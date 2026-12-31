#!/usr/bin/env python3
"""Publish a validated national batch without replacing immutable history.

Only the Git remote is contacted; the collector is never called. Keep the
original worktree and uploaded batch intact. Never force-push or merge.
"""
from __future__ import annotations

import argparse
from datetime import date
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from scripts.snapshot_national_afo import archive_complete_batch, load_active_afo_catalog, SEASON

CATALOG = "data/national_area_catalog/national_area_catalog.csv"
ROOT = "data/national_afo_snapshots"
DASH = "data/national_afo_dashboard.json"
COLLECTOR = "scripts/snapshot_national_afo.py"
MAIN = "refs/heads/main"
MAX_ATTEMPTS = 2
FETCH_DEPTH = 32


class Hold(RuntimeError):
    """Publication stopped; use the retained artifact, not new source calls."""


def require(condition, reason):
    if not condition:
        raise Hold(reason)


def json_bytes(raw):
    def pairs(items):
        result = {}
        for k, v in items:
            require(k not in result, "duplicate JSON key")
            result[k] = v
        return result

    def bad(_):
        raise Hold("nonfinite JSON value")

    return json.loads(raw, object_pairs_hook=pairs, parse_constant=bad)


def valid_day(value):
    require(isinstance(value, str), "invalid snapshot date")
    require(date.fromisoformat(value).isoformat() == value, "invalid snapshot date")
    return value


class Git:
    def __init__(self, root):
        self.root = root

    def run(self, *args, data=None, env=None, check=True):
        return subprocess.run(
            ["git", "-C", str(self.root), *args], input=data, capture_output=True,
            env=env, check=check, timeout=120,
        )

    def out(self, *args, **kwargs):
        return self.run(*args, **kwargs).stdout.decode().strip()

    def tree(self, rev, *paths):
        result = {}
        raw = self.run("ls-tree", "-r", "-z", rev, "--", *paths).stdout
        for line in raw.split(b"\0"):
            if not line:
                continue
            meta, name = line.split(b"\t", 1)
            mode, kind, oid = meta.decode().split(" ")
            result[name.decode()] = (mode, kind, oid)
        return result

    def blob(self, oid):
        return self.run("cat-file", "blob", oid).stdout

    def fetch(self):
        # The Actions checkout is shallow. Bound ancestry retrieval and HOLD
        # rather than rebasing over an unverified or rewritten main.
        self.run("fetch", "--no-tags", f"--depth={FETCH_DEPTH}", "origin", MAIN)
        return self.out("rev-parse", "FETCH_HEAD")

    def push(self, commit):
        return self.run("push", "origin", f"{commit}:{MAIN}", check=False)


def regular(root, rel):
    path = root / rel
    require(path.is_file() and not path.is_symlink() and
            path.resolve().is_relative_to(root.resolve()) and
            all(not parent.is_symlink() for parent in path.parents
                if parent != root and parent.is_relative_to(root)),
            f"missing or unsafe candidate path: {rel}")
    return path.read_bytes()


def candidate(git, base):
    require(git.out("rev-parse", "HEAD") == base, "checkout is not approved base")
    require(re.fullmatch(r"[0-9a-f]{40}", base) is not None, "invalid base SHA")
    raw = regular(git.root, DASH)
    dash = json_bytes(raw)
    day = valid_day(dash["snapshot_date"])
    season = dash["hunting_season"]
    require(season == SEASON, "unexpected collection season")
    catalogue = regular(git.root, CATALOG)
    base_inputs = git.tree(base, CATALOG, COLLECTOR)
    require(set(base_inputs) == {CATALOG, COLLECTOR}, "base input missing")
    require(git.blob(base_inputs[CATALOG][2]) == catalogue, "catalogue modified")
    require(git.blob(base_inputs[COLLECTOR][2]) == regular(git.root, COLLECTOR),
            "collector modified")
    require(all(v[:2] == ("100644", "blob") for v in base_inputs.values()),
            "unsafe base input mode")
    items = load_active_afo_catalog(git.root / CATALOG, season)
    expected = {x["afo_id"]: x for x in items}
    require(len(expected) == len(items) and expected, "empty or duplicate catalogue")
    files = {DASH: raw}
    records = []
    for afo, item in sorted(expected.items()):
        require(re.fullmatch(r"\d{2}-\d{3}", afo) is not None, "invalid area ID")
        rel = f"{ROOT}/{afo}/{day}.json"
        data = regular(git.root, rel)
        record = json_bytes(data)
        require(record["snapshot_date"] == day, "record date mismatch")
        require(record.get("report_id") == "3" and record.get("boundary_mode") == "current",
                "record report or boundary mismatch")
        require(all(record.get(key) == value for key, value in item.items()),
                f"record catalogue scope mismatch: {afo}")
        records.append(record)
        files[rel] = data
    # Rebuild with the existing archive writer in disposable storage. Check
    # exact bytes, dashboard membership and sums, never mutate source files.
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / ROOT
        archive_complete_batch(records, target, season, set(expected), day)
        for rel, data in files.items():
            require((Path(tmp) / rel).read_bytes() == data,
                    f"candidate/archive parity mismatch: {rel}")
    # Reject unexpected dated files (also untracked) and changes outside the
    # candidate within the archive. The real index remains untouched.
    local_day = {p.relative_to(git.root).as_posix()
                 for p in (git.root / ROOT).glob(f"*/{day}.json")}
    require(local_day == set(files) - {DASH}, "unexpected same-day membership")
    status = git.run("status", "--porcelain=v1", "-z", "--untracked-files=all",
                     "--", ROOT, DASH).stdout
    for entry in status.split(b"\0"):
        if not entry:
            continue
        require(entry[:2] in {b"??", b" M", b"M ", b"A ", b"AM"} and
                entry[3:].decode() in files, "unexpected archive change")
    # Hash each file once; commit-tree uses those immutable object IDs.
    blobs = {rel: git.out("hash-object", "-w", "--stdin", data=body)
             for rel, body in files.items()}
    return day, blobs, base_inputs


def plan(git, fresh, day, blobs, inputs):
    require(git.tree(fresh, CATALOG, COLLECTOR) == inputs,
            "catalogue or collector changed on main")
    tree = git.tree(fresh, ROOT, DASH)
    day_paths = {name for name in tree if name.startswith(ROOT + "/") and
                 name.endswith("/" + day + ".json")}
    require(day_paths <= set(blobs) - {DASH}, "unexpected same-day remote membership")
    changes = {}
    for rel, oid in blobs.items():
        current = tree.get(rel)
        if current:
            require(current[:2] == ("100644", "blob"), f"unexpected mode: {rel}")
        if rel == DASH and current:
            live_day = valid_day(json_bytes(git.blob(current[2]))["snapshot_date"])
            if live_day > day:
                continue
            if live_day == day:
                require(current[2] == oid, "different same-day dashboard")
                continue
        elif current:
            require(current[2] == oid, f"immutable collision: {rel}")
            continue
        changes[rel] = oid
    return changes


def commit_on(git, fresh, changes, day):
    # A disposable index starts with exactly the fresh main tree. No git
    # reset, rebase, checkout, force push or working-tree edits are needed.
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(tmp) / "index"))
        git.run("read-tree", fresh, env=env)
        payload = "".join(f"100644 {oid}\t{rel}\n" for rel, oid in sorted(changes.items()))
        git.run("update-index", "--index-info", data=payload.encode(), env=env)
        tree = git.out("write-tree", env=env)
        changed = git.run("diff-tree", "--no-commit-id", "--name-only", "-r", "-z",
                          fresh, tree).stdout
        require(set(filter(None, changed.decode().split("\0"))) == set(changes),
                "commit tree path mismatch")
        return git.out("commit-tree", tree, "-p", fresh,
                       "-m", f"Add daily national ÄFO avskjutning snapshot {day}")


def publish(git, base):
    day, blobs, inputs = candidate(git, base)
    # Compare against the original base as well, so an altered pre-existing
    # immutable file cannot be smuggled in via an upstream deletion.
    plan(git, base, day, blobs, inputs)
    original = git.tree(base, ROOT, DASH)
    previous = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        fresh = git.fetch()
        require(git.run("merge-base", "--is-ancestor", base, fresh, check=False).returncode == 0,
                "main ancestry not established")
        if previous is not None:
            require(fresh != previous and
                    git.run("merge-base", "--is-ancestor", previous, fresh, check=False).returncode == 0,
                    "push failed without verified main advance")
        changes = plan(git, fresh, day, blobs, inputs)
        fresh_tree = git.tree(fresh, ROOT, DASH)
        require(all(rel in fresh_tree for rel in blobs if rel in original),
                "candidate path removed from main")
        if not changes:
            return {"status": "ALREADY_PRESENT", "day": day, "main": fresh, "attempt": attempt}
        commit = commit_on(git, fresh, changes, day)
        result = git.push(commit)
        if result.returncode == 0:
            return {"status": "PUBLISHED", "day": day, "commit": commit,
                    "parent": fresh, "files": len(changes), "attempt": attempt}
        previous = fresh
    raise Hold("bounded push attempts exhausted; retain uploaded batch")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--base", required=True)
    args = parser.parse_args()
    try:
        require(os.environ.get("GITHUB_REF") == MAIN, "publication restricted to main")
        result = publish(Git(args.root.resolve()), args.base)
        print(json.dumps(result, sort_keys=True))
    except (Hold, ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
        # Avoid echoing raw Git stderr (may contain credentials or remote URLs).
        reason = str(exc) if isinstance(exc, Hold) else type(exc).__name__
        print(json.dumps({"status": "HOLD", "reason": reason, "retained_artifact": True}))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

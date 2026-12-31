"""N4c.2b3b: observe denied endpoint names, never submit a POST.

Use the existing metadata guard without expanding the transport allowlist.
Only a bounded, conventional exact path corroborated by a quoted literal in
an already permitted root/script response can be emitted. This establishes
naming evidence, not endpoint purpose, request schema or authorization.
"""
from __future__ import annotations

import json
import os
import re
from urllib.parse import urlsplit

from . import afo_season_metadata as s
from . import afo_real_report3_review as review

CONFIRM = "N4C-REPORT3-HOME-ENDPOINT-NAMES-ONCE"
MAX_LITERALS = 64
STAGES = ("SELECTOR_STRUCTURE", "SELECT_FROM", "SELECT_TO")
EXPECTED_CLASSES = {f"{stage}:POST:xhr:HOME_FAMILY:NO_QUERY": 1 for stage in STAGES}
ROOT_PATH = urlsplit(s.ROOT).path
ACTION = re.compile(r"[A-Za-z]{3,40}")
SENSITIVE = re.compile(r"token|password|secret|cookie|credential|session|auth|apikey", re.I)
# Exact quoted literals only, no computed URLs, queries, arbitrary path segments,
# or matching a substring within a longer quoted value.
PREFIXES = (s.ROOT, ROOT_PATH, "./", "")
LITERAL = re.compile(rb"""(['"])([^'"\r\n]{1,160})\1""")


def safe_relative(value):
    """Return one conventional case-preserved Home/action path or None."""
    if not isinstance(value, str) or not value.startswith("Home/"):
        return None
    action = value[5:]
    if not ACTION.fullmatch(action) or SENSITIVE.search(action):
        return None
    return value


def exact_denied_path(method, url, resource, stage):
    if method != "POST" or resource != "xhr" or stage not in STAGES:
        return None
    if not isinstance(url, str) or not url.startswith(s.ROOT):
        return None
    # String equality avoids normalization of encoded paths, query/fragment,
    # credentials, alternate hosts, ports, suffixes or case.
    return safe_relative(url[len(s.ROOT):])


def static_literals(body):
    """Only public quoted literals in existing admitted response bytes."""
    for match in LITERAL.finditer(body):
        try:
            value = match.group(2).decode("ascii")
        except UnicodeDecodeError:
            continue
        for prefix in PREFIXES:
            if value.startswith(prefix):
                name = safe_relative(value[len(prefix):])
                if name is not None:
                    yield name
                    break


class NamesBudget(s.Budget):
    def __init__(self, clock=s.time.monotonic):
        super().__init__(clock)
        self.literals = {}
        self.literal_overflow = False
        self.denied_names = []
        self.name_overflow = False

    def remember_body(self, body, resource):
        if resource not in {"document", "script"} or self.literal_overflow:
            return
        sha = s.digest(body)
        for name in static_literals(body):
            if name in self.literals:
                continue
            if len(self.literals) == MAX_LITERALS:
                self.literals.clear()
                self.literal_overflow = True
                return
            self.literals[name] = {"resource": resource, "body_sha256": sha}

    def reserve(self, method, url, resource):
        try:
            return super().reserve(method, url, resource)
        except s.ProbeHold as exc:
            if exc.reason is s.Reason.REQUEST_SCOPE:
                if len(self.denied_names) >= len(STAGES):
                    self.name_overflow = True
                else:
                    self.denied_names.append((self.stage, exact_denied_path(method, url, resource, self.stage)))
            raise

    def fetch(self, method, url, resource):
        body, mime = super().fetch(method, url, resource)
        self.remember_body(body, resource)
        return body, mime


def diagnostic_result(budget, exc, roster, roster_receipt, at, env, previous):
    """Keep only safely corroborated names; never grant subsequent transport."""
    out = s.hold_receipt(budget, exc)
    out.update({"endpoint_diagnostic_status": "HOLD", "endpoint_observations": [],
                "transport_qualified": False, "national_collection_authorized": False,
                "post_submissions_via_guard": 0, "endpoint_purpose_verified": False})
    partial = s.partial_observation(budget, exc, roster, roster_receipt, at, env)
    if partial is not None:
        out["selector_observation"] = partial
    if (partial is None or partial["choices"] != previous["season_choices"]
            or previous["blocked_request_classes"] != EXPECTED_CLASSES
            or budget.blocked_request_classes != EXPECTED_CLASSES
            or budget.literal_overflow or budget.name_overflow
            or len(budget.denied_names) != len(STAGES)
            or sorted(stage for stage, _ in budget.denied_names) != sorted(STAGES)):
        return out
    for stage, name in budget.denied_names:
        witness = budget.literals.get(name)
        if witness is not None:
            out["endpoint_observations"].append({"stage": stage, "method": "POST",
                "resource": "xhr", "relative_path": name, "static_literal": witness,
                "transmitted": False})
    if len(out["endpoint_observations"]) == len(STAGES):
        out["endpoint_diagnostic_status"] = "ENDPOINT_NAMES_OBSERVED_ONLY"
    return out


def owner(env):
    if env.get("N4C_SEASON_CONFIRMATION") != CONFIRM:
        raise ValueError("New separate owner confirmation required")
    s.owner(dict(env, N4C_SEASON_CONFIRMATION=s.CONFIRM))


def precheck(env, at):
    owner(env)
    raw, meta, roster, evidence = (s.CAT.read_bytes(), s.META.read_bytes(),
                                    s.ROSTER.read_bytes(), review.EVIDENCE.read_bytes())
    previous = review.review_scope(raw, meta, roster, evidence)
    roster_sha = s.qualify_witness(raw, meta, json.loads(roster), at)
    return previous, roster_sha, s.digest(roster)


def main():
    previous, roster, roster_receipt = precheck(os.environ, s.now_utc())
    budget = NamesBudget()
    try:
        s.observe(budget)
    except Exception as exc:
        result = diagnostic_result(budget, exc, roster, roster_receipt, s.now_utc(), os.environ, previous)
    else:
        # A changed portal with no denied requests is not evidence about the
        # exact historical three calls. Do not mark transport qualified.
        result = {"status": "HOLD", "endpoint_diagnostic_status": "HOLD",
                  "reason": "EXPECTED_DENIALS_NOT_OBSERVED", "endpoint_observations": [],
                  "source_gets": budget.gets, "body_bytes": budget.bytes,
                  "transport_qualified": False, "national_collection_authorized": False}
    print(json.dumps(result))
    # Green workflow is names-only success; top-level transport remains HOLD.
    if result["endpoint_diagnostic_status"] != "ENDPOINT_NAMES_OBSERVED_ONLY":
        raise SystemExit(1)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        print(json.dumps({"status": "HOLD", "endpoint_diagnostic_status": "HOLD",
                          "reason": "PRECHECK_FAILED", "national_collection_authorized": False}))
        raise SystemExit(1)

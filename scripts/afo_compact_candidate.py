"""Offline-only compact report-3 receipt store; no cloud, portal or publisher.

Keep exact canonical receipt bytes reconstructable. Compress immutable row
payloads separately from dated receipts, reuse by SHA-256, never infer deletion.
SQLite is a disposable rehearsal substrate, not an Azure implementation.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import tempfile
import zlib
from pathlib import Path

from .afo_durable_recovery import PATH, ZERO
from .afo_recovery_checkpoint import create, digest, encoded, recover

MAX_OBJECT = 8 * 1024 * 1024
MAX_BYTES = 512 * 1024 * 1024
MAX_ENTRIES = 800
MAX_SESSIONS = 3
REVIEW_RESERVE = 128 * 1024
MAX_REFS = 10_000
KEY = re.compile(r"[a-f0-9]{64}")
# Keep path metadata out of the source payload; no reserved-marker collision.
ROW_PATHS = (
    ("record", "raw_area_rows"),
    ("record", "source_capture", "payload", "Data", "TableDataFormatted"),
    ("rejected_record", "raw_area_rows"),
    ("rejected_record", "source_capture", "payload", "Data", "TableDataFormatted"),
    ("rejected_capture", "payload", "Data", "TableDataFormatted"),
)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def decode(body, size):
    if type(size) is not int or not 0 < size <= MAX_OBJECT:
        raise ValueError("Invalid uncompressed object size")
    z = zlib.decompressobj()
    raw = z.decompress(body, size + 1)
    if len(raw) != size or not z.eof or z.unused_data or z.unconsumed_tail:
        raise ValueError("Invalid compressed object")
    return raw


def canonical(raw):
    value = json.loads(raw)
    if encoded(value) != raw:
        raise ValueError("Noncanonical JSON")
    return value


def parent(value, path):
    for key in path[:-1]:
        if not isinstance(value, dict) or key not in value:
            return None
        value = value[key]
    return value if isinstance(value, dict) else None


def decompose(value):
    """Separate exact row lists; keep order, repeats, unknown fields and timestamps."""
    raw = encoded(value)
    if len(raw) > MAX_OBJECT:
        raise ValueError("Receipt exceeds encoded-byte bound")
    template = canonical(raw)
    refs, objects = [], {}
    count = 0
    for path in ROW_PATHS:
        node = parent(template, path)
        if node is None or not isinstance(node.get(path[-1]), list):
            continue
        keys = []
        for row in node[path[-1]]:
            row_raw = encoded(row)
            key = sha(row_raw)
            objects[key] = row_raw
            keys.append(key)
        count += len(keys)
        if count > MAX_REFS:
            raise ValueError("Too many row references")
        node[path[-1]] = None
        refs.append([list(path), keys])
    manifest = encoded({"template": template, "refs": refs})
    if len(manifest) > MAX_OBJECT:
        raise ValueError("Manifest exceeds encoded-byte bound")
    return raw, manifest, objects


def reconstruct(manifest, get, size, expected):
    value = canonical(manifest)
    if not isinstance(value, dict) or set(value) != {"template", "refs"}:
        raise ValueError("Malformed compact manifest")
    template = value["template"]
    seen, count, restored_bytes = set(), 0, len(manifest)
    for path, keys in value["refs"]:
        p = tuple(path)
        node = parent(template, p) if p in ROW_PATHS else None
        if p in seen or node is None or p[-1] not in node or node[p[-1]] is not None or not isinstance(keys, list):
            raise ValueError("Unexpected row reference path")
        seen.add(p)
        count += len(keys)
        if count > MAX_REFS:
            raise ValueError("Too many references")
        rows = []
        for key in keys:
            if not isinstance(key, str) or not KEY.fullmatch(key):
                raise ValueError("Invalid row hash")
            raw = get(key)
            restored_bytes += len(raw)
            if restored_bytes > 2 * MAX_OBJECT:
                raise ValueError("Reconstruction byte bound")
            if sha(raw) != key:
                raise ValueError("Row hash mismatch")
            rows.append(canonical(raw))
        node[p[-1]] = rows
    raw = encoded(template)
    if len(raw) != size or sha(raw) != expected:
        raise ValueError("Receipt reconstruction mismatch")
    return template


class CompactJournal:
    """One exact frozen synthetic collection in a shared local object store.

    The caller holds the separate SQLite writer gate over the entire session.
    The append transaction includes new rows, receipt, head and logical budget.
    """
    def __init__(self, path, basis, *, new_store=False, new_collection=False,
                 expected_head=None, byte_limit=MAX_BYTES, entry_limit=MAX_ENTRIES):
        self.basis = basis
        self.cid = basis["collection_id"]
        if (not re.fullmatch(r"compact-fixture-[a-zA-Z0-9_-]+", self.cid)
                or len(basis["candidates"]) > 129
                or not all(i["county"] == "Synthetic" for i in basis["candidates"].values())):
            raise ValueError("Synthetic candidate only")
        if not 0 < byte_limit <= MAX_BYTES or not 0 < entry_limit <= MAX_ENTRIES:
            raise ValueError("Invalid budget")
        if new_store:
            with path.open("xb"):
                pass
        self.db = sqlite3.connect(path.resolve().as_uri() + "?mode=rw", uri=True, timeout=0, isolation_level=None)
        try:
            self.db.execute("PRAGMA synchronous=FULL")
            self.db.execute("PRAGMA foreign_keys=ON")
            if new_store:
                self.db.executescript("""
                    CREATE TABLE objects (hash TEXT PRIMARY KEY, size INTEGER NOT NULL, body BLOB NOT NULL);
                    CREATE TABLE heads (cid TEXT PRIMARY KEY, basis TEXT NOT NULL, n INTEGER NOT NULL,
                        hash TEXT NOT NULL, used INTEGER NOT NULL, sessions INTEGER NOT NULL,
                        byte_limit INTEGER NOT NULL, entry_limit INTEGER NOT NULL);
                    CREATE TABLE receipts (cid TEXT NOT NULL, n INTEGER NOT NULL, path TEXT NOT NULL,
                        prev TEXT NOT NULL, hash TEXT NOT NULL, payload_hash TEXT NOT NULL,
                        size INTEGER NOT NULL, manifest_size INTEGER NOT NULL, manifest BLOB NOT NULL,
                        PRIMARY KEY(cid,n), UNIQUE(cid,path), FOREIGN KEY(cid) REFERENCES heads(cid));
                """)
            self.db.execute("BEGIN IMMEDIATE")
            if new_collection:
                if expected_head is not None:
                    raise ValueError("New collection cannot have predecessor")
                self.db.execute("INSERT INTO heads VALUES(?,?,?,?,?,?,?,?)",
                                (self.cid, digest(basis), 0, ZERO, 0, 0, byte_limit, entry_limit))
            row = self.db.execute("SELECT basis,n,hash,used,sessions,byte_limit,entry_limit FROM heads WHERE cid=?", (self.cid,)).fetchone()
            if row is None or row[0] != digest(basis) or row[5:] != (byte_limit, entry_limit):
                raise ValueError("Collection basis or budget mismatch")
            if not new_collection and (expected_head is None or row[2] != expected_head):
                raise ValueError("Independent expected head required and must match")
            self.n, self.head, self.used, self.sessions = row[1:5]
            self.byte_limit, self.entry_limit = byte_limit, entry_limit
            if self.sessions >= MAX_SESSIONS:
                raise ValueError("Session budget exhausted")
            self.verify()
            self.db.execute("UPDATE heads SET sessions=sessions+1 WHERE cid=?", (self.cid,))
            self.db.commit()
        except BaseException:
            self.db.close()
            raise

    def close(self):
        self.db.close()

    def get(self, key):
        row = self.db.execute("SELECT size,body FROM objects WHERE hash=?", (key,)).fetchone()
        if row is None:
            raise ValueError("Missing row object")
        raw = decode(row[1], row[0])
        if sha(raw) != key:
            raise ValueError("Corrupt row object")
        return raw

    def validate_path(self, path, n, value):
        if not PATH.fullmatch(path) or (n == 1) != (path == "basis.json"):
            raise ValueError("Invalid receipt path")
        if n == 1 and value != self.basis:
            raise ValueError("Basis differs")
        if path.startswith("areas/") and path.split("/")[1] not in self.basis["candidates"]:
            raise ValueError("Unknown area")

    def verify(self, root=None):
        n, previous, used = 0, ZERO, 0
        for seq, path, prev, token, ph, size, ms, body in self.db.execute(
            "SELECT n,path,prev,hash,payload_hash,size,manifest_size,manifest FROM receipts WHERE cid=? ORDER BY n", (self.cid,)):
            n += 1
            if seq != n or prev != previous or token != digest([self.cid, n, prev, path, ph]):
                raise ValueError("Receipt chain mismatch")
            value = reconstruct(decode(body, ms), self.get, size, ph)
            self.validate_path(path, n, value)
            used += size
            previous = token
            if root is not None:
                create(root / path, value)
        if (n, previous, used) != (self.n, self.head, self.used) or n > self.entry_limit or used > self.byte_limit:
            raise ValueError("Head or budget mismatch")

    def append(self, path, value):
        n = self.n + 1
        self.validate_path(path, n, value)
        raw, manifest, objects = decompose(value)
        # Reserve a maximum-sized outcome and review before any new source call.
        # This is a conservative canonical-byte budget, not physical storage cost.
        start = path.endswith(".start.json")
        reserve = MAX_OBJECT + REVIEW_RESERVE if start else 0
        entries = 2 if start else 0
        if self.used + len(raw) + reserve > self.byte_limit or n + entries > self.entry_limit:
            raise ValueError("Receipt/reserved outcome budget exhausted")
        ph = sha(raw)
        token = digest([self.cid, n, self.head, path, ph])
        self.db.execute("BEGIN IMMEDIATE")
        try:
            for key, body in objects.items():
                self.db.execute("INSERT OR IGNORE INTO objects VALUES(?,?,?)",
                                (key, len(body), zlib.compress(body)))
                if self.get(key) != body:
                    raise ValueError("Existing row object mismatch")
            self.db.execute("INSERT INTO receipts VALUES(?,?,?,?,?,?,?,?,?)",
                (self.cid, n, path, self.head, token, ph, len(raw), len(manifest), zlib.compress(manifest)))
            changed = self.db.execute("UPDATE heads SET n=?,hash=?,used=? WHERE cid=? AND n=? AND hash=? AND used=?",
                (n, token, self.used + len(raw), self.cid, self.n, self.head, self.used)).rowcount
            if changed != 1:
                raise ValueError("Stale head")
            got = self.db.execute("SELECT size,manifest_size,manifest FROM receipts WHERE cid=? AND n=?", (self.cid, n)).fetchone()
            if encoded(reconstruct(decode(got[2], got[1]), self.get, got[0], ph)) != raw:
                raise ValueError("Receipt readback mismatch")
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise
        self.n, self.head, self.used = n, token, self.used + len(raw)
        got = self.db.execute("SELECT size,manifest_size,manifest FROM receipts WHERE cid=? AND n=?", (self.cid, n)).fetchone()
        if encoded(reconstruct(decode(got[2], got[1]), self.get, got[0], ph)) != raw:
            raise ValueError("Committed receipt readback mismatch")

    def metrics(self):
        n, rows = self.db.execute("SELECT count(*),coalesce(sum(length(body)),0) FROM objects").fetchone()
        refs = self.db.execute("SELECT coalesce(sum(length(manifest)),0) FROM receipts").fetchone()[0]
        return {"unique_row_objects": n, "compressed_row_bytes": rows, "compressed_manifest_bytes": refs,
                "collection_logical_bytes": self.used, "collection_entries": self.n,
                "head": self.head}


async def recover_compact(path, basis, fetch, now, sleep, *, new_store=False,
                          new_collection=False, expected_head=None, repaired_ids=(),
                          byte_limit=MAX_BYTES, entry_limit=MAX_ENTRIES):
    """Rehearse existing recovery contract with a compact persistent journal."""
    path = path.resolve()
    gate_path = path.with_name(path.name + ".writer")
    if new_store:
        with gate_path.open("xb"):
            pass
    gate = sqlite3.connect(gate_path.as_uri() + "?mode=rw", uri=True, isolation_level=None, timeout=0)
    try:
        gate.execute("BEGIN IMMEDIATE")
        journal = CompactJournal(path, basis, new_store=new_store, new_collection=new_collection,
                                 expected_head=expected_head, byte_limit=byte_limit, entry_limit=entry_limit)
        try:
            with tempfile.TemporaryDirectory(prefix="compact-afo-") as directory:
                root = Path(directory)
                journal.verify(root)
                result = await recover(root, basis, fetch, now, sleep, repaired_ids=repaired_ids, persist=journal.append)
                journal.verify()
                return {"receipt": result, "metrics": journal.metrics()}
        finally:
            journal.close()
    finally:
        gate.close()

"""Offline-only durable receipt journal for report-3 recovery.

SQLite is a disposable local qualification substrate, not a cloud provider.
Each receipt and its generation/head advance commit in one transaction.
The independent writer gate is held for the whole restore/fetch session.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import tempfile
from pathlib import Path

from .afo_recovery_checkpoint import create, digest, encoded, recover

ZERO = "0" * 64
PATH = re.compile(r"basis\.json|areas/[0-9]{2}-[0-9]{3}/0[1-3]\.(?:start|result)\.json|reviews/[0-9a-f]{32}\.json")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def entry_hash(generation, previous, path, payload_hash):
    return digest([generation, previous, path, payload_hash])


class Journal:
    """One frozen collection per database. Caller supplies its expected basis."""

    def __init__(self, path: Path, basis, *, initialize=False):
        if initialize:
            # Explicit new-collection permission, never silently reinitialize.
            with path.open("xb"):
                pass
        self.db = sqlite3.connect(path.resolve().as_uri() + "?mode=rw", uri=True,
                                  timeout=0, isolation_level=None)
        try:
            self.db.execute("PRAGMA synchronous=FULL")
            self.db.execute("PRAGMA journal_mode=DELETE")
            self.db.execute("BEGIN IMMEDIATE")
            if initialize:
                self.db.execute("""CREATE TABLE head (
                singleton INTEGER PRIMARY KEY CHECK(singleton=1), basis TEXT NOT NULL,
                generation INTEGER NOT NULL, hash TEXT NOT NULL)""")
                self.db.execute("""CREATE TABLE receipts (
                generation INTEGER PRIMARY KEY, path TEXT UNIQUE NOT NULL,
                payload BLOB NOT NULL, payload_hash TEXT NOT NULL,
                previous TEXT NOT NULL, hash TEXT NOT NULL)""")
                self.db.execute("INSERT INTO head VALUES (1, ?, 0, ?)",
                            (digest(basis), ZERO))
            self.db.commit()
            self.basis = basis
            self.generation, self.head = self.verify()[0]
        except BaseException:
            self.db.close()
            raise

    def close(self):
        self.db.close()

    def verify(self):
        row = self.db.execute("SELECT basis,generation,hash FROM head WHERE singleton=1").fetchone()
        if row is None or row[0] != digest(self.basis):
            raise ValueError("Frozen journal basis mismatch")
        previous = ZERO
        generation = 0
        files = []
        for n, path, payload, payload_hash, prev, h in self.db.execute(
                "SELECT generation,path,payload,payload_hash,previous,hash FROM receipts ORDER BY generation"):
            generation += 1
            if (n != generation or not PATH.fullmatch(path) or prev != previous
                    or sha(payload) != payload_hash
                    or h != entry_hash(n, previous, path, payload_hash)):
                raise ValueError("Journal receipt integrity mismatch")
            value = json.loads(payload)
            if encoded(value) != payload:
                raise ValueError("Noncanonical receipt")
            if n == 1 and (path != "basis.json" or value != self.basis):
                raise ValueError("Journal basis receipt mismatch")
            if path.startswith("areas/") and path.split("/")[1] not in self.basis["candidates"]:
                raise ValueError("Unknown journal area")
            files.append((path, value))
            previous = h
        if (generation, previous) != tuple(row[1:]):
            raise ValueError("Journal head mismatch")
        return (generation, previous), files

    def append(self, path, value):
        if not PATH.fullmatch(path):
            raise ValueError("Invalid receipt path")
        payload = encoded(value)
        payload_hash = sha(payload)
        n = self.generation + 1
        h = entry_hash(n, self.head, path, payload_hash)
        self.db.execute("BEGIN IMMEDIATE")
        try:
            # Stale connections cannot advance a newer head.
            changed = self.db.execute("""UPDATE head SET generation=?,hash=?
                WHERE singleton=1 AND basis=? AND generation=? AND hash=?""",
                (n, h, digest(self.basis), self.generation, self.head)).rowcount
            if changed != 1:
                raise ValueError("Stale journal head")
            self.db.execute("INSERT INTO receipts VALUES (?,?,?,?,?,?)",
                            (n, path, payload, payload_hash, self.head, h))
            actual = self.db.execute("SELECT payload,payload_hash FROM receipts WHERE generation=?", (n,)).fetchone()
            if actual != (payload, payload_hash):
                raise ValueError("Receipt readback mismatch")
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise
        # Post-commit readback before acknowledging, not an external witness.
        actual = self.db.execute("SELECT payload,payload_hash FROM receipts WHERE generation=?", (n,)).fetchone()
        if actual != (payload, payload_hash):
            raise ValueError("Committed receipt readback mismatch")
        self.generation, self.head = n, h

    def restore(self, root):
        if not root.is_dir() or any(root.iterdir()):
            raise ValueError("Restore requires empty working directory")
        head, files = self.verify()
        if head != (self.generation, self.head):
            raise ValueError("Journal changed during session")
        for path, value in files:
            create(root / path, value)


async def recover_durable(database: Path, basis, fetch, now, sleep, *, repaired_ids=(), initialize=False):
    """Rebuild disposable working state from committed journal every invocation.

    The gate database is never deleted or replaced. OS/SQLite releases the
    transaction on process death; a second local process fails before fetch.
    No cloud lock, provider authorization or live dispatch is implemented.
    """
    database = database.resolve()
    gate_path = database.with_name(database.name + ".writer")
    if initialize:
        with gate_path.open("xb"):
            pass
    gate = sqlite3.connect(gate_path.as_uri() + "?mode=rw", uri=True,
                           timeout=0, isolation_level=None)
    try:
        gate.execute("BEGIN IMMEDIATE")
        journal = Journal(database, basis, initialize=initialize)
        try:
            with tempfile.TemporaryDirectory(prefix="afo-recovery-working-") as directory:
                root = Path(directory)
                journal.restore(root)
                result = await recover(root, basis, fetch, now, sleep,
                                       repaired_ids=repaired_ids, persist=journal.append)
                journal.verify()
                return result
        finally:
            journal.close()
    finally:
        gate.close()

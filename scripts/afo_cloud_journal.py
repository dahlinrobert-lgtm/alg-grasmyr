"""N4a.4 synthetic-only remote receipt journal. No source or credential discovery.

Azure adapter consumes an explicitly supplied container. No production entry
point, auto lease break, or writes outside a unique synthetic namespace.
"""
from __future__ import annotations

import hashlib
import json
import re
import tempfile
from pathlib import Path

from .afo_durable_recovery import PATH, ZERO
from .afo_recovery_checkpoint import create, digest, encoded, freeze, recover
from datetime import datetime, timezone

MAX_BYTES = 128 * 1024
MAX_ENTRIES = 24
MAX_OPERATIONS = 100
PREFIX = "national-algdata/report3-recovery-n4-synthetic/"
HASH = re.compile(r"[0-9a-f]{64}")
COLLECTION = re.compile(r"synthetic-n4-[0-9]{1,20}-[0-9]{1,4}")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def decode(raw):
    if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_BYTES:
        raise ValueError("Object size outside synthetic limit")
    value = json.loads(raw)
    if not isinstance(value, dict) or encoded(value) != raw:
        raise ValueError("Noncanonical object")
    return value


class AzureObjects:
    """Narrow synchronous Azure SDK boundary, with counted logical operations."""
    def __init__(self, container, collection, *, match_condition=None):
        if not COLLECTION.fullmatch(collection):
            raise ValueError("Synthetic collection only")
        if getattr(container, "container_name", None) != "national-algdata":
            raise ValueError("Unexpected container")
        if getattr(container, "account_name", None) != "stskogkolldata":
            raise ValueError("Unexpected account")
        if match_condition is None:
            from azure.core import MatchConditions
            match_condition = MatchConditions.IfNotModified
        self.container, self.prefix = container, PREFIX + collection + "/"
        self.condition = match_condition
        self.operations = 0

    def _blob(self, key):
        if key != "head.json" and not re.fullmatch(r"entries/[0-9a-f]{64}\.json", key):
            raise ValueError("Forbidden object key")
        return self.container.get_blob_client(self.prefix + key)

    def _count(self):
        if self.operations >= MAX_OPERATIONS:
            raise RuntimeError("Storage operation budget exhausted")
        self.operations += 1

    def create(self, key, raw):
        decode(raw)
        self._count()
        self._blob(key).upload_blob(raw, overwrite=False, timeout=10)

    def read(self, key):
        self._count()
        d = self._blob(key).download_blob(offset=0, length=MAX_BYTES+1, timeout=10)
        value = d.readall()
        decode(value)
        # ETag from this same download, never a separate properties request.
        etag = d.properties.etag
        if not isinstance(etag, str) or not etag:
            raise ValueError("Missing download ETag")
        return value, etag

    def acquire(self):
        self._count()
        return self._blob("head.json").acquire_lease(lease_duration=-1, timeout=10)

    def renew(self, lease):
        self._count()
        lease.renew(timeout=10)

    def release(self, lease):
        self._count()
        lease.release(timeout=10)

    def cas(self, raw, etag, lease):
        decode(raw)
        self._count()
        self._blob("head.json").upload_blob(raw, overwrite=True, etag=etag,
            match_condition=self.condition, lease=lease, timeout=10)


class RemoteJournal:
    """Immutable content-addressed entries; leased head is the sole commit point."""
    def __init__(self, objects, basis, *, initialize=False, expected_head=None):
        self.objects, self.basis = objects, basis
        collection = basis["collection_id"]
        # Exact fixed synthetic roster; this qualification code is not yet a
        # general real-data journal or a production source dispatcher.
        fixed = [{"afo_id": f"01-00{i}", "county": "Test", "county_portal_value": "01",
                  "afo_name": f"ÄFO {i}", "afo_portal_value": str(i),
                  "hunting_season": "2026/2027", "expected_ajo_ids": [str(900000+i)]}
                 for i in range(1, 4)]
        synthetic = freeze(collection, "2026-12-30", "2026/2027", fixed, "a"*64,
                           datetime(2026, 12, 30, 12, tzinfo=timezone.utc))
        if (not COLLECTION.fullmatch(collection) or basis != synthetic
                or objects.prefix != PREFIX + collection + "/"):
            raise ValueError("Exact synthetic fixture only")
        self.basis_hash = digest(basis)
        self.paths = set()
        self.head = self._head(0, ZERO)
        if initialize:
            if expected_head is not None:
                raise ValueError("Initialization cannot have a predecessor")
            objects.create("head.json", encoded(self.head))
        self.lease = objects.acquire()
        # On any error after acquire, retain the infinite lease for manual
        # review; never automatically break an ambiguous/in-flight writer.
        self.head, self.etag = self._read_head()
        if initialize and self.head != self._head(0, ZERO):
            raise ValueError("Nonempty initial head")
        if expected_head is not None and self.head["hash"] != expected_head:
            raise ValueError("Independent handoff head mismatch")
        if not initialize and self.head["generation"] == 0:
            raise ValueError("Uncommitted initial journal requires review")
        self.files = self._verify_chain()

    def _head(self, n, h):
        return {"schema": "afo_cloud_journal_v1", "basis": self.basis_hash,
                "generation": n, "hash": h, "production_write": False}

    def _read_head(self):
        raw, etag = self.objects.read("head.json")
        h = decode(raw)
        n, token = h.get("generation"), h.get("hash")
        if (type(n) is not int or not 0 <= n <= MAX_ENTRIES or not isinstance(token, str)
                or not HASH.fullmatch(token) or (n == 0) != (token == ZERO)
                or h != self._head(n, token)):
            raise ValueError("Invalid frozen head")
        return h, etag

    def _validate_path(self, path, value, n):
        if not isinstance(path, str) or not PATH.fullmatch(path):
            raise ValueError("Invalid receipt path")
        if (n == 1) != (path == "basis.json") or (n == 1 and value != self.basis):
            raise ValueError("Invalid basis receipt")
        if path.startswith("areas/") and path.split("/")[1] not in self.basis["candidates"]:
            raise ValueError("Unexpected receipt area")

    def _verify_chain(self):
        token = self.head["hash"]
        files = []
        paths = set()
        for n in range(self.head["generation"], 0, -1):
            raw, _ = self.objects.read("entries/" + token + ".json")
            e = decode(raw)
            if (sha(raw) != token or e.get("generation") != n or e.get("basis") != self.basis_hash
                    or set(e) != {"generation", "basis", "previous", "path", "payload", "payload_sha256"}
                    or e["payload_sha256"] != digest(e["payload"])
                    or not isinstance(e["previous"], str) or not HASH.fullmatch(e["previous"])):
                raise ValueError("Receipt chain integrity mismatch")
            self._validate_path(e["path"], e["payload"], n)
            if e["path"] in paths:
                raise ValueError("Duplicate committed receipt")
            paths.add(e["path"])
            files.append((e["path"], e["payload"]))
            token = e["previous"]
        if token != ZERO:
            raise ValueError("Missing chain origin")
        self.paths = paths
        return list(reversed(files))

    def restore(self, root):
        if not root.is_dir() or any(root.iterdir()):
            raise ValueError("Restore requires an empty directory")
        for path, value in self.files:
            create(root / path, value)

    def guard(self):
        self.objects.renew(self.lease)
        head, etag = self._read_head()
        if (head, etag) != (self.head, self.etag):
            raise ValueError("Writer head changed")

    def append(self, path, value):
        n = self.head["generation"] + 1
        self._validate_path(path, value, n)
        if n > MAX_ENTRIES or path in self.paths:
            raise ValueError("Duplicate receipt or budget exhausted")
        raw = encoded({"generation": n, "basis": self.basis_hash,
                       "previous": self.head["hash"], "path": path,
                       "payload": value, "payload_sha256": digest(value)})
        key = "entries/" + sha(raw) + ".json"
        self.objects.create(key, raw)
        if self.objects.read(key)[0] != raw:
            raise ValueError("Immutable receipt readback mismatch")
        head = self._head(n, sha(raw))
        self.objects.cas(encoded(head), self.etag, self.lease)
        committed, etag = self._read_head()
        if committed != head:
            raise ValueError("Head commit readback mismatch")
        self.head, self.etag = committed, etag
        self.paths.add(path)

    def close(self):
        self.objects.release(self.lease)


class SyntheticHandoff(BaseException):
    """Deliberate fixture-only interruption after a committed start receipt."""


async def recover_remote(objects, basis, fetch, now, sleep, *, initialize=False,
                         expected_head=None, controlled_handoff=False):
    journal = RemoteJournal(objects, basis, initialize=initialize, expected_head=expected_head)
    with tempfile.TemporaryDirectory(prefix="afo-remote-working-") as directory:
        root = Path(directory)
        journal.restore(root)

        async def guarded_fetch(item):
            journal.guard()
            return await fetch(item)

        try:
            result = await recover(root, basis, guarded_fetch, now, sleep, persist=journal.append)
        except SyntheticHandoff:
            if not controlled_handoff:
                raise
            # Only the fixed synthetic caller may deliberately stop with no
            # running source request. An actual crash leaves a leased head.
            journal.guard()
            journal.close()
            return {"handoff": True, "head": journal.head["hash"]}
        journal.guard()
        journal.close()
        return {"handoff": False, "head": journal.head["hash"], "receipt": result}

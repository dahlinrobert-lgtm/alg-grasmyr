"""Offline-only packed candidate journal with Azure-shaped create/read/lease/CAS.

No live Azure account, credentials, source or publisher. The injected container
is a test double; the existing real synthetic adapter remains unchanged.
"""
from __future__ import annotations

import re
import struct
import tempfile
import zlib
from datetime import datetime
from pathlib import Path

from .afo_compact_candidate import (MAX_BYTES, MAX_ENTRIES, MAX_OBJECT, MAX_SESSIONS,
    REVIEW_RESERVE, canonical, decompose, reconstruct, sha)
from .afo_durable_recovery import PATH, ZERO
from .afo_recovery_checkpoint import create, digest, encoded, freeze, recover
from .afo_cloud_journal import SyntheticHandoff

LIMIT = 2000
PACK_LIMIT = 16 * 1024 * 1024
HASH = re.compile(r"[0-9a-f]{64}")
PREFIX = "offline-packed-fixture/"


class BudgetPause(BaseException):
    """Stop before a new start, keeping enough operations to release the lease."""


class FenceLost(BaseException):
    """Do not classify uncertain storage/fencing as a source error."""


def unpack(raw):
    if not isinstance(raw, bytes) or not 4 < len(raw) <= PACK_LIMIT:
        raise ValueError("Invalid pack length")
    size = struct.unpack(">I", raw[:4])[0]
    if not 0 < size <= PACK_LIMIT:
        raise ValueError("Invalid decoded pack length")
    z = zlib.decompressobj()
    body = z.decompress(raw[4:], size+1)
    if len(body) != size or not z.eof or z.unused_data or z.unconsumed_tail:
        raise ValueError("Invalid pack compression")
    return canonical(body)


def pack(value):
    body = encoded(value)
    if len(body) > PACK_LIMIT:
        raise ValueError("Pack decoded byte limit")
    raw = struct.pack(">I", len(body)) + zlib.compress(body)
    if len(raw) > PACK_LIMIT:
        raise ValueError("Pack encoded byte limit")
    return raw


class PackedObjects:
    """Count every logical call before invocation, including failing calls."""
    def __init__(self, container, collection, *, limit=LIMIT):
        if (getattr(container, "account_name", None) != "offline-packed-fixture"
                or getattr(container, "container_name", None) != "offline-packed-fixture"
                or not re.fullmatch(r"compact-fixture-[a-zA-Z0-9_-]+", collection)
                or type(limit) is not int or not 30 <= limit <= LIMIT):
            raise ValueError("Offline fixture and bounded grant required")
        self.container, self.prefix = container, PREFIX + collection + "/"
        self.limit, self.operations = limit, 0

    def _blob(self, key):
        if key != "head.json" and not re.fullmatch(r"packs/[0-9a-f]{64}\.bin", key):
            raise ValueError("Forbidden object key")
        return self.container.get_blob_client(self.prefix + key)

    def count(self):
        if self.operations >= self.limit:
            raise RuntimeError("Storage grant exhausted")
        self.operations += 1

    def create(self, key, raw):
        if key == "head.json":
            canonical(raw)
        else:
            unpack(raw)
        self.count()
        self._blob(key).upload_blob(raw, overwrite=False, timeout=10)

    def read(self, key):
        self.count()
        maximum = 4096 if key == "head.json" else PACK_LIMIT
        d = self._blob(key).download_blob(offset=0, length=maximum+1, timeout=10)
        raw, etag = d.readall(), d.properties.etag
        if not isinstance(raw, bytes) or not 0 < len(raw) <= maximum or not isinstance(etag, str) or not etag:
            raise ValueError("Bad object read")
        return raw, etag

    def acquire(self):
        self.count()
        return self._blob("head.json").acquire_lease(lease_duration=-1, timeout=10)

    def renew(self, lease):
        self.count()
        lease.renew(timeout=10)

    def release(self, lease):
        self.count()
        lease.release(timeout=10)

    def cas(self, raw, etag, lease):
        canonical(raw)
        self.count()
        self._blob("head.json").upload_blob(raw, overwrite=True, etag=etag,
                        match_condition="if-match", lease=lease, timeout=10)


class PackedJournal:
    """One frozen fixture collection. Packed row reuse is within the collection."""
    def __init__(self, objects, basis, *, initialize=False, expected_head=None,
                 byte_limit=MAX_BYTES, entry_limit=MAX_ENTRIES):
        self.objects, self.basis = objects, basis
        cid = basis["collection_id"]
        if (objects.prefix != PREFIX + cid + "/" or not 0 < len(basis["candidates"]) <= 129
                or not all(i["county"] == "Synthetic" for i in basis["candidates"].values())
                or type(byte_limit) is not int or not 0 < byte_limit <= MAX_BYTES
                or type(entry_limit) is not int or not 0 < entry_limit <= MAX_ENTRIES):
            raise ValueError("Invalid frozen fixture")
        # Exact opt-in synthetic schema; all other bases keep the old gate.
        if basis.get("adapter_schema") == "afo_report3_strict_fixture_v1":
            from .afo_report3_strict import validate_basis
            validate_basis(basis)
        else:
            # Revalidate the caller's frozen scope and attempt/window bounds.
            # This fixture contract deliberately does not admit adapter extensions.
            opened = datetime.fromisoformat(basis["opened_utc"])
            deadline = datetime.fromisoformat(basis["deadline_utc"])
            seconds = (deadline-opened).total_seconds()
            minutes = int(seconds/60)
            if (seconds != minutes*60 or not 1 <= minutes <= 90
                    or type(basis["max_attempts"]) is not int
                    or basis != freeze(cid,basis["snapshot_date"],basis["hunting_season"],
                        list(basis["candidates"].values()),basis["catalogue_sha256"],opened,
                        max_attempts=basis["max_attempts"],window_minutes=minutes)):
                raise ValueError("Invalid frozen scope")
        self.basis_hash = digest(basis)
        self.byte_limit, self.entry_limit = byte_limit, entry_limit
        self.rows, self.paths = {}, set()
        self.head = self._head(0, ZERO, 0, 0)
        if initialize:
            if expected_head is not None:
                raise ValueError("Initialization cannot have witness")
            objects.create("head.json", encoded(self.head))
        elif not isinstance(expected_head, str) or not HASH.fullmatch(expected_head):
            raise ValueError("Independent witness required")
        self.lease = objects.acquire()
        self.head, self.etag = self._read_head()
        if initialize:
            if self.head != self._head(0, ZERO, 0, 0):
                raise ValueError("Nonempty initial head")
        elif self.witness != expected_head or not self.head["generation"]:
            raise ValueError("Handoff witness mismatch")
        if self.head["sessions"] >= MAX_SESSIONS:
            raise ValueError("Session grant exhausted")
        # Conservatively charge the entire session, not only observed calls.
        # If acknowledgment is lost the lease remains held for operator review.
        self._commit(self._head(self.head["generation"], self.head["hash"],
                                self.head["used"], self.head["sessions"]+1))
        self.files = self._restore_chain()

    def _head(self, n, token, used, sessions):
        return {"schema": "afo_packed_fixture_v1", "basis": self.basis_hash,
                "generation": n, "hash": token, "used": used, "sessions": sessions,
                "grant": self.objects.limit, "reserved_ops": sessions*self.objects.limit,
                "byte_limit": self.byte_limit, "entry_limit": self.entry_limit,
                "production_write": False}

    @property
    def witness(self):
        return digest(self.head)

    def _read_head(self):
        raw, etag = self.objects.read("head.json")
        h = canonical(raw)
        n, token, used, sessions = (h[k] for k in ("generation","hash","used","sessions"))
        if (type(n) is not int or not 0 <= n <= self.entry_limit
                or not isinstance(token,str) or not HASH.fullmatch(token) or (n == 0) != (token == ZERO)
                or type(used) is not int or not 0 <= used <= self.byte_limit
                or type(sessions) is not int or not 0 <= sessions <= MAX_SESSIONS
                or h != self._head(n,token,used,sessions)):
            raise ValueError("Invalid head")
        return h, etag

    def _commit(self, h):
        self.objects.cas(encoded(h), self.etag, self.lease)
        actual, etag = self._read_head()
        if actual != h:
            raise ValueError("Head readback mismatch")
        self.head, self.etag = actual, etag

    def _path(self, path, value, n):
        if (not PATH.fullmatch(path) or (n == 1) != (path == "basis.json")
                or (n == 1 and value != self.basis)
                or (path.startswith("areas/") and path.split("/")[1] not in self.basis["candidates"])
                or path in self.paths):
            raise ValueError("Invalid or duplicate receipt path")

    def _decode_entry(self, e, n, expected_prev):
        if (not isinstance(e,dict) or set(e) != {"basis","generation","prev","path","size","payload_hash","manifest","new_rows"}
                or e["basis"] != self.basis_hash or e["generation"] != n or e["prev"] != expected_prev
                or not isinstance(e["new_rows"],dict) or type(e["size"]) is not int
                or not 0 < e["size"] <= MAX_OBJECT):
            raise ValueError("Invalid pack envelope")
        path = e["path"]
        area = path.split("/")[1] if path.startswith("areas/") else "_metadata"
        index = self.rows.setdefault(area,{})
        new = {key:encoded(row) for key,row in e["new_rows"].items()}
        if any(not HASH.fullmatch(k) or sha(v) != k or k in index for k,v in new.items()):
            raise ValueError("Invalid or duplicate new row")
        def get(k):
            return new[k] if k in new else index[k]
        value = reconstruct(encoded(e["manifest"]),get,e["size"],e["payload_hash"])
        self._path(path,value,n)
        # Reject unreferenced objects and noncanonical alternate representations.
        original, manifest, rows = decompose(value)
        if (encoded(e["manifest"]) != manifest or set(new) != set(rows)-set(index)
                or any(get(k) != v for k,v in rows.items())):
            raise ValueError("Pack reference set mismatch")
        return area, new, path, value, len(original)

    def _restore_chain(self):
        token = self.head["hash"]
        envelopes = []
        for n in range(self.head["generation"],0,-1):
            raw,_ = self.objects.read("packs/"+token+".bin")
            if sha(raw) != token:
                raise ValueError("Pack hash mismatch")
            e = unpack(raw)
            prev = e["prev"]
            if e["generation"] != n or not isinstance(prev,str) or not HASH.fullmatch(prev):
                raise ValueError("Broken pack chain")
            envelopes.append((e,prev,token))
            token = prev
        if token != ZERO:
            raise ValueError("Missing origin")
        used, previous, files = 0,ZERO,[]
        for n,(e,prev,token) in enumerate(reversed(envelopes),1):
            if previous != prev:
                raise ValueError("Broken predecessor")
            area,new,path,value,size = self._decode_entry(e,n,previous)
            self.rows[area].update(new)
            self.paths.add(path)
            used += size
            if used > self.byte_limit:
                raise ValueError("Restore budget exceeded")
            previous = token
            files.append((path,value))
        if used != self.head["used"] or previous != self.head["hash"]:
            raise ValueError("Head chain budget mismatch")
        return files

    def guard(self):
        try:
            self.objects.renew(self.lease)
            h,etag = self._read_head()
            if (h,etag) != (self.head,self.etag):
                raise ValueError("Fence changed")
        except Exception as exc:
            raise FenceLost("Uncertain writer fence") from exc

    def append(self,path,value):
        n = self.head["generation"]+1
        self._path(path,value,n)
        original, manifest, rows = decompose(value)
        # Each append = 4 calls; preflight start reserves its outcome, review,
        # two-call source guard and three-call guarded close (17 total).
        # Pause before start, never after calling source due to op exhaustion.
        start = path.endswith(".start.json")
        if self.objects.operations + (17 if start else 7) > self.objects.limit:
            if start:
                raise BudgetPause()
            raise ValueError("Insufficient reserved operations")
        reserved = MAX_OBJECT + REVIEW_RESERVE if start else 0
        if (n + (2 if start else 0) > self.entry_limit
                or self.head["used"] + len(original) + reserved > self.byte_limit):
            raise ValueError("Receipt or outcome budget exhausted")
        area = path.split("/")[1] if path.startswith("areas/") else "_metadata"
        index = self.rows.setdefault(area,{})
        new = {k:canonical(raw) for k,raw in rows.items() if k not in index}
        e = {"basis":self.basis_hash,"generation":n,"prev":self.head["hash"],
             "path":path,"size":len(original),"payload_hash":sha(original),
             "manifest":canonical(manifest),"new_rows":new}
        raw = pack(e)
        token = sha(raw)
        self.objects.create("packs/"+token+".bin",raw)
        got,_ = self.objects.read("packs/"+token+".bin")
        if got != raw:
            raise ValueError("Pack readback mismatch")
        a,new_bytes,p,v,size = self._decode_entry(unpack(got),n,self.head["hash"])
        if encoded(v) != original:
            raise ValueError("Receipt readback mismatch")
        self._commit(self._head(n,token,self.head["used"]+size,self.head["sessions"]))
        self.rows[a].update(new_bytes)
        self.paths.add(p)

    def close(self):
        self.guard()
        self.objects.release(self.lease)


async def recover_packed(objects,basis,fetch,now,sleep,*,initialize=False,
                         expected_head=None, controlled_handoff=False, repaired_ids=(), **limits):
    j = PackedJournal(objects,basis,initialize=initialize,expected_head=expected_head,**limits)
    with tempfile.TemporaryDirectory(prefix="packed-fixture-") as directory:
        root = Path(directory)
        for path,value in j.files:
            create(root/path,value)
        async def guarded_fetch(item):
            j.guard()
            return await fetch(item)
        try:
            receipt = await recover(root,basis,guarded_fetch,now,sleep,persist=j.append,repaired_ids=repaired_ids)
        except (SyntheticHandoff,BudgetPause) as exc:
            if isinstance(exc,SyntheticHandoff) and not controlled_handoff:
                raise
            j.close()
            return {"handoff":True,"head":j.witness,"operations":objects.operations,
                    "reserved_ops":j.head["reserved_ops"]}
        j.close()
        return {"handoff":False,"head":j.witness,"operations":objects.operations,
                "reserved_ops":j.head["reserved_ops"],"receipt":receipt}

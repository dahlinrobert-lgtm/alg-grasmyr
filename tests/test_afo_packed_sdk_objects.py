import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from scripts.afo_packed_cloud_candidate import recover_packed, pack, PACK_LIMIT
from scripts.afo_packed_sdk_objects import (
    SdkPackedObjects, ENDPOINT, CONTAINER, NAMESPACE, HEAD_LIMIT,
)
from scripts.afo_compact_candidate import sha
from scripts.afo_cloud_journal import SyntheticHandoff
from scripts.afo_recovery_checkpoint import encoded
from tests.test_afo_compact_candidate import basis, record

CONDITION = object()


class FixtureContainer:
    url = ENDPOINT + "/" + CONTAINER
    container_name = CONTAINER

    def __init__(self):
        self.data, self.etags, self.calls = {}, {}, []
        self.lock = None
        self.serial = 0
        self.lose_ack = False
        self.fail_release = False
        self.read_override = None

    def get_blob_client(self, name):
        assert name.startswith(NAMESPACE + "compact-fixture-")
        return FixtureBlob(self, name)


class FixtureLease:
    def __init__(self, container, name):
        self.c, self.name = container, name

    def renew(self, *, timeout):
        self.c.calls.append(("renew", self.name, timeout))
        if self.c.lock is not self:
            raise RuntimeError("lost lease")

    def release(self, *, timeout):
        self.c.calls.append(("release", self.name, timeout))
        if self.c.lock is not self or self.c.fail_release:
            raise RuntimeError("release uncertain")
        self.c.lock = None


class FixtureBlob:
    def __init__(self, container, name):
        self.c, self.name = container, name

    def upload_blob(self, data, *, length, overwrite, max_concurrency, timeout, **kw):
        c, name = self.c, self.name
        assert length == len(data) and max_concurrency == 1 and timeout == 10
        c.calls.append(("upload", name, overwrite, kw))
        if overwrite:
            if (not name.endswith("/head.json") or c.lock is not kw["lease"]
                    or c.etags[name] != kw["etag"] or kw["match_condition"] is not CONDITION):
                raise RuntimeError("stale fenced CAS")
        elif name in c.data:
            raise FileExistsError(name)
        c.serial += 1
        c.data[name] = data
        c.etags[name] = f'"{c.serial}"'
        if overwrite and c.lose_ack:
            raise RuntimeError("ambiguous CAS")

    def download_blob(self, *, offset, length, max_concurrency, timeout):
        c, name = self.c, self.name
        assert offset == 0 and max_concurrency == 1 and timeout == 10
        assert length == (HEAD_LIMIT if name.endswith("/head.json") else PACK_LIMIT) + 1
        c.calls.append(("download", name, length))
        if c.read_override is not None:
            return c.read_override
        data = c.data[name][:length]
        return SimpleNamespace(properties=SimpleNamespace(etag=c.etags[name]),
                               chunks=lambda: iter((data[:17], data[17:])))

    def acquire_lease(self, *, lease_duration, timeout):
        c, name = self.c, self.name
        c.calls.append(("acquire", name, lease_duration, timeout))
        if lease_duration != -1 or timeout != 10 or name not in c.data or c.lock:
            raise RuntimeError("lease unavailable")
        c.lock = FixtureLease(c, name)
        return c.lock


class SdkBoundaryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.now, self.basis = basis()
        self.c = FixtureContainer()

    def objects(self, limit=2000):
        return SdkPackedObjects(self.c, self.basis["collection_id"],
                                if_not_modified=CONDITION, limit=limit)

    def test_namespace_rejects_live_and_invalid_collection_before_io(self):
        for url in ("https://stskogkolldata.blob.core.windows.net/national-algdata",
                    ENDPOINT + "/" + CONTAINER + "?sig=x",
                    ENDPOINT + "/other"):
            with patch.object(self.c, "url", url), self.assertRaises(ValueError):
                self.objects()
        for collection in ("../x", "compact-fixture-../x", "synthetic-n4-1-1", "compact-fixture-" + "x"*49):
            with self.assertRaises(ValueError):
                SdkPackedObjects(self.c, collection, if_not_modified=CONDITION)
        o = self.objects()
        for key in ("../head.json", "head.json?x", "packs/ABC.bin", "other.json"):
            with self.assertRaises(ValueError):
                o.read(key)
        self.assertEqual(self.c.calls, [])
        self.assertEqual(o.operations, 0)

    def test_exact_etag_cas_create_only_and_failed_attempt_count(self):
        o = self.objects()
        a, b = encoded({"a": 1}), encoded({"a": 2})
        o.create("head.json", a)
        with self.assertRaises(FileExistsError):
            o.create("head.json", b)
        lease = o.acquire()
        got, etag = o.read("head.json")
        self.assertEqual(got, a)
        with self.assertRaises(ValueError):
            o.cas(b, "*", lease)
        with self.assertRaises(ValueError):
            o.cas(b, etag, object())
        with self.assertRaises(RuntimeError):
            o.cas(b, '"stale"', lease)
        self.assertEqual(o.read("head.json")[0], a)
        o.cas(b, etag, lease)
        self.assertEqual(o.read("head.json")[0], b)
        o.release(lease)
        with self.assertRaises(ValueError):
            o.renew(lease)
        self.assertEqual(o.operations, len(self.c.calls))

    def test_bound_and_content_address_on_write_and_read(self):
        o = self.objects()
        p = pack({"data": "example"})
        key = "packs/" + sha(p) + ".bin"
        for k, raw in (("packs/" + "a"*64 + ".bin", p),
                       ("head.json", b"x"*(HEAD_LIMIT+1)),
                       ("head.json", b"[]")):
            with self.assertRaises(ValueError):
                o.create(k, raw)
        self.assertEqual(o.operations, 0)
        o.create(key, p)
        self.assertEqual(o.read(key)[0], p)
        self.c.data[o.physical_prefix+key] = pack({"other": 1})
        with self.assertRaises(ValueError):
            o.read(key)

    def test_oversize_or_nonbytes_and_missing_etag_fail_closed(self):
        o = self.objects()
        o.create("head.json", encoded({"ok": True}))
        for chunks, etag in (([b"x"*HEAD_LIMIT,b"y"], '"a"'),
                             ([b"{}"], None), ([b"{}"], "*"),
                             (["bad"], '"a"'), ([], '"a"')):
            self.c.read_override = SimpleNamespace(
                properties=SimpleNamespace(etag=etag), chunks=lambda: iter(chunks))
            with self.assertRaises(ValueError):
                o.read("head.json")
        self.assertEqual(o.operations, len(self.c.calls))

    def test_budget_and_ambiguous_release_preserve_lease(self):
        o = self.objects(limit=30)
        o.create("head.json", encoded({"ok": True}))
        lease = o.acquire()
        self.c.fail_release = True
        with self.assertRaises(RuntimeError):
            o.release(lease)
        self.assertIs(o._lease, lease)
        self.assertIs(self.c.lock, lease)
        for _ in range(27):
            o.read("head.json")
        with self.assertRaises(RuntimeError):
            o.release(lease)
        self.assertEqual(o.operations, 30)
        self.assertEqual(len(self.c.calls), 30)

    async def test_real_journal_two_runner_handoff_and_exact_restore(self):
        seen = []
        async def first(item):
            if item["afo_id"] == "01-002":
                raise SyntheticHandoff()
            seen.append(item["afo_id"])
            return record(item, 30)
        async def second(item):
            seen.append(item["afo_id"])
            return record(item, 30)
        one = await recover_packed(self.objects(), self.basis, first, lambda: self.now,
                                   asyncio.sleep, initialize=True, controlled_handoff=True)
        self.assertTrue(one["handoff"])
        packs = {k:v for k,v in self.c.data.items() if "/packs/" in k}
        two = await recover_packed(self.objects(), self.basis, second, lambda: self.now,
                                   asyncio.sleep, expected_head=one["head"])
        self.assertTrue(two["receipt"]["complete"])
        self.assertEqual(seen, sorted(self.basis["candidates"]))
        self.assertTrue(packs.items() <= self.c.data.items())
        self.assertEqual(two["reserved_ops"], 4000)
        self.assertEqual(two["receipt"]["deletion_events"], 0)
        self.assertEqual(two["receipt"]["historical_alerts"], 0)
        self.assertEqual(one["operations"]+two["operations"], len(self.c.calls))
        self.assertIsNone(self.c.lock)

    async def test_national_sdk_shaped_two_runner_pressure(self):
        self.now, self.basis = basis(n=129)
        seen = []
        async def first(item):
            if item["afo_id"] == "01-065":
                raise SyntheticHandoff()
            seen.append(item["afo_id"])
            return record(item, 30, large=True)
        async def second(item):
            seen.append(item["afo_id"])
            return record(item, 30, large=True)
        a = await recover_packed(self.objects(), self.basis, first, lambda: self.now,
                                 asyncio.sleep, initialize=True, controlled_handoff=True)
        b = await recover_packed(self.objects(), self.basis, second, lambda: self.now,
                                 asyncio.sleep, expected_head=a["head"])
        from scripts.afo_packed_cloud_candidate import unpack
        packs = [v for k,v in self.c.data.items() if "/packs/" in k]
        self.assertTrue(b["receipt"]["complete"])
        self.assertEqual(seen, sorted(self.basis["candidates"]))
        self.assertEqual(len(packs), 261)
        self.assertEqual(sum(len(unpack(v)["new_rows"]) for v in packs), 3237)
        self.assertEqual(b["receipt"]["historical_alerts"], 0)
        self.assertEqual(b["receipt"]["deletion_events"], 0)
        self.assertEqual(a["operations"] + b["operations"], len(self.c.calls))
        self.assertEqual(b["reserved_ops"], 4000)
        print("SDK_FIXTURE_METRICS", {"areas": len(seen), "packs": len(packs),
              "bytes": sum(map(len,packs)), "first_ops": a["operations"],
              "second_ops": b["operations"], "reserved_ops": b["reserved_ops"]})

    async def test_ambiguous_cas_stops_before_source_and_retains_lease(self):
        self.c.lose_ack = True
        async def forbidden(item):
            self.fail("source must not be called")
        with self.assertRaises(RuntimeError):
            await recover_packed(self.objects(), self.basis, forbidden, lambda: self.now,
                                 asyncio.sleep, initialize=True)
        self.assertIsNotNone(self.c.lock)
        self.assertFalse(any(x[0]=="release" for x in self.c.calls))

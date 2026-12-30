import asyncio
import unittest
from types import SimpleNamespace

from scripts.afo_cloud_journal import AzureObjects, RemoteJournal, SyntheticHandoff, recover_remote
from scripts.afo_recovery_checkpoint import encoded
from tests.test_afo_durable_recovery import fixture, valid


class FakeContainer:
    account_name = "stskogkolldata"
    container_name = "national-algdata"

    def __init__(self):
        self.data = {}
        self.etags = {}
        self.lock = None
        self.serial = 0
        self.fail_cas = False
        self.lose_ack = False
        self.corrupt_entry = False

    def get_blob_client(self, name):
        assert name.startswith("national-algdata/report3-recovery-n4-synthetic/synthetic-n4-")
        return FakeBlob(self, name)


class FakeLease:
    def __init__(self, c):
        self.c = c

    def renew(self, **kw):
        if self.c.lock is not self:
            raise RuntimeError("lease lost")

    def release(self, **kw):
        self.renew()
        self.c.lock = None


class FakeBlob:
    def __init__(self, c, name):
        self.c, self.name = c, name

    def upload_blob(self, data, *, overwrite, **kw):
        c, name = self.c, self.name
        if overwrite:
            if c.lock is not kw["lease"] or c.etags[name] != kw["etag"] or kw["match_condition"] != "if-match":
                raise RuntimeError("stale fenced CAS")
            if c.fail_cas:
                raise RuntimeError("CAS failed")
        elif name in c.data:
            raise FileExistsError(name)
        c.serial += 1
        c.data[name] = data
        c.etags[name] = str(c.serial)
        if overwrite and c.lose_ack:
            raise RuntimeError("ambiguous commit")

    def download_blob(self, *, offset, length, **kw):
        data = self.c.data[self.name]
        if self.c.corrupt_entry and "/entries/" in self.name:
            data = b"{}\n"
        return SimpleNamespace(readall=lambda: data[offset:offset+length],
                               properties=SimpleNamespace(etag=self.c.etags[self.name]))

    def acquire_lease(self, *, lease_duration, **kw):
        assert lease_duration == -1
        if self.name not in self.c.data or self.c.lock is not None:
            raise RuntimeError("missing or leased head")
        self.c.lock = FakeLease(self.c)
        return self.c.lock


class CloudTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.now, basis = fixture()
        self.basis = dict(basis, collection_id="synthetic-n4-123-1")
        self.c = FakeContainer()
        self.calls = []

    def objects(self):
        return AzureObjects(self.c, self.basis["collection_id"], match_condition="if-match")

    async def fetch(self, item):
        self.calls.append(item["afo_id"])
        return valid(item)

    async def run_with(self, fetch=None, **kw):
        return await recover_remote(self.objects(), self.basis, fetch or self.fetch,
                                    lambda: self.now, asyncio.sleep, **kw)

    async def test_two_fresh_runners_handoff_and_replay(self):
        async def first(item):
            if item["afo_id"] == "01-002":
                raise SyntheticHandoff()
            return await self.fetch(item)
        a = await self.run_with(first, initialize=True, controlled_handoff=True)
        self.assertTrue(a["handoff"])
        first_entries = {k:v for k,v in self.c.data.items() if "/entries/" in k}
        b = await self.run_with(expected_head=a["head"])
        self.assertTrue(b["receipt"]["complete"])
        self.assertEqual(self.calls, ["01-001", "01-002", "01-003"])
        self.assertTrue(first_entries.items() <= self.c.data.items())
        await self.run_with(expected_head=b["head"])
        self.assertEqual(len(self.calls), 3)

    async def test_competing_writer_stops_before_fetch(self):
        async def first(item):
            with self.assertRaisesRegex(RuntimeError, "leased head"):
                await self.run_with()
            return await self.fetch(item)
        self.assertTrue((await self.run_with(first, initialize=True))["receipt"]["complete"])

    async def test_uncontrolled_crash_retains_lease_and_receipts(self):
        async def first(item):
            if item["afo_id"] == "01-002":
                raise SyntheticHandoff()
            return await self.fetch(item)
        with self.assertRaises(SyntheticHandoff):
            await self.run_with(first, initialize=True)
        with self.assertRaisesRegex(RuntimeError, "leased head"):
            await self.run_with()
        self.assertEqual(self.calls, ["01-001"])

    async def test_lost_cas_ack_no_next_fetch(self):
        async def first(item):
            self.c.lose_ack = True
            return await self.fetch(item)
        with self.assertRaisesRegex(RuntimeError, "ambiguous commit"):
            await self.run_with(first, initialize=True)
        self.assertEqual(self.calls, ["01-001"])
        self.assertIsNotNone(self.c.lock)

    async def test_cas_failure_and_orphan_no_next_fetch(self):
        async def first(item):
            self.c.fail_cas = True
            return await self.fetch(item)
        with self.assertRaisesRegex(RuntimeError, "CAS failed"):
            await self.run_with(first, initialize=True)
        self.assertEqual(self.calls, ["01-001"])
        self.assertIsNotNone(self.c.lock)

    async def test_corrupt_readback_stops_before_source(self):
        self.c.corrupt_entry = True
        with self.assertRaisesRegex(ValueError, "readback mismatch"):
            await self.run_with(initialize=True)
        self.assertEqual(self.calls, [])

    async def test_missing_and_wrong_handoff(self):
        with self.assertRaisesRegex(RuntimeError, "leased head"):
            await self.run_with()
        self.assertEqual(self.calls, [])
        a = await self.run_with(initialize=True)
        with self.assertRaisesRegex(ValueError, "handoff head mismatch"):
            await self.run_with(expected_head="0"*64)
        self.assertEqual(len(self.calls), 3)

    async def test_missing_committed_entry_not_silently_refetched(self):
        result = await self.run_with(initialize=True)
        key = self.objects().prefix + "entries/" + result["head"] + ".json"
        del self.c.data[key]
        with self.assertRaises(KeyError):
            await self.run_with()
        self.assertEqual(len(self.calls), 3)

    async def test_stale_writer_rejected_after_lease_lost(self):
        j = RemoteJournal(self.objects(), self.basis, initialize=True)
        j.append("basis.json", self.basis)
        self.c.lock = FakeLease(self.c)  # Simulated external admin break/takeover.
        with self.assertRaisesRegex(RuntimeError, "stale fenced CAS"):
            j.append("reviews/"+"a"*32+".json", {"synthetic": True})
        with self.assertRaisesRegex(RuntimeError, "lease lost"):
            j.guard()

    def test_namespace_and_budget(self):
        with self.assertRaises(ValueError):
            AzureObjects(self.c, "production")
        o = self.objects()
        with self.assertRaises(ValueError):
            o.create("../outside", encoded({"hello":1}))
        o.operations = 100
        with self.assertRaisesRegex(RuntimeError, "budget"):
            o.acquire()


if __name__ == "__main__":
    unittest.main()

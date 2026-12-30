import asyncio
import json
import unittest

from scripts.afo_packed_cloud_candidate import (PackedObjects, PackedJournal, recover_packed,
    pack, unpack, PREFIX)
from scripts.afo_cloud_journal import SyntheticHandoff
from scripts.afo_recovery_checkpoint import ReviewAreaError, GlobalHold, encoded
from tests.test_afo_cloud_journal import FakeContainer, FakeBlob
from tests.test_afo_compact_candidate import basis, record


class OfflineContainer(FakeContainer):
    account_name = container_name = "offline-packed-fixture"

    def get_blob_client(self,name):
        if not name.startswith(PREFIX+"compact-fixture-"):
            raise AssertionError("Unexpected namespace")
        return FakeBlob(self,name)


class PackedTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.now,self.basis = basis()
        self.c = OfflineContainer()
        self.calls = []

    def objects(self,limit=2000):
        return PackedObjects(self.c,self.basis["collection_id"],limit=limit)

    async def fetch(self,item):
        self.calls.append(item["afo_id"])
        return record(item,30)

    async def run_with(self,fetch=None,limit=2000,**kw):
        return await recover_packed(self.objects(limit),self.basis,fetch or self.fetch,
                                    lambda:self.now,asyncio.sleep,**kw)

    def packs(self):
        return {k:v for k,v in self.c.data.items() if "/packs/" in k}

    async def test_national_two_runner_pressure(self):
        self.now,self.basis = basis(n=129)
        async def first(item):
            if item["afo_id"] == "01-065":
                raise SyntheticHandoff()
            self.calls.append(item["afo_id"])
            return record(item,30,large=True)
        async def second(item):
            self.calls.append(item["afo_id"])
            return record(item,30,large=True)
        a = await self.run_with(first,initialize=True,controlled_handoff=True)
        self.assertTrue(a["handoff"])
        first_packs = self.packs()
        b = await self.run_with(second,expected_head=a["head"])
        self.assertTrue(b["receipt"]["complete"])
        self.assertEqual(self.calls,sorted(self.basis["candidates"]))
        self.assertTrue(first_packs.items() <= self.packs().items())
        self.assertEqual(b["receipt"]["deletion_events"],0)
        self.assertEqual(b["receipt"]["historical_alerts"],0)
        self.assertEqual(b["reserved_ops"],4000)
        packs = self.packs()
        values = [unpack(v) for v in packs.values()]
        self.assertEqual(sum(len(e["new_rows"]) for e in values),3237)
        self.assertEqual(len(values),261) # 260 + one interrupted start
        self.assertLess(a["operations"]+b["operations"],2000)
        print("PACKED_METRICS",json.dumps({"areas":len(self.calls),"rows":3237,
                 "packs":len(packs),"bytes":sum(map(len,packs.values())),
                 "first_ops":a["operations"],"second_ops":b["operations"],
                 "reserved_ops":b["reserved_ops"]}))

    async def test_persistent_session_grant_and_auto_pause(self):
        a = await self.run_with(limit=30,initialize=True)
        self.assertTrue(a["handoff"])
        self.assertEqual(self.calls,["01-001"])
        b = await self.run_with(limit=30,expected_head=a["head"])
        self.assertTrue(b["handoff"])
        c = await self.run_with(limit=30,expected_head=b["head"])
        self.assertTrue(c["receipt"]["complete"])
        self.assertEqual(c["reserved_ops"],90)
        self.assertEqual(self.calls,["01-001","01-002","01-003"])
        with self.assertRaisesRegex(ValueError,"Session grant exhausted"):
            await self.run_with(limit=30,expected_head=c["head"])
        self.assertEqual(len(self.calls),3)

    async def test_targeted_review_reuses_rows(self):
        async def first(item):
            self.calls.append(item["afo_id"])
            r = record(item,30)
            if item["afo_id"] == "01-001":
                e = ReviewAreaError("synthetic capture review")
                e.evidence = r["source_capture"]
                raise e
            return r
        a = await self.run_with(first,initialize=True)
        self.assertFalse(a["receipt"]["complete"])
        self.calls.clear()
        b = await self.run_with(expected_head=a["head"],repaired_ids=["01-001"])
        self.assertTrue(b["receipt"]["complete"])
        self.assertEqual(self.calls,["01-001"])
        self.assertEqual(sum(len(unpack(v)["new_rows"]) for v in self.packs().values()),3)

    async def test_missing_and_wrong_witness(self):
        a = await self.run_with(initialize=True)
        self.calls.clear()
        with self.assertRaises(ValueError):
            await self.run_with()
        with self.assertRaisesRegex(ValueError,"witness"):
            await self.run_with(expected_head="a"*64)
        self.assertEqual(self.calls,[])

    async def test_scope_and_attempt_bound_before_any_storage(self):
        for changed in ({"max_attempts":4},{"hunting_season":"2025/2026"},
                        {"deadline_utc":"2026-12-30T14:00:00+00:00"}):
            objects = self.objects()
            with self.assertRaises(ValueError):
                await recover_packed(objects,dict(self.basis,**changed),self.fetch,
                                     lambda:self.now,asyncio.sleep,initialize=True)
            self.assertEqual(objects.operations,0)
        self.assertEqual(self.calls,[])

    async def test_missing_pack_and_cas_failure(self):
        async def first(item):
            self.c.fail_cas = True
            return await self.fetch(item)
        with self.assertRaisesRegex(RuntimeError,"CAS failed"):
            await self.run_with(first,initialize=True)
        self.assertEqual(self.calls,["01-001"])
        self.assertIsNotNone(self.c.lock)
        self.assertEqual(len(self.packs()),3) # basis, start, orphan outcome

    async def test_missing_pack_stops_before_fetch(self):
        a = await self.run_with(initialize=True)
        self.calls.clear()
        del self.c.data[next(iter(self.packs()))]
        with self.assertRaises(KeyError):
            await self.run_with(expected_head=a["head"])
        self.assertEqual(self.calls,[])

    async def test_corrupt_pack_stops_before_fetch(self):
        a = await self.run_with(initialize=True)
        self.calls.clear()
        key = next(iter(self.packs()))
        self.c.data[key] += b"bad"
        with self.assertRaisesRegex(ValueError,"Pack hash mismatch"):
            await self.run_with(expected_head=a["head"])
        self.assertEqual(self.calls,[])

    async def test_competing_writer_and_ambiguous_commit(self):
        async def first(item):
            with self.assertRaises(RuntimeError):
                await self.run_with(expected_head="a"*64)
            self.c.lose_ack = True
            return await self.fetch(item)
        with self.assertRaisesRegex(RuntimeError,"ambiguous commit"):
            await self.run_with(first,initialize=True)
        self.assertEqual(self.calls,["01-001"])
        self.assertIsNotNone(self.c.lock)

    async def test_unclean_interrupt_retains_lease(self):
        async def stop(item):
            raise SyntheticHandoff()
        with self.assertRaises(SyntheticHandoff):
            await self.run_with(stop,initialize=True)
        self.assertIsNotNone(self.c.lock)

    async def test_budget_rejects_before_source(self):
        with self.assertRaisesRegex(ValueError,"budget"):
            await self.run_with(initialize=True,byte_limit=1000000)
        self.assertEqual(self.calls,[])

    async def test_global_hold_not_automatic_retry(self):
        async def stop(item):
            self.calls.append(item["afo_id"])
            raise GlobalHold("synthetic 429")
        a = await self.run_with(stop,initialize=True)
        self.assertTrue(a["receipt"]["global_hold"])
        self.calls.clear()
        b = await self.run_with(expected_head=a["head"])
        self.assertFalse(b["receipt"]["complete"])
        self.assertEqual(self.calls,[])

    def test_namespace_and_compression_bounds(self):
        with self.assertRaises(ValueError):
            PackedObjects(FakeContainer(),self.basis["collection_id"])
        with self.assertRaises(ValueError):
            self.objects().create("../outside",pack({"a":1}))
        raw = pack({"a":1})
        self.assertEqual(unpack(raw),{"a":1})
        with self.assertRaises(ValueError):
            unpack(raw+b"x")


if __name__ == "__main__":
    unittest.main()

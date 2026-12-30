import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from scripts.afo_recovery_checkpoint import (
    freeze, recover, TransientAreaError, ReviewAreaError, GlobalHold, create,
)


class RecoveryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.clock = datetime(2026, 12, 30, 12, tzinfo=timezone.utc)
        self.candidates = [
            {"afo_id": f"01-00{i}", "county": "Test", "county_portal_value": "01",
             "afo_name": f"ÄFO {i}", "afo_portal_value": str(i), "hunting_season": "2026/2027",
             "expected_ajo_ids": [str(900000+i)]}
            for i in range(1, 4)
        ]
        self.basis = freeze("offline-001", "2026-12-30", "2026/2027", self.candidates, "a"*64, self.clock)
        self.calls = []
        self.sleeps = []

    def now(self):
        return self.clock

    async def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.clock += timedelta(seconds=seconds)

    def valid(self, item):
        pid = item["expected_ajo_ids"][0]
        return {**item, "snapshot_date": "2026-12-30", "boundary_mode": "current",
                "report_id": "3", "data_status": "area_rows_available", "source_row_count": 1,
                "fallda_totalt": 0, "avskjutningsmal_totalt": 3,
                "raw_area_rows": [[{"Name": "AfoName", "Text": f"drillDownToAjoReport(4,'{pid}')"},
                    {"Name": "Season", "Text": "2026/2027"},
                    {"Name": "ShotTotal", "Text": "0"}, {"Name": "AssignedTotal", "Text": "3"}]]}

    async def run_with(self, fetch, **kw):
        return await recover(self.root, self.basis, fetch, self.now, self.sleep, **kw)

    async def test_first_pass_then_retry_only_one(self):
        async def fetch(c):
            a = c["afo_id"]
            self.calls.append(a)
            if a == "01-002" and self.calls.count(a) == 1:
                raise TransientAreaError("timeout")
            return self.valid(c)
        r = await self.run_with(fetch)
        self.assertTrue(r["complete"])
        self.assertEqual(self.calls, ["01-001", "01-002", "01-003", "01-002"])
        self.assertEqual(self.sleeps, [60])
        original = (self.root / "areas/01-001/01.result.json").read_bytes()
        await self.run_with(fetch)
        self.assertEqual(len(self.calls), 4)
        self.assertEqual(original, (self.root / "areas/01-001/01.result.json").read_bytes())

    async def test_persistent_review_continues_and_only_explicit_repair_retries(self):
        async def broken(c):
            self.calls.append(c["afo_id"])
            r = self.valid(c)
            if c["afo_id"] == "01-002":
                r["raw_area_rows"][0][-1]["Text"] = "-"
            return r
        r = await self.run_with(broken)
        self.assertFalse(r["complete"])
        self.assertEqual(r["success_ids"], ["01-001", "01-003"])
        self.assertEqual(r["pending"]["01-002"]["status"], "review")
        self.assertEqual(len(self.calls), 3)
        p = self.root / "areas/01-002/01.result.json"
        evidence = p.read_bytes()
        self.assertIn("rejected_record_sha256", json.loads(evidence))
        await self.run_with(broken)
        self.assertEqual(len(self.calls), 3)
        async def fixed(c):
            self.calls.append(c["afo_id"])
            return self.valid(c)
        r = await self.run_with(fixed, repaired_ids=["01-002"])
        self.assertTrue(r["complete"])
        self.assertEqual(self.calls[-1], "01-002")
        self.assertEqual(len(self.calls), 4)
        self.assertEqual(p.read_bytes(), evidence)
        self.assertEqual(r["deletion_events"], 0)

    async def test_global_hold_halts_and_cannot_restart_automatically(self):
        async def fetch(c):
            self.calls.append(c["afo_id"])
            if c["afo_id"] == "01-002":
                raise GlobalHold("rate limit")
            return self.valid(c)
        r = await self.run_with(fetch)
        self.assertTrue(r["global_hold"])
        self.assertEqual(self.calls, ["01-001", "01-002"])
        await self.run_with(fetch)
        self.assertEqual(len(self.calls), 2)

    async def test_repeated_transient_respects_total_attempt_budget(self):
        async def fetch(c):
            self.calls.append(c["afo_id"])
            if c["afo_id"] == "01-001":
                raise TransientAreaError("timeout")
            return self.valid(c)
        r = await self.run_with(fetch)
        self.assertEqual(r["pending"]["01-001"]["attempts"], 3)
        self.assertEqual(len(self.calls), 5)
        await self.run_with(fetch)
        self.assertEqual(len(self.calls), 5)

    async def test_interruption_preserves_accepted_areas_and_counts_started_attempt(self):
        class Interruption(BaseException):
            pass
        async def interrupted(c):
            self.calls.append(c["afo_id"])
            if c["afo_id"] == "01-002":
                raise Interruption()
            return self.valid(c)
        with self.assertRaises(Interruption):
            await self.run_with(interrupted)
        async def fixed(c):
            self.calls.append(c["afo_id"])
            return self.valid(c)
        r = await self.run_with(fixed)
        self.assertTrue(r["complete"])
        self.assertEqual(self.calls, ["01-001", "01-002", "01-002", "01-003"])
        self.assertTrue((self.root / "areas/01-002/02.result.json").exists())
        self.assertFalse((self.root / "areas/01-002/01.result.json").exists())

    async def test_deadline_and_tamper_and_basis_change_fail_closed(self):
        async def fetch(c):
            self.calls.append(c["afo_id"])
            self.clock += timedelta(minutes=91)
            return self.valid(c)
        r = await self.run_with(fetch)
        self.assertFalse(r["complete"])
        self.assertEqual(self.calls, ["01-001"])
        self.assertEqual(r["pending"]["01-001"]["status"], "deadline")
        changed = dict(self.basis, collection_id="different")
        with self.assertRaisesRegex(ValueError, "Frozen"):
            await recover(self.root, changed, fetch, self.now, self.sleep)
        p = self.root / "areas/01-001/01.result.json"
        result = json.loads(p.read_bytes())
        result["start_sha256"] = "0"*64
        p.write_text(json.dumps(result))
        with self.assertRaisesRegex(ValueError, "Outcome receipt mismatch"):
            await self.run_with(fetch)


if __name__ == "__main__":
    unittest.main()

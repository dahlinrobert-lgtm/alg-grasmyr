import asyncio
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from scripts.afo_durable_recovery import Journal, recover_durable
from scripts.afo_recovery_checkpoint import freeze, GlobalHold, TransientAreaError


def fixture():
    now = datetime(2026, 12, 30, 12, tzinfo=timezone.utc)
    candidates = [
        {"afo_id": f"01-00{i}", "county": "Test", "county_portal_value": "01",
         "afo_name": f"ÄFO {i}", "afo_portal_value": str(i), "hunting_season": "2026/2027",
         "expected_ajo_ids": [str(900000+i)]}
        for i in range(1, 4)
    ]
    return now, freeze("offline-001", "2026-12-30", "2026/2027", candidates, "a"*64, now)


def valid(item):
    pid = item["expected_ajo_ids"][0]
    return {**item, "snapshot_date": "2026-12-30", "boundary_mode": "current",
            "report_id": "3", "data_status": "area_rows_available", "source_row_count": 1,
            "fallda_totalt": 0, "avskjutningsmal_totalt": 3,
            "raw_area_rows": [[{"Name": "AfoName", "Text": f"drillDownToAjoReport(4,'{pid}')"},
                {"Name": "Season", "Text": "2026/2027"}, {"Name": "ShotTotal", "Text": "0"},
                {"Name": "AssignedTotal", "Text": "3"}]]}


class JournalTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / "collection.db"
        self.clock, self.basis = fixture()
        self.calls = []

    def now(self):
        return self.clock

    async def sleep(self, seconds):
        self.clock += timedelta(seconds=seconds)

    async def fetch(self, item):
        self.calls.append(item["afo_id"])
        return valid(item)

    async def run_with(self, fetch=None, **kw):
        return await recover_durable(self.db, self.basis, fetch or self.fetch, self.now, self.sleep, **kw)

    def history(self):
        with sqlite3.connect(self.db) as db:
            return dict(db.execute("SELECT path,payload FROM receipts"))

    async def test_complete_replay_and_create_only(self):
        first = await self.run_with(initialize=True)
        self.assertTrue(first["complete"])
        history = self.history()
        second = await self.run_with()
        self.assertEqual(first, second)
        self.assertEqual(len(self.calls), 3)
        self.assertTrue(history.items() <= self.history().items())
        with self.assertRaises(FileExistsError):
            await self.run_with(initialize=True)
        self.assertEqual(len(self.calls), 3)

    async def test_actual_process_death_mid_fetch(self):
        # The child loses all in-memory state and skips finally/cleanup.
        # Its scratch directory is disposable and never reused by the parent.
        code = """
import asyncio, os, sys
from pathlib import Path
from tests.test_afo_durable_recovery import fixture, valid
from scripts.afo_durable_recovery import recover_durable
now,basis=fixture()
async def fetch(item):
    if item['afo_id']=='01-002':
        os._exit(73)
    return valid(item)
asyncio.run(recover_durable(Path(sys.argv[1]),basis,fetch,lambda:now,asyncio.sleep,initialize=True))
"""
        cp = subprocess.run([sys.executable, "-c", code, str(self.db)],
                            env={**os.environ, "TMPDIR": str(self.root)}, timeout=15)
        self.assertEqual(cp.returncode, 73)
        before = self.history()
        self.assertIn("areas/01-001/01.result.json", before)
        self.assertIn("areas/01-002/01.start.json", before)
        self.assertNotIn("areas/01-002/01.result.json", before)
        result = await self.run_with()
        self.assertTrue(result["complete"])
        self.assertEqual(self.calls, ["01-002", "01-003"])
        self.assertTrue(before.items() <= self.history().items())
        self.assertIn("areas/01-002/02.result.json", self.history())

    async def test_writer_conflict_before_fetch(self):
        async def nested(item):
            with self.assertRaises(sqlite3.OperationalError):
                await self.run_with()
            return await self.fetch(item)
        self.assertTrue((await self.run_with(nested, initialize=True))["complete"])
        self.assertEqual(len(self.calls), 3)

    async def test_global_hold_and_review_resume(self):
        async def failing(item):
            self.calls.append(item["afo_id"])
            if item["afo_id"] == "01-002":
                raise GlobalHold("rate limit")
            return valid(item)
        result = await self.run_with(failing, initialize=True)
        self.assertTrue(result["global_hold"])
        self.assertTrue((await self.run_with())["global_hold"])
        self.assertEqual(self.calls, ["01-001", "01-002"])

    async def test_receipt_write_failure_stops_before_next_fetch(self):
        # Abort the SQL transaction after the source result returns.
        async def fetch(item):
            self.calls.append(item["afo_id"])
            with sqlite3.connect(self.db) as conn:
                conn.execute("""CREATE TRIGGER reject_result BEFORE INSERT ON receipts
                    WHEN NEW.path LIKE '%.result.json' BEGIN SELECT RAISE(ABORT,'fault'); END""")
            return valid(item)
        with self.assertRaises(sqlite3.IntegrityError):
            await self.run_with(fetch, initialize=True)
        self.assertEqual(self.calls, ["01-001"])
        self.assertIn("areas/01-001/01.start.json", self.history())
        self.assertNotIn("areas/01-001/01.result.json", self.history())
        with sqlite3.connect(self.db) as conn:
            conn.execute("DROP TRIGGER reject_result")
        self.assertTrue((await self.run_with())["complete"])

    async def test_tamper_missing_receipt_and_frozen_scope(self):
        await self.run_with(initialize=True)
        self.basis = {**self.basis, "collection_id": "different"}
        with self.assertRaisesRegex(ValueError, "basis mismatch"):
            await self.run_with()
        _, self.basis = fixture()
        with sqlite3.connect(self.db) as conn:
            conn.execute("DELETE FROM receipts WHERE path='areas/01-001/01.result.json'")
        with self.assertRaisesRegex(ValueError, "integrity mismatch"):
            await self.run_with()
        self.assertEqual(len(self.calls), 3)

    async def test_missing_database_does_not_restart(self):
        with self.assertRaises(sqlite3.OperationalError):
            await self.run_with()
        self.assertEqual(self.calls, [])
        self.assertFalse(self.db.exists())
        await self.run_with(initialize=True)
        self.db.unlink()
        with self.assertRaises(sqlite3.OperationalError):
            await self.run_with()
        self.assertFalse(self.db.exists())
        self.assertEqual(len(self.calls), 3)

    async def test_stale_head_and_payload_corruption(self):
        a = Journal(self.db, self.basis, initialize=True)
        b = Journal(self.db, self.basis)
        try:
            a.append("basis.json", self.basis)
            with self.assertRaisesRegex(ValueError, "Stale journal head"):
                b.append("basis.json", self.basis)
            with sqlite3.connect(self.db) as conn:
                conn.execute("UPDATE receipts SET payload=? WHERE generation=1", (b"{}",))
            with self.assertRaisesRegex(ValueError, "integrity mismatch"):
                a.verify()
        finally:
            a.close()
            b.close()


if __name__ == "__main__":
    unittest.main()

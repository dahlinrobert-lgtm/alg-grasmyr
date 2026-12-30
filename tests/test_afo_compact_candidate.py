import asyncio
import json
import random
import sqlite3
import tempfile
import unittest
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

from scripts.afo_compact_candidate import (
    CompactJournal, decompose, reconstruct, sha, decode, recover_compact, MAX_OBJECT,
)
from scripts.afo_recovery_checkpoint import encoded, freeze, GlobalHold, TransientAreaError


def basis(day=30, n=3):
    now = datetime(2026, 12, day, 12, tzinfo=timezone.utc)
    roster = []
    pid = 900000
    for i in range(1, n + 1):
        count = (260 if i == 1 else 56 if i == n else 23) if n == 129 else 1
        ids = [str(x) for x in range(pid, pid + count)]
        pid += count
        roster.append({"afo_id": f"01-{i:03d}", "county": "Synthetic", "county_portal_value": "01",
                       "afo_name": f"Fake {i}", "afo_portal_value": str(i),
                       "hunting_season": "2026/2027", "expected_ajo_ids": ids})
    return now, freeze(f"compact-fixture-{day}-{n}", now.date().isoformat(),
                       "2026/2027", roster, "a"*64, now)


def record(item, day, change=False, large=False):
    rows = []
    for pid in item["expected_ajo_ids"]:
        shot = "1" if change and not rows and item["afo_id"] == "01-001" else "0"
        row = [{"Name": "AfoName", "Text": f"drillDownToAjoReport(4,'{pid}')"},
               {"Name": "Season", "Text": "2026/2027"}, {"Name": "ShotTotal", "Text": shot},
               {"Name": "AssignedTotal", "Text": "3"},
               {"Name": "Synthetic", "Text": "fixture-" + pid + "-" + "x"*512}]
        if large and item["afo_id"] == "01-001" and not rows:
            row[-1]["Text"] += random.Random(123).randbytes(350_000).hex()
        rows.append(row)
    return {**item, "snapshot_date": f"2026-12-{day}", "boundary_mode": "current",
            "report_id": "3", "data_status": "area_rows_available", "source_row_count": len(rows),
            "fallda_totalt": sum(int(row[2]["Text"]) for row in rows),
            "avskjutningsmal_totalt": 3*len(rows), "raw_area_rows": rows,
            "source_capture": {"payload": {"Data": {"TableDataFormatted": rows}},
                               "received_at_utc": f"2026-12-{day}T12:00:00+00:00",
                               "tables": [{"rows": [["Synthetic", "unchanged"]]}]}}


class CodecTests(unittest.TestCase):
    def test_exact_duplicate_row_reuse_and_order(self):
        v = {"record": {"raw_area_rows": [{"x": 1}, {"x": 2}, {"x": 1}],
                        "source_capture": {"payload": {"Data": {"TableDataFormatted": [{"x": 1}]}}},
                        "unrelated": {"refs": ["untouched"], "template": None}}}
        raw, manifest, objects = decompose(v)
        self.assertEqual(len(objects), 2)
        self.assertEqual(encoded(reconstruct(manifest, objects.__getitem__, len(raw), sha(raw))), raw)
        with self.assertRaises((ValueError, KeyError)):
            reconstruct(manifest, lambda k: b"bad", len(raw), sha(raw))
        with self.assertRaises((ValueError, KeyError)):
            reconstruct(manifest, {}.__getitem__, len(raw), sha(raw))

    def test_missing_and_rejected_capture_preserved(self):
        v = {"rejected_capture": {"payload": {"Data": {"TableDataFormatted": [{"x": None}, ["-"]]}}},
             "record": {"raw_area_rows": None}, "diagnostic": "mismatch"}
        raw, m, o = decompose(v)
        self.assertEqual(reconstruct(m, o.__getitem__, len(raw), sha(raw)), v)

    def test_bound_and_compressed_trailing_garbage(self):
        with self.assertRaises(ValueError):
            decompose({"record": "x"*MAX_OBJECT})
        with self.assertRaises(ValueError):
            decode(zlib.compress(b"x") + b"trailing", 1)
        with self.assertRaises(ValueError):
            decode(zlib.compress(b"xx"), 1)


class Rehearsal(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"store.sqlite"
        self.calls = []

    async def run_day(self, day=30, n=3, change=False, large=False, fetch=None, **kw):
        clock, b = basis(day, n)
        async def default(item):
            self.calls.append(item["afo_id"])
            return record(item, day, change, large)
        async def sleep(seconds):
            nonlocal clock
            clock += timedelta(seconds=seconds)
        return await recover_compact(self.path, b, fetch or default, lambda: clock, sleep, **kw)

    def head(self, day=30, n=3):
        with sqlite3.connect(self.path) as db:
            return db.execute("SELECT hash FROM heads WHERE cid=?", (basis(day,n)[1]["collection_id"],)).fetchone()[0]

    async def test_full_national_three_observations(self):
        # Use days 28-30, exact fictional 129-area / 3237-row membership.
        first = await self.run_day(28, 129, large=True, new_store=True, new_collection=True)
        self.assertTrue(first["receipt"]["complete"])
        self.assertEqual(len(first["receipt"]["success_ids"]), 129)
        self.assertEqual(first["metrics"]["collection_entries"], 260)
        self.assertEqual(first["metrics"]["unique_row_objects"], 3237)
        second = await self.run_day(29, 129, large=True, new_collection=True)
        self.assertEqual(first["metrics"]["unique_row_objects"], second["metrics"]["unique_row_objects"])
        self.assertEqual(first["metrics"]["compressed_row_bytes"], second["metrics"]["compressed_row_bytes"])
        third = await self.run_day(30, 129, change=True, large=True, new_collection=True)
        self.assertEqual(third["metrics"]["unique_row_objects"], 3238)
        self.assertTrue(third["receipt"]["complete"])
        self.assertEqual(len(self.calls), 387)
        self.assertEqual(third["receipt"]["deletion_events"], 0)
        self.assertEqual(third["receipt"]["historical_alerts"], 0)
        # Compare with independent zlib compression of each full canonical
        # receipt, not with uncompressed input alone. Exclude DB overhead
        # from both codec totals; report physical SQLite size separately.
        clock, first_basis = basis(28, 129)
        journal = CompactJournal(self.path, first_basis, expected_head=first["metrics"]["head"])
        try:
            journal.verify()
            full_zlib = 0
            for ph, size, ms, body in journal.db.execute(
                    "SELECT payload_hash,size,manifest_size,manifest FROM receipts"):
                value = reconstruct(decode(body, ms), journal.get, size, ph)
                full_zlib += len(zlib.compress(encoded(value)))
        finally:
            journal.close()
        compact = third["metrics"]["compressed_row_bytes"] + third["metrics"]["compressed_manifest_bytes"]
        print("N4C_COMPACT_METRICS", json.dumps({
            "days": [first["metrics"], second["metrics"], third["metrics"]],
            "independent_full_zlib_bytes": full_zlib, "compact_codec_bytes": compact,
            "sqlite_file_bytes": self.path.stat().st_size,
        }))

    async def test_interruption_restores_only_remaining(self):
        class Pause(BaseException):
            pass
        async def first(item):
            self.calls.append(item["afo_id"])
            if item["afo_id"] == "01-002":
                raise Pause()
            return record(item, 30)
        with self.assertRaises(Pause):
            await self.run_day(fetch=first, new_store=True, new_collection=True)
        witness = self.head()
        self.calls.clear()
        with self.assertRaises(ValueError):
            await self.run_day(expected_head="b"*64)
        self.assertEqual(self.calls, [])
        result = await self.run_day(expected_head=witness)
        self.assertTrue(result["receipt"]["complete"])
        self.assertEqual(self.calls, ["01-002", "01-003"])
        self.calls.clear()
        await self.run_day(expected_head=result["metrics"]["head"])
        self.assertEqual(self.calls, [])
        with self.assertRaises(ValueError):
            await self.run_day(expected_head=self.head())

    async def test_budget_stops_before_fetch(self):
        with self.assertRaises(ValueError):
            await self.run_day(new_store=True, new_collection=True, byte_limit=1024*1024)
        self.assertEqual(self.calls, [])
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM receipts").fetchone()[0], 1)

    async def test_entry_budget_stops_before_next_fetch(self):
        with self.assertRaises(ValueError):
            await self.run_day(new_store=True, new_collection=True, entry_limit=4)
        self.assertEqual(self.calls, ["01-001"])

    async def test_oversized_outcome_preserves_start_and_stops(self):
        async def oversized(item):
            self.calls.append(item["afo_id"])
            return {**record(item, 30), "padding": "x"*MAX_OBJECT}
        with self.assertRaises(ValueError):
            await self.run_day(fetch=oversized, new_store=True, new_collection=True)
        self.assertEqual(self.calls, ["01-001"])
        with sqlite3.connect(self.path) as db:
            paths = [r[0] for r in db.execute("SELECT path FROM receipts ORDER BY n")]
        self.assertEqual(paths, ["basis.json", "areas/01-001/01.start.json"])

    async def test_corruption_stops_before_fetch(self):
        done = await self.run_day(new_store=True, new_collection=True)
        with sqlite3.connect(self.path) as db:
            db.execute("UPDATE objects SET body=? WHERE hash=(SELECT min(hash) FROM objects)", (b"bad",))
        self.calls.clear()
        with self.assertRaises((ValueError, zlib.error)):
            await self.run_day(expected_head=done["metrics"]["head"])
        self.assertEqual(self.calls, [])

    async def test_global_hold_not_automatic_retry(self):
        async def stop(item):
            self.calls.append(item["afo_id"])
            raise GlobalHold("synthetic 429")
        part = await self.run_day(fetch=stop, new_store=True, new_collection=True)
        self.assertFalse(part["receipt"]["complete"])
        self.assertTrue(part["receipt"]["global_hold"])
        self.assertEqual(self.calls, ["01-001"])
        self.calls.clear()
        again = await self.run_day(expected_head=part["metrics"]["head"])
        self.assertFalse(again["receipt"]["complete"])
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()

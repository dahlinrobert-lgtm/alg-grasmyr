import json
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch

from scripts import snapshot_national_afo as producer
from scripts.afo_recovery_adapter import (
    ADAPTER_SCHEMA, catalogue_basis, make_record, report_title, report_title_matches, run_review, Report3Adapter,
)
from scripts.afo_recovery_checkpoint import (
    freeze, ReviewAreaError, GlobalHold, TransientAreaError,
)


class FakeLocator:
    def __init__(self, value=None, count=1, checked=True):
        self.value, self.n, self.checked = value, count, checked
    async def input_value(self):
        return self.value
    async def count(self):
        return self.n
    async def is_checked(self):
        return self.checked
    async def check(self):
        pass
    async def click(self):
        pass


class FakePage:
    def __init__(self, item, capture, status=200, county=None):
        config = json.dumps({"Id": "3", "Name": "ÄFO", "HuntingArea": "0"})
        self.selects = [FakeLocator(v) for v in (config, county or item["county_portal_value"],
                        item["afo_portal_value"], "season-from", "season-to")]
        self.closed = False
        self.payload, self.tables = capture["payload"], capture["tables"]
        self.status = status
        self.clicks = 0

    def locator(self, name):
        if name == "select":
            return self
        if "optTypeAFO" in name:
            return FakeLocator()
        if "Visa statistik" in name:
            loc = FakeLocator()
            async def click():
                self.clicks += 1
            loc.click = click
            return loc
        raise AssertionError(name)

    def nth(self, n):
        return self.selects[n]

    async def wait_for_timeout(self, ms):
        pass

    async def evaluate(self, script):
        return self.tables

    async def close(self):
        self.closed = True

    def expect_response(self, predicate, timeout):
        page = self
        class Response:
            url = producer.PORTAL_URL + "LoadData/GetData"
            request = type("Request", (), {"method": "POST"})()
            ok = page.status == 200
            status = page.status
            async def json(self):
                return page.payload
        resp = Response()
        assert predicate(resp)
        wrong = type("Wrong", (), {"url": "https://fixture.invalid/LoadData/GetData", "request": resp.request})()
        assert not predicate(wrong)
        class Info:
            @property
            def value(self):
                async def value():
                    return resp
                return value()
        class Wait:
            async def __aenter__(self):
                return Info()
            async def __aexit__(self, *exc):
                return False
        return Wait()


class AdapterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.clock = datetime(2026, 12, 30, 12, tzinfo=timezone.utc)
        self.items = [{"afo_id": f"01-00{i}", "county": "Test län", "county_portal_value": "01",
                       "afo_name": f"ÄFO {i}", "afo_portal_value": str(i),
                       "hunting_season": producer.SEASON, "expected_ajo_ids": [str(900000+i)]}
                      for i in (1, 2)]
        self.basis = freeze("adapter-test", "2026-12-30", producer.SEASON, self.items, "a"*64, self.clock)
        self.basis["adapter_schema"] = ADAPTER_SCHEMA

    def now(self):
        return self.clock

    async def sleep(self, seconds):
        self.clock += timedelta(seconds=seconds)

    def capture(self, item):
        return {"selector_readback": {"county": item["county_portal_value"], "afo": item["afo_portal_value"],
                 "from": "season-from", "to": "season-to", "report_id": "3", "current_boundary": True},
                "received_at_utc": self.clock.isoformat(), "tables": [],
                "payload": {"Data": {"ReportName": report_title(item), "TableDataFormatted": [[
                    {"Name": "AfoName", "Text": f"drillDownToAjoReport(4,'{item['expected_ajo_ids'][0]}')"},
                    {"Name": "Season", "Text": producer.SEASON}, {"Name": "ShotTotal", "Text": "0"},
                    {"Name": "AssignedTotal", "Text": "3"}, {"Name": "FinishedReporting", "Text": "Nej"}]]}}}

    async def test_real_capture_seam_checks_scope_and_http(self):
        item = self.items[0]
        for http, error in ((200, None), (429, GlobalHold), (403, GlobalHold), (502, TransientAreaError)):
            page = FakePage(item, self.capture(item), status=http)
            with patch.object(producer, "select_exact", AsyncMock(side_effect=["01", "1"])), \
                 patch.object(producer, "select_season", AsyncMock(side_effect=["season-from", "season-to"])):
                if error:
                    with self.assertRaises(error):
                        await producer.collect_one(page, item, producer.SEASON, recovery_capture=True, clock=self.now)
                else:
                    cap = await producer.collect_one(page, item, producer.SEASON, recovery_capture=True, clock=self.now)
                    self.assertEqual(make_record(item, self.basis, cap)["fallda_totalt"], 0)
            self.assertEqual(page.clicks, 1)
        page = FakePage(item, self.capture(item), county="99")
        with patch.object(producer, "select_exact", AsyncMock(side_effect=["01", "1"])), \
             patch.object(producer, "select_season", AsyncMock(side_effect=["season-from", "season-to"])):
            with self.assertRaises(ReviewAreaError):
                await producer.collect_one(page, item, producer.SEASON, recovery_capture=True, clock=self.now)
        self.assertEqual(page.clicks, 0)

    async def test_report_title_membership_and_timestamp_reject(self):
        item = self.items[0]
        bad = self.capture(item)
        bad["payload"]["Data"]["ReportName"] = report_title(self.items[1])
        with self.assertRaises(ReviewAreaError) as cm:
            make_record(item, self.basis, bad)
        self.assertEqual(cm.exception.evidence, bad)
        bad = self.capture(item)
        bad["payload"]["Data"]["TableDataFormatted"][0][0]["Text"] = "drillDownToAjoReport(4,'999999')"
        with self.assertRaises(ReviewAreaError):
            make_record(item, self.basis, bad)
        bad = self.capture(item)
        bad["received_at_utc"] = self.basis["deadline_utc"]
        with self.assertRaises(ReviewAreaError):
            make_record(item, self.basis, bad)

    async def test_targeted_repair_keeps_rejected_capture_and_reuses_success(self):
        pages, calls = [], []
        async def prepare(browser):
            p = FakePage(self.items[0], self.capture(self.items[0]))
            pages.append(p)
            return p
        async def fetch(page, item, season, *, recovery_capture, clock):
            self.assertTrue(recovery_capture)
            calls.append(item["afo_id"])
            cap = self.capture(item)
            if item["afo_id"] == "01-001" and calls.count("01-001") == 1:
                cap["payload"]["Data"]["TableDataFormatted"][0][2]["Text"] = "-"
            return cap
        r = await run_review(self.root, self.basis, object(), self.now, self.sleep, prepare=prepare, capture=fetch)
        self.assertFalse(r["complete"])
        self.assertEqual(r["success_ids"], ["01-002"])
        evidence = json.loads((self.root / "areas/01-001/01.result.json").read_text())
        self.assertIn("rejected_capture_sha256", evidence)
        saved = (self.root / "areas/01-002/01.result.json").read_bytes()
        r = await run_review(self.root, self.basis, object(), self.now, self.sleep,
                             repaired_ids=["01-001"], prepare=prepare, capture=fetch)
        self.assertTrue(r["complete"])
        self.assertEqual(calls, ["01-001", "01-002", "01-001"])
        self.assertEqual(saved, (self.root / "areas/01-002/01.result.json").read_bytes())
        self.assertTrue(all(p.closed for p in pages))

    async def test_global_hold_and_expired_scope_no_more_calls(self):
        calls = []
        async def prepare(browser):
            return FakePage(self.items[0], self.capture(self.items[0]))
        async def capture(page, item, season, **kw):
            calls.append(item["afo_id"])
            raise GlobalHold("HTTP 429")
        for _ in range(2):
            r = await run_review(self.root, self.basis, object(), self.now, self.sleep, prepare=prepare, capture=capture)
            self.assertTrue(r["global_hold"])
        self.assertEqual(calls, ["01-001"])

    def test_retained_whitespace_variants_not_identity_aliases(self):
        for id, county, afo, original, variant in (
            ("06-003", "Jönköpings län", "ÄFO 3 Centrala Väster-E4", "Väster-E4 - ", "Väster-E4  - "),
            ("17-010", "Värmlands län", "Vänern-Möckeln ÄFO", "Möckeln ÄFO", "Möckeln  ÄFO"),
        ):
            item = dict(self.items[0], afo_id=id, county=county, afo_name=afo)
            title = report_title(item).replace(original, variant)
            self.assertTrue(report_title_matches(item, title))
            self.assertFalse(report_title_matches(dict(item, afo_id="99-999"), title))
            self.assertFalse(report_title_matches(item, title + " "))
            self.assertFalse(report_title_matches(item, title.replace("2026/2027", "2025/2026")))

    def test_catalogue_basis_binds_exact_frozen_membership(self):
        path, meta = self.root / "catalog.csv", self.root / "catalog.json"
        path.write_text("county;county_portal_value;afo_name;afo_portal_value;boundary_mode;from_year;to_year;area_portal_id\n"
                        "Test län;01;ÄFO 1;1;current;2026/2027;2026/2027;900001\n"
                        "Test län;01;ÄFO 2;2;current;2026/2027;2026/2027;900002\n")
        meta.write_text(json.dumps({"report_id": "4", "errors": [], "area_observations": 2,
            "catalogued_at_utc": "2026-12-28T13:00:00Z", "county_audit": {"complete": True, "seen_counties": ["Test län"]}}))
        b = catalogue_basis(path, meta, {"01-001", "01-002"}, "test", self.clock, expected_afo_count=2)
        self.assertEqual(b["candidates"]["01-001"]["expected_ajo_ids"], ["900001"])
        with self.assertRaisesRegex(ValueError, "boundary roster"):
            catalogue_basis(path, meta, {"01-001", "01-003"}, "test", self.clock, expected_afo_count=2)


if __name__ == "__main__":
    unittest.main()

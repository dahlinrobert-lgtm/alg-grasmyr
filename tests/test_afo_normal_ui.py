"""N4c.2b3c3-UI: synthetic Chromium only; no source or cloud connection."""
import asyncio
import html
import json
import os
import time
import unittest
from unittest.mock import patch

from playwright.async_api import async_playwright
from scripts import snapshot_national_afo as producer
from scripts.afo_recovery_adapter import make_record, report_title
from scripts.afo_recovery_checkpoint import ReviewAreaError
from scripts.afo_report3_strict import (
    ROSTER_SCHEMA, freeze_strict, validate_season_capture, validate_success,
)
from tests.test_afo_compact_candidate import basis, record

ORIGIN = "https://report-fixture.invalid/"
# Deliberately invented lookup paths; not a claim about actual portal traffic.
STAGES = ("report", "county", "area", "boundary", "from", "to")
PLAN = [("GET", ORIGIN)] + [
    ("POST", ORIGIN + "fixture-lookup/" + stage) for stage in STAGES
] + [("POST", ORIGIN + "LoadData/GetData")]
MAX_BODY = 1024


class Budget:
    def __init__(self, now=time.monotonic):
        self.now = now
        self.deadline = now() + 15
        self.seen = []
        self.denied = 0

    def admit(self, method, url, body):
        if (self.denied or self.now() >= self.deadline
                or len(self.seen) >= len(PLAN)
                or (method, url) != PLAN[len(self.seen)]
                or len(body) > MAX_BODY
                or (method == "GET" and body)):
            self.denied += 1
            return False
        self.seen.append((method, url))
        return True

    def complete(self):
        if self.denied or self.seen != PLAN or self.now() >= self.deadline:
            raise ReviewAreaError("Fixture request sequence/budget HOLD")


class BudgetTests(unittest.TestCase):
    def test_exact_sequence(self):
        b = Budget()
        for method, url in PLAN:
            self.assertTrue(b.admit(method, url, b""))
        b.complete()
        self.assertFalse(b.admit(*PLAN[-1], b""))
        with self.assertRaises(ReviewAreaError):
            b.complete()

    def test_unknown_wrong_method_query_oversize_and_expiry(self):
        for method, url, body in [
            ("GET", "https://unexpected.invalid/", b""),
            ("POST", ORIGIN, b""),
            ("GET", ORIGIN + "?x=1", b""),
            ("GET", ORIGIN, b"x"),
        ]:
            b = Budget()
            self.assertFalse(b.admit(method, url, body))
            self.assertFalse(b.admit(*PLAN[0], b""))
        b = Budget()
        self.assertTrue(b.admit(*PLAN[0], b""))
        self.assertFalse(b.admit(*PLAN[1], b"x"*(MAX_BODY+1)))
        clock = [0]
        b = Budget(lambda: clock[0])
        clock[0] = 15
        self.assertFalse(b.admit(*PLAN[0], b""))

    def test_incomplete(self):
        with self.assertRaises(ReviewAreaError):
            Budget().complete()


def fixture_html(item, choices, fault):
    def select(stage, label, value):
        return (f'<select id="{stage}"><option value="">Välj</option>'
                f'<option value="{html.escape(value, quote=True)}">'
                f'{html.escape(label)}</option></select>')
    controls = [
        select("report", "ÄFO", json.dumps({"Id":3,"Name":"ÄFO","HuntingArea":"0"})),
        select("county", item["county"], item["county_portal_value"]),
        select("area", item["afo_name"], item["afo_portal_value"]),
        select("from", choices["from"]["label"], choices["from"]["value"]),
        select("to", choices["to"]["label"], choices["to"]["value"]),
        '<select><option>Unused synthetic control</option></select>',
    ]
    script = """
    let chain = Promise.resolve();
    for (const id of ["report","county","area","boundary","from","to"]) {
      document.getElementById(id).addEventListener("change", () => {
        chain = chain.then(() => fetch("fixture-lookup/" + id, {method:"POST",
                         body:"synthetic"}));
      });
    }
    document.getElementById("show").onclick = async () => {
      await chain;
      const response = await fetch("LoadData/GetData", {method:"POST",body:"synthetic"});
      const result = await response.json();
      const table = document.querySelector("table");
      for (const row of result.FixtureVisibleRows) {
        const tr = table.insertRow();
        for (const value of row) tr.insertCell().textContent = value;
      }
    };
    """
    if fault == "unexpected":
        script += 'fetch("fixture-unknown", {method:"POST"}).catch(()=>{});'
    return ('<!doctype html><meta charset="utf-8"><link rel="icon" href="data:,">'
            + "".join(controls)
            + '<input id="boundary" type="radio" name="optTypeAFO" value="G">'
            + '<input id="show" type="button" value="Visa statistik"><table></table>'
            + '<script>' + script + '</script>')


def verify_visible(capture, accepted, item):
    """Fixture-specific parity rule, not a production HTML schema claim."""
    expected = [["Registreringsnummer", "Fällda", "Mål"]]
    for pid, row in zip(item["expected_ajo_ids"], accepted["raw_area_rows"]):
        fields = {cell["Name"]:cell["Text"] for cell in row}
        expected.append([pid, fields["ShotTotal"], fields["AssignedTotal"]])
    expected.append(["Summa", str(accepted["fallda_totalt"]),
                     str(accepted["avskjutningsmal_totalt"])])
    if capture["tables"] != [{"rows":expected}]:
        raise ReviewAreaError("Fixture HTML parity missing, truncated or inconsistent")


@unittest.skipUnless(os.environ.get("N4C_NORMAL_UI_BROWSER_FIXTURE") == "1",
                     "Dedicated Chromium fixture job required")
class ChromiumTests(unittest.IsolatedAsyncioTestCase):
    async def exercise(self, fault=None, count=3):
        now, old = basis(n=1)
        item = next(iter(old["candidates"].values()))
        item["expected_ajo_ids"] = [str(900000+i) for i in range(count)]
        choices = {k:{"label":producer.SEASON,"value":"fixture-"+k} for k in ("from","to")}
        frozen = freeze_strict(old["collection_id"], [item],
            {"schema":ROSTER_SCHEMA,"observed_utc":now.isoformat(),"afo_ids":[item["afo_id"]]},
            choices, now, source_attempt_limit=1, max_attempts=1)
        raw = record(item, 30, change=True)["raw_area_rows"]
        visible = [["Registreringsnummer", "Fällda", "Mål"]] + [
            [pid, str(int(i == 0)), "3"] for i,pid in enumerate(item["expected_ajo_ids"])
        ] + [["Summa", "1", str(3*count)]]
        title = report_title(item)
        if fault == "wrong_title":
            title += " wrong"
        if fault == "missing":
            raw.pop()
        if fault == "duplicate":
            raw[-1] = raw[0]
        if fault == "missing_count":
            raw[0][2]["Text"] = "-"
        if fault == "sum":
            visible[-1][1] = "2"
        if fault == "wrong_season":
            raw[0][1]["Text"] = "2025/2026"
        payload = {"Data":{"ReportName":title,"TableDataFormatted":raw},
                   "FixtureVisibleRows":visible}
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=True, args=[
                "--host-resolver-rules=MAP * ~NOTFOUND", "--disable-background-networking"])
            ctx = await browser.new_context(service_workers="block", accept_downloads=False)
            guard = Budget()
            async def route_request(route):
                req = route.request
                if not guard.admit(req.method, req.url, req.post_data_buffer or b""):
                    await route.abort()
                elif req.url == ORIGIN:
                    await route.fulfill(status=200, content_type="text/html",
                                        body=fixture_html(item, choices, fault))
                elif req.url == PLAN[-1][1]:
                    await route.fulfill(status=200, json=payload)
                else:
                    await route.fulfill(status=200, json={"fixture":True})
            async def deny_ws(ws):
                guard.denied += 1
                await ws.close()
            await ctx.route("**/*", route_request)
            await ctx.route_web_socket("**/*", deny_ws)
            try:
                # The actual producer is reused, but the only configured origin
                # is .invalid and all routed traffic is fulfilled or aborted.
                with patch.object(producer, "PORTAL_URL", ORIGIN):
                    page = await ctx.new_page()
                    page.set_default_timeout(3000)
                    async with asyncio.timeout(12):
                        await page.goto(ORIGIN)
                        await producer.choose_report(page.locator("select").nth(0), "3")
                        if fault == "unexpected":
                            # A denied request is sticky even if the UI looks usable.
                            await page.wait_for_timeout(200)
                            self.assertGreater(guard.denied, 0)
                            with self.assertRaises(ReviewAreaError):
                                guard.complete()
                            return
                        captured = await producer.collect_one(page, item, producer.SEASON,
                            recovery_capture=True, clock=lambda:now, strict_season=choices)
                        guard.complete()
                        validate_season_capture(frozen, captured)
                        accepted = make_record(item, frozen, captured)
                        validate_success(item, frozen, accepted, now, now)
                        verify_visible(captured, accepted, item)
                        return accepted
            finally:
                await ctx.close()
                await browser.close()

    async def test_complete_zero_and_nonzero(self):
        accepted = await self.exercise()
        self.assertEqual(accepted["source_row_count"], 3)
        self.assertEqual(accepted["fallda_totalt"], 1)
        self.assertEqual(accepted["avskjutningsmal_totalt"], 9)

    async def test_wrong_report_membership_counts_season_and_sum(self):
        for fault in ("wrong_title","missing","duplicate","missing_count","wrong_season","sum"):
            with self.subTest(fault=fault), self.assertRaises(ReviewAreaError):
                await self.exercise(fault)

    async def test_truncated_visible_table_is_hold(self):
        with self.assertRaisesRegex(ReviewAreaError, "truncated"):
            await self.exercise(count=205)

    async def test_unknown_request_denied(self):
        await self.exercise("unexpected")


if __name__ == "__main__":
    unittest.main()

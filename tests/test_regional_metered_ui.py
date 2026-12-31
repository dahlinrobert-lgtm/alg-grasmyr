import os
from pathlib import Path
import tempfile
import unittest

from scripts import algdata_source_budget as budget
from scripts import regional_metered_ui_r5b3 as m
from scripts.regional_live_readback_r5b3 import SOURCE,REPORT_PATH
from scripts.regional_one_click_r5b import FIXTURE_URL,FIXTURE_ENDPOINT
from tests.test_regional_checkpoint_r5 import fixture,L

ORIGIN=m.FIXTURE_ORIGIN
REPORT="/LoadData/GetData"
DOC=("/", "GET","document",())
REP=(REPORT,"POST","fetch",())


class MeterTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/"meter.db"
        self.ledger=budget.Ledger(self.path,budget.Policy(30,600,4800),create=True)
        self.addCleanup(self.ledger.close)
        self.now=1000
        self.window=budget.Window(0,100000)
        self.m=m.FixtureMeter(self.ledger,self.window,{DOC:1,REP:1},
                             lambda:self.now,REPORT)

    def test_exact_charge_then_report(self):
        self.assertTrue(self.m.admit(FIXTURE_URL,"GET","document"))
        self.m.arm_click()
        self.assertTrue(self.m.admit(FIXTURE_ENDPOINT,"POST","fetch"))
        self.assertEqual(self.m.result()["status"],"FIXTURE_PASS")
        self.assertFalse(self.m.result()["source_execution_allowed"])
        self.assertEqual(sum(self.ledger.totals().values()),2)

    def test_report_before_click(self):
        self.assertFalse(self.m.admit(FIXTURE_ENDPOINT,"POST","fetch"))
        self.assertFalse(self.m.admit(FIXTURE_URL,"GET","document"))
        self.assertEqual(self.m.result()["status"],"HOLD")

    def test_duplicate_and_no_refund(self):
        self.assertTrue(self.m.admit(FIXTURE_URL,"GET","document"))
        self.assertFalse(self.m.admit(FIXTURE_URL,"GET","document"))
        self.assertEqual(sum(self.ledger.totals().values()),1)

    def test_source_forbidden(self):
        self.assertFalse(self.m.admit(SOURCE.geturl(),"GET","document"))

    def test_redirect_denied(self):
        self.assertFalse(self.m.admit(FIXTURE_URL,"GET","document",redirect=True))

    def test_unobserved_path(self):
        self.assertFalse(self.m.admit(ORIGIN+"/other","GET","document"))

    def test_restart_no_new_attempt(self):
        self.assertTrue(self.m.admit(FIXTURE_URL,"GET","document"))
        with self.assertRaises(ValueError):
            m.FixtureMeter(self.ledger,self.window,{DOC:1,REP:1},lambda:self.now,REPORT)

    def test_rolling_limit_precharged(self):
        other=budget.Ledger(Path(self.temp.name)/"small.db",budget.Policy(1,1,1),create=True)
        self.addCleanup(other.close)
        meter=m.FixtureMeter(other,self.window,{DOC:1,REP:1},lambda:self.now,REPORT)
        self.assertTrue(meter.admit(FIXTURE_URL,"GET","document"))
        meter.arm_click()
        self.assertFalse(meter.admit(FIXTURE_ENDPOINT,"POST","fetch"))
        self.assertEqual(meter.result()["charged"],1)

    def test_query_values_not_part_of_shape(self):
        a=m.shape(ORIGIN+"/a?q=one","GET","xhr",ORIGIN)
        b=m.shape(ORIGIN+"/a?q=two","GET","xhr",ORIGIN)
        self.assertEqual(m.signature(a),m.signature(b))
        with self.assertRaises(ValueError):
            m.shape(ORIGIN+"/a?q=x&q=y","GET","xhr",ORIGIN)

    def test_retained_shape_caps(self):
        origin=SOURCE.scheme+"://"+SOURCE.netloc
        requests=[{"url":SOURCE.geturl(),"method":"GET","resource_type":"document"}]
        requests += [{"url":origin+"/asset","method":"GET","resource_type":"image"}]*28
        requests += [{"url":origin+REPORT_PATH,"method":"POST","resource_type":"xhr"}]
        self.assertEqual(sum(m.retained_envelope(requests).values()),30)
        with self.assertRaises(ValueError):
            m.retained_envelope(requests+[requests[-1]])
        requests[-1]["url"]=ORIGIN+REPORT_PATH
        with self.assertRaises(ValueError):
            m.retained_envelope(requests)


@unittest.skipUnless(os.environ.get("REGIONAL_R5_BROWSER_TEST")=="1","dedicated Chromium workflow")
class BrowserMeterTests(unittest.IsolatedAsyncioTestCase):
    async def case(self,fault):
        from playwright.async_api import async_playwright
        from tests.test_regional_one_click_browser import form
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            _,_,plan=fixture(root)
            c=plan["members"][0]["candidate"]
            ledger=budget.Ledger(root/"budget.db",budget.Policy(30,600,4800),create=True)
            meter=m.FixtureMeter(ledger,budget.Window(0,100000),{DOC:1,REP:1},lambda:1000,REPORT)
            async with async_playwright() as p:
                browser=await p.chromium.launch(headless=True)
                context=await browser.new_context(service_workers="block")
                async def route(rt):
                    req=rt.request
                    # Every branch fulfills invented content or aborts, never continues.
                    if not meter.admit(req.url,req.method,req.resource_type,
                                       redirect=req.redirected_from is not None):
                        await rt.abort()
                    elif req.resource_type=="document":
                        await rt.fulfill(status=200,content_type="text/html; charset=utf-8",body=form(c,fault))
                    else:
                        await rt.fulfill(status=429 if fault=="throttle" else 200,
                                         content_type="application/json",body="{}")
                await context.route("**/*",route)
                try:
                    page=await context.new_page()
                    await page.goto(FIXTURE_URL)
                    try:
                        await m.capture_metered_fixture(page,c,meter,lambda:L)
                    except Exception:
                        meter.stop()
                    return meter.result()
                finally:
                    await context.close()
                    await browser.close()
                    ledger.close()

    async def test_browser_success(self):
        r=await self.case("ok")
        self.assertEqual(r["status"],"FIXTURE_PASS")
        self.assertEqual(r["charged"],2)

    async def test_browser_duplicate(self):
        r=await self.case("double")
        self.assertEqual(r["status"],"HOLD")
        self.assertEqual(r["charged"],2)

    async def test_browser_throttle(self):
        r=await self.case("throttle")
        self.assertEqual(r["status"],"HOLD")
        self.assertEqual(r["charged"],2)

    async def test_browser_stale(self):
        r=await self.case("stale")
        self.assertEqual(r["status"],"HOLD")
        self.assertEqual(r["charged"],1)

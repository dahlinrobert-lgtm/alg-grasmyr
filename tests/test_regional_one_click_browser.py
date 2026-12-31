"""Actual Chromium on an invented, route-fulfilled normal UI; no source access."""
import html
import json
import os
from pathlib import Path
import tempfile
import unittest

from playwright.async_api import async_playwright
from scripts import regional_checkpoint_r5 as r5
from scripts.download_statistics import CSV_FIELDS
from scripts.regional_one_click_r5b import (
    FIXTURE_URL,FIXTURE_ENDPOINT,capture_one_fixture,reserve_and_rehearse,
)
from tests.test_regional_checkpoint_r5 import fixture,T,L


def form(c,fault):
    def sel(value,label):
        return f'<select><option selected value="{html.escape(value,quote=True)}">{html.escape(label)}</option></select>'
    controls=sel(json.dumps({"Id":4,"Name":"ÄJO"}),"ÄJO")+sel("c",c["county"])+sel("a",c["afo_name"])
    controls+=sel(r5.SEASON,r5.SEASON)*2+sel(c["area_portal_id"],c["area_label_raw"])
    values=[c["area_display_id"],c["area_name"],"Nej"]+["0"]*(len(CSV_FIELDS)-3)
    table='<table><tr><th>Registreringsnummer</th></tr><tr><th>Header</th></tr><tr>'+''.join(
        '<td>'+html.escape(v)+'</td>' for v in values)+'</tr></table>'
    script=f"""
    const fault={json.dumps(fault)}, table={json.dumps(table)}, endpoint={json.dumps(FIXTURE_ENDPOINT)};
    document.querySelector('input[type=button]').addEventListener('click',async()=>{{
      const response=await fetch(endpoint,{{method:'POST',body:'synthetic'}});
      await response.json();
      if(fault==='double') await fetch(endpoint,{{method:'POST',body:'synthetic'}});
      if(fault==='drift') document.querySelectorAll('select')[5].innerHTML='<option value="wrong">wrong</option>';
      if(fault!=='empty' && response.ok) document.getElementById('result').innerHTML=table;
    }});
    """
    return ('<!doctype html><meta charset="utf-8">'+controls+'<input type="radio" name="optTypeAFO" value="G" checked>'
            +'<input type="button" value="Visa statistik"><div id="result">'
            +(table if fault=="stale" else "")+'</div><script>'+script+'</script>')


@unittest.skipUnless(os.environ.get("REGIONAL_R5_BROWSER_TEST")=="1",
                     "dedicated Chromium workflow required")
class BrowserTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        _,_,self.plan=fixture(Path(self.tmp.name))
        self.j=r5.Journal(Path(self.tmp.name)/"j.db",self.plan)
        self.addCleanup(self.j.close)
        self.p=await async_playwright().start()
        self.addAsyncCleanup(self.p.stop)
        self.browser=await self.p.chromium.launch(headless=True)
        self.addAsyncCleanup(self.browser.close)
        self.clock_value=T
        self.requests=[]
        self.denied=[]
        self.observed_error=None

    def clock(self):return self.clock_value

    async def run_case(self,fault):
        async def transport(c):
            context=await self.browser.new_context(service_workers="block")
            async def route(req_route):
                req=req_route.request
                if req.url==FIXTURE_URL and req.method=="GET" and not self.requests:
                    self.requests.append("document")
                    await req_route.fulfill(status=200,content_type="text/html; charset=utf-8",body=form(c,fault))
                elif req.url==FIXTURE_ENDPOINT and req.method=="POST" and self.requests==["document"] and req.post_data=="synthetic":
                    self.requests.append("report")
                    await req_route.fulfill(status=429 if fault=="throttle" else 200,
                                            content_type="application/json",body="{}")
                else:
                    self.denied.append(req.url)
                    await req_route.abort()
            await context.route("**/*",route)
            try:
                page=await context.new_page()
                await page.goto(FIXTURE_URL)
                if fault=="wrong":
                    await page.locator("select").nth(5).evaluate("(s)=>s.innerHTML='<option value=wrong>wrong</option>'")
                self.clock_value=L
                try:
                    data=await capture_one_fixture(page,c,self.clock,timeout_ms=1000)
                except Exception as exc:
                    self.observed_error=f"{type(exc).__name__}: {exc}"
                    raise
                if self.denied:
                    raise r5.Hold("fixture route budget")
                return data
            finally:
                await context.close()
        return await reserve_and_rehearse(self.j,self.clock,transport)

    async def test_real_browser_one_click_commit(self):
        self.assertEqual((await self.run_case("ok"))["state"],"complete",self.observed_error)
        self.assertEqual(self.requests,["document","report"],self.observed_error)
        self.assertEqual(self.denied,[])

    async def test_stale_no_click(self):
        self.assertEqual((await self.run_case("stale"))["state"],"hold")
        self.assertEqual(self.requests,["document"])
        self.assertIn("stale pre-click rows",self.observed_error)
        self.assertEqual(self.denied,[])

    async def test_wrong_selector_no_click(self):
        self.assertEqual((await self.run_case("wrong"))["state"],"hold")
        self.assertEqual(self.requests,["document"])
        self.assertIn("selector readback mismatch",self.observed_error)

    async def test_throttle_no_retry(self):
        self.assertEqual((await self.run_case("throttle"))["state"],"hold")
        self.assertEqual(self.requests,["document","report"],self.observed_error)
        self.assertIn("non-2xx response",self.observed_error)
        self.assertEqual(self.denied,[])

    async def test_empty_no_retry(self):
        self.assertEqual((await self.run_case("empty"))["state"],"hold")
        self.assertEqual(self.requests,["document","report"],self.observed_error)
        self.assertIn("TimeoutError",self.observed_error)

    async def test_post_click_selector_drift(self):
        self.assertEqual((await self.run_case("drift"))["state"],"hold")
        self.assertEqual(self.requests,["document","report"],self.observed_error)
        self.assertIn("post-click selector mismatch",self.observed_error)

    async def test_duplicate_fixture_request_denied(self):
        self.assertEqual((await self.run_case("double"))["state"],"hold")
        self.assertEqual(self.requests,["document","report"],self.observed_error)
        self.assertEqual(self.denied,[FIXTURE_ENDPOINT])

"""Pure scope checks and dedicated isolated retained-plan Chromium fixture."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from collections import Counter

from scripts import regional_portal_probe_r5b as m
from scripts import algdata_source_budget as budget

REPORT=m.ORIGIN+m.REPORT_PATH


class PureTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ledger=budget.Ledger(Path(self.tmp.name)/"budget.db",budget.Policy(30,600,4800),create=True)
        self.addCleanup(self.ledger.close)
        self.c={}
        with patch.object(m,"candidate_bound",return_value=True),patch.object(m,"exact_limits",return_value=Counter({(m.URL,"GET","document"):1,(REPORT,"POST","xhr"):1})):
            self.g=m.PortalAdmission(self.ledger,budget.Window(0,100000),lambda:1000,self.c,[])
    def doc(self):return self.g.admit(m.URL,"GET","document",{},b"")
    def report(self,**changes):
        p={"url":REPORT,"method":"POST","kind":"xhr","headers":{"content-type":"application/x-www-form-urlencoded"},"body":b"x=y"}
        p.update(changes);return self.g.admit(**p)
    def test_doc_charge(self):
        self.assertFalse(self.doc()["source_execution_allowed"])
        self.assertEqual(sum(self.ledger.totals().values()),1)
    def test_report_before_arm(self):
        self.doc();self.assertIsNone(self.report());self.assertEqual(sum(self.ledger.totals().values()),1)
    def test_one_click(self):
        self.doc()
        with patch.object(m,"real_readback",return_value=True),patch.object(m,"one_button",return_value=True),patch.object(m,"has_rendered_report_rows",return_value=False):
            self.g.arm({})
        self.assertIsNotNone(self.report())
        self.assertIsNone(self.report())
        self.assertEqual(sum(self.ledger.totals().values()),2)
    def test_exact_url_not_shape_only(self):
        self.assertIsNone(self.g.admit(m.URL+"?x=y","GET","document",{},b""))
        self.assertEqual(sum(self.ledger.totals().values()),0)
    def test_cross_origin(self):
        self.assertIsNone(self.g.admit("https://example.invalid/","GET","document",{},b""))
    def test_redirect(self):
        self.assertIsNone(self.g.admit(m.URL,"GET","document",{},b"",redirected=True))
    def test_navigation_header(self):
        self.assertEqual(m.request_headers({"upgrade-insecure-requests":"1"},"GET",b"")["upgrade-insecure-requests"],"1")
        with self.assertRaises(ValueError):m.request_headers({"upgrade-insecure-requests":"other"},"GET",b"")
    def test_auth_header(self):
        with self.assertRaises(ValueError):m.request_headers({"authorization":"Bearer x"},"GET",b"")
    def test_opaque_body_unmodified(self):
        self.assertEqual(m.request_headers({"content-type":"text/plain","cookie":"x=y"},"POST",b"synthetic")["cookie"],"x=y")
    def test_unqualified_encoding(self):
        with self.assertRaises(ValueError):m.response_packet(200,[("content-type","text/html"),("content-encoding","gzip")],b"x")
    def test_multiple_cookies_hold(self):
        with self.assertRaises(ValueError):m.response_packet(200,[("content-type","text/html"),("set-cookie","a=b"),("set-cookie","c=d")],b"x")
    def test_non_success_hold(self):
        with self.assertRaises(ValueError):m.response_packet(302,[("content-type","text/html")],b"x")
    def test_response_cap(self):
        with self.assertRaises(ValueError):m.response_packet(200,[("content-type","text/html")],b"x"*(m.MAX_REPLY+1))
    def test_candidate_pin(self):
        self.assertFalse(m.candidate_bound({"area_portal_id":m.AREA,"area_uid":m.UID}))
    def test_forward_precharged_and_no_refund(self):
        calls=[]
        def fake(r):
            self.assertEqual(sum(self.ledger.totals().values()),1)
            calls.append(r["request_id"])
            return 302,[("location","/other")],b""
        self.assertIsNone(m.forward_admitted_fixture(self.g,fake,url=m.URL,method="GET",kind="document",headers={},body=b""))
        self.assertIsNone(m.forward_admitted_fixture(self.g,fake,url=m.URL,method="GET",kind="document",headers={},body=b""))
        self.assertEqual(calls,["portal-1"])
        self.assertEqual(sum(self.ledger.totals().values()),1)

    def test_no_authority(self):
        self.assertFalse(self.g.receipt()["activation_allowed"])


@unittest.skipUnless(os.environ.get("REGIONAL_R5_PORTAL_FIXTURE")=="1","isolated retained fixture only")
class RetainedBrowserTests(unittest.IsolatedAsyncioTestCase):
    async def case(self,fault):
        import html
        import json
        from playwright.async_api import async_playwright
        from scripts.regional_transport_boundary_r5b import require_loopback_namespace
        from scripts.review_regional_portal_probe import retained_plan
        from tests.test_regional_one_click_browser import form
        from scripts.regional_one_click_r5b import FIXTURE_ENDPOINT
        require_loopback_namespace()
        c,req=retained_plan(Path("."),Path(os.environ["REGIONAL_R5_PINNED_ZIP"]))
        report=[r for r in req if m.exact_report_url(r["url"])][0]
        doc=[r for r in req if r["resource_type"]=="document"][0]
        self.assertEqual(doc["url"],m.URL)
        fixture_candidate=dict(c,area_display_id=c["area_label_raw"].split(" - ")[0])
        html_data=form(fixture_candidate,fault).replace('value="c"',f'value="{html.escape(c["county_portal_value"],quote=True)}"').replace('value="a"',f'value="{html.escape(c["afo_portal_value"],quote=True)}"').replace(FIXTURE_ENDPOINT,report["url"])
        if fault=="wrong":html_data=html_data.replace(f'value="{m.AREA}"', 'value="wrong"')
        # XHR/fetch resource type must match retained metadata, not be widened.
        if report["resource_type"]=="xhr":
            html_data=html_data.replace("await fetch(endpoint,{method:'POST',body:'synthetic'})",
                "await new Promise((resolve,reject)=>{let x=new XMLHttpRequest();x.open('POST',endpoint);x.onload=()=>resolve({ok:x.status>=200&&x.status<300,json:async()=>JSON.parse(x.responseText)});x.onerror=reject;x.send('synthetic');})")
        with tempfile.TemporaryDirectory() as tmp:
            ledger=budget.Ledger(Path(tmp)/"budget.db",budget.Policy(30,600,4800),create=True)
            meter=m.PortalAdmission(ledger,budget.Window(0,100000),lambda:1000,c,req)
            hits=[]
            async with async_playwright() as p:
                browser=await p.chromium.launch(headless=True)
                context=await browser.new_context(service_workers="block")
                async def route(rt):
                    r=rt.request
                    admitted=meter.admit(r.url,r.method,r.resource_type,await r.all_headers(),
                                         r.post_data_buffer or b"",redirected=r.redirected_from is not None)
                    if admitted is None:
                        await rt.abort();return
                    hits.append(r.resource_type)
                    if r.resource_type=="document":
                        await rt.fulfill(status=200,content_type="text/html; charset=utf-8",body=html_data)
                    elif m.exact_report_url(r.url):
                        await rt.fulfill(status=429 if fault=="throttle" else 200,content_type="application/json",body="{}")
                    else:
                        meter.stop();await rt.abort()
                await context.route("**/*",route)
                async def arm(state):meter.arm(state)
                try:
                    page=await context.new_page()
                    try:await page.goto(m.URL)
                    except Exception:self.fail("fixture navigation HOLD: "+str(meter.failure_category))
                    try:
                        await m.capture_ui(page,c,arm,lambda:"2026-12-31T12:00:00+00:00",timeout_ms=1500)
                    except Exception as exc:
                        meter.stop()
                        if fault=="ok":self.fail("fixture capture HOLD: "+type(exc).__name__+" / "+str(meter.failure_category))
                    return meter.receipt(),hits
                finally:
                    await context.close();await browser.close();ledger.close()

    async def test_exact_readback(self):
        r,h=await self.case("ok")
        self.assertEqual(r["status"],"REVIEW_PASS")
        self.assertEqual(r["charged"],2)
    async def test_stale(self):
        r,h=await self.case("stale")
        self.assertEqual(r["status"],"HOLD");self.assertEqual(r["charged"],1)
    async def test_wrong(self):
        r,h=await self.case("wrong")
        self.assertEqual(r["status"],"HOLD");self.assertEqual(r["charged"],1)
    async def test_throttle(self):
        r,h=await self.case("throttle")
        self.assertEqual(r["status"],"HOLD");self.assertEqual(r["charged"],2)

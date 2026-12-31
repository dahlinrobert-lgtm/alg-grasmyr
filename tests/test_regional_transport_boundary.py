"""Synthetic localhost only. Network tests require actual isolated namespace."""
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest

from scripts import algdata_source_budget as budget
from scripts import regional_transport_boundary_r5b as b


class PureTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.ledger=budget.Ledger(Path(self.temp.name)/"budget.db",budget.Policy(30,600,4800),create=True)
        self.addCleanup(self.ledger.close)
        self.origin="http://127.0.0.1:43210"
        self.m=b.TransportBoundary(self.ledger,budget.Window(0,100000),lambda:1000,
                                   self.origin,{b.DOC:1,b.REP:1})

    def test_exact_single_attempt(self):
        self.assertEqual(self.m.admit(self.origin+"/","GET","document"),"loopback-1")
        self.m.arm_click()
        self.assertEqual(self.m.admit(self.origin+"/report","POST","fetch"),"loopback-2")
        self.assertEqual(self.m.receipt()["status"],"FIXTURE_PASS")
        self.assertFalse(self.m.receipt()["source_execution_allowed"])

    def test_cross_origin_denied(self):
        self.assertIsNone(self.m.admit("http://127.0.0.1:43211/","GET","document"))
        self.assertEqual(self.m.charged,0)
        self.assertEqual(self.m.receipt()["status"],"HOLD")

    def test_redirect_denied_without_charge(self):
        self.assertIsNone(self.m.admit(self.origin+"/","GET","document",True))
        self.assertEqual(self.m.charged,0)

    def test_preclick_report_denied(self):
        self.assertIsNone(self.m.admit(self.origin+"/report","POST","fetch"))
        self.assertEqual(self.m.charged,0)

    def test_duplicate_exhaustion(self):
        self.m.admit(self.origin+"/","GET","document")
        self.assertIsNone(self.m.admit(self.origin+"/","GET","document"))
        self.assertEqual(sum(self.ledger.totals().values()),1)

    def test_live_origin_rejected(self):
        for origin in ("https://example.invalid","http://localhost:43210",
                       "http://127.0.0.1:43210/path","http://127.0.0.1:80"):
            with self.assertRaises(ValueError):b.loopback_origin(origin)

    def test_throttle_persists(self):
        self.m.admit(self.origin+"/","GET","document")
        self.m.hold("throttle")
        self.assertEqual(self.ledger.admit(1001,budget.Window(0,100000),"other",
                                         "report4","auxiliary")["status"],"HOLD")


class Witness:
    """Independent HTTP counter: SQLite charge must already exist for each hit."""
    def __init__(self, path, fault):
        self.path=path
        self.fault=fault
        self.hits=[]
        self.unpaid=[]
        self.lock=threading.Lock()
        owner=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_GET(self):self.handle_request()
            def do_POST(self):self.handle_request()
            def handle_request(self):
                token=self.headers.get("x-fixture-charge")
                with owner.lock:
                    with sqlite3.connect(owner.path) as con:
                        exists=con.execute("SELECT kind FROM charges WHERE request_id=?",(token,)).fetchone()
                    paid=(exists is not None and token not in [x[1] for x in owner.hits]
                          and exists[0]==("report" if self.path=="/report" else "auxiliary"))
                    owner.hits.append((self.path,token))
                    if not paid:owner.unpaid.append(self.path)
                if not paid:
                    self.send_response(403);self.end_headers();return
                if self.path=="/":
                    status=302 if owner.fault=="redirect_document" else 200
                    script="""<button id="go">Visa statistik</button><div id="result"></div>
                    <script>document.getElementById('go').onclick=async()=>{
                    try{let r=await fetch('/report',{method:'POST',body:'synthetic'});
                    if(r.ok)document.getElementById('result').textContent=await r.text();}
                    catch(e){document.getElementById('result').textContent='blocked';}};</script>"""
                    body=script.encode()
                    content="text/html; charset=utf-8"
                elif self.path=="/report":
                    status={"redirect_report":307,"throttle":429,"auth":403}.get(owner.fault,200)
                    body=b"synthetic-result";content="text/plain"
                else:
                    status=200;body=b"unexpected";content="text/plain"
                self.send_response(status)
                if 300<=status<400:self.send_header("Location","/redirect-target")
                self.send_header("Content-Type",content)
                self.send_header("Content-Length",str(len(body)))
                self.end_headers();self.wfile.write(body)
        self.server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
        self.origin=f"http://127.0.0.1:{self.server.server_port}"
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown();self.server.server_close();self.thread.join()


@unittest.skipUnless(os.environ.get("REGIONAL_R5_TRANSPORT_TEST")=="1",
                     "dedicated isolated network namespace required")
class BrowserTests(unittest.IsolatedAsyncioTestCase):
    async def case(self,fault):
        from playwright.async_api import async_playwright
        b.require_loopback_namespace()
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"budget.db"
            ledger=budget.Ledger(path,budget.Policy(30,600,4800),create=True)
            server=Witness(path,fault)
            other=Witness(path,"other")
            meter=b.TransportBoundary(ledger,budget.Window(0,100000),lambda:1000,
                                      server.origin,{b.DOC:1,b.REP:1})
            try:
                async with async_playwright() as p:
                    browser=await p.chromium.launch(headless=True)
                    context=await browser.new_context(service_workers="block")
                    await meter.install(context)
                    try:
                        page=await context.new_page()
                        try:
                            await page.goto(server.origin+"/",timeout=3000)
                        except Exception:
                            if fault!="redirect_document":raise
                        if fault=="redirect_document":pass
                        elif fault=="websocket":
                            await page.evaluate("""() => new Promise(resolve=>{
                                let w=new WebSocket(location.origin.replace('http','ws')+'/ws');
                                w.onclose=()=>resolve();w.onerror=()=>resolve();})""")
                        elif fault=="service_worker":
                            await page.evaluate("""async()=>{try{
                                await Promise.race([navigator.serviceWorker.register('/sw.js'),
                                new Promise(r=>setTimeout(r,250))]);}catch(e){}}""")
                            self.assertEqual(meter.charged,1)
                            self.assertEqual(await page.evaluate("navigator.serviceWorker.controller===null"),True)
                            # No verified report if service worker test only.
                        elif fault=="beacon":
                            await page.evaluate("navigator.sendBeacon('/beacon','x')")
                            await page.wait_for_timeout(200)
                        elif fault=="cross_origin":
                            await page.evaluate("(u)=>fetch(u).catch(()=>null)",other.origin+"/other")
                        elif fault=="popup":
                            popup=await context.new_page()
                            try:await popup.goto(server.origin+"/unlisted",timeout=2000)
                            except Exception:pass
                        elif fault=="duplicate":
                            meter.arm_click()
                            await page.locator("#go").click()
                            await page.wait_for_function("document.querySelector('#result').textContent==='synthetic-result'")
                            await page.evaluate("fetch('/report',{method:'POST'}).catch(()=>null)")
                        else:
                            meter.arm_click()
                            await page.locator("#go").click()
                            await page.wait_for_function("document.querySelector('#result').textContent!==''",timeout=3000)
                            if fault=="ok":
                                self.assertEqual(await page.locator("#result").inner_text(),"synthetic-result")
                    finally:
                        await context.close()
                        await browser.close()
                self.assertEqual(server.unpaid,[])
                self.assertEqual(other.hits,[])
                self.assertEqual(len(server.hits),meter.charged)
                self.assertEqual(meter.charged,sum(ledger.totals().values()))
                return meter.receipt(),[x[0] for x in server.hits]
            finally:
                server.close();other.close();ledger.close()

    async def test_success(self):
        r,h=await self.case("ok")
        self.assertEqual(h,["/","/report"]);self.assertEqual(r["status"],"FIXTURE_PASS")

    async def test_redirect_document(self):
        r,h=await self.case("redirect_document")
        self.assertEqual(h,["/"]);self.assertEqual(r["denials"],{"redirect":1})

    async def test_redirect_report(self):
        r,h=await self.case("redirect_report")
        self.assertEqual(h,["/","/report"]);self.assertEqual(r["denials"],{"redirect":1})

    async def test_throttle(self):
        r,h=await self.case("throttle")
        self.assertEqual(h,["/","/report"]);self.assertEqual(r["denials"],{"throttle":1})

    async def test_auth(self):
        r,h=await self.case("auth")
        self.assertEqual(h,["/","/report"]);self.assertEqual(r["denials"],{"authorization":1})

    async def test_websocket(self):
        r,h=await self.case("websocket")
        self.assertEqual(h,["/"]);self.assertEqual(r["denials"],{"websocket_denied":1})

    async def test_service_worker(self):
        r,h=await self.case("service_worker")
        self.assertEqual(h,["/"]);self.assertEqual(r["status"],"HOLD")

    async def test_beacon(self):
        r,h=await self.case("beacon")
        self.assertEqual(h,["/"]);self.assertEqual(r["status"],"HOLD")

    async def test_cross_origin(self):
        r,h=await self.case("cross_origin")
        self.assertEqual(h,["/"]);self.assertEqual(r["status"],"HOLD")

    async def test_popup(self):
        r,h=await self.case("popup")
        self.assertEqual(h,["/"]);self.assertEqual(r["status"],"HOLD")

    async def test_duplicate(self):
        r,h=await self.case("duplicate")
        self.assertEqual(h,["/","/report"]);self.assertEqual(r["status"],"HOLD")

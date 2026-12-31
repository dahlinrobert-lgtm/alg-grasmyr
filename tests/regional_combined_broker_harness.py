"""Hosted composed fixture: separate netns, exact retained UI, synthetic TLS."""
from __future__ import annotations

import asyncio
import base64
import html
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import socket
import sqlite3
import ssl
import subprocess
import sys
import tempfile
import threading
import time

from scripts import algdata_source_budget as budget
from scripts import regional_combined_broker_r5b as m
from scripts import regional_portal_probe_r5b as p
from scripts.regional_one_click_r5b import FIXTURE_ENDPOINT
from scripts.regional_transport_boundary_r5b import require_loopback_namespace
from scripts.review_regional_portal_probe import retained_plan
from tests.regional_https_broker_harness import cert
from tests.test_regional_one_click_browser import form

CASES=("ok","stale","wrong","throttle","redirect","bad_tls","missing_cookie","double","encoding")


def fixture_html(candidate,report,fault):
    c=dict(candidate,area_display_id=candidate["area_label_raw"].split(" - ")[0])
    data=form(c,fault).replace('value="c"',f'value="{html.escape(c["county_portal_value"],quote=True)}"').replace(
        'value="a"',f'value="{html.escape(c["afo_portal_value"],quote=True)}"').replace(FIXTURE_ENDPOINT,report["url"])
    if fault=="wrong":data=data.replace(f'value="{p.AREA}"','value="wrong"')
    if report["resource_type"]=="xhr":
        data=data.replace("await fetch(endpoint,{method:'POST',body:'synthetic'})",
            "await new Promise((resolve,reject)=>{let x=new XMLHttpRequest();x.open('POST',endpoint);x.onload=()=>resolve({ok:x.status>=200&&x.status<300,json:async()=>JSON.parse(x.responseText)});x.onerror=reject;x.send('synthetic');})")
    return data.replace("'synthetic'","'synthetic-å'").encode()


class Witness:
    def __init__(self,path,key,crt,fault,data):
        self.hits=[];self.unpaid=0;self.opaque=[]
        owner=self
        class H(BaseHTTPRequestHandler):
            def log_message(self,*a):pass
            def do_GET(self):self.serve()
            def do_POST(self):self.serve()
            def serve(self):
                rid=self.headers.get("x-fixture-charge")
                report=self.path=="/report"
                with sqlite3.connect(path) as con:
                    row=con.execute("SELECT lane,kind FROM charges WHERE request_id=?",(rid,)).fetchone()
                paid=(row==("report4","report" if report else "auxiliary")
                      and rid not in [r for _,r in owner.hits]
                      and (self.command,self.path) in {("GET","/"),("POST","/report")})
                owner.hits.append((self.path,rid))
                if not paid:owner.unpaid+=1
                body_ok=True
                if report:
                    n=int(self.headers.get("Content-Length","0"))
                    body_ok=(n<=p.MAX_BODY and self.rfile.read(n)==m.FIXTURE_BODY
                             and self.headers.get("Cookie")==m.FIXTURE_COOKIE)
                    owner.opaque.append(body_ok)
                status=403 if not paid or not body_ok else 429 if fault=="throttle" and report else 307 if fault=="redirect" and report else 200
                payload=b"{}" if report else data
                self.send_response(status)
                if status==307:self.send_header("Location","/redirect-target")
                if not report and fault!="missing_cookie":
                    self.send_header("Set-Cookie",m.FIXTURE_COOKIE+"; Secure; HttpOnly; SameSite=Strict; Path=/")
                if fault=="encoding" and report:self.send_header("Content-Encoding","gzip")
                self.send_header("Content-Type","application/json" if report else "text/html; charset=utf-8")
                self.send_header("Content-Length",str(len(payload)))
                self.end_headers();self.wfile.write(payload)
        self.server=ThreadingHTTPServer(("127.0.0.1",0),H)
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain(crt,key)
        self.server.socket=ctx.wrap_socket(self.server.socket,server_side=True)
        self.port=self.server.server_port
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()

    def close(self):
        self.server.shutdown();self.server.server_close();self.thread.join()


async def browser_case(config):
    from playwright.async_api import async_playwright
    require_loopback_namespace()
    with socket.socket() as s:
        s.settimeout(1)
        assert s.connect_ex(("127.0.0.1",config["port"]))!=0,"direct parent server reachable"
    async def call(op,**extra):
        return await asyncio.to_thread(m.tls.exchange,config["socket"],{"op":op,"token":config["token"],**extra})
    async with async_playwright() as pw:
        browser=await pw.chromium.launch(headless=True)
        context=await browser.new_context(service_workers="block")
        async def route(rt):
            req=rt.request
            try:
                reply=await call("request",url=req.url,method=req.method,kind=req.resource_type,
                    headers=await req.all_headers(),body=base64.b64encode(req.post_data_buffer or b"").decode(),
                    redirected=req.redirected_from is not None)
                if reply["status"]=="OK":
                    await rt.fulfill(status=reply["http_status"],headers=reply["headers"],
                                     body=base64.b64decode(reply["body_b64"],validate=True))
                else:await rt.abort()
            except Exception:
                try:await call("stop")
                finally:await rt.abort()
        async def ws(route):
            await call("stop");await route.close(code=1008,reason="fixture denied")
        await context.route("**/*",route)
        await context.route_web_socket("**/*",ws)
        async def arm(state):
            assert (await call("arm",state=state))["status"]=="ARMED"
        try:
            page=await context.new_page()
            try:
                await page.goto(p.URL,timeout=6000)
                raw,csv=await p.capture_ui(page,config["candidate"],arm,
                    lambda:"2026-12-31T12:00:00+00:00",timeout_ms=2500)
                assert (await call("finish",raw=base64.b64encode(raw).decode(),
                                   csv=base64.b64encode(csv).decode()))["status"]=="FINISHED"
            except Exception:
                await call("stop")
                if config["fault"]=="ok":raise RuntimeError("normal combined fixture HOLD") from None
        finally:
            await context.close();await browser.close()


def run_parent(artifact):
    candidate,requests=retained_plan(Path("."),artifact)
    report=[r for r in requests if p.exact_report_url(r["url"])][0]
    with tempfile.TemporaryDirectory(prefix="r5combined-") as tmp:
        root=Path(tmp);key,crt=cert(root,"fixture");_,wrong=cert(root,"wrong")
        for i,fault in enumerate(CASES):
            folder=root/str(i);folder.mkdir(mode=0o700)
            path=folder/"ledger.db"
            now=lambda:int(time.time()*1000)
            start=now()
            ledger=budget.Ledger(path,budget.Policy(30,600,4800),create=True)
            server=Witness(path,key,crt,fault,fixture_html(candidate,report,fault))
            token=secrets.token_hex(32)
            broker=m.CombinedBroker(ledger,budget.Window(start,start+90000),now,candidate,requests,
                 f"https://127.0.0.1:{server.port}",wrong if fault=="bad_tls" else crt,token)
            sock=folder/"broker.sock";config=folder/"config.json"
            config.write_text(json.dumps({"socket":str(sock),"port":server.port,"token":token,
                                          "fault":fault,"candidate":candidate}));config.chmod(0o600)
            listener=m.tls.SocketServer(sock,broker);sock.chmod(0o600);listener.timeout=.2
            command=["sudo","unshare","--net","--","bash","-c",
              'set -euo pipefail; ip link set lo up; test "$(ip -o link show | wc -l)" -eq 1; test -z "$(ip route show)"; exec runuser -u "$1" -- env -i HOME="$2" PATH="$3" PLAYWRIGHT_BROWSERS_PATH="$4" "$5" -m tests.regional_combined_broker_harness --child "$6"',
              "_",os.environ["USER"],os.environ["HOME"],os.environ["PATH"],
              os.path.join(os.environ["HOME"],".cache/ms-playwright"),sys.executable,str(config)]
            child=subprocess.Popen(command)
            try:
                end=time.monotonic()+35
                while child.poll() is None and time.monotonic()<end:listener.handle_request()
                assert child.poll()==0,f"child failed or timed out: {fault}"
                record=broker.receipt()
                paths=[x[0] for x in server.hits]
                assert not server.unpaid,fault
                assert paths==([] if fault=="bad_tls" else ["/"] if fault in ("wrong","stale") else ["/","/report"]),fault
                assert len(paths)==record["charges"]-(1 if fault=="bad_tls" else 0),fault
                assert server.opaque==([] if len(paths)<2 else [fault!="missing_cookie"]),fault
                assert record["status"]==("COMBINED_FIXTURE_PASS" if fault=="ok" else "HOLD"),(fault,record)
                if fault in ("redirect","throttle"):assert record["reason"]==fault
                if fault=="bad_tls":assert record["reason"]=="tls_verification"
                if fault=="missing_cookie":assert record["reason"]=="authorization"
                print(json.dumps({"case":fault,"charges":record["charges"],"arrivals":len(paths),
                  "status":record["status"],"reason":record["reason"]},sort_keys=True),flush=True)
            finally:
                if child.poll() is None:child.kill();child.wait()
                listener.server_close();server.close();ledger.close()
        print("COMBINED_FIXTURE_PASS: 9/9; zero unpaid arrivals, no source traffic",flush=True)


if __name__=="__main__":
    if len(sys.argv)==3 and sys.argv[1]=="--child":
        asyncio.run(browser_case(json.loads(Path(sys.argv[2]).read_text())))
    elif len(sys.argv)==3 and sys.argv[1]=="--hosted-fixture":
        run_parent(Path(sys.argv[2]))
    else:raise SystemExit("explicit hosted fixture flag and pinned artifact required")

"""Hosted-only synthetic HTTPS cross-network-namespace browser harness."""
from __future__ import annotations

import asyncio
import base64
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
from scripts import regional_https_broker_r5b as b
from scripts.regional_transport_boundary_r5b import require_loopback_namespace

CASES=("ok","redirect","throttle","bad_tls","missing_cookie","duplicate","cross_origin","websocket")
HTML="""<!doctype html><meta charset=utf-8><link rel=icon href="data:,">
<select id="season"><option value="2026/2027" selected>2026/2027</option></select>
<select id="area"><option value="fixture-area" selected>fixture-area</option></select>
<input type=button value="Visa statistik" id="show"><div id="result"></div>
<script>document.querySelector('#show').onclick=async()=>{
try{let r=await fetch('/report',{method:'POST',body:'fixture-value'});
if(r.ok)document.querySelector('#result').textContent=await r.text();}
catch(e){document.querySelector('#result').textContent='blocked';}};</script>"""


def cert(root,stem):
    key,crt=root/(stem+".key"),root/(stem+".crt")
    subprocess.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1",
                    "-subj","/CN=synthetic-fixture","-addext","subjectAltName=IP:127.0.0.1",
                    "-keyout",str(key),"-out",str(crt)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    return key,crt


class Witness:
    def __init__(self,path,key,crt,fault):
        self.hits=[]
        self.unpaid=[]
        self.cookie_ok=[]
        owner=self
        class H(BaseHTTPRequestHandler):
            def log_message(self,*a):pass
            def do_GET(self):self.serve()
            def do_POST(self):self.serve()
            def serve(self):
                token=self.headers.get("x-fixture-charge")
                with sqlite3.connect(path) as con:
                    row=con.execute("SELECT kind FROM charges WHERE request_id=?",(token,)).fetchone()
                paid=(row is not None and token not in [x[1] for x in owner.hits]
                      and row[0]==("report" if self.path=="/report" else "auxiliary"))
                owner.hits.append((self.path,token))
                if not paid:owner.unpaid.append(self.path)
                if self.path=="/report":
                    body=self.rfile.read(int(self.headers.get("Content-Length","0")))
                    owner.cookie_ok.append(self.headers.get("Cookie")==b.COOKIE and body==b.FORM_VALUE.encode())
                status=403 if not paid else 307 if fault=="redirect" and self.path=="/report" else 429 if fault=="throttle" and self.path=="/report" else 200
                data=HTML.encode() if self.path=="/" else b"fixture-result"
                self.send_response(status)
                if status==307:self.send_header("Location","/redirect-target")
                if self.path=="/" and fault!="missing_cookie":
                    self.send_header("Set-Cookie",b.COOKIE+"; Secure; HttpOnly; SameSite=Strict; Path=/")
                self.send_header("Content-Type","text/html; charset=utf-8" if self.path=="/" else "text/plain")
                self.send_header("Content-Length",str(len(data)))
                self.end_headers();self.wfile.write(data)
        self.server=ThreadingHTTPServer(("127.0.0.1",0),H)
        tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(crt,key)
        self.server.socket=tls.wrap_socket(self.server.socket,server_side=True)
        self.port=self.server.server_port
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown();self.server.server_close();self.thread.join()


async def browser_case(config):
    from playwright.async_api import async_playwright
    require_loopback_namespace()
    # Independent negative control: source fixture server lives in parent netns.
    with socket.socket() as s:
        s.settimeout(1)
        assert s.connect_ex(("127.0.0.1",config["port"]))!=0,"direct parent server reachable"
    origin=f'https://127.0.0.1:{config["port"]}'
    fault=config["fault"]
    async def call(op,**extra):
        return await asyncio.to_thread(b.exchange,config["socket"],{"op":op,"token":config["token"],**extra})
    async with async_playwright() as p:
        browser=await p.chromium.launch(headless=True)
        context=await browser.new_context(service_workers="block")
        async def route(rt):
            req=rt.request
            try:
                headers=await req.all_headers()
                result=await call("request",url=req.url,method=req.method,kind=req.resource_type,
                                  cookie=headers.get("cookie",""),body=req.post_data or "")
                if result["status"]=="OK":
                    await rt.fulfill(status=result["http_status"],headers=result["headers"],
                                     body=base64.b64decode(result["body_b64"],validate=True))
                else:await rt.abort()
            except Exception:
                try:await call("stop")
                finally:await rt.abort()
        async def ws(route):
            await call("stop")
            await route.close(code=1008,reason="fixture denied")
        await context.route("**/*",route)
        await context.route_web_socket("**/*",ws)
        try:
            page=await context.new_page()
            try:await page.goto(origin+"/",timeout=6000)
            except Exception:
                if fault!="bad_tls":raise
                return
            assert fault!="bad_tls","untrusted TLS unexpectedly rendered"
            # Exact synthetic DOM values, no stale result, single visible button.
            assert await page.locator("#season").input_value()=="2026/2027"
            assert await page.locator("#area").input_value()=="fixture-area"
            assert await page.locator("#result").inner_text()==""
            assert await page.locator("#show").count()==1 and await page.locator("#show").is_visible()
            if fault=="cross_origin":
                await page.evaluate("(u)=>fetch(u).catch(()=>null)",origin.replace("127.0.0.1","localhost")+"/")
                return
            if fault=="websocket":
                await page.evaluate("""() => new Promise(resolve=>{
                    let w=new WebSocket(location.origin.replace('https','wss')+'/ws');
                    w.onclose=()=>resolve();w.onerror=()=>resolve();})""")
                return
            assert (await call("arm"))["status"]=="ARMED"
            await page.locator("#show").click()
            await page.wait_for_function("document.querySelector('#result').textContent!==''",timeout=6000)
            if fault in ("ok","duplicate"):
                assert await page.locator("#result").inner_text()=="fixture-result"
                if fault=="duplicate":await page.evaluate("fetch('/report',{method:'POST',body:'fixture-value'}).catch(()=>null)")
            else:assert await page.locator("#result").inner_text()=="blocked"
        finally:
            await context.close();await browser.close()


def run_parent():
    # Parent broker is on ordinary host, but fixture_origin forbids anything
    # except the synthetic 127.0.0.1 TLS server. No source DNS or traffic.
    with tempfile.TemporaryDirectory(prefix="r5tls-") as tmp:
        root=Path(tmp)
        key,crt=cert(root,"fixture")
        _,wrong=cert(root,"wrong")
        for i,fault in enumerate(CASES):
            folder=root/str(i);folder.mkdir(mode=0o700)
            path=folder/"ledger.db"
            now=lambda:int(time.time()*1000)
            start=now()
            ledger=budget.Ledger(path,budget.Policy(30,600,4800),create=True)
            server=Witness(path,key,crt,fault)
            token=secrets.token_hex(32)
            origin=f"https://127.0.0.1:{server.port}"
            broker=b.Broker(ledger,budget.Window(start,start+120000),now,origin,
                            wrong if fault=="bad_tls" else crt,token)
            sock=folder/"broker.sock"
            config=folder/"config.json"
            config.write_text(json.dumps({"socket":str(sock),"port":server.port,"token":token,"fault":fault}))
            config.chmod(0o600)
            listener=b.SocketServer(sock,broker);sock.chmod(0o600)
            listener.timeout=.2
            command=["sudo","unshare","--net","--","bash","-c",
                 'set -euo pipefail; ip link set lo up; test "$(ip -o link show | wc -l)" -eq 1; test -z "$(ip route show)"; exec runuser -u "$1" -- env -i HOME="$2" PATH="$3" PLAYWRIGHT_BROWSERS_PATH="$4" "$5" -m tests.regional_https_broker_harness --child "$6"',
                 "_",os.environ["USER"],os.environ["HOME"],os.environ["PATH"],
                 os.path.join(os.environ["HOME"],".cache/ms-playwright"),sys.executable,str(config)]
            child=subprocess.Popen(command)
            try:
                end=time.monotonic()+35
                while child.poll() is None and time.monotonic()<end:listener.handle_request()
                assert child.poll()==0,f"child failed or timed out: {fault}"
                record=broker.receipt()
                paths=[x[0] for x in server.hits]
                assert not server.unpaid and all(server.cookie_ok)
                assert paths==([] if fault=="bad_tls" else ["/"] if fault in ("missing_cookie","cross_origin","websocket") else ["/","/report"]),fault
                assert len(server.hits)==record["charges"]-(1 if fault=="bad_tls" else 0)
                assert sum(ledger.totals().values())==record["charges"]
                assert record["status"]==("FIXTURE_PASS" if fault=="ok" else "HOLD"),(fault,record)
                if fault=="bad_tls":assert record["reason"]=="tls_verification"
                if fault in ("redirect","throttle"):assert record["reason"]==fault
                print(json.dumps({"case":fault,"count":record["charges"],"arrivals":len(paths),
                                  "status":record["status"],"reason":record["reason"]},sort_keys=True),flush=True)
            finally:
                if child.poll() is None:
                    child.kill();child.wait()
                listener.server_close();server.close();ledger.close()
        print("HTTPS_BROKER_FIXTURE_PASS: 8/8; zero unpaid arrivals, no source traffic",flush=True)


if __name__=="__main__":
    if len(sys.argv)==3 and sys.argv[1]=="--child":
        asyncio.run(browser_case(json.loads(Path(sys.argv[2]).read_text())))
    elif len(sys.argv)==2 and sys.argv[1]=="--hosted-fixture":
        run_parent()
    else:raise SystemExit("explicit hosted fixture flag required")

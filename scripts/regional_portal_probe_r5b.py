"""One nominated report-4 browser probe: offline contract and inert adapter.

No source dispatch entrypoint. A separately reviewed runner must bind this
adapter to the qualified isolated namespace/broker, immutable owner ticket
and custody gate. Importing or testing this module does not contact source.
"""
from __future__ import annotations

import asyncio
from collections import Counter
import json
from pathlib import Path
import tempfile
from urllib.parse import urlsplit

from scripts import regional_checkpoint_r5 as r5
from scripts.download_statistics import URL,capture_visible_state,has_rendered_report_rows,save_statistics_table
from scripts.regional_live_readback_r5b3 import SOURCE,REPORT_PATH,real_readback,one_button,exact_report_url
from scripts.regional_metered_ui_r5b3 import CEILING,CANDIDATE_SHA,PROPOSAL_SHA,retained_envelope,shape,signature
from scripts.regional_report4_contract import assess

AREA="716238"
UID="ALG-AREA-000023"
SHAPE_DIGEST="6f80f7baa5aff2882fd276575a8fb6c973fdf0f6d39d59d4c613925b91dc24b9"
ORIGIN=SOURCE.scheme+"://"+SOURCE.netloc
MAX_BODY=65536
MAX_REPLY=2_000_000
REQUEST_HEADERS={"accept","accept-language","cache-control","pragma","content-type","cookie",
                 "origin","referer","user-agent","x-requested-with","sec-fetch-dest",
                 "sec-fetch-mode","sec-fetch-site","sec-fetch-user","sec-ch-ua",
                 "sec-ch-ua-mobile","sec-ch-ua-platform","priority","dnt","sec-gpc",
                 "upgrade-insecure-requests"}
IGNORED_HEADERS={"host","content-length","connection","accept-encoding"}
RESPONSE_HEADERS={"content-type","set-cookie","cache-control","expires","pragma","content-language",
                  "last-modified","etag","vary","content-security-policy","x-content-type-options",
                  "x-frame-options","referrer-policy","permissions-policy","strict-transport-security"}


def candidate_bound(candidate):
    return (candidate.get("area_portal_id")==AREA and candidate.get("area_uid")==UID
            and r5.digest(r5.canonical(candidate))==CANDIDATE_SHA)


def exact_limits(requests):
    limits=retained_envelope(requests)
    hashes={signature(s):n for s,n in limits.items()}
    r5.require(len(limits)==24 and sum(limits.values())==CEILING
               and r5.digest(r5.canonical(hashes))==SHAPE_DIGEST,"retained envelope mismatch")
    # Retain exact observed URL values in memory only. Unexpected cache-buster
    # or other value drift may HOLD; never broaden automatically.
    return Counter((x["url"],x["method"],x["resource_type"]) for x in requests)


def request_headers(headers, method, body):
    """No synthetic witness headers; no auth or unknown forwarding semantics."""
    r5.require(isinstance(headers,dict) and isinstance(body,bytes)
               and len(body)<=MAX_BODY,"request framing")
    out={}
    for key,value in headers.items():
        low=key.lower()
        r5.require(low not in out and isinstance(value,str) and len(value)<=8192
                   and not any(c in value for c in ("\r","\n","\0")),"header framing")
        if low in IGNORED_HEADERS:continue
        r5.require(low in REQUEST_HEADERS,"unsupported request header")
        if low=="upgrade-insecure-requests":r5.require(value=="1","unsupported upgrade header")
        if low=="origin":r5.require(value==ORIGIN,"wrong origin header")
        if low=="referer":
            p=urlsplit(value)
            r5.require(p.scheme+"://"+p.netloc==ORIGIN and not p.fragment,"wrong referer")
        out[low]=value
    if method=="POST":
        r5.require(bool(body) and out.get("content-type","").split(";")[0].strip().lower() in
                   {"application/x-www-form-urlencoded","application/json","text/plain"},"unsupported POST media type")
    else:r5.require(method=="GET" and not body,"unexpected body")
    # The input body is produced by the real UI; never generated/reconstructed.
    out["accept-encoding"]="identity"
    return out


def response_packet(status,headers,body):
    """Conservative response contract; explicit HOLD for unqualified behavior."""
    r5.require(type(status) is int and 200<=status<300,"non-success response")
    r5.require(isinstance(body,bytes) and len(body)<=MAX_REPLY,"response byte limit")
    out={}
    for key,value in headers:
        key=key.lower()
        r5.require(isinstance(value,str) and len(value)<=8192 and not any(c in value for c in ("\r","\n","\0")),"response header framing")
        if key in {"content-encoding","location","refresh","clear-site-data"}:
            r5.require(key=="content-encoding" and value.lower()=="identity","unsupported response transport")
        if key in RESPONSE_HEADERS:
            r5.require(key not in out,"multiple response headers unsupported")
            out[key]=value
    r5.require("content-type" in out,"missing response content type")
    return {"http_status":status,"headers":out,"body":body}


class PortalAdmission:
    """Inert scope guard. No network or execution permission is conferred.

    The caller must implement an independent broker, use the admitted request
    at most once and keep isolated browser egress. No live dispatch here.
    """
    def __init__(self,ledger,window,clock,candidate,requests):
        r5.require(candidate_bound(candidate) and not ledger.totals(),"exact fresh nominee")
        self.limits=exact_limits(requests)
        self.counts=Counter()
        self.ledger,self.window,self.clock=ledger,window,clock
        self.candidate=candidate
        self.armed=False
        self.stopped=False
        self.failure_category=None
        self.report_count=0
        self.document_count=0

    def stop(self,reason="uncertain"):
        self.stopped=True
        self.ledger.hold(self.clock(),reason)

    def arm(self,state):
        r5.require(not self.stopped and not self.armed and self.document_count==1
                   and real_readback(state,self.candidate) and one_button(state)
                   and not has_rendered_report_rows(state),"preclick scope mismatch")
        self.armed=True

    def admit(self,url,method,kind,headers,body,*,redirected=False):
        if self.stopped:return None
        try:
            r5.require(not redirected,"redirect denied")
            s=shape(url,method,kind,ORIGIN)
            key=(url,method,kind)
            r5.require(self.counts[key]<self.limits[key] and sum(self.counts.values())<CEILING,
                       "exact retained URL or count mismatch")
            report=s[0]==REPORT_PATH
            r5.require(not report or (self.armed and not self.report_count and method=="POST"),"report gate")
            r5.require(kind!="document" or not self.document_count,"document gate")
            safe=request_headers(headers,method,body)
            rid="portal-"+str(sum(self.counts.values())+1)
            rec=self.ledger.admit(self.clock(),self.window,rid,"report4","report" if report else "auxiliary")
            r5.require(rec["status"]=="CHARGED","rolling capacity hold")
            self.counts[key]+=1
            self.report_count+=int(report)
            self.document_count+=int(kind=="document")
            return {"request_id":rid,"url":url,"method":method,"headers":safe,"body":body,
                    "source_execution_allowed":False}
        except r5.Hold as exc:
            self.failure_category=str(exc)
            self.stop()
            return None
        except Exception:
            self.failure_category="unexpected admission failure"
            self.stop()
            return None

    def receipt(self):
        return {"charged":sum(self.counts.values()),"report_charges":self.report_count,
                "status":"HOLD" if self.stopped or self.report_count!=1 else "REVIEW_PASS",
                "source_execution_allowed":False,"activation_allowed":False,"publication_allowed":False}


async def select_exact(select,value,label=None):
    """Wait only for the already requested exact option; never substitute."""
    await select.locator("option").first.wait_for(state="attached",timeout=5000)
    options=await select.locator("option").evaluate_all(
        "(els)=>els.map(o=>({value:o.value,label:o.text.trim(),disabled:o.disabled||!!o.closest('optgroup[disabled]')}))")
    matches=[o for o in options if o["value"]==value and (label is None or o["label"]==label)]
    r5.require(len(matches)==1 and not matches[0]["disabled"],"exact enabled option unavailable")
    await select.select_option(value=value,timeout=5000)


async def prepare_ui(page,candidate):
    """Existing normal-UI sequence on an already navigated, isolated page."""
    r5.require(candidate_bound(candidate) and page.url==URL,"wrong nominated page")
    selects=page.locator("select")
    r5.require(await selects.count()==6,"six selectors required")
    options=await selects.nth(0).locator("option").evaluate_all(
        "(els)=>els.map(o=>({value:o.value,label:o.text.trim(),disabled:o.disabled||!!o.closest('optgroup[disabled]')}))")
    reports=[]
    for o in options:
        try:
            c=json.loads(o["value"])
            if str(c["Id"])=="4" and c["Name"]=="ÄJO":reports.append(o)
        except (ValueError,TypeError,KeyError):pass
    r5.require(len(reports)==1 and not reports[0]["disabled"],"report option ambiguous")
    await select_exact(selects.nth(0),reports[0]["value"],reports[0]["label"])
    await select_exact(selects.nth(1),candidate["county_portal_value"],candidate["county"])
    await page.wait_for_timeout(500)
    await select_exact(selects.nth(2),candidate["afo_portal_value"],candidate["afo_name"])
    await page.wait_for_timeout(900)
    radio=page.locator('input[name="optTypeAFO"][value="G"]')
    r5.require(await radio.count()==1 and await radio.is_enabled(),"current boundary missing")
    await radio.check(timeout=5000)
    await page.wait_for_timeout(350)
    await select_exact(selects.nth(3),r5.SEASON,r5.SEASON)
    await select_exact(selects.nth(4),r5.SEASON,r5.SEASON)
    await page.wait_for_timeout(350)
    await select_exact(selects.nth(5),AREA,candidate["area_label_raw"])
    await page.wait_for_timeout(500)
    before=await capture_visible_state(page)
    r5.require(real_readback(before,candidate) and one_button(before)
               and not has_rendered_report_rows(before),"preclick scope mismatch")
    return before


async def capture_ui(page,candidate,arm,clock,*,timeout_ms=5000):
    """Staged one-click DOM/report extractor, caller supplies inert arm hook."""
    r5.require(type(timeout_ms) is int and 0<timeout_ms<=15000,"bounded timeout")
    before=await prepare_ui(page,candidate)
    button=page.locator('input[type="button"][value="Visa statistik"]')
    r5.require(await button.count()==1 and await button.is_visible() and await button.is_enabled(),"button unavailable")
    requests,finished=[],[]
    event=asyncio.Event()
    def req(x):
        if exact_report_url(x.url):requests.append(x)
    def fin(x):
        if exact_report_url(x.url):finished.append(x);event.set()
    page.on("request",req);page.on("requestfinished",fin)
    try:
        await arm(before)
        async with page.expect_response(lambda x:exact_report_url(x.url),timeout=timeout_ms) as info:
            await button.click(timeout=timeout_ms)
        res=await info.value
        r5.require(200<=res.status<300 and res.request.method=="POST"
                   and res.request.redirected_from is None,"report transport")
        await asyncio.wait_for(event.wait(),timeout_ms/1000)
        await page.wait_for_function("""()=>Array.from(document.querySelectorAll('table')).some(t=>{
          const rows=Array.from(t.querySelectorAll('tr'));return rows.length>2
          && rows[0].innerText.includes('Registreringsnummer')&&rows.slice(2).some(r=>r.querySelectorAll('td').length>=5);})""",timeout=timeout_ms)
        after=await capture_visible_state(page)
        r5.require(real_readback(after,candidate) and has_rendered_report_rows(after)
                   and requests==[res.request] and finished==[res.request],"report ambiguity")
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/"report.csv"
            r5.require(save_statistics_table(after,out)==1,"one rendered row required")
            csv=out.read_bytes()
        observed=clock()
        raw=r5.canonical({"source_url":URL,"county":candidate["county"],"afo":candidate["afo_name"],
          "selected_area":{"area_id":AREA,"display_label":candidate["area_label_raw"]},
          "report_config":{"Id":"4","Name":"ÄJO"},"boundary_mode":"current",
          "hunting_year_from":r5.SEASON,"hunting_year_to_requested":r5.SEASON,"hunting_year_to_selected":r5.SEASON,
          "inspected_at_utc":observed,"navigation_error":None,"errors":[],"data_csv":"report.csv",
          "data_csv_rows":1,"data_csv_size_bytes":len(csv),"data_status":"data_rows",
          "report_attempts":[{"attempt":1,"response_status":res.status,"rendered_rows":True}],
          "before_stats":before,"after_stats":after})
        result=assess(candidate,observed[:10],raw,csv,exit_code=0,reserved_clicks=1)
        r5.require(result["status"]=="DATA_ROWS","CSV parity hold: "+result["reason"])
        return raw,csv
    finally:
        page.remove_listener("request",req);page.remove_listener("requestfinished",fin)


def forward_admitted_fixture(gate,transport,*,url,method,kind,headers,body,redirected=False):
    """Compose the source-specific admission with an injected fixture transport.

    No real transport is provided. In particular a returned receipt is not an
    approval token. Non-success and uncertain response stop the whole probe.
    """
    admitted=gate.admit(url,method,kind,headers,body,redirected=redirected)
    if admitted is None:return None
    try:
        status,response_headers,data=transport(admitted)
        if status in (401,403,429):
            gate.stop("throttle" if status==429 else "authorization")
            return None
        return response_packet(status,response_headers,data)
    except Exception:
        gate.stop()
        return None

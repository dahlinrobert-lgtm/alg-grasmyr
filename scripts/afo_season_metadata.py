"""Owner-gated report-3 selector-only probe; no report submission or Azure.

Browser requests are intercepted and served by bounded HTTPS GETs. This is
an application guard, not a network sandbox. Unknown resources fail closed.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from datetime import timedelta
from pathlib import Path
from urllib.request import Request, ProxyHandler, build_opener

from .afo_national_roster_preflight import (
    CAT, META, SEASON, NoRedirect, digest, now_utc, qualify_catalogue, utc,
)

ROOT = "https://algdata-apps.lansstyrelsen.se/algdata-apps-stat/"
CONFIRM = "N4C-REPORT3-SEASON-METADATA-ONCE"
ROSTER = Path("docs/evidence/n4c-roster-52847969579.json")
WITNESS_RESPONSE_SHA256 = "aede0e22cc11ada7f96cb16a5fabc9b956cc5784eb302565814c3034b8ee6804"
WITNESS_OBSERVED_UTC = "2026-12-30T21:56:07.053115+00:00"
MAX_GETS = 24
MAX_BYTES = 4 * 1024 * 1024
MAX_ONE = 1024 * 1024
MAX_SECONDS = 60
# No URLs derived from API response fields, no query strings, redirects or API calls.
ASSET = re.compile(r"(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_.-]+\.(?:js|css)$", re.I)


def qualify_witness(raw, meta, receipt, at):
    _, expected = qualify_catalogue(raw, meta, at)
    required = {**expected, "fresh_source": True, "mode": "probe",
                "boundary_count": 129, "equal": True,
                "boundary_roster_sha256": expected["roster_sha256"],
                "source_requests": 1, "status": "PASS_ROSTER_ONLY",
                "season_selector_verified": False, "national_collection_authorized": False}
    if set(receipt) != set(required) | {"boundary_response_sha256", "observed_utc", "response_bytes"}:
        raise ValueError("Unexpected roster witness fields")
    if any(type(receipt[k]) is not type(v) or receipt[k] != v for k,v in required.items()):
        raise ValueError("Roster witness mismatch")
    if receipt["boundary_response_sha256"] != WITNESS_RESPONSE_SHA256:
        raise ValueError("Malformed response digest")
    if type(receipt["response_bytes"]) is not int or receipt["response_bytes"] != 4725:
        raise ValueError("Unexpected body size")
    if receipt["observed_utc"] != WITNESS_OBSERVED_UTC:
        raise ValueError("Unexpected observed timestamp")
    when = utc(receipt["observed_utc"])
    if not utc(expected["catalogued_at_utc"]) <= when <= at <= when + timedelta(hours=24):
        raise ValueError("Stale/future roster witness")
    return expected["roster_sha256"]


def owner(env):
    exact = {"GITHUB_REPOSITORY":"dahlinrobert-lgtm/alg-grasmyr",
             "GITHUB_REF":"refs/heads/main", "GITHUB_EVENT_NAME":"workflow_dispatch",
             "GITHUB_ACTOR":"dahlinrobert-lgtm", "GITHUB_TRIGGERING_ACTOR":"dahlinrobert-lgtm",
             "GITHUB_RUN_ATTEMPT":"1", "N4C_SEASON_CONFIRMATION":CONFIRM}
    if any(env.get(k) != v for k,v in exact.items()):
        raise ValueError("Owner first manual main attempt required")
    sha = env.get("GITHUB_SHA","")
    if not re.fullmatch(r"[a-f0-9]{40}",sha) or env.get("N4C_SEASON_APPROVED_SHA") != sha:
        raise ValueError("Exact approved revision required")


def allowed(method, url, resource):
    if method != "GET" or not url.startswith(ROOT):
        return False
    if url == ROOT:
        return resource == "document"
    suffix = url[len(ROOT):]
    return (resource in {"script","stylesheet"} and ASSET.fullmatch(suffix) is not None
            and not any(part in {".",".."} for part in suffix.split("/"))
            and not any(part.lower() == "loaddata" for part in suffix.split("/"))
            and suffix.lower().endswith(".js" if resource == "script" else ".css"))


class Budget:
    def __init__(self, clock=time.monotonic):
        self.clock=clock
        self.deadline=clock()+MAX_SECONDS
        self.gets=0
        self.bytes=0
        self.denied=0
        self.root_seen=False
        self.passive_blocked=0

    def reserve(self, method, url, resource):
        if (not allowed(method,url,resource) or (url == ROOT and self.root_seen)
                or self.gets >= MAX_GETS or self.bytes >= MAX_BYTES
                or self.clock() >= self.deadline):
            self.denied += 1
            raise ValueError("Request outside nominated scope")
        if url == ROOT:
            self.root_seen=True
        self.gets += 1
        return min(MAX_ONE, MAX_BYTES-self.bytes)

    def fetch(self, method, url, resource):
        cap=self.reserve(method,url,resource)
        opener=build_opener(ProxyHandler({}),NoRedirect())
        req=Request(url, method="GET", headers={"Accept-Encoding":"identity"})
        with opener.open(req, timeout=min(10,max(.1,self.deadline-self.clock()))) as response:
            if response.status != 200 or response.geturl() != url:
                raise ValueError("Unexpected response")
            if response.headers.get("Content-Encoding","identity").lower() != "identity":
                raise ValueError("Unexpected encoding")
            mime=response.headers.get_content_type()
            accepted={"document":{"text/html"},"script":{"application/javascript","text/javascript","application/x-javascript"},
                      "stylesheet":{"text/css"}}
            if mime not in accepted[resource]:
                raise ValueError("Unexpected media")
            length=response.headers.get("Content-Length")
            if length is not None and (not length.isdecimal() or int(length)>cap):
                raise ValueError("Body cap")
            parts=[]
            total=0
            while True:
                if self.clock()>=self.deadline:
                    raise TimeoutError("Deadline")
                part=response.read(min(8192,cap+1-total))
                if not part:
                    break
                total+=len(part)
                self.bytes+=len(part)
                if total>cap or self.clock()>=self.deadline:
                    raise ValueError("Body/time cap")
                parts.append(part)
            if length is not None and int(length)!=total:
                raise ValueError("Incomplete body")
            return b"".join(parts),response.headers.get("Content-Type")


def exact_season(options):
    matches=[o for o in options if o.get("label")==SEASON]
    if len(matches)!=1:
        raise ValueError("Ambiguous or missing season")
    o=matches[0]
    value=o.get("value")
    if (o.get("disabled") is not False or not isinstance(value,str)
            or not re.fullmatch(r"[A-Za-z0-9_./-]{1,40}",value)
            or sum(v.get("value")==value for v in options)!=1):
        raise ValueError("Invalid/ambiguous season value")
    return {"label":SEASON,"value":value}


def report_option(options):
    matches=[]
    for o in options:
        try:
            config=json.loads(o["value"])
        except (ValueError,TypeError):
            continue
        if isinstance(config,dict) and str(config.get("Id"))=="3":
            matches.append((o,config))
    if len(matches)!=1:
        raise ValueError("Missing or ambiguous report")
    o,config=matches[0]
    if o["disabled"] is not False or config.get("Name")!="ÄFO" or config.get("HuntingArea")!="0":
        raise ValueError("Wrong report config")
    return o["value"]


def observe(budget, *, executable_path=None):
    from playwright.sync_api import sync_playwright
    def route_handler(route):
        req=route.request
        if req.method=="GET" and req.resource_type in {"image","font","media"}:
            budget.passive_blocked+=1
            route.abort()
            return
        try:
            body,mime=budget.fetch(req.method,req.url,req.resource_type)
            route.fulfill(status=200,content_type=mime,body=body)
        except Exception:
            route.abort()
            failures.append(True)
    def options(locator):
        return locator.locator("option").evaluate_all(
            "(els)=>els.map(o=>({label:(o.text||'').trim(),value:o.value,disabled:o.matches(':disabled')}))")
    failures=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=executable_path,args=["--disable-background-networking"])
        try:
            context=browser.new_context(service_workers="block",accept_downloads=False)
            context.route("**/*",route_handler)
            context.route_web_socket("**/*",lambda ws: (failures.append(True),ws.close()))
            page=context.new_page()
            page.set_default_timeout(10000)
            page.goto(ROOT,wait_until="domcontentloaded",timeout=20000)
            selects=page.locator("select")
            selects.nth(5).wait_for(state="attached")
            value=report_option(options(selects.nth(0)))
            selects.nth(0).select_option(value=value)
            # Do not select county/AFO or press Visa statistik. If season choices
            # depend on dynamic lookup, this bounded probe must HOLD.
            page.wait_for_timeout(500)
            first=exact_season(options(selects.nth(3)))
            selects.nth(3).select_option(value=first["value"])
            page.wait_for_timeout(500)
            second=exact_season(options(selects.nth(4)))
            selects.nth(4).select_option(value=second["value"])
            page.wait_for_timeout(500)
            if (selects.nth(0).input_value()!=value
                    or selects.nth(3).input_value()!=first["value"]
                    or selects.nth(4).input_value()!=second["value"]
                    or exact_season(options(selects.nth(3)))!=first
                    or exact_season(options(selects.nth(4)))!=second
                    or failures or budget.denied or budget.clock()>=budget.deadline):
                raise ValueError("Selector/readback/transport HOLD")
            return {"from":first,"to":second}
        finally:
            browser.close()


def main():
    owner(os.environ)
    raw=ROSTER.read_bytes()
    receipt=json.loads(raw)
    roster=qualify_witness(CAT.read_bytes(),META.read_bytes(),receipt,now_utc())
    budget=Budget()
    try:
        choices=observe(budget)
        print(json.dumps({"status":"PASS_SEASON_ONLY","report_id":"3","season":SEASON,
                          "choices":choices,"roster_sha256":roster,"roster_receipt_sha256":digest(raw),
                          "observed_utc":now_utc().isoformat(),"source_gets":budget.gets,
                          "body_bytes":budget.bytes,"passive_blocked":budget.passive_blocked,"report_submissions":0,
                          "national_collection_authorized":False}))
    except Exception as exc:
        print(json.dumps({"status":"HOLD","error_type":type(exc).__name__,"source_gets":budget.gets,
                          "body_bytes":budget.bytes,"blocked_requests":budget.denied}))
        raise SystemExit(1)


if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        print(json.dumps({"status":"HOLD","error_type":type(exc).__name__}))
        raise SystemExit(1)

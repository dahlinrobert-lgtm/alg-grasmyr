"""Owner-gated report-3 selector-only probe; no report submission or Azure.

Browser requests are intercepted and served by bounded HTTPS GETs. This is
an application guard, not a network sandbox. Unknown resources fail closed.
"""
from __future__ import annotations

import json
import os
import re
import time
from datetime import timedelta
from enum import Enum
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from pathlib import Path
from urllib.request import Request, ProxyHandler, build_opener

from .afo_national_roster_preflight import (
    CAT, META, SEASON, NoRedirect, digest, now_utc, qualify_catalogue, utc,
)

ROOT = "https://algdata-apps.lansstyrelsen.se/algdata-apps-stat/"
CONFIRM = "N4C-REPORT3-SEASON-OBSERVATION-ONCE"
ROSTER = Path("docs/evidence/n4c-roster-52847969579.json")
WITNESS_RESPONSE_SHA256 = "aede0e22cc11ada7f96cb16a5fabc9b956cc5784eb302565814c3034b8ee6804"
WITNESS_OBSERVED_UTC = "2026-12-30T21:56:07.053115+00:00"
MAX_GETS = 24
MAX_BYTES = 4 * 1024 * 1024
MAX_DOCUMENT = 1024 * 1024
# Static assets share the existing total budget; no additional allowance.
MAX_STATIC = MAX_BYTES
MAX_SECONDS = 60
# No URLs derived from API response fields, no query strings, redirects or API calls.
ASSET = re.compile(r"(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_.-]+\.(?:js|css)$", re.I)


class Reason(str, Enum):
    REQUEST_SCOPE = "REQUEST_SCOPE"
    HTTP_RESPONSE = "HTTP_RESPONSE"
    HTTP_ERROR = "HTTP_ERROR"
    NETWORK_ERROR = "NETWORK_ERROR"
    ENCODING = "ENCODING"
    MEDIA = "MEDIA"
    INVALID_CONTENT_LENGTH = "INVALID_CONTENT_LENGTH"
    DECLARED_BODY_CAP = "DECLARED_BODY_CAP"
    STREAM_BODY_CAP = "STREAM_BODY_CAP"
    DEADLINE = "DEADLINE"
    INCOMPLETE_BODY = "INCOMPLETE_BODY"
    ROUTE_OTHER = "ROUTE_OTHER"
    WEBSOCKET = "WEBSOCKET"
    REPORT_MISSING = "REPORT_MISSING"
    REPORT_DUPLICATE = "REPORT_DUPLICATE"
    REPORT_DISABLED = "REPORT_DISABLED"
    REPORT_NAME = "REPORT_NAME"
    REPORT_HUNTING_AREA = "REPORT_HUNTING_AREA"
    SEASON_MISSING = "SEASON_MISSING"
    SEASON_DUPLICATE = "SEASON_DUPLICATE"
    SEASON_DISABLED = "SEASON_DISABLED"
    SEASON_VALUE_FORMAT = "SEASON_VALUE_FORMAT"
    SEASON_VALUE_DUPLICATE = "SEASON_VALUE_DUPLICATE"
    READBACK_MISMATCH = "READBACK_MISMATCH"
    TRANSPORT_HOLD = "TRANSPORT_HOLD"
    TIMEOUT = "TIMEOUT"
    UNEXPECTED_ERROR = "UNEXPECTED_ERROR"


class ProbeHold(ValueError):
    def __init__(self, reason: Reason):
        self.reason = reason
        super().__init__(reason.value)


def route_reason(exc):
    if isinstance(exc, ProbeHold):
        return exc.reason
    if isinstance(exc, HTTPError):
        return Reason.HTTP_ERROR
    if isinstance(exc, URLError):
        return Reason.NETWORK_ERROR
    if isinstance(exc, TimeoutError):
        return Reason.TIMEOUT
    return Reason.ROUTE_OTHER


def hold_receipt(budget, exc):
    """Fixed codes/counters only; never raw exception text, URLs, DOM or values."""
    reason = exc.reason if isinstance(exc, ProbeHold) else (
        Reason.TIMEOUT if isinstance(exc, TimeoutError) or type(exc).__name__ == "TimeoutError"
        else Reason.UNEXPECTED_ERROR)
    return {"status":"HOLD", "reason":reason.value, "stage":budget.stage,
            "source_gets":budget.gets, "body_bytes":budget.bytes,
            "blocked_requests":budget.denied, "passive_blocked":budget.passive_blocked,
            "route_failure_counts":dict(budget.route_failure_counts),
            "option_counts":dict(budget.option_counts),
            "route_failure_resource_counts":dict(budget.route_failure_resource_counts),
            "selector_readback_complete":budget.selector_readback_complete,
            "blocked_request_classes":dict(budget.blocked_request_classes),
            "national_collection_authorized":False}


def blocked_class(method, url, resource, stage):
    """Finite diagnostic categories only. No path, host, query, body or headers."""
    method=method if method in {"GET","POST","HEAD","OPTIONS"} else "OTHER_METHOD"
    resource=resource if resource in {"document","script","stylesheet","xhr","fetch","image","font","media","websocket"} else "other"
    stages={"BROWSER_LAUNCH","CONTEXT_SETUP","NAVIGATION","SELECTOR_STRUCTURE","REPORT_OPTIONS",
            "SELECT_REPORT","FROM_OPTIONS","SELECT_FROM","TO_OPTIONS","SELECT_TO","READBACK","TRANSPORT_CHECK"}
    phase=stage if stage in stages else "OTHER_STAGE"
    category="OTHER_ORIGIN"
    query="NO_QUERY"
    try:
        parts=urlsplit(url)
        root=urlsplit(ROOT)
        query="QUERY" if parts.query else "NO_QUERY"
        if (parts.scheme,parts.netloc)==(root.scheme,root.netloc):
            category="SAME_ORIGIN_OUTSIDE_ROOT"
            if parts.path.startswith(root.path):
                suffix=parts.path[len(root.path):].lower()
                if not suffix:
                    category="ROOT"
                elif suffix=="loaddata/getdata":
                    category="REPORT_ENDPOINT"
                elif suffix.startswith("loaddata/"):
                    category="LOADDATA_FAMILY"
                elif suffix.startswith("home/"):
                    category="HOME_FAMILY"
                elif suffix.endswith((".js",".css")):
                    category="STATIC_FAMILY"
                else:
                    category="OTHER_UNDER_ROOT"
    except (ValueError,TypeError):
        category="UNPARSEABLE"
    return ":".join((phase,method,resource,category,query))


def partial_observation(budget, exc, roster, roster_receipt, at, env):
    """Literal public year choices, not transport or collection qualification.

    On HOLD only emit safe year-shaped values after full exact readback and
    exclusively scope-denied requests (no unhandled transport failures). All
    denials remain denied. A blocked known report endpoint suppresses evidence.
    """
    if (not isinstance(exc,ProbeHold) or exc.reason is not Reason.TRANSPORT_HOLD
            or budget.stage!="TRANSPORT_CHECK" or not budget.selector_readback_complete
            or budget.route_failure_counts!={"REQUEST_SCOPE":budget.denied}
            or budget.denied<=0 or sum(budget.blocked_request_classes.values())!=budget.denied
            or any(":REPORT_ENDPOINT:" in key for key in budget.blocked_request_classes)
            or not budget.root_seen or budget.gets>MAX_GETS or budget.bytes>MAX_BYTES
            or budget.clock()>=budget.deadline
            or not utc(WITNESS_OBSERVED_UTC)<=at<=utc(WITNESS_OBSERVED_UTC)+timedelta(hours=24)):
        return None
    choices=budget.selector_choices
    if not isinstance(choices,dict) or set(choices)!={"from","to"}:
        return None
    for option in choices.values():
        if (not isinstance(option,dict) or set(option)!={"label","value"}
                or option["label"]!=SEASON or not isinstance(option["value"],str)
                or not re.fullmatch(r"[0-9]{1,10}(?:[/_-][0-9]{1,10})?",option["value"])):
            return None
    sha=env.get("GITHUB_SHA","")
    run=env.get("GITHUB_RUN_ID","")
    if (not re.fullmatch(r"[a-f0-9]{40}",sha) or not re.fullmatch(r"[0-9]{1,20}",run)
            or not re.fullmatch(r"[a-f0-9]{64}",roster) or not re.fullmatch(r"[a-f0-9]{64}",roster_receipt)):
        return None
    return {"status":"OBSERVED_SELECTOR_ONLY","report_id":"3","season":SEASON,
            "choices":choices,"roster_sha256":roster,"roster_receipt_sha256":roster_receipt,
            "observed_utc":at.isoformat(),"head_sha":sha,"run_id":run,
            "transport_qualified":False,"national_collection_authorized":False}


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
        self.stage="BROWSER_LAUNCH"
        self.route_failure_counts={}
        self.option_counts={}
        self.route_failure_resource_counts={}
        self.selector_readback_complete=False
        self.selector_choices=None
        self.blocked_request_classes={}

    def record_route_failure(self, reason, resource=None):
        key=reason.value
        self.route_failure_counts[key]=self.route_failure_counts.get(key,0)+1
        kind=resource if resource in {"document","script","stylesheet","websocket"} else "other"
        pair=f"{kind}:{key}"
        self.route_failure_resource_counts[pair]=self.route_failure_resource_counts.get(pair,0)+1

    def reserve(self, method, url, resource):
        if (not allowed(method,url,resource) or (url == ROOT and self.root_seen)
                or self.gets >= MAX_GETS or self.bytes >= MAX_BYTES
                or self.clock() >= self.deadline):
            self.denied += 1
            key=blocked_class(method,url,resource,self.stage)
            self.blocked_request_classes[key]=self.blocked_request_classes.get(key,0)+1
            raise ProbeHold(Reason.REQUEST_SCOPE)
        if url == ROOT:
            self.root_seen=True
        self.gets += 1
        # Only previously allowed static requests get the remaining total.
        single=MAX_DOCUMENT if resource=="document" else MAX_STATIC
        return min(single, MAX_BYTES-self.bytes)

    def fetch(self, method, url, resource):
        cap=self.reserve(method,url,resource)
        opener=build_opener(ProxyHandler({}),NoRedirect())
        req=Request(url, method="GET", headers={"Accept-Encoding":"identity"})
        with opener.open(req, timeout=min(10,max(.1,self.deadline-self.clock()))) as response:
            if response.status != 200 or response.geturl() != url:
                raise ProbeHold(Reason.HTTP_RESPONSE)
            if response.headers.get("Content-Encoding","identity").lower() != "identity":
                raise ProbeHold(Reason.ENCODING)
            mime=response.headers.get_content_type()
            accepted={"document":{"text/html"},"script":{"application/javascript","text/javascript","application/x-javascript"},
                      "stylesheet":{"text/css"}}
            if mime not in accepted[resource]:
                raise ProbeHold(Reason.MEDIA)
            lengths=response.headers.get_all("Content-Length",[])
            if len(lengths)>1 or (lengths and not re.fullmatch(r"[0-9]{1,20}",lengths[0])):
                raise ProbeHold(Reason.INVALID_CONTENT_LENGTH)
            length=int(lengths[0]) if lengths else None
            if length is not None and length>cap:
                raise ProbeHold(Reason.DECLARED_BODY_CAP)
            parts=[]
            total=0
            while True:
                if self.clock()>=self.deadline:
                    raise ProbeHold(Reason.DEADLINE)
                part=response.read(min(8192,cap+1-total))
                if not part:
                    break
                total+=len(part)
                self.bytes+=len(part)
                if total>cap:
                    raise ProbeHold(Reason.STREAM_BODY_CAP)
                if self.clock()>=self.deadline:
                    raise ProbeHold(Reason.DEADLINE)
                parts.append(part)
            if length is not None and length!=total:
                raise ProbeHold(Reason.INCOMPLETE_BODY)
            return b"".join(parts),response.headers.get("Content-Type")


def exact_season(options):
    matches=[o for o in options if o.get("label")==SEASON]
    if not matches:
        raise ProbeHold(Reason.SEASON_MISSING)
    if len(matches)!=1:
        raise ProbeHold(Reason.SEASON_DUPLICATE)
    o=matches[0]
    value=o.get("value")
    if o.get("disabled") is not False:
        raise ProbeHold(Reason.SEASON_DISABLED)
    if not isinstance(value,str) or not re.fullmatch(r"[A-Za-z0-9_./-]{1,40}",value):
        raise ProbeHold(Reason.SEASON_VALUE_FORMAT)
    if sum(v.get("value")==value for v in options)!=1:
        raise ProbeHold(Reason.SEASON_VALUE_DUPLICATE)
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
    if not matches:
        raise ProbeHold(Reason.REPORT_MISSING)
    if len(matches)!=1:
        raise ProbeHold(Reason.REPORT_DUPLICATE)
    o,config=matches[0]
    if o["disabled"] is not False:
        raise ProbeHold(Reason.REPORT_DISABLED)
    if config.get("Name")!="ÄFO":
        raise ProbeHold(Reason.REPORT_NAME)
    if config.get("HuntingArea")!="0":
        raise ProbeHold(Reason.REPORT_HUNTING_AREA)
    return o["value"]


def observe(budget, *, executable_path=None, on_denied_request=None):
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
        except Exception as exc:
            budget.record_route_failure(route_reason(exc),req.resource_type)
            route.abort()
            # Optional observer runs only after a scope-denied route is aborted.
            # It has no route object or authority to fulfill/continue requests.
            if (on_denied_request is not None and isinstance(exc,ProbeHold)
                    and exc.reason is Reason.REQUEST_SCOPE):
                try:
                    on_denied_request(req,budget.stage)
                except Exception:
                    budget.record_route_failure(Reason.ROUTE_OTHER,req.resource_type)
    def options(locator):
        return locator.locator("option").evaluate_all(
            "(els)=>els.map(o=>({label:(o.text||'').trim(),value:o.value,disabled:o.matches(':disabled')}))")
    def read_options(locator, stage):
        budget.stage=stage
        result=options(locator)
        budget.option_counts[stage]=len(result)
        return result

    def close_websocket(ws):
        budget.record_route_failure(Reason.WEBSOCKET,"websocket")
        ws.close()
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=executable_path,args=["--disable-background-networking"])
        try:
            budget.stage="CONTEXT_SETUP"
            context=browser.new_context(service_workers="block",accept_downloads=False)
            context.route("**/*",route_handler)
            context.route_web_socket("**/*",close_websocket)
            page=context.new_page()
            page.set_default_timeout(10000)
            budget.stage="NAVIGATION"
            page.goto(ROOT,wait_until="domcontentloaded",timeout=20000)
            selects=page.locator("select")
            budget.stage="SELECTOR_STRUCTURE"
            selects.nth(5).wait_for(state="attached")
            value=report_option(read_options(selects.nth(0),"REPORT_OPTIONS"))
            budget.stage="SELECT_REPORT"
            selects.nth(0).select_option(value=value)
            # Do not select county/AFO or press Visa statistik. If season choices
            # depend on dynamic lookup, this bounded probe must HOLD.
            page.wait_for_timeout(500)
            first=exact_season(read_options(selects.nth(3),"FROM_OPTIONS"))
            budget.stage="SELECT_FROM"
            selects.nth(3).select_option(value=first["value"])
            page.wait_for_timeout(500)
            second=exact_season(read_options(selects.nth(4),"TO_OPTIONS"))
            budget.stage="SELECT_TO"
            selects.nth(4).select_option(value=second["value"])
            page.wait_for_timeout(500)
            budget.stage="READBACK"
            if (selects.nth(0).input_value()!=value
                    or selects.nth(3).input_value()!=first["value"]
                    or selects.nth(4).input_value()!=second["value"]
                    or exact_season(options(selects.nth(3)))!=first
                    or exact_season(options(selects.nth(4)))!=second):
                raise ProbeHold(Reason.READBACK_MISMATCH)
            budget.selector_readback_complete=True
            budget.selector_choices={"from":first,"to":second}
            budget.stage="TRANSPORT_CHECK"
        finally:
            browser.close()
    # Check after browser teardown, including any late intercepted requests.
    if budget.clock()>=budget.deadline:
        raise ProbeHold(Reason.DEADLINE)
    if budget.route_failure_counts or budget.denied:
        raise ProbeHold(Reason.TRANSPORT_HOLD)
    return budget.selector_choices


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
        out=hold_receipt(budget,exc)
        partial=partial_observation(budget,exc,roster,digest(raw),now_utc(),os.environ)
        if partial is not None:
            out["selector_observation"]=partial
        print(json.dumps(out))
        raise SystemExit(1)


if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        print(json.dumps({"status":"HOLD","stage":"PRECHECK","reason":"PRECHECK_FAILED",
                          "national_collection_authorized":False}))
        raise SystemExit(1)

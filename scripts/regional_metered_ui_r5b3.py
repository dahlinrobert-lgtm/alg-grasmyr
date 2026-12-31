"""Offline R5b.3b: retained request-shape envelope and metered UI seam.

No actual outbound transport or CLI is installed here. Route handlers may
only fulfill an isolated fixture; an execution/owner gate is separate.
"""
from collections import Counter
import hashlib
import json
from urllib.parse import parse_qsl, urlsplit

from scripts import algdata_source_budget as budget
from scripts import regional_checkpoint_r5 as r5
from scripts.regional_live_readback_r5b3 import SOURCE, REPORT_PATH

CEILING = 30
CANDIDATE_SHA = "b0759be329464baced0949d497033596197c1f636b10cd55abfe5d497ff5e3bb"
PROPOSAL_SHA = "5a8f8ebfa67a7c29cf1f96c42844721192e5d46ca22530b5c8f73db67a7a9d26"
FIXTURE_ORIGIN = "https://regional-report-fixture.invalid"
ALLOWED = {("document","GET"),("image","GET"),("script","GET"),
           ("stylesheet","GET"),("xhr","GET"),("xhr","POST"),("fetch","POST")}


def shape(url, method, resource_type, origin):
    """Exact origin/path, method/type and query-key signature, no query values."""
    p = urlsplit(url)
    base = urlsplit(origin)
    r5.require((p.scheme,p.netloc)==(base.scheme,base.netloc)
               and p.username is None and p.password is None and not p.fragment,
               "origin_or_fragment")
    r5.require((resource_type,method) in ALLOWED and p.path.startswith("/")
               and not any(x in p.path for x in ("\\","//","%",";"))
               and not any(x in (".","..") for x in p.path.split("/")),
               "path_or_method")
    pairs = parse_qsl(p.query, keep_blank_values=True, strict_parsing=True, max_num_fields=16)
    keys = sorted(k for k,_ in pairs)
    r5.require(len(set(keys))==len(keys) and all(0<len(k)<=64 for k in keys),"query_shape")
    return (p.path, method, resource_type, tuple(keys))


def signature(s):
    return hashlib.sha256(json.dumps(s,ensure_ascii=True,separators=(",",":")).encode()).hexdigest()


def retained_envelope(requests):
    """Build only from a successfully pinned, nominated historical member."""
    origin = SOURCE.scheme + "://" + SOURCE.netloc
    r5.require(isinstance(requests,list) and len(requests)==CEILING,"retained_count")
    shapes = [shape(x["url"],x["method"],x["resource_type"],origin) for x in requests]
    reports = [s for s in shapes if s[0]==REPORT_PATH]
    r5.require(len(reports)==1 and reports[0][1:3] in
               {("POST","xhr"),("POST","fetch")},"report_shape")
    r5.require(sum(s[2]=="document" for s in shapes)==1,"document_shape")
    return Counter(shapes)


class FixtureMeter:
    """One local ledger and one inert browser attempt. No production transport.

    Denials are terminal. Every eligible request is charged before fixture
    fulfillment, regardless of failure. No waiting/retry inside one-shot.
    A nonempty reopened ledger cannot start a second fixture attempt.
    """
    def __init__(self, ledger, window, limits, clock, report_path):
        self.ledger,self.window,self.clock=ledger,window,clock
        self.limits=Counter(limits)
        r5.require(0<sum(self.limits.values())<=CEILING
                   and all(type(n) is int and n>0 for n in self.limits.values()),
                   "invalid_fixture_limits")
        r5.require(sum(n for s,n in self.limits.items() if s[0]==report_path)==1,
                   "exactly_one_report")
        r5.require(not ledger.totals(),"attempt_already_started")
        self.report_path=report_path
        self.counts=Counter()
        self.click=False
        self.stopped=False
        self.reports=0

    def stop(self, reason="uncertain"):
        self.stopped=True
        self.ledger.hold(self.clock(),reason)

    def arm_click(self):
        r5.require(not self.stopped and not self.click,"click_not_available")
        self.click=True

    def admit(self, url, method, kind, *, redirect=False):
        if self.stopped:return False
        try:
            r5.require(not redirect,"redirect_denied")
            s=shape(url,method,kind,FIXTURE_ORIGIN)
            r5.require(self.counts[s]<self.limits[s]
                       and sum(self.counts.values())<CEILING,"unobserved_or_exhausted_shape")
            report=s[0]==self.report_path
            r5.require(not report or (self.click and not self.reports),"report_without_unique_click")
            receipt=self.ledger.admit(self.clock(),self.window,
                        "fixture-"+str(sum(self.counts.values())+1),"report4",
                        "report" if report else "auxiliary")
            r5.require(receipt["status"]=="CHARGED","rolling_budget_hold")
            self.counts[s]+=1
            self.reports+=int(report)
            return True
        except Exception:
            self.stop()
            return False

    def result(self):
        return {"charged":sum(self.counts.values()),"report_charges":self.reports,
                "status":"HOLD" if self.stopped or self.reports!=1 else "FIXTURE_PASS",
                "source_execution_allowed":False,"activation_allowed":False}


async def capture_metered_fixture(page, candidate, meter, observation_clock, *, timeout_ms=1000):
    """Reuse exact one-click extractor; the caller must route-fulfill all traffic."""
    from scripts.download_statistics import capture_visible_state,has_rendered_report_rows
    from scripts.regional_one_click_r5b import exact_selection,capture_one_fixture,FIXTURE_URL
    from scripts.regional_live_readback_r5b3 import one_button
    state=await capture_visible_state(page)
    r5.require(page.url==FIXTURE_URL and exact_selection(state,candidate)
               and not has_rendered_report_rows(state) and one_button(state)
               and not meter.stopped,"fixture_preclick_hold")
    meter.arm_click()
    try:
        raw,data=await capture_one_fixture(page,candidate,observation_clock,timeout_ms=timeout_ms)
        r5.require(meter.result()["status"]=="FIXTURE_PASS","meter_hold")
        return raw,data
    except Exception:
        meter.stop()
        raise

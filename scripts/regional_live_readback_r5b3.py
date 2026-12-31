"""Read-only real-page evidence and a non-executable one-area probe proposal.

No browser launch, navigation, source dispatch, retries or activation. Request
metadata is historical browser observation, not a live/network-wide budget.
"""
from __future__ import annotations

from collections import Counter
from urllib.parse import urlsplit

from scripts import regional_checkpoint_r5 as r5
from scripts.download_statistics import URL, REPORT_DATA_ENDPOINT, has_rendered_report_rows
from scripts.regional_one_click_r5b import exact_selection
from scripts.regional_report4_contract import assess

SOURCE=urlsplit(URL)
REPORT_PATH=SOURCE.path.rstrip("/") + REPORT_DATA_ENDPOINT
MAX_METADATA=1000


def same_origin(url):
    try:
        p=urlsplit(url)
        return (p.scheme,p.netloc)==(SOURCE.scheme,SOURCE.netloc) and p.username is None and p.password is None
    except (ValueError,TypeError,AttributeError):
        return False


def report_like(url):
    try:
        return urlsplit(url).path.endswith(REPORT_DATA_ENDPOINT)
    except (ValueError,TypeError,AttributeError):
        return False


def exact_report_url(url):
    try:
        p=urlsplit(url)
        return same_origin(url) and p.path==REPORT_PATH and not p.fragment
    except (ValueError,TypeError,AttributeError):
        return False


def real_readback(state,candidate):
    """Reuse the synthetic readback rule, then bind real catalogue values."""
    try:
        if state["url"] != URL or not exact_selection(state,candidate):
            return False
        controls=state["form_controls"]
        return (isinstance(candidate["county_portal_value"],str)
                and isinstance(candidate["afo_portal_value"],str)
                and bool(candidate["county_portal_value"]) and bool(candidate["afo_portal_value"])
                and controls[1]["value"]==candidate["county_portal_value"]
                and controls[2]["value"]==candidate["afo_portal_value"])
    except (KeyError,TypeError,IndexError):
        return False


def one_button(state):
    try:
        buttons=[b for b in state["buttons"] if b["tag"]=="input" and b["value"]=="Visa statistik"]
        return len(buttons)==1 and buttons[0]["visible"] is True and buttons[0]["disabled"] is False
    except (TypeError,KeyError):
        return False


def assess_retained(candidate,day,raw,data):
    """Historical parity only. Return safe counts/reasons, never report bodies/URLs."""
    result={"eligible_for_nomination":False,"activation_allowed":False,"source_execution_allowed":False,
            "reasons":[],"request_count":None,"response_count":None,"report_requests":None,
            "report_responses":None,"cross_origin_requests":None,"request_kinds":{}}
    reasons=result["reasons"]
    parity=assess(candidate,day,raw,data,exit_code=0,reserved_clicks=1)
    if parity["status"]!="DATA_ROWS" or parity["observed_click_attempts"]!=1:
        reasons.append("report_contract_hold")
    try:
        r=r5.read_json(raw)
        if not real_readback(r["before_stats"],candidate):
            reasons.append("before_readback_mismatch")
        if not real_readback(r["after_stats"],candidate):
            reasons.append("after_readback_mismatch")
        if has_rendered_report_rows(r["before_stats"]):
            reasons.append("preexisting_rows")
        if not one_button(r["before_stats"]):
            reasons.append("button_not_unique_visible_enabled")
        reqs=r["request_metadata"];responses=r["response_metadata"]
        if (not isinstance(reqs,list) or not isinstance(responses,list)
                or not 1<=len(reqs)<=MAX_METADATA or not 1<=len(responses)<=MAX_METADATA
                or not all(isinstance(x,dict) and isinstance(x.get("url"),str)
                           and isinstance(x.get("resource_type"),str) for x in reqs+responses)
                or not all(isinstance(x.get("method"),str) for x in reqs)):
            reasons.append("metadata_missing_or_oversized")
            return result
        result.update(request_count=len(reqs),response_count=len(responses),
                      cross_origin_requests=sum(not same_origin(x["url"]) for x in reqs))
        allowed_types={"document","stylesheet","image","media","font","script","texttrack",
                       "xhr","fetch","eventsource","websocket","manifest","other"}
        methods={"GET","POST","HEAD","OPTIONS","PUT","PATCH","DELETE"}
        result["request_kinds"]=dict(Counter(
            ("same_origin" if same_origin(x["url"]) else "other_origin")+"/"+
            (x["resource_type"] if x["resource_type"] in allowed_types else "unknown")+"/"+
            (x["method"] if x["method"] in methods else "unknown") for x in reqs))
        reports=[x for x in reqs if report_like(x["url"])]
        replies=[x for x in responses if report_like(x["url"])]
        result.update(report_requests=len(reports),report_responses=len(replies))
        if (len(reports)!=1 or len(replies)!=1 or not exact_report_url(reports[0]["url"])
                or replies[0]["url"]!=reports[0]["url"] or reports[0]["method"]!="POST"
                or reports[0]["resource_type"] not in {"xhr","fetch"}
                or replies[0]["resource_type"]!=reports[0]["resource_type"]
                or type(replies[0].get("status")) is not int or not 200<=replies[0]["status"]<300
                or replies[0]["status"]!=r["report_attempts"][0]["response_status"]):
            reasons.append("report_request_response_mismatch")
        # No claim of causality: old logs lack request IDs, full timestamps and
        # requestfinished evidence. A live probe must independently prove these.
    except (KeyError,TypeError,IndexError,ValueError,AttributeError):
        reasons.append("malformed_retained_metadata")
    result["eligible_for_nomination"]=not reasons
    return result


def make_nomination(records,*,selector_sha,registry_sha,source_revision,artifact_sha):
    """Select one existing eligible ID for review, not for execution."""
    for name,value,n in (("selector",selector_sha,64),("registry",registry_sha,64),
                         ("revision",source_revision,40),("artifact",artifact_sha,64)):
        r5.require(isinstance(value,str) and len(value)==n and all(c in "0123456789abcdef" for c in value),name+" digest")
    r5.require(len(records)==30 and len({c["area_portal_id"] for c,_ in records})==30,"expected original 30")
    eligible=[(c,x) for c,x in records if x["eligible_for_nomination"]]
    if not eligible:
        return None
    c,x=min(eligible,key=lambda item:(item[1]["request_count"],item[0]["area_portal_id"]))
    # The proposal binds actual member and retained inputs; separate fresh
    # workflow revision, source envelope and owner approval remain mandatory.
    proposal={"schema":1,"area_id":c["area_portal_id"],"area_uid":c["area_uid"],
              "candidate_sha256":r5.digest(r5.canonical(c)),"selector_sha256":selector_sha,
              "registry_sha256":registry_sha,"retained_source_revision":source_revision,
              "artifact_sha256":artifact_sha,"report":"4","season":r5.SEASON,"boundary":"current",
              "historical_observed_requests":x["request_count"],
              "historical_other_origin_requests":x["cross_origin_requests"],
              "historical_report_requests":x["report_requests"],
              "proposed_max_areas":1,"proposed_max_report_clicks":1,"proposed_retries":0,
              "live_total_request_ceiling":None,"workflow_revision":None,
              "status":"REVIEW_ONLY_NOT_ARMED","activation_allowed":False,"source_execution_allowed":False}
    return {"proposal":proposal,"proposal_sha256":r5.digest(r5.canonical(proposal))}

"""Review-only one-click normal-UI report-4 seam and R5 journal composition.

No live navigation, source dispatch, retries, or publication. The browser
fixture uses an invented origin. The production portal adapter is NOT armed.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
import tempfile

from scripts import regional_checkpoint_r5 as r5
from scripts.download_statistics import (
    URL, REPORT_DATA_ENDPOINT, capture_visible_state, has_rendered_report_rows,
    save_statistics_table,
)
from scripts.regional_report4_contract import assess

FIXTURE_URL = "https://regional-report-fixture.invalid/"
FIXTURE_ENDPOINT = FIXTURE_URL.rstrip("/") + REPORT_DATA_ENDPOINT


def exact_selection(state, candidate):
    """Check all six actual selector readbacks, not the requested arguments."""
    try:
        controls=state["form_controls"]
        if len(controls)!=6:
            return False
        config=json.loads(controls[0]["value"])
        boundary=[x["value"] for x in state["radios"]
                  if x["name"]=="optTypeAFO" and x["checked"] is True]
        return (str(config["Id"])=="4" and config["Name"]=="ÄJO"
                and controls[1]["selected_text"]==candidate["county"]
                and controls[2]["selected_text"]==candidate["afo_name"]
                and controls[3]["selected_text"]==controls[3]["value"]==candidate["from_year"]==r5.SEASON
                and controls[4]["selected_text"]==controls[4]["value"]==candidate["to_year"]==r5.SEASON
                and controls[5]["value"]==candidate["area_portal_id"]
                and controls[5]["selected_text"]==candidate["area_label_raw"]
                and candidate["boundary_mode"]=="current" and boundary==["G"])
    except (ValueError, KeyError, TypeError, IndexError):
        return False


async def capture_one_fixture(page, candidate, clock, *, timeout_ms=3000):
    """One click on an already prepared, isolated synthetic normal UI.

    Reject stale pre-existing result rows, wrong selectors, multiple report
    requests, non-2xx, redirects and ambiguous render. The caller must enforce
    network isolation; this is deliberately not callable on the actual portal.
    """
    r5.require(page.url==FIXTURE_URL, "fixture only")
    r5.require(type(timeout_ms) is int and 0<timeout_ms<=5000, "bounded timeout")
    before=await capture_visible_state(page)
    r5.require(exact_selection(before,candidate), "selector readback mismatch")
    r5.require(not has_rendered_report_rows(before), "stale pre-click rows")
    button=page.locator('input[type="button"][value="Visa statistik"]')
    r5.require(await button.count()==1 and await button.is_visible() and await button.is_enabled(),
               "unavailable or ambiguous statistics button")
    requests=[]
    finished=[]
    finished_event=asyncio.Event()
    def on_request(req):
        if req.url==FIXTURE_ENDPOINT:
            requests.append(req)
    def on_finished(req):
        if req.url==FIXTURE_ENDPOINT:
            finished.append(req)
            finished_event.set()
    page.on("request",on_request)
    page.on("requestfinished",on_finished)
    try:
        async with page.expect_response(lambda res: res.url==FIXTURE_ENDPOINT,
                                        timeout=timeout_ms) as info:
            await button.click(timeout=timeout_ms)
        response=await info.value
        r5.require(200<=response.status<300, "non-2xx response")
        r5.require(response.request.method=="POST" and response.request.redirected_from is None,
                   "unexpected fixture method or redirect")
        await page.wait_for_function(
            """() => Array.from(document.querySelectorAll('table')).some(t => {
              const rows=Array.from(t.querySelectorAll('tr'));
              return rows.length>2 && rows[0].innerText.includes('Registreringsnummer')
                && rows.slice(2).some(r=>r.querySelectorAll('td').length>=5);
            })""",timeout=timeout_ms)
        after=await capture_visible_state(page)
        r5.require(page.url==FIXTURE_URL and exact_selection(after,candidate), "post-click selector mismatch")
        await asyncio.wait_for(finished_event.wait(), timeout=timeout_ms/1000)
        r5.require(len(requests)==1 and requests[0]==response.request
                   and len(finished)==1 and finished[0]==response.request,
                   "ambiguous or unfinished report request")
        r5.require(has_rendered_report_rows(after), "no verified rendered row")
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/"report.csv"
            r5.require(save_statistics_table(after,out)==1, "not one rendered report row")
            data=out.read_bytes()
        observed=clock()
        report={"offline_fixture_only":True,"source_url":URL,"inspected_at_utc":observed,
                "county":candidate["county"],"afo":candidate["afo_name"],
                "selected_area":{"area_id":candidate["area_portal_id"],
                                 "display_label":candidate["area_label_raw"]},
                "report_config":{"Id":"4","Name":"ÄJO"},"boundary_mode":"current",
                "hunting_year_from":r5.SEASON,"hunting_year_to_requested":r5.SEASON,
                "hunting_year_to_selected":r5.SEASON,"navigation_error":None,"errors":[],
                "data_csv":"report.csv","data_csv_rows":1,"data_csv_size_bytes":len(data),
                "data_status":"data_rows","report_attempts":[{"attempt":1,
                    "response_status":response.status,"rendered_rows":True}],
                "before_stats":before,"after_stats":after}
        return r5.canonical(report),data
    finally:
        page.remove_listener("request",on_request)
        page.remove_listener("requestfinished",on_finished)


async def reserve_and_rehearse(journal, clock, transport, *, retry_ids=()):
    """Reserve durably before invoking injected fixture transport exactly once.

    No auto-retry or error-string inference. Only journal's already reviewed
    failed IDs can be retried explicitly. Crash leaves an uncertain reservation.
    """
    r5.require(journal.plan["source_revision"]=="b"*40 and journal.plan["selector_sha256"]=="a"*64,
               "synthetic plan required; live journal composition disabled")
    reservation=journal.reserve(clock(),retry_ids=retry_ids)
    if reservation is None:
        return None
    pid,token=reservation
    candidate=journal.members[pid]["candidate"]
    try:
        raw,data=await transport(dict(candidate))
        record=r5.read_json(raw)
        r5.require(record.get("offline_fixture_only") is True,"fixture evidence required")
        outcome=assess(candidate,journal.plan["day"],raw,data,exit_code=0,reserved_clicks=1)
        r5.require(outcome["status"]=="DATA_ROWS" and outcome["observed_click_attempts"]==1,
                   "report contract HOLD")
        r5.require(exact_selection(record["before_stats"],candidate)
                   and exact_selection(record["after_stats"],candidate)
                   and not has_rendered_report_rows(record["before_stats"]), "fixture readback HOLD")
        journal.complete(pid,token,raw,data,clock())
        return {"area_id":pid,"state":"complete","activation_allowed":False}
    except Exception:
        # Never interpret a transport, empty, schema or unknown failure as a
        # reviewed area-local retry. If even fail() cannot commit, leave inflight.
        journal.fail(pid,token,clock(),reason="uncertain")
        return {"area_id":pid,"state":"hold","activation_allowed":False}

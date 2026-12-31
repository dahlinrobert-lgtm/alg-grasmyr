"""One real-area nomination and retained report validation, offline only.

No browser launch, sockets, live dispatch, storage or executable grant.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from datetime import timedelta
from .afo_real_report3_review import review_scope, canonical
from .afo_national_roster_preflight import digest, utc
from .afo_season_metadata import ROOT, allowed, qualify_witness
from .afo_recovery_checkpoint import validate_record, ReviewAreaError
from .afo_recovery_adapter import report_title

AREA = "21-007"
HISTORICAL = Path("data/national_afo_snapshots/21-007/2026-12-30.json")
HISTORICAL_SHA = "9e1307f746f0a27b8a5a34191b78dc150357b0ef578a07a42d775192b6d3cdfe"
LOOKUP = ROOT + "Home/GetAjoInCountyAfo"
REPORT = ROOT + "LoadData/GetData"
LIMITS = {"get_attempts":24, "selector_post_attempts":8, "report_post_attempts":1,
          "request_body_bytes":1024, "accepted_response_bytes_total":4*1024*1024,
          "accepted_response_bytes_each":1024*1024, "app_seconds":60,
          "process_seconds":75, "process_grace_seconds":3, "attempts":1}
SELECTOR_STAGES = ("REPORT_SELECT", "COUNTY_SELECT", "AREA_SELECT", "BOUNDARY_SELECT",
                   "SELECT_FROM", "SELECT_TO")


def strict_integer(cell):
    """The portal's parenthetical total, not the leading display value.

    The retained national runbook documents different meanings of the two
    values. Require an explicit pair; an absent total or altered layout is HOLD.
    """
    integer = r"(?:[0-9]+|[0-9]{1,3}(?:[ \u00a0\u202f][0-9]{3})+)"
    match = re.fullmatch(rf"{integer} \(({integer})\)", cell) if isinstance(cell, str) else None
    if match is None:
        raise ReviewAreaError("Missing or invalid visible parenthetical total")
    return int(re.sub(r"[ \u00a0\u202f]", "", match.group(1)))


def report_parity(item, record, day, reference):
    """Reuse exact row validator, then require known header/order and sum parity.

    Reference is the pinned real retained report, not a new portal response.
    Changed schema is review HOLD, never automatic inference/re-indexing.
    """
    validate_record(item, record, {"snapshot_date":day, "hunting_season":item["hunting_season"]})
    if record.get("report_name_from_api") != report_title(item):
        raise ReviewAreaError("Report title mismatch")
    for field in ("raw_header_one","raw_header_two"):
        if record.get(field) != reference[field]:
            raise ReviewAreaError("Report header layout changed")
    columns = [cell["Name"] for cell in reference["raw_area_rows"][0]]
    if any([cell["Name"] for cell in row] != columns for row in record["raw_area_rows"]):
        raise ReviewAreaError("Report row layout changed")
    # Retained real summary has 25 cells, one fewer than data rows; the
    # positions are validated only for this exact historical layout.
    row = record.get("raw_html_summa_row")
    if (not isinstance(row,list) or len(row)!=25 or row[0]!="Summa:"
            or strict_integer(row[10]) != record["fallda_totalt"]
            or strict_integer(row[20]) != record["avskjutningsmal_totalt"]):
        raise ReviewAreaError("Visible summary absent, truncated or inconsistent")
    return {"rows":record["source_row_count"], "shot":record["fallda_totalt"],
            "assigned":record["avskjutningsmal_totalt"]}


def nominate(raw, meta, roster, season, historical, at):
    scope = review_scope(raw, meta, roster, season)
    at = utc(at)
    if at < utc(scope["observed_utc"]):
        raise ValueError("Season observation is in the future")
    qualify_witness(raw, meta, json.loads(roster), at)
    # Reserve time for the proposed process; no last-second start.
    if at+timedelta(seconds=LIMITS["process_seconds"]+LIMITS["process_grace_seconds"]) >= utc(scope["roster_witness_expires_utc"]):
        raise ValueError("Insufficient roster validity remaining")
    if digest(historical)!=HISTORICAL_SHA:
        raise ValueError("Unreviewed retained report")
    item = next(x for x in scope["candidates"] if x["afo_id"] == AREA)
    record = json.loads(historical)
    observed = report_parity(item,record,"2026-12-30",record)
    return {"status":"NOMINATED_REVIEW_ONLY","candidate":item,
            "historical_sha256":HISTORICAL_SHA,"historical_parity":observed,
            "catalogue_sha256":scope["catalogue_sha256"],
            "roster_receipt_sha256":scope["roster_receipt_sha256"],
            "season_evidence_sha256":scope["evidence_sha256"],
            "season_choices":scope["season_choices"],"boundary_mode":"current","report_id":"3",
            "roster_witness_expires_utc":scope["roster_witness_expires_utc"],
            "reviewed_at_utc":at.isoformat(),"limits":dict(LIMITS),
            "lookup_candidate":LOOKUP,"report_candidate":REPORT,
            "membership_fresh_source":False,"transport_qualified":False,
            "executable":False,"national_collection_authorized":False}


def validate_nomination(plan, *inputs, at):
    if canonical(plan)!=canonical(nominate(*inputs,at)):
        raise ValueError("Nomination differs from recomputed retained evidence")


class ProposedAdmission:
    """Review-only finite policy, never sends or forwards any request.

    Stage/readback flags must be independently bound to actual UI actions by a
    future runner; caller-supplied flags are not transport qualification.
    """
    def __init__(self):
        self.gets = self.lookups = self.reports = 0
        self.root_seen = False
        self.seen_assets = set()
        self.denied = False

    def admit(self, method, url, resource, stage, body_bytes=0, readback=False):
        if self.denied:
            return False
        valid = type(body_bytes) is int and 0 <= body_bytes <= LIMITS["request_body_bytes"]
        if valid and method=="GET" and body_bytes==0 and allowed(method,url,resource):
            if (self.reports==0 and self.gets<LIMITS["get_attempts"]
                    and ((url==ROOT and stage=="NAVIGATION" and not self.root_seen)
                         or (url!=ROOT and self.root_seen and url not in self.seen_assets))):
                self.gets+=1
                self.root_seen=True
                self.seen_assets.add(url)
                return True
        if valid and method=="POST" and body_bytes>0 and resource in ("xhr","fetch") and self.root_seen:
            if (url==LOOKUP and stage in SELECTOR_STAGES and not self.reports
                    and self.lookups<LIMITS["selector_post_attempts"]):
                self.lookups+=1
                return True
            if (url==REPORT and stage=="REPORT_CLICK" and readback is True and not self.reports):
                self.reports+=1
                return True
        self.denied=True
        return False

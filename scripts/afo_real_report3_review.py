"""N4c.2b3a: immutable retained observation -> non-executable scope review.

No browser, HTTP, Azure, CLI, frozen collection, report request or publisher.
Historical evidence is validated at its observation instant, not asserted fresh.
"""
from __future__ import annotations

import csv
import io
import json
from datetime import timedelta
from pathlib import Path

from .afo_national_roster_preflight import qualify_catalogue, digest, SEASON, utc
from .afo_season_metadata import qualify_witness

EVIDENCE = Path("docs/evidence/n4c-season-52940582354.json")
EVIDENCE_SHA256 = "da6576f6a3c3317c7f38028be50a435702bafa9fb4cb6cd57066c309cad037f9"
HEAD = "478d9af5876bbafa86b53c5d44b0b22f43c92079"
RUN = "52940582354"
SCHEMA = "afo_report3_retained_scope_review_v1"


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode()


def review_scope(raw, meta_raw, roster_raw, season_raw):
    """Use only the reviewed run transcription and exact roster/catalogue bytes."""
    if digest(season_raw) != EVIDENCE_SHA256:
        raise ValueError("Unreviewed season evidence")
    receipt = json.loads(season_raw)
    obs = receipt["selector_observation"]
    if (receipt["status"] != "HOLD" or receipt["reason"] != "TRANSPORT_HOLD"
            or receipt["selector_readback_complete"] is not True
            or receipt["national_collection_authorized"] is not False
            or obs["status"] != "OBSERVED_SELECTOR_ONLY"
            or obs["report_id"] != "3" or obs["season"] != SEASON
            or obs["head_sha"] != HEAD or obs["run_id"] != RUN
            or obs["transport_qualified"] is not False
            or obs["national_collection_authorized"] is not False
            or obs["roster_receipt_sha256"] != digest(roster_raw)):
        raise ValueError("Observation provenance or non-authorization mismatch")
    at = utc(obs["observed_utc"])
    roster = json.loads(roster_raw)
    roster_sha = qualify_witness(raw, meta_raw, roster, at)
    ids, facts = qualify_catalogue(raw, meta_raw, at)
    if obs["roster_sha256"] != roster_sha:
        raise ValueError("Observed roster mismatch")
    choices = obs["choices"]
    if choices != {k: {"label": SEASON, "value": SEASON} for k in ("from", "to")}:
        raise ValueError("Unexpected observed exact selector values")

    # Preserve the producer's exact ID and candidate field composition. All
    # membership is retained report-4 catalogue evidence, not newly observed.
    groups = {}
    for row in csv.DictReader(io.StringIO(raw.decode("utf-8-sig")), delimiter=";"):
        if (row["boundary_mode"], row["from_year"], row["to_year"]) != ("current", SEASON, SEASON):
            continue
        county, afo = row["county_portal_value"], row["afo_portal_value"]
        key = f"{int(county):02d}-{int(afo):03d}"
        item = {"afo_id": key, "county": row["county"], "county_portal_value": county,
                "afo_name": row["afo_name"], "afo_portal_value": afo,
                "hunting_season": SEASON}
        group = groups.setdefault(key, {**item, "expected_ajo_ids": []})
        if any(group[k] != v for k, v in item.items()):
            raise ValueError("Conflicting retained candidate")
        group["expected_ajo_ids"].append(row["area_portal_id"])
    candidates = [groups[key] for key in sorted(groups)]
    for item in candidates:
        item["expected_ajo_ids"].sort()
    if sorted(groups) != ids or sum(len(c["expected_ajo_ids"]) for c in candidates) != facts["ajo"]:
        raise ValueError("Candidate scope mismatch")

    return {"schema": SCHEMA, "status": "REVIEW_SCOPE_ONLY",
            "report_id": "3", "boundary_mode": "current",
            "season_choices": choices, "run_id": RUN, "head_sha": HEAD,
            "observed_utc": obs["observed_utc"],
            "roster_witness_expires_utc": (utc(roster["observed_utc"])+timedelta(hours=24)).isoformat(),
            "evidence_sha256": EVIDENCE_SHA256, "roster_receipt_sha256": digest(roster_raw),
            "catalogue_sha256": facts["catalogue_sha256"], "metadata_sha256": facts["metadata_sha256"],
            "roster_sha256": roster_sha, "candidate_sha256": digest(canonical(candidates)),
            "afo": facts["afo"], "ajo": facts["ajo"], "counties": facts["counties"],
            "candidates": candidates, "membership_fresh_source": False,
            "transport_qualified": False, "national_collection_authorized": False,
            "executable": False,
            "blocked_request_classes": receipt["blocked_request_classes"]}


def validate_review_scope(review, raw, meta_raw, roster_raw, season_raw):
    """Replay rather than trusting supplied hashes or an edited review object."""
    if canonical(review) != canonical(review_scope(raw, meta_raw, roster_raw, season_raw)):
        raise ValueError("Review scope differs from retained evidence")

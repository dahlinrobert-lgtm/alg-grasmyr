#!/usr/bin/env python3
"""N3: read-only, resumable per-ÄFO projection of retained report-3 snapshots."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import uuid
from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path

from scripts.audit_national_ajo_coverage import audit, display_id, SEASON
from scripts.audit_national_ajo_report_parity import MAPPING, canonical, classify_display
from scripts.compare_national_ajo_snapshots import load_snapshot

SCHEMA = "national_ajo_n3_candidate_v1"
DAY = "2026-12-30"
AFO_ID = re.compile(r"[0-9]{2}-[0-9]{3}")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("Expected JSON object")
    return value


def immutable(path, value):
    """Create-only deterministic review material; do not overwrite a prior result."""
    payload = (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()
    if path.exists():
        if path.read_bytes() != payload:
            raise ValueError(f"Existing review material differs: {path.name}")
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    # Write a complete temporary sibling before the create-only hard link.
    temp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temp.open("xb") as handle:
            handle.write(payload)
        # os.link is atomic and refuses an existing destination.
        import os
        os.link(temp, path)
    finally:
        temp.unlink(missing_ok=True)
    return True


def load_basis(root, day, expected_afo_count, expected_ajo_count):
    data = root / "data"
    dashboard_path = data / "national_afo_dashboard.json"
    catalogue_path = data / "national_area_catalog/national_area_catalog.csv"
    meta_path = catalogue_path.with_suffix(".json")
    dashboard, meta = read(dashboard_path), read(meta_path)
    if (dashboard.get("snapshot_date"), dashboard.get("hunting_season"),
        dashboard.get("boundary_mode"), str(dashboard.get("report_id")),
        dashboard.get("afo_count"), dashboard.get("areas_with_data")) != (
        day, SEASON, "current", "3", expected_afo_count, expected_afo_count):
        raise ValueError("Dashboard is not the expected complete report-3 day")
    entries = dashboard["areas"]
    by_afo = {a["afo_id"]: a for a in entries}
    if (len(entries) != expected_afo_count or len(by_afo) != expected_afo_count
        or not all(AFO_ID.fullmatch(k) for k in by_afo)):
        raise ValueError("Invalid expected ÄFO membership")
    catalogue_day = date.fromisoformat(meta["catalogued_at_utc"][:10])
    if (not 0 <= (date.fromisoformat(day) - catalogue_day).days <= 14
        or str(meta.get("report_id")) != "4" or meta.get("errors") != []
        or meta.get("county_audit", {}).get("complete") is not True):
        raise ValueError("Catalogue does not attest the required selector scope")
    with catalogue_path.open(encoding="utf-8-sig", newline="") as handle:
        records = list(csv.DictReader(handle, delimiter=";"))
    if len(records) != meta["area_observations"]:
        raise ValueError("Catalogue count mismatch")
    catalog = {}
    for r in records:
        if (r["boundary_mode"], r["from_year"], r["to_year"]) != ("current", SEASON, SEASON):
            continue
        pid = r["area_portal_id"]
        if (not pid.isascii() or not pid.isdigit() or pid in catalog
            or not all(r[k].strip() for k in ("county", "county_portal_value",
              "afo_portal_value", "area_display_id"))):
            raise ValueError("Invalid or duplicate catalogue identity")
        catalog[pid] = r
    if len(catalog) != expected_ajo_count:
        raise ValueError("Unexpected national ÄJO catalogue count")
    if {r["county"] for r in catalog.values()} != set(meta["county_audit"]["seen_counties"]):
        raise ValueError("Catalogue county set mismatch")
    basis = {
        "schema": SCHEMA, "snapshot_date": day, "hunting_season": SEASON,
        "boundary_mode": "current", "source_report_id": "3",
        "catalogue_date": catalogue_day.isoformat(),
        "dashboard_sha256": sha(dashboard_path), "catalogue_sha256": sha(catalogue_path),
        "catalogue_metadata_sha256": sha(meta_path), "expected_afo_ids": sorted(by_afo),
        "expected_ajo_count": expected_ajo_count,
    }
    return basis, by_afo, catalog


def project_afo(root, basis, afo_id, dash, catalog):
    day = basis["snapshot_date"]
    path = root / "data/national_afo_snapshots" / afo_id / f"{day}.json"
    source_hash = sha(path)
    loaded = load_snapshot(path, day, afo_id)
    m = loaded["metadata"]
    if (str(m.get("report_id")) != "3" or m.get("data_status") != "area_rows_available"
        or any(m.get(k) != dash.get(k) for k in (
            "county", "afo_name", "source_row_count", "fallda_totalt", "avskjutningsmal_totalt"))
        or not all(str(m.get(k, "")).strip() for k in ("county_portal_value", "afo_portal_value"))):
        raise ValueError("Report-3 metadata/scope disagrees with dashboard")
    scope = (m["county"], str(m["county_portal_value"]), str(m["afo_portal_value"]))
    expected = {pid for pid, row in catalog.items() if
                (row["county"], row["county_portal_value"], row["afo_portal_value"]) == scope}
    if set(loaded["rows"]) != expected:
        raise ValueError("ÄJO membership differs from selector scope")
    rows = []
    for pid, raw in sorted(loaded["rows"].items()):
        if raw.get("Season") != SEASON or not set(MAPPING).issubset(raw):
            raise ValueError(f"{pid}: missing expected field or mismatched season")
        reg = display_id(raw["AfoName"])
        label = catalog[pid]["area_display_id"]
        pattern = classify_display(label, reg)
        if pattern != "exact" and not (pattern == "observed_appended_type_suffix" and reg == label + "-A"):
            raise ValueError(f"{pid}: unreviewed display code difference")
        values = {}
        for field, column in MAPPING.items():
            status, value = canonical(raw[field], field == "FinishedReporting", column.endswith("_pct"))
            if status == "invalid":
                raise ValueError(f"{pid}: invalid {field}")
            if field in {"ShotTotal", "AssignedTotal", "FinishedReporting"} and status != "value":
                raise ValueError(f"{pid}: unavailable required {field}")
            if field in {"ShotTotal", "AssignedTotal"} and value != value.to_integral_value():
                raise ValueError(f"{pid}: noninteger {field}")
            values[column] = {"status": status, "value": str(value) if status == "value" else None}
        rows.append({
            "portal_id": pid, "afo_id": afo_id, "county": scope[0], "afo_name": m["afo_name"],
            "observed_registration": reg, "catalogue_display_id": label, "display_comparison": pattern,
            "raw_fields": raw, "values": values,
        })
    for name in ("fallda_totalt", "avskjutningsmal_totalt"):
        if sum(Decimal(r["values"][name]["value"]) for r in rows) != dash[name]:
            raise ValueError(f"Raw area total disagrees with dashboard: {name}")
    if sha(path) != source_hash:
        raise ValueError("Source changed during projection")
    return {"afo_id": afo_id, "source_sha256": source_hash, "rows": rows}


def build(root, out, day=DAY, expected_afo_count=129, expected_ajo_count=3237):
    if out.resolve().is_relative_to((root / "data").resolve()):
        raise ValueError("Review output must be outside source archives")
    basis, by_afo, catalog = load_basis(root, day, expected_afo_count, expected_ajo_count)
    immutable(out / "basis.json", basis)
    successes, failures, reused = {}, {}, []
    # Each successful shard survives a different area's failure. Every rerun revalidates
    # local source bytes; immutable identical shards are reused, never silently replaced.
    for afo_id, dash in sorted(by_afo.items()):
        try:
            shard = project_afo(root, basis, afo_id, dash, catalog)
            p = out / "shards" / f"{afo_id}.json"
            if not immutable(p, shard):
                reused.append(afo_id)
            successes[afo_id] = shard
        except (OSError, ValueError, KeyError, TypeError, ArithmeticError) as exc:
            failures[afo_id] = {"class": type(exc).__name__, "detail": str(exc)[:300]}
    extras = sorted({p.parent.name for p in (root / "data/national_afo_snapshots").glob(f"*/{day}.json")}
                    - set(by_afo))
    rows = sorted((r for s in successes.values() for r in s["rows"]), key=lambda r: r["portal_id"])
    ids = [r["portal_id"] for r in rows]
    complete = not failures and not extras and len(ids) == len(set(ids)) and set(ids) == set(catalog)
    gate_error = None
    if complete:
        try:
            n1 = audit(root, day, expected_afo_count)
            if (not n1["exact_portal_id_membership"] or n1["geographic_scope_mismatch_count"]
                or n1["row_season_mismatches"] or not n1["core_fields_nonblank"]
                or n1["afo_snapshot_sha256"] != {a: s["source_sha256"] for a, s in successes.items()}
                or any(n1[k] != basis[k] for k in (
                    "catalogue_sha256", "catalogue_metadata_sha256", "dashboard_sha256"))):
                raise ValueError("Final independent N1 audit disagrees")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            complete, gate_error = False, str(exc)[:300]
    flags = {"activation_allowed": False, "production_write": False, "source_requests": 0,
             "deletion_events": 0, "historical_alerts": 0, "report4_national_value_parity_verified": False}
    summary = {
        "schema": SCHEMA, "snapshot_date": day, "complete_internal_candidate": complete,
        "expected_afo_count": len(by_afo), "validated_afo_count": len(successes),
        "expected_ajo_count": len(catalog), "validated_ajo_count": len(ids),
        "unconfirmed_missing_ajo_count": len(set(catalog) - set(ids)),
        "failed_afo": failures, "unexpected_afo": extras, "final_gate_error": gate_error,
        "reused_shard_count": len(reused), "display_counts": dict(Counter(r["display_comparison"] for r in rows)),
        "field_status_counts": dict(Counter(v["status"] for r in rows for v in r["values"].values())),
        **flags,
    }
    if complete:
        candidate = {"basis": basis, "source_hashes": {a: s["source_sha256"] for a, s in successes.items()},
                     "rows": rows, **flags}
        p = out / "national-ajo-candidate.json"
        immutable(p, candidate)
        summary["candidate_sha256"] = sha(p)
    # A previous complete result is immutable history, not evidence that a later failed
    # attempt was complete. Only the current attempt receipt attests the current input.
    immutable(out / "attempts" / f"{uuid.uuid4().hex}.json", summary)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    summary = build(args.root, args.out)
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if summary["complete_internal_candidate"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

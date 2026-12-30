#!/usr/bin/env python3
"""N2: compare retained national and regional reports; never activate collection."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
from collections import Counter
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

from scripts.audit_national_ajo_coverage import audit, display_id, SEASON
from scripts.compare_national_ajo_snapshots import load_snapshot

NATIONAL_DAY = "2026-12-30"
PAIR_DAY = "2026-12-29"
NATIONAL_WINDOW = ("2026-12-29T12:57:26+00:00", "2026-12-29T13:05:15+00:00")
REGIONAL_WINDOW = ("2026-12-29T16:48:29+00:00", "2026-12-29T16:51:54+00:00")
MAPPING = {
    "Areal": "registrerad_areal_ha", "ShotAdult": "fallda_vuxna_totalt",
    "ShotBull": "fallda_vuxna_handjur", "ShotCow": "fallda_vuxna_hondjur",
    "ShotCalf": "fallda_kalvar_totalt", "ShotBullcalf": "fallda_kalvar_handjur",
    "ShotCowcalf": "fallda_kalvar_hondjur", "ShotTotal": "fallda_totalt",
    "ShotUnfitElk": "fallda_otjanliga", "ShotUnregLandElk": "fallda_oregistrerad_mark",
    "ShotAreal": "fallda_per_1000_ha", "ShotBullPercentageByAdult": "tjur_andel_pct",
    "ShotCalfPercentageByTotal": "kalv_andel_pct",
    "AssignedAdult": "avskjutningsmal_vuxna", "AssignedBull": "avskjutningsmal_handjur",
    "AssignedCow": "avskjutningsmal_hondjur", "AssignedCalf": "avskjutningsmal_kalv",
    "AssignedTotal": "avskjutningsmal_totalt", "AssignedAreal": "avskjutningsmal_per_1000_ha",
    "AssignedUtilizationAdult": "nyttjandegrad_vuxna_pct",
    "AssignedUtilizationCalf": "nyttjandegrad_kalv_pct",
    "AssignedUtilizationTotal": "nyttjandegrad_totalt_pct",
    "FinishedReporting": "slutrapporterat",
}


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def classify_display(catalogue: str, observed: str) -> str:
    """Describe exact suffix patterns, not aliases or an identity correction."""
    if catalogue == observed and catalogue:
        return "exact"
    if catalogue and re.fullmatch(re.escape(catalogue) + r"-[A-ZÅÄÖ]", observed):
        return "observed_appended_type_suffix"
    if observed and re.fullmatch(re.escape(observed) + r"-[A-ZÅÄÖ]", catalogue):
        return "catalogue_appended_type_suffix"
    return "other_difference"


def canonical(value: str | None, status: bool = False, percentage: bool = False):
    if value is None or value.strip() in {"", "-", "–"}:
        return "unavailable", None
    s = value.strip()
    if status:
        return ("value", s) if s in {"Ja", "Nej"} else ("invalid", None)
    if percentage:
        if not s.endswith("%"):
            return "invalid", None
        s = s[:-1].rstrip()
    # Strict decimal syntax: Swedish comma or decimal point; spaced thousands
    # only if the grouping is explicit. Never infer "-" as zero.
    if not re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?:[ \u00a0\u202f][0-9]{3})+)(?:[,.][0-9]+)?", s):
        return "invalid", None
    return "value", Decimal(re.sub(r"[ \u00a0\u202f]", "", s).replace(",", "."))


def compare_values(a: str | None, b: str | None, status: bool = False, percentage: bool = False) -> str:
    ka, va = canonical(a, status, percentage)
    kb, vb = canonical(b, status, percentage)
    if "invalid" in (ka, kb):
        return "invalid"
    if ka == kb == "unavailable":
        return "both_unavailable"
    if "unavailable" in (ka, kb):
        return "one_unavailable"
    return "equal" if va == vb else "different_observations"


def load_national(root: Path, day: str, dashboard_path: Path, expected_count=129):
    dashboard = read_json(dashboard_path)
    if (dashboard.get("snapshot_date"), dashboard.get("hunting_season"),
        dashboard.get("boundary_mode"), str(dashboard.get("report_id")),
        dashboard.get("afo_count"), dashboard.get("areas_with_data")) != (
            day, SEASON, "current", "3", expected_count, expected_count):
        raise ValueError("Reference dashboard is not the complete requested report-3 day")
    entries = dashboard["areas"]
    by_afo = {a["afo_id"]: a for a in entries}
    paths = {p.parent.name: p for p in (root / "data/national_afo_snapshots").glob(f"*/{day}.json")}
    if len(entries) != expected_count or len(by_afo) != expected_count or set(paths) != set(by_afo):
        raise ValueError("Archive ÄFO set differs from reference dashboard")
    rows, hashes = {}, {}
    for afo_id, path in sorted(paths.items()):
        s = load_snapshot(path, day, afo_id)
        m = s["metadata"]
        if (str(m.get("report_id")) != "3" or m.get("data_status") != "area_rows_available"
            or m.get("source_row_count") != by_afo[afo_id].get("source_row_count")
            or m.get("county") != by_afo[afo_id].get("county")
            or m.get("afo_name") != by_afo[afo_id].get("afo_name")):
            raise ValueError(f"{afo_id}: report-3 scope inconsistent")
        hashes[afo_id] = digest(path)
        for pid, row in s["rows"].items():
            if pid in rows or not pid.isascii() or not pid.isdigit() or row.get("Season") != SEASON:
                raise ValueError("Duplicate or invalid national portal ID/season")
            rows[pid] = (m, row)
    return rows, hashes


def load_regional(root: Path, area: dict, day: str):
    key = area["area_key"]
    if not re.fullmatch(r"[a-z0-9-]+", key):
        raise ValueError("Invalid area key")
    directory = root / "data/regional_pilot_snapshots" / key
    path = directory / f"{day}.json"
    m = read_json(path)
    if (m.get("snapshot_date_utc"), m.get("area_key"), m.get("area_uid"),
        str(m.get("area_id")), m.get("county"), m.get("afo"), m.get("hunting_season"),
        m.get("boundary_mode"), str(m.get("report_id")), m.get("csv_file"),
        m.get("row_count")) != (
            day, key, area["area_uid"], str(area["area_id"]), area["county"], area["afo"],
            SEASON, "current", "4", f"{day}.csv", 1):
        raise ValueError(f"{key}: regional snapshot identity/scope differs from dashboard")
    d = m["download_report"]
    if (str(d["selected_area"]["area_id"]) != str(m["area_id"])
        or str(d["report_config"]["Id"]) != "4"
        or d["county"] != m["county"] or d["afo"] != m["afo"]
        or d["hunting_year_from"] != SEASON or d["hunting_year_to_selected"] != SEASON
        or d["boundary_mode"] != "current" or d["data_status"] != "data_rows"
        or d["data_csv_rows"] != 1 or d["errors"] != [] or d["navigation_error"] is not None):
        raise ValueError(f"{key}: report-4 download metadata inconsistent")
    inspected = datetime.fromisoformat(d["inspected_at_utc"])
    captured = datetime.fromisoformat(m["captured_at_utc"])
    if (inspected.date().isoformat() != day or captured.date().isoformat() != day
        or not (datetime.fromisoformat(REGIONAL_WINDOW[0]) <= inspected
                < datetime.fromisoformat(REGIONAL_WINDOW[1]) + timedelta(seconds=1))
        or captured < inspected):
        raise ValueError(f"{key}: report observation time inconsistent with retained run")
    csv_path = directory / f"{day}.csv"
    if digest(csv_path) != m["sha256"]:
        raise ValueError(f"{key}: CSV checksum differs from snapshot metadata")
    with csv_path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter=";")
        if not set(MAPPING.values()).union({"registreringsnummer"}).issubset(reader.fieldnames or []):
            raise ValueError(f"{key}: regional CSV missing expected fields")
        records = list(reader)
    if len(records) != 1:
        raise ValueError(f"{key}: expected one report-4 row")
    row = records[0]
    return m, row, {"metadata_sha256": digest(path), "csv_sha256": digest(csv_path)}


def run(root: Path, historical_dashboard: Path) -> dict:
    n1 = audit(root, NATIONAL_DAY)
    if not n1["exact_portal_id_membership"] or n1["geographic_scope_mismatch_count"] or n1["row_season_mismatches"]:
        raise ValueError("N1 exact portal membership/scope not established")
    latest, hashes = load_national(root, NATIONAL_DAY, root / "data/national_afo_dashboard.json")
    catalog = {}
    with (root / "data/national_area_catalog/national_area_catalog.csv").open(encoding="utf-8-sig", newline="") as f:
        for record in csv.DictReader(f, delimiter=";"):
            if record["boundary_mode"] == "current" and record["from_year"] == record["to_year"] == SEASON:
                pid = record["area_portal_id"]
                if pid in catalog:
                    raise ValueError("Duplicate current catalogue ID")
                catalog[pid] = record["area_display_id"]
    labels = []
    for item in n1["scope_or_display_mismatches"]:
        pid = item["portal_id"]
        observed = display_id(latest[pid][1]["AfoName"])
        expected = catalog[pid]
        labels.append({"portal_id": pid, "catalogue_display_id": expected,
                       "observed_registration": observed, "pattern": classify_display(expected, observed)})
    historical, hist_hashes = load_national(root, PAIR_DAY, historical_dashboard)
    regional_path = root / "data/regional_pilot_dashboard.json"
    regional = read_json(regional_path)
    areas = regional["areas"]
    if (regional.get("latest_snapshot_date"), regional.get("hunting_season"),
        regional.get("area_count"), regional.get("areas_with_latest_snapshot"), len(areas)) != (
            PAIR_DAY, SEASON, 30, 30, 30):
        raise ValueError("Expected complete retained 30-area report-4 cohort")
    if len({str(a["area_id"]) for a in areas}) != 30 or len({a["area_uid"] for a in areas}) != 30:
        raise ValueError("Duplicate regional membership")
    counts = Counter()
    field_counts = {k: Counter() for k in MAPPING}
    pair_review, region_hashes = [], {}
    for area in areas:
        m, row, provenance = load_regional(root, area, PAIR_DAY)
        pid = str(area["area_id"])
        region_hashes[pid] = provenance
        if pid not in historical:
            counts["missing_national"] += 1
            pair_review.append({"portal_id": pid, "status": "missing_national_unconfirmed"})
            continue
        meta, national = historical[pid]
        scopes = [k for k, regional_v, national_v in (
            ("county", m["county"], meta["county"]),
            ("afo_name", m["afo"], meta["afo_name"]),
            ("observed_registration", row["registreringsnummer"], display_id(national["AfoName"])),
        ) if regional_v != national_v]
        statuses = {}
        for k, v in MAPPING.items():
            status = compare_values(national.get(k), row.get(v), k == "FinishedReporting", v.endswith("_pct"))
            field_counts[k][status] += 1
            statuses[k] = status
        diffs = [{"field": k, "classification": v, "report3": national.get(k),
                  "report4": row.get(MAPPING[k])} for k, v in statuses.items()
                 if v not in {"equal", "both_unavailable"}]
        if scopes:
            counts["scope_or_registration_difference"] += 1
        if diffs:
            counts["value_review_required"] += 1
        if not scopes and not diffs:
            counts["all_comparable_values_equal"] += 1
        counts["matched_portal_ids"] += 1
        pair_review.append({"portal_id": pid, "scope_or_registration_differences": scopes,
                            "review_values": diffs, "field_status_counts": dict(Counter(statuses.values())),
                            "report4_inspected_at_utc": m["download_report"]["inspected_at_utc"]})
    return {
        "report_type": "national_ajo_n2_retained_report_audit",
        "n1_date": NATIONAL_DAY, "n2_date": PAIR_DAY,
        "display_patterns": dict(Counter(x["pattern"] for x in labels)),
        "display_discrepancies": labels, "regional_pair_counts": dict(counts),
        "field_counts": {k: dict(v) for k, v in field_counts.items()},
        "regional_pairs": pair_review,
        "report3_collection_window_utc": NATIONAL_WINDOW,
        "report4_collection_window_utc": REGIONAL_WINDOW,
        "catalogue_sha256": n1["catalogue_sha256"], "current_archive_sha256": hashes,
        "historical_dashboard_sha256": digest(historical_dashboard),
        "historical_archive_sha256": hist_hashes, "regional_dashboard_sha256": digest(regional_path),
        "regional_snapshot_sha256": region_hashes,
        "activation_allowed": False, "identity_changes": 0, "source_requests": 0,
        "report4_value_parity_verified": False,
        "interpretation": "Non-simultaneous retained observations; equality is cohort evidence only. No aliases, normalization of IDs, deletions, or historical alerts.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--historical-dashboard", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.resolve().is_relative_to((args.root / "data").resolve()):
        parser.error("output must be outside source data")
    report = run(args.root, args.historical_dashboard)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
        f.write("\n")
    summary = {k: report[k] for k in ("display_patterns", "regional_pair_counts", "activation_allowed")}
    summary["all_field_status_counts"] = dict(sum((Counter(v) for v in report["field_counts"].values()), Counter()))
    summary["review_fields"] = {k: {s: n for s, n in v.items() if s not in {"equal", "both_unavailable"}}
                                for k, v in report["field_counts"].items()
                                if any(s not in {"equal", "both_unavailable"} for s in v)}
    summary["observed_appended_suffix_counts"] = dict(Counter(
        item["observed_registration"].rsplit("-", 1)[-1] for item in report["display_discrepancies"]
        if item["pattern"] == "observed_appended_type_suffix"))
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()

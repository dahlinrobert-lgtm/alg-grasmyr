#!/usr/bin/env python3
"""Read-only comparison of report-3 ÄJO rows with a report-4 selector catalogue."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from datetime import date
from html.parser import HTMLParser
from pathlib import Path

from scripts.compare_national_ajo_snapshots import load_snapshot

SEASON = "2026/2027"
FIELDS = (
    "Season", "AjoName", "FinishedReporting", "Areal", "ShotAdult", "ShotBull",
    "ShotCow", "ShotCalf", "ShotTotal", "AssignedAdult", "AssignedBull",
    "AssignedCow", "AssignedCalf", "AssignedTotal",
)
CORE_FIELDS = {"Season", "FinishedReporting", "Areal", "ShotTotal", "AssignedTotal"}


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def display_id(value: str) -> str:
    parser = _Text()
    parser.feed(value)
    parser.close()
    return "".join(parser.parts).strip()


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_json(path: Path) -> dict:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path}: expected JSON object")
    return value


def audit(root: Path, snapshot_date: str, expected_afo_count: int = 129) -> dict:
    """Compare exact membership and source metadata, without assigning identities."""
    data = root / "data"
    catalog_path = data / "national_area_catalog/national_area_catalog.csv"
    metadata_path = catalog_path.with_suffix(".json")
    dashboard_path = data / "national_afo_dashboard.json"
    catalogue_metadata = _load_json(metadata_path)
    dashboard = _load_json(dashboard_path)
    snapshot_day = date.fromisoformat(snapshot_date)
    catalogue_day = date.fromisoformat(catalogue_metadata["catalogued_at_utc"][:10])
    catalogue_age = (snapshot_day - catalogue_day).days
    if not 0 <= catalogue_age <= 14:
        raise ValueError("Catalogue date outside the 0–14 day comparison window")
    if (str(catalogue_metadata.get("report_id")) != "4"
        or catalogue_metadata.get("errors") != []
        or catalogue_metadata.get("county_audit", {}).get("complete") is not True):
        raise ValueError("Incomplete or wrong report-4 catalogue metadata")
    if (dashboard.get("snapshot_date") != snapshot_date
        or dashboard.get("hunting_season") != SEASON
        or dashboard.get("boundary_mode") != "current"
        or str(dashboard.get("report_id")) != "3"
        or dashboard.get("afo_count") != expected_afo_count
        or dashboard.get("areas_with_data") != expected_afo_count):
        raise ValueError("Dashboard does not attest the requested complete report-3 snapshot")
    entries = dashboard.get("areas")
    if not isinstance(entries, list):
        raise ValueError("Dashboard areas missing")
    by_afo = {a["afo_id"]: a for a in entries}
    if len(entries) != expected_afo_count or len(by_afo) != expected_afo_count:
        raise ValueError("Duplicate or incomplete dashboard ÄFO membership")

    with catalog_path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter=";")
        required = {"boundary_mode", "from_year", "to_year", "area_portal_id",
                    "county", "county_portal_value", "afo_portal_value",
                    "area_display_id"}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError("Catalogue columns missing")
        source_rows = list(reader)
    if catalogue_metadata.get("area_observations") != len(source_rows):
        raise ValueError("Catalogue observation count does not match CSV")
    current = [r for r in source_rows if r["boundary_mode"] == "current"]
    expected = defaultdict(list)
    excluded = Counter()
    for row in current:
        if row["from_year"] != SEASON or row["to_year"] != SEASON:
            excluded[f'{row["from_year"]}–{row["to_year"]}'] += 1
            continue
        pid = row["area_portal_id"]
        if not pid.isascii() or not pid.isdigit():
            raise ValueError("Malformed current catalogue portal ID")
        if not all(row[k].strip() for k in ("county", "county_portal_value",
                                            "afo_portal_value", "area_display_id")):
            raise ValueError("Catalogue current row lacks identity/scope evidence")
        expected[pid].append(row)
    if not expected:
        raise ValueError("No current-season catalogue candidates")
    seen_counties = {r["county"] for r in current}
    if seen_counties != set(catalogue_metadata["county_audit"]["seen_counties"]):
        raise ValueError("Catalogue county membership differs from metadata")

    base = data / "national_afo_snapshots"
    date_files = {p.parent.name: p for p in base.glob(f"*/{snapshot_date}.json")}
    if set(date_files) != set(by_afo):
        raise ValueError("Archive date membership differs from the dashboard ÄFO set")
    actual = defaultdict(list)
    hashes = {}
    fields_present, fields_nonblank = Counter(), Counter()
    row_count = 0
    wrong_season = []
    for afo_id, path in sorted(date_files.items()):
        loaded = load_snapshot(path, snapshot_date, afo_id)
        meta = loaded["metadata"]
        dash = by_afo[afo_id]
        if (str(meta.get("report_id")) != "3"
            or meta.get("data_status") != "area_rows_available"
            or meta.get("source_row_count") != dash.get("source_row_count")
            or meta.get("county") != dash.get("county")
            or not str(meta.get("county_portal_value", "")).strip()
            or not str(meta.get("afo_portal_value", "")).strip()):
            raise ValueError(f"{afo_id}: snapshot metadata disagrees with certified scope")
        hashes[afo_id] = _sha(path)
        for pid, row in loaded["rows"].items():
            if not pid.isascii() or not pid.isdigit():
                raise ValueError(f"{afo_id}: malformed snapshot portal ID")
            actual[pid].append({
                "afo_id": afo_id,
                "county": meta["county"],
                "county_portal_value": str(meta["county_portal_value"]),
                "afo_portal_value": str(meta["afo_portal_value"]),
                "area_display_id": display_id(row["AfoName"]),
            })
            if row.get("Season") != SEASON:
                wrong_season.append({"portal_id": pid, "afo_id": afo_id})
            row_count += 1
            for field in FIELDS:
                if field in row:
                    fields_present[field] += 1
                    if row[field].strip():
                        fields_nonblank[field] += 1

    missing = sorted(set(expected) - set(actual))
    extra = sorted(set(actual) - set(expected))
    duplicate_catalog = sorted(k for k, v in expected.items() if len(v) != 1)
    duplicate_archive = sorted(k for k, v in actual.items() if len(v) != 1)
    mismatches = []
    for pid in sorted(set(expected) & set(actual)):
        if len(expected[pid]) != 1 or len(actual[pid]) != 1:
            continue
        e, a = expected[pid][0], actual[pid][0]
        differing = [k for k in ("county", "county_portal_value", "afo_portal_value",
                                 "area_display_id") if e[k] != a[k]]
        if differing:
            mismatches.append({"portal_id": pid, "afo_id": a["afo_id"], "fields": differing})
    membership_exact = not (missing or extra or duplicate_catalog or duplicate_archive)
    mismatch_fields = Counter(field for item in mismatches for field in item["fields"])
    display_only = sum(item["fields"] == ["area_display_id"] for item in mismatches)
    exact = membership_exact and not (mismatches or wrong_season)
    core_complete = all(fields_nonblank[f] == row_count for f in CORE_FIELDS)
    return {
        "report_type": "national_ajo_coverage_audit_v1",
        "snapshot_date": snapshot_date,
        "catalogue_date": catalogue_day.isoformat(),
        "catalogue_age_days": catalogue_age,
        "hunting_season": SEASON,
        "boundary_mode": "current",
        "afo_count": len(date_files),
        "catalogue_current_row_count": len(current),
        "catalogue_current_season_unique_ids": len(expected),
        "catalogue_excluded_other_seasons": dict(sorted(excluded.items())),
        "archive_row_count": row_count,
        "archive_unique_portal_ids": len(actual),
        "shared_portal_ids": len(set(actual) & set(expected)),
        "missing_from_archive_unconfirmed": missing,
        "unexpected_archive_ids_unconfirmed": extra,
        "duplicate_catalogue_ids": duplicate_catalog,
        "duplicate_archive_ids": duplicate_archive,
        "scope_or_display_mismatches": mismatches,
        "row_season_mismatches": wrong_season,
        "exact_portal_id_membership": membership_exact,
        "exact_membership_and_scope": exact,
        "scope_or_display_mismatch_field_counts": dict(sorted(mismatch_fields.items())),
        "display_only_mismatch_count": display_only,
        "geographic_scope_mismatch_count": len(mismatches) - display_only,
        "core_fields_nonblank": core_complete,
        "fields": {f: {"present": fields_present[f], "nonblank": fields_nonblank[f]} for f in FIELDS},
        "catalogue_sha256": _sha(catalog_path),
        "catalogue_metadata_sha256": _sha(metadata_path),
        "dashboard_sha256": _sha(dashboard_path),
        "afo_snapshot_sha256": hashes,
        "report4_value_parity_verified": False,
        "source_snapshots_modified": False,
        "deletion_events": 0,
        "historical_alerts": 0,
        "activation_allowed": False,
        "interpretation": "Cross-date selector comparison, not permanent identity or report-4 value equivalence. Gaps are unconfirmed, not deleted or zero.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--date", required=True)
    parser.add_argument("--expected-afo-count", type=int, default=129)
    parser.add_argument("--out", type=Path, default=Path("out/national-ajo-coverage.json"))
    args = parser.parse_args()
    # Prevent an accidental output path in the source archive or catalogue.
    if args.out.resolve().is_relative_to((args.root / "data").resolve()):
        parser.error("output must not be within source data")
    report = audit(args.root, args.date, args.expected_afo_count)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    summary = {k: report[k] for k in (
        "afo_count", "catalogue_current_season_unique_ids", "archive_row_count",
        "archive_unique_portal_ids", "shared_portal_ids", "exact_portal_id_membership",
        "exact_membership_and_scope", "scope_or_display_mismatch_field_counts",
        "display_only_mismatch_count", "geographic_scope_mismatch_count",
        "core_fields_nonblank", "activation_allowed")}
    for k in ("missing_from_archive_unconfirmed", "unexpected_archive_ids_unconfirmed",
              "duplicate_catalogue_ids", "duplicate_archive_ids", "scope_or_display_mismatches",
              "row_season_mismatches"):
        summary[k] = len(report[k])
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Create a read-only identity diagnostic for selected IDs in the live area catalogue."""
from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from pathlib import Path
import sys

# Direct script execution sets sys.path[0] to scripts/, not the repository root.
# Add the root explicitly so imports work in CLI and module/test contexts.
REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from scripts.area_identity import (
    find_identity_candidates,
    identity_components,
    identity_fingerprint,
    load_registry,
    resolve_candidate_identity,
)
from scripts.run_geographic_pilot import DEFAULT_COUNTIES, select_candidates


def _review_candidate(candidate: dict, registry: dict, by_portal: dict, registry_path: Path) -> dict:
    portal_id = str(candidate.get("area_portal_id") or "")
    exact = by_portal.get(portal_id)
    matches = find_identity_candidates(candidate, registry)
    resolution_error = None
    if exact:
        try:
            resolve_candidate_identity(candidate, registry_path)
        except Exception as exc:
            resolution_error = str(exc)
    if exact and resolution_error is None:
        status = "exact_registry_match"
    elif exact:
        status = "exact_portal_id_requires_attribute_review"
    elif len(matches) == 1:
        status = "unique_fingerprint_candidate_review_required"
    elif len(matches) > 1:
        status = "ambiguous_fingerprint_review_required"
    else:
        status = "no_registry_match_review_required"
    return {
        "observation": {
            key: candidate.get(key) for key in (
                "county", "afo_name", "area_portal_id", "area_display_id",
                "area_name", "boundary_mode", "from_year", "to_year"
            )
        },
        "identity_components": identity_components(candidate),
        "identity_fingerprint": identity_fingerprint(candidate),
        "exact_portal_id_registry_match": (
            {"area_id": exact.get("area_id"), "area_uid": exact.get("area_uid"),
             "area_key": exact.get("area_key")} if exact else None
        ),
        "fingerprint_match_count": len(matches),
        "fingerprint_matches": [
            {"area_id": area.get("area_id"), "area_uid": area.get("area_uid"),
             "area_key": area.get("area_key"),
             "portal_area_id": (area.get("source_identifiers") or {}).get("portal_area_id"),
             "official_display_id": (area.get("source_identifiers") or {}).get("official_display_id"),
             "county": area.get("county")}
            for area in matches
        ],
        "resolution_error": resolution_error,
        "review_status": status,
    }


def diagnose(
    catalog_path: Path,
    registry_path: Path,
    portal_ids: list[str],
    *,
    include_pilot_sample: bool = False,
    counties: list[str] | None = None,
    min_end_year: int = 2026,
    areas_per_county: int = 5,
) -> dict:
    with catalog_path.open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle, delimiter=";"))
    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    by_portal = load_registry(registry_path)
    requested = set(portal_ids)
    observations = [row for row in rows if str(row.get("area_portal_id") or "") in requested]

    target_results = []
    for row in observations:
        candidate = {
            "county": row.get("county"),
            "afo_name": row.get("afo_name"),
            "area_portal_id": row.get("area_portal_id"),
            "area_display_id": row.get("area_display_id"),
            "area_name": row.get("area_name"),
            "boundary_mode": row.get("boundary_mode"),
            "from_year": row.get("from_year"),
            "to_year": row.get("to_year"),
        }
        target_results.append(_review_candidate(candidate, registry, by_portal, registry_path))

    pilot_report = None
    if include_pilot_sample:
        sample, missing_counties, collisions = select_candidates(
            catalog_path,
            counties or DEFAULT_COUNTIES,
            min_end_year=min_end_year,
            areas_per_county=areas_per_county,
        )
        reviewed = [_review_candidate(candidate, registry, by_portal, registry_path) for candidate in sample]
        unresolved = [item for item in reviewed if item["review_status"] != "exact_registry_match"]
        pilot_report = {
            "selection_rule": {
                "counties": counties or DEFAULT_COUNTIES,
                "min_end_year": min_end_year,
                "areas_per_county": areas_per_county,
                "boundary_mode": "current",
                "selection_function": "scripts.run_geographic_pilot.select_candidates",
            },
            "selected_candidate_count": len(sample),
            "missing_counties": missing_counties,
            "portal_id_collisions": collisions,
            "exact_registry_match_count": len(reviewed) - len(unresolved),
            "identity_review_required_count": len(unresolved),
            "candidates": reviewed,
            "identity_review_required": unresolved,
        }

    counts = Counter(row.get("boundary_mode") or "missing" for row in rows)
    return {
        "diagnostic_schema": 1,
        "mode": "read_only_no_identity_allocation",
        "catalog_path": str(catalog_path),
        "catalog_observation_count": len(rows),
        "catalog_unique_portal_id_count": len({
            str(row.get("area_portal_id") or "") for row in rows
            if row.get("area_portal_id")
        }),
        "boundary_mode_counts": dict(sorted(counts.items())),
        "requested_portal_ids": sorted(requested),
        "target_observation_count": len(observations),
        "target_observations": target_results,
        "pilot_sample_review": pilot_report,
        "missing_requested_portal_ids": sorted(
            requested - {str(row.get("area_portal_id") or "") for row in observations}
        ),
        "registry_schema_version": registry.get("schema_version"),
        "registry_area_count": len(registry.get("areas", [])),
        "identity_allocations": 0,
        "registry_writes": 0,
        "statistics_downloads": 0,
        "snapshot_writes": 0,
        "interpretation": (
            "Fingerprint matches are review candidates only. This diagnostic never "
            "assigns IDs, merges entities, changes the registry, downloads statistics, "
            "or writes snapshots."
        ),
    }



def review_regional_expansion(catalog_path: Path, registry_path: Path) -> dict:
    """Compare the fixed 30-area baseline to a 60-area proposal, offline only."""
    baseline = diagnose(catalog_path, registry_path, [], include_pilot_sample=True,
                        areas_per_county=5)["pilot_sample_review"]
    expanded = diagnose(catalog_path, registry_path, [], include_pilot_sample=True,
                        areas_per_county=10)["pilot_sample_review"]
    registry = load_registry(registry_path)

    def by_id(sample: dict) -> dict:
        return {item["observation"]["area_portal_id"]: item for item in sample["candidates"]}

    old, new = by_id(baseline), by_id(expanded)
    registered = set(registry)
    retained = set(old) & set(new)
    additions = set(new) - set(old)
    county_counts = Counter(item["observation"]["county"] for item in new.values())
    blockers = []
    if len(registered) != 30 or set(old) != registered or baseline["identity_review_required_count"]:
        blockers.append("baseline_registry_not_exact_30")
    if len(old) != 30 or len(new) != 60 or any(county_counts[c] != 10 for c in DEFAULT_COUNTIES):
        blockers.append("incomplete_county_coverage")
    if retained != set(old) or len(additions) != 30:
        blockers.append("baseline_not_retained")
    if baseline["portal_id_collisions"] or expanded["portal_id_collisions"]:
        blockers.append("portal_id_collision")
    if expanded["identity_review_required_count"]:
        blockers.append("identity_review_required")
    # A local catalogue never establishes source limits, fresh selection or rights.
    blockers.extend(["fresh_selector_evidence_required", "provider_load_review_required"])
    return {
        "mode": "offline_expansion_review_only",
        "baseline_count": len(old),
        "proposed_count": len(new),
        "retained_count": len(retained),
        "addition_count": len(additions),
        "county_counts": dict(sorted(county_counts.items())),
        "missing_baseline_portal_ids": sorted(set(old) - set(new)),
        "missing_registered_portal_ids": sorted(registered - set(new)),
        "new_candidates": [new[k] for k in sorted(additions)],
        "blockers": blockers,
        "activation_allowed": False,
        "identity_allocations": 0,
        "registry_writes": 0,
        "statistics_downloads": 0,
        "snapshot_writes": 0,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=Path("data/national_area_catalog/national_area_catalog.csv"))
    parser.add_argument("--registry", type=Path, default=Path("data/regional_area_identity_registry.json"))
    parser.add_argument("--portal-id", action="append", default=[])
    parser.add_argument("--expansion-review", action="store_true", help="Compare the fixed 30 and 60 area samples offline; never activates collection")
    parser.add_argument("--pilot-sample", action="store_true", help="Review the exact bounded sample selected by the daily pilot")
    parser.add_argument("--county", action="append", dest="counties")
    parser.add_argument("--min-end-year", type=int, default=2026)
    parser.add_argument("--areas-per-county", type=int, default=5)
    parser.add_argument("--out", type=Path, default=Path("out/area-identity-diagnostic.json"))
    args = parser.parse_args()
    if not args.portal_id and not args.pilot_sample and not args.expansion_review:
        parser.error("provide --portal-id, --pilot-sample or --expansion-review")
    report = diagnose(
        args.catalog, args.registry, args.portal_id,
        include_pilot_sample=args.pilot_sample,
        counties=args.counties,
        min_end_year=args.min_end_year,
        areas_per_county=args.areas_per_county,
    )
    if args.expansion_review:
        report["regional_expansion_review"] = review_regional_expansion(args.catalog, args.registry)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    # An absent requested portal ID is a valid diagnostic finding, not a CLI failure.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

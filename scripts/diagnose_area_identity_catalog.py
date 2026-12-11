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
)


def diagnose(catalog_path: Path, registry_path: Path, portal_ids: list[str]) -> dict:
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
        matches = find_identity_candidates(candidate, registry)
        exact = by_portal.get(str(row.get("area_portal_id") or ""))
        target_results.append({
            "observation": candidate,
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
            "review_status": (
                "exact_registry_match" if exact else
                "unique_fingerprint_candidate_review_required" if len(matches) == 1 else
                "ambiguous_fingerprint_review_required" if len(matches) > 1 else
                "no_registry_match_review_required"
            ),
        })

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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=Path("data/national_area_catalog/national_area_catalog.csv"))
    parser.add_argument("--registry", type=Path, default=Path("data/regional_area_identity_registry.json"))
    parser.add_argument("--portal-id", action="append", required=True)
    parser.add_argument("--out", type=Path, default=Path("out/area-identity-diagnostic.json"))
    args = parser.parse_args()
    report = diagnose(args.catalog, args.registry, args.portal_id)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    # An absent requested portal ID is a valid diagnostic finding, not a CLI failure.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

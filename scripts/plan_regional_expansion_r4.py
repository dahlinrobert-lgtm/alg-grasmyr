#!/usr/bin/env python3
"""Offline review only: retained six-county selector + national archive + baseline."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
from datetime import date, timedelta
import hashlib
import json
from pathlib import Path
import zipfile

from scripts.area_identity import candidate_area_key, identity_fingerprint, load_registry
from scripts.audit_national_ajo_coverage import audit, display_id, SEASON
from scripts.compare_national_ajo_snapshots import load_snapshot
from scripts.diagnose_area_identity_catalog import diagnose
from scripts.run_geographic_pilot import DEFAULT_COUNTIES, select_candidates

RUN = 52791671845
ARTIFACT = 18259285718
SOURCE_HEAD = "915c83917b02b771221d66d89153bf0905a97a19"
ZIP_BYTES = 15416790
ZIP_SHA = "5e7b5358f378116df42e3ea47aacb21a30e018d9e79e318f5b4128bb62bb55b0"
DAY = "2026-12-31"
SELECTOR_DAY = "2026-12-30"
CAT = "data/national_area_catalog/national_area_catalog.csv"
REG = "data/regional_area_identity_registry.json"
DASH = "data/regional_pilot_dashboard.json"
FIELDS = ("county", "county_portal_value", "afo_name", "afo_portal_value",
          "boundary_mode", "from_year", "to_year", "area_portal_id",
          "area_display_id", "area_name", "area_label_raw")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, delimiter=";")
        require(set(FIELDS) <= set(reader.fieldnames or []), "selector columns missing")
        return list(reader)


def current_index(rows):
    by_id = defaultdict(list)
    for row in rows:
        if row["boundary_mode"] == "current" and row["from_year"] == row["to_year"] == SEASON:
            by_id[row["area_portal_id"]].append(row)
    return by_id


def extract_selector(zpath, out, *, expected_bytes=ZIP_BYTES, expected_sha=ZIP_SHA):
    require(zpath.stat().st_size == expected_bytes and sha(zpath) == expected_sha,
            "artifact length or digest mismatch")
    with zipfile.ZipFile(zpath) as z:
        by_name = defaultdict(list)
        for entry in z.infolist():
            by_name[entry.filename].append(entry)
        # Exact paths only; historical snapshots are not extracted.
        paths = (CAT, CAT.removesuffix(".csv") + ".json")
        for path in paths:
            require(len(by_name[path]) == 1, f"missing/duplicate artifact member {path}")
            entry = by_name[path][0]
            require(not entry.is_dir() and entry.file_size <= 2_000_000, "selector member over cap")
            raw = z.read(entry)
            require(len(raw) == entry.file_size, "selector length mismatch")
            dest = out / Path(path).name
            with dest.open("xb") as f:
                f.write(raw)
    return out / Path(CAT).name


def verify_selector(path):
    rows = read_rows(path)
    meta = json.loads(path.with_suffix(".json").read_bytes())
    scope = meta.get("county_audit", {})
    require(str(meta.get("report_id")) == "4" and meta.get("errors") == [],
            "selector report or errors invalid")
    require(meta.get("catalogued_at_utc", "")[:10] == SELECTOR_DAY, "unexpected selector date")
    require(scope.get("scope") == "filtered" and
            set(scope.get("seen_counties", [])) == set(DEFAULT_COUNTIES) and
            {r["county"] for r in rows} == set(DEFAULT_COUNTIES), "selector county scope")
    require(meta.get("area_observations") == len(rows) and
            meta.get("unique_portal_area_ids") == len({r["area_portal_id"] for r in rows}),
            "selector observation count mismatch")
    coverage = Counter((r["county"], r["afo_name"], r["afo_portal_value"],
                        r["boundary_mode"], r["from_year"], r["to_year"]) for r in rows)
    declared = {}
    for r in meta.get("county_afo_coverage", []):
        key = (r["county"], r["afo"], r["afo_id"], r["boundary_mode"], r["from_year"], r["to_year"])
        require(key not in declared, "duplicate coverage declaration")
        declared[key] = r["area_count"]
    require(dict(coverage) == {k:v for k,v in declared.items() if v},
            "selector coverage count mismatch")
    return rows


def partition(catalog, counties=DEFAULT_COUNTIES, per_group=5):
    """Reuse exact production selection; four nested same-county groups."""
    groups = []
    previous = set()
    for stage in range(1, 5):
        chosen, missing, collisions = select_candidates(
            catalog, list(counties), min_end_year=2026, areas_per_county=stage * per_group)
        ids = {x["area_portal_id"] for x in chosen}
        require(not missing and not collisions and len(ids) == len(chosen)
                and previous <= ids and len(ids) == stage * per_group * len(counties),
                "selector incomplete, collision or non-nested scope")
        members = [r for r in chosen if r["area_portal_id"] not in previous]
        require(Counter(r["county"] for r in members) ==
                Counter({c: per_group for c in counties}), "uneven group")
        groups.append(members)
        previous = ids
    return groups


def baseline_check(groups, registry_path, dash_path):
    registry = load_registry(registry_path)
    dash = json.loads(dash_path.read_bytes())
    members = {r["area_portal_id"] for r in groups[0]}
    areas = dash["areas"]
    require(dash["latest_snapshot_date"] == SELECTOR_DAY and
            dash["area_count"] == dash["areas_with_latest_snapshot"] == 30 and
            len(areas) == 30 and {str(x["area_id"]) for x in areas} == members == set(registry),
            "baseline membership differs from frozen registry/dashboard")
    dates = {(date(2026, 12, 15) + timedelta(days=i)).isoformat() for i in range(16)}
    for x in areas:
        reg = registry[str(x["area_id"])]
        require(x["area_uid"] == reg["area_uid"] and x["area_key"] == reg["area_key"],
                "baseline stable identity mismatch")
        require(dates <= {y["date"] for y in x["snapshots"]}, "baseline dates incomplete")
    return registry


def compare_candidate(row, recent, national, archive_summary, fingerprints, keys, registry_keys, diagnostic, group):
    pid = row["area_portal_id"]
    issues = []
    if len(recent[pid]) != 1 or len(national[pid]) != 1:
        issues.append("duplicate_or_missing_selector_identity")
    else:
        changes = [k for k in FIELDS if row[k] != national[pid][0][k]]
        if changes:
            issues.append("observed_selector_fields_differ")
    changes = [k for k in FIELDS if len(national[pid]) == 1 and row[k] != national[pid][0][k]]
    if row["from_year"] != SEASON or row["to_year"] != SEASON or not row["area_display_id"]:
        issues.append("season_or_display_missing")
    fp = identity_fingerprint(row)
    key = candidate_area_key(row)
    if not fp or len(fingerprints[fp]) != 1 or len(keys[key]) != 1:
        issues.append("ambiguous_recent_identity_or_key")
    if group > 1 and (key in registry_keys or diagnostic["review_status"] != "no_registry_match_review_required"):
        issues.append("existing_identity_or_alias_requires_review")
    if group == 1 and diagnostic["review_status"] != "exact_registry_match":
        issues.append("baseline_resolution_not_exact")
    if pid in archive_summary["bad"] or pid not in archive_summary.get("observations", {}):
        issues.append("report3_membership_or_scope_mismatch")
    evidence = archive_summary.get("observations", {}).get(pid)
    if evidence and any(str(row[k]) != str(evidence[k]) for k in ("county", "county_portal_value", "afo_portal_value")):
        issues.append("report3_scope_differs_from_retained_selector")
    if evidence and row["area_display_id"] != evidence["area_display_id"]:
        issues.append("report3_display_difference_preserved")
    return {"group": group, "portal_id": pid, "candidate": {k: row[k] for k in FIELDS},
            "identity_fingerprint": fp, "candidate_area_key": key,
            "selector_changed_fields": changes, "registry_review_status": diagnostic["review_status"],
            "fingerprint_matches": diagnostic["fingerprint_matches"],
            "report3_evidence": evidence,
            "issues": issues, "review_status": "REVIEW_REQUIRED" if issues else "CORROBORATED_NOT_APPROVED",
            "identity_approved": False}


def plan(root, retained):
    recent_rows = verify_selector(retained)
    groups = partition(retained)
    old_groups = partition(root / CAT)
    registry = baseline_check(groups, root / REG, root / DASH)
    national = current_index(read_rows(root / CAT))
    recent = current_index(recent_rows)
    national_audit = audit(root, DAY)
    require(national_audit["exact_portal_id_membership"], "national archive membership not exact")
    mismatches = national_audit["scope_or_display_mismatches"]
    bad = {x["portal_id"] for x in mismatches if x["fields"] != ["area_display_id"]}
    bad |= {x["portal_id"] for x in national_audit["row_season_mismatches"]}
    observations = {}
    selected_ids = {row["area_portal_id"] for group in groups for row in group}
    for afo in national_audit["afo_snapshot_sha256"]:
        path = root / "data/national_afo_snapshots" / afo / f"{DAY}.json"
        loaded = load_snapshot(path, DAY, afo)
        meta = loaded["metadata"]
        for pid, row in loaded["rows"].items():
            if pid in selected_ids:
                require(pid not in observations, "duplicate report3 ID")
                observations[pid] = {"afo_id": afo, "county": meta["county"],
                    "county_portal_value": meta["county_portal_value"],
                    "afo_portal_value": meta["afo_portal_value"],
                    "area_display_id": display_id(row["AfoName"]),
                    "raw_display": row["AfoName"], "reported_name": row.get("AjoName"),
                    "snapshot_sha256": national_audit["afo_snapshot_sha256"][afo]}
    diagnostic = diagnose(retained, root / REG, [], include_pilot_sample=True,
                          areas_per_county=20)["pilot_sample_review"]
    diag = {x["observation"]["area_portal_id"]:x for x in diagnostic["candidates"]}
    fingerprints, keys = defaultdict(set), defaultdict(set)
    for pid, values in recent.items():
        for row in values:
            fingerprints[identity_fingerprint(row)].add(pid)
            keys[candidate_area_key(row)].add(pid)
    registry_keys = {x["area_key"] for x in registry.values()}
    rows = [compare_candidate(row, recent, national, {"bad":bad,"observations":observations},
                              fingerprints, keys, registry_keys, diag[row["area_portal_id"]], i)
            for i, group in enumerate(groups, 1) for row in group]
    planned = {r["portal_id"] for r in rows}
    previous = {r["area_portal_id"] for group in old_groups for r in group}
    return {"mode":"OFFLINE_REVIEW_ONLY", "snapshot_day":DAY, "selector_day":SELECTOR_DAY,
            "source_run":RUN, "source_artifact":ARTIFACT, "source_head":SOURCE_HEAD,
            "selector_sha256":sha(retained), "selector_metadata_sha256":sha(retained.with_suffix(".json")),
            "national_catalogue_sha256":sha(root / CAT), "registry_sha256":sha(root / REG),
            "baseline_dashboard_sha256":sha(root / DASH),
            "report3_afo_count":national_audit["afo_count"], "report3_area_count":national_audit["archive_row_count"],
            "report3_snapshot_sha256":national_audit["afo_snapshot_sha256"],
            "group_sizes":[len(g) for g in groups], "baseline_days":16,
            "retained_baseline":30, "new_candidates":90,
            "group_differences_against_committed":[len({r["area_portal_id"] for r in a} ^ {r["area_portal_id"] for r in b}) for a,b in zip(groups,old_groups)],
            "new_vs_committed":sorted(planned-previous), "missing_vs_committed":sorted(previous-planned),
            "new_candidate_status":dict(Counter(r["review_status"] for r in rows if r["group"]>1)),
            "new_candidate_issues":dict(Counter(issue for r in rows if r["group"]>1 for issue in r["issues"])),
            "baseline_issues":dict(Counter(issue for r in rows if r["group"]==1 for issue in r["issues"])),
            "rows":rows, "activation_allowed":False, "identity_allocations":0,
            "provider_capacity_confirmed":False, "source_requests":0,
            "registry_writes":0, "archive_writes":0,
            "blockers":["individual_identity_approval","provider_load_rights_budget",
                        "durable_partition_recovery","explicit_owner_activation"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--artifact", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    require(not args.out.resolve().is_relative_to((args.root / "data").resolve()), "out inside source data")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        retained = extract_selector(args.artifact, Path(tmp))
        result = plan(args.root, retained)
    with args.out.open("x", encoding="utf-8") as f:
        json.dump(result,f,ensure_ascii=False,indent=2)
        f.write("\n")
    print(json.dumps({k:v for k,v in result.items() if k not in ("rows","report3_snapshot_sha256")}, ensure_ascii=False))


if __name__ == "__main__":
    main()

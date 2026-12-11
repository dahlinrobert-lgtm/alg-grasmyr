#!/usr/bin/env python3
"""Versioned identity attributes and numeric surrogate codes for Älgdata areas.

This module is deliberately additive: it does not alter the v1 registry or the
daily pilot. Missing attribute values use code 0 plus an explicit status; 0 is
never an area identity and never proves that two areas are the same entity.
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_V1 = ROOT / "data" / "regional_area_identity_registry.json"
DEFAULT_OUTPUT = ROOT / "data" / "regional_area_identity_registry_v2.preview.json"
UID_RE = re.compile(r"^ALG-AREA-(\d{6})$")

DIMENSIONS = ("county", "afo_name", "area_type", "official_display_id", "area_name")
MISSING_CODE = 0
MISSING_STATUSES = {"not_reported", "not_applicable", "unresolved"}


def normalize(value: Any) -> str:
    """Normalize text for comparison, without discarding meaningful digits."""
    if value is None:
        return ""
    text = unicodedata.normalize("NFKC", str(value))
    return " ".join(text.strip().casefold().split())


def migrate_v1_registry(payload: dict) -> dict:
    """Create an in-memory v2 representation while preserving every existing UID."""
    if payload.get("schema_version") != 1 or not isinstance(payload.get("areas"), list):
        raise ValueError("expected a schema_version=1 registry")
    values: dict[str, set[str]] = {dimension: set() for dimension in DIMENSIONS}
    for area in payload["areas"]:
        source = area.get("source_identifiers") or {}
        candidates = {
            "county": area.get("county"),
            "afo_name": area.get("afo_name"),
            "area_type": area.get("area_type"),
            "official_display_id": source.get("official_display_id"),
            "area_name": area.get("area_name"),
        }
        for dimension, value in candidates.items():
            if normalize(value):
                values[dimension].add(normalize(value))

    # Initial codes are deterministic for the one-time migration. Thereafter
    # codes are append-only and must never be regenerated from sorted values.
    codebooks = {
        dimension: {value: index for index, value in enumerate(sorted(items), start=1)}
        for dimension, items in values.items()
    }
    migrated = []
    for old in payload["areas"]:
        source = dict(old.get("source_identifiers") or {})
        attrs = {
            "county": old.get("county"),
            "afo_name": old.get("afo_name"),
            "area_type": old.get("area_type"),
            "official_display_id": source.get("official_display_id"),
            "area_name": old.get("area_name"),
        }
        codes, statuses = encode_attributes(attrs, codebooks)
        uid = str(old.get("area_uid", ""))
        match = UID_RE.fullmatch(uid)
        if not match:
            raise ValueError(f"invalid existing area_uid: {uid!r}")
        record = dict(old)
        record["area_id"] = int(match.group(1))
        record["attribute_codes"] = codes
        record["attribute_status"] = statuses
        record["identity_fingerprint"] = identity_fingerprint(attrs, codes, statuses)
        record.setdefault("aliases", [])
        record.setdefault("boundary_versions", [])
        migrated.append(record)

    return {
        "schema_version": 2,
        "registry_id": payload.get("registry_id", "algdata-regional-area-identities"),
        "migration": {
            "from_schema_version": 1,
            "source_area_count": len(migrated),
            "preserved_existing_area_uids": True,
            "numeric_missing_code": MISSING_CODE,
            "code_assignment": "deterministic initial migration; append-only thereafter",
        },
        "identity_policy": {
            "area_id": "repository-assigned positive integer; immutable and never reused",
            "area_uid": "ALG-AREA-NNNNNN compatibility identifier; preserve existing values",
            "missing_attribute_code": 0,
            "missing_attribute_status": "explicit status is mandatory; code 0 is not an identity",
            "fingerprint": "candidate-generation aid only; never sole proof of identity",
            "automatic_creation": "new identities require explicit review approval",
            "geography": "boundary versions and split/merge lineage remain separate from entity identity",
        },
        "attribute_codebooks": {
            dimension: {"0": {"value": None, "status": "not_reported"}, **{
                str(code): {"value": value, "status": "observed"}
                for value, code in mapping.items()
            }}
            for dimension, mapping in codebooks.items()
        },
        "areas": migrated,
    }


def encode_attributes(
    attributes: dict,
    codebooks: dict[str, dict[str, int]],
    *,
    allocate: bool = False,
    statuses: dict[str, str] | None = None,
) -> tuple[dict[str, int], dict[str, str]]:
    """Encode attributes. Missing/unresolved values always map to 0, not a guessed value."""
    supplied_statuses = statuses or {}
    codes: dict[str, int] = {}
    result_statuses: dict[str, str] = {}
    for dimension in DIMENSIONS:
        value = attributes.get(dimension)
        normalized = normalize(value)
        status = supplied_statuses.get(dimension)
        if status in MISSING_STATUSES or not normalized:
            codes[dimension] = MISSING_CODE
            result_statuses[dimension] = status or "not_reported"
            continue
        mapping = codebooks.setdefault(dimension, {})
        if normalized not in mapping:
            if not allocate:
                raise KeyError(f"unregistered attribute value for {dimension}: {value!r}")
            mapping[normalized] = max(mapping.values(), default=0) + 1
        codes[dimension] = int(mapping[normalized])
        result_statuses[dimension] = "observed"
    return codes, result_statuses


def identity_fingerprint(
    attributes: dict,
    codes: dict[str, int],
    statuses: dict[str, str],
) -> str:
    """Stable candidate fingerprint; incomplete fingerprints are not identity assertions."""
    payload = {
        "normalized_attributes": {key: normalize(attributes.get(key)) for key in DIMENSIONS},
        "attribute_codes": {key: int(codes.get(key, 0)) for key in DIMENSIONS},
        "attribute_status": {key: statuses.get(key, "not_reported") for key in DIMENSIONS},
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def next_area_id(registry: dict) -> int:
    """Return next positive integer; retired IDs remain occupied and are never reused."""
    used = []
    for area in registry.get("areas", []):
        if isinstance(area.get("area_id"), int):
            used.append(area["area_id"])
        else:
            match = UID_RE.fullmatch(str(area.get("area_uid", "")))
            if match:
                used.append(int(match.group(1)))
    return max(used, default=0) + 1


def propose_identity(candidate: dict, registry: dict) -> dict:
    """Create a review proposal, not a persisted identity or a live-pilot assignment."""
    codebooks = {
        dimension: {
            normalize(item["value"]): int(code)
            for code, item in registry.get("attribute_codebooks", {}).get(dimension, {}).items()
            if str(code).isdigit() and int(code) > 0 and item.get("value") is not None
        }
        for dimension in DIMENSIONS
    }
    attrs = {
        "county": candidate.get("county"),
        "afo_name": candidate.get("afo_name"),
        "area_type": candidate.get("area_type"),
        "official_display_id": candidate.get("area_display_id") or candidate.get("official_display_id"),
        "area_name": candidate.get("area_name"),
    }
    codes, statuses = encode_attributes(attrs, codebooks, allocate=True)
    fingerprint = identity_fingerprint(attrs, codes, statuses)
    # A display identifier or a full descriptive tuple is needed even to offer
    # a candidate match. Missing fields are ignored, never treated as equal.
    strong = bool(normalize(attrs["official_display_id"])) or all(
        normalize(attrs[key]) for key in ("county", "afo_name", "area_name")
    )
    matches = []
    if strong:
        for area in registry.get("areas", []):
            existing = {
                "county": area.get("county"),
                "afo_name": area.get("afo_name"),
                "area_type": area.get("area_type"),
                "official_display_id": (area.get("source_identifiers") or {}).get("official_display_id"),
                "area_name": area.get("area_name"),
            }
            # Compare only observed candidate fields; missing values cannot
            # create a match. At least the display ID or full descriptive tuple
            # must be present in the candidate.
            if all(
                not normalize(attrs[key]) or normalize(attrs[key]) == normalize(existing[key])
                for key in DIMENSIONS
            ):
                if normalize(attrs["official_display_id"]) or all(
                    normalize(attrs[key]) and normalize(existing[key])
                    for key in ("county", "afo_name", "area_name")
                ):
                    matches.append(area.get("area_uid"))
    return {
        "proposal_status": "candidate_match_review" if len(matches) == 1 else (
            "ambiguous_match_review" if len(matches) > 1 else "new_identity_review_required"
        ),
        "candidate_area_uids": sorted(set(matches)),
        "suggested_area_id": next_area_id(registry) if not matches else None,
        "attribute_codes": codes,
        "attribute_status": statuses,
        "identity_fingerprint": fingerprint,
        "identity_fingerprint_is_identity_proof": False,
        "requires_explicit_approval": True,
    }


def write_migration_preview(source: Path = DEFAULT_V1, output: Path = DEFAULT_OUTPUT) -> dict:
    payload = json.loads(source.read_text(encoding="utf-8"))
    migrated = migrate_v1_registry(payload)
    output.write_text(json.dumps(migrated, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {
        "source_area_count": len(payload["areas"]),
        "migrated_area_count": len(migrated["areas"]),
        "preserved_area_uids": [area["area_uid"] for area in migrated["areas"]],
        "output": str(output),
    }


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_V1)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    print(json.dumps(write_migration_preview(args.source, args.output), ensure_ascii=False, indent=2))

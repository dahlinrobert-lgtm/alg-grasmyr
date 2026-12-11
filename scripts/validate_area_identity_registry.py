#!/usr/bin/env python3
"""Validate the repository-owned regional Älgdata area identity registry."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REGISTRY = ROOT / "data" / "regional_area_identity_registry.json"
UID_RE = re.compile(r"^ALG-AREA-\d{6}$")


def validate_registry(payload: dict) -> list[str]:
    errors: list[str] = []
    schema_version = payload.get("schema_version")
    if schema_version not in {1, 2}:
        errors.append("unsupported schema_version")
    areas = payload.get("areas")
    if not isinstance(areas, list) or not areas:
        return errors + ["areas must be a non-empty list"]

    seen_uid: set[str] = set()
    seen_key: set[str] = set()
    seen_portal: set[str] = set()
    seen_alias_portal: set[str] = set()
    seen_area_id: set[int] = set()
    max_area_id = 0
    for index, area in enumerate(areas):
        prefix = f"areas[{index}]"
        if not isinstance(area, dict):
            errors.append(f"{prefix} must be an object")
            continue
        uid = str(area.get("area_uid", ""))
        key = str(area.get("area_key", ""))
        source_ids = area.get("source_identifiers") or {}
        portal_value = source_ids.get("portal_area_id")
        portal_id = str(portal_value or "")
        display_id = source_ids.get("official_display_id")
        if not UID_RE.fullmatch(uid):
            errors.append(f"{prefix}: invalid area_uid {uid!r}")
        if uid in seen_uid:
            errors.append(f"{prefix}: duplicate area_uid {uid}")
        seen_uid.add(uid)
        if not key:
            errors.append(f"{prefix}: missing legacy area_key")
        elif key in seen_key:
            errors.append(f"{prefix}: duplicate area_key {key}")
        seen_key.add(key)
        if portal_id:
            if not portal_id.isdigit():
                errors.append(f"{prefix}: portal_area_id must contain digits or be null")
            elif portal_id in seen_portal or portal_id in seen_alias_portal:
                errors.append(f"{prefix}: duplicate current portal_area_id {portal_id}")
            seen_portal.add(portal_id)
        aliases = area.get("aliases") or []
        if not isinstance(aliases, list):
            errors.append(f"{prefix}: aliases must be a list")
            aliases = []
        for alias_index, alias in enumerate(aliases):
            alias_prefix = f"{prefix}.aliases[{alias_index}]"
            if not isinstance(alias, dict):
                errors.append(f"{alias_prefix}: alias must be an object")
                continue
            alias_id = str(alias.get("portal_area_id") or "")
            if not alias_id.isdigit():
                errors.append(f"{alias_prefix}: portal_area_id must contain digits")
            if alias_id and (alias_id in seen_portal or alias_id in seen_alias_portal):
                errors.append(f"{alias_prefix}: duplicate portal ID across primary IDs/aliases: {alias_id}")
            if alias_id:
                seen_alias_portal.add(alias_id)
            if alias.get("status") not in {"approved", "retired"}:
                errors.append(f"{alias_prefix}: status must be approved or retired")
            if not str(alias.get("evidence") or "").strip():
                errors.append(f"{alias_prefix}: evidence is required")
            if not str(alias.get("approval_ref") or "").strip():
                errors.append(f"{alias_prefix}: approval_ref is required")
        if display_id is not None and not str(display_id).strip():
            errors.append(f"{prefix}: official_display_id must be null or non-empty")
        if area.get("identity_status") not in {"provisional", "verified", "retired"}:
            errors.append(f"{prefix}: invalid identity_status")
        if area.get("boundary_mode") not in {"current", "historical", "unknown"}:
            errors.append(f"{prefix}: invalid boundary_mode")
        if area.get("area_name_status") not in {"observed_name", "unresolved_or_identifier_fallback", "unknown"}:
            errors.append(f"{prefix}: invalid area_name_status")
        if schema_version == 2:
            area_id = area.get("area_id")
            if not isinstance(area_id, int) or isinstance(area_id, bool) or area_id < 1:
                errors.append(f"{prefix}: area_id must be a positive integer")
            elif area_id in seen_area_id:
                errors.append(f"{prefix}: duplicate area_id {area_id}")
            else:
                seen_area_id.add(area_id)
                max_area_id = max(max_area_id, area_id)
            missing_codes = area.get("missing_attribute_codes", {})
            if not isinstance(missing_codes, dict):
                errors.append(f"{prefix}: missing_attribute_codes must be an object")
            elif any(value != 0 for value in missing_codes.values()):
                errors.append(f"{prefix}: missing attribute sentinel code must be 0")
    if schema_version == 2:
        next_id = payload.get("next_area_id")
        if not isinstance(next_id, int) or next_id <= max_area_id:
            errors.append("next_area_id must be an integer greater than every assigned area_id")
        if payload.get("identity_policy", {}).get("missing_attribute_code") != 0:
            errors.append("identity_policy.missing_attribute_code must be 0")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)
    args = parser.parse_args()
    try:
        payload = json.loads(args.registry.read_text(encoding="utf-8"))
    except Exception as exc:
        print(json.dumps({"valid": False, "errors": [f"cannot read registry: {exc}"]}, ensure_ascii=False))
        return 1
    errors = validate_registry(payload)
    print(json.dumps({
        "valid": not errors,
        "area_count": len(payload.get("areas", [])) if isinstance(payload.get("areas"), list) else 0,
        "unique_area_uid_count": len({x.get("area_uid") for x in payload.get("areas", []) if isinstance(x, dict)}),
        "unique_area_id_count": len({x.get("area_id") for x in payload.get("areas", []) if isinstance(x, dict) and x.get("area_id") is not None}),
        "next_area_id": payload.get("next_area_id"),
        "errors": errors,
    }, ensure_ascii=False, indent=2))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())

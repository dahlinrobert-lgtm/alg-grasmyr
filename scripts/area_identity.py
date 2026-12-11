#!/usr/bin/env python3
"""Resolve stable repository-owned IDs for known regional Älgdata entities."""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REGISTRY = ROOT / "data" / "regional_area_identity_registry.json"
UID_RE = re.compile(r"^ALG-AREA-\d{6}$")
MISSING_ATTRIBUTE_CODE = 0


def normalize_identity_value(value: object) -> str:
    """Normalize text for comparison without discarding meaningful letters/digits."""
    if value is None:
        return ""
    text = unicodedata.normalize("NFKC", str(value)).casefold().strip()
    text = re.sub(r"[\W_]+", " ", text, flags=re.UNICODE)
    return " ".join(text.split())


def candidate_area_key(candidate: dict) -> str:
    county = re.sub(r"[^a-z0-9]+", "-", str(candidate["county"]).casefold()).strip("-")
    display_id = str(candidate.get("area_display_id") or candidate["area_portal_id"])
    stable = re.sub(r"[^a-zA-Z0-9-]+", "-", display_id).strip("-").lower()
    return f"{county}-{stable}"


def identity_components(candidate: dict) -> dict | None:
    """Return a conservative, source-independent matching key.

    Official display ID is preferred. Without it, county + area type + observed
    area name is required. AFO, area, geometry and portal IDs are deliberately
    excluded because they can change or be missing.
    """
    county = normalize_identity_value(candidate.get("county"))
    display_id = normalize_identity_value(
        candidate.get("area_display_id")
        or (candidate.get("source_identifiers") or {}).get("official_display_id")
    )
    area_type = normalize_identity_value(candidate.get("area_type") or candidate.get("area_type_label"))
    area_name = normalize_identity_value(candidate.get("area_name"))
    if not county:
        return None
    if display_id:
        return {"county": county, "official_display_id": display_id}
    if area_type and area_name:
        return {"county": county, "area_type": area_type, "area_name": area_name}
    return None


def identity_fingerprint(candidate: dict) -> str | None:
    components = identity_components(candidate)
    if components is None:
        return None
    canonical = json.dumps(components, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _registry_area_fingerprint(area: dict) -> str | None:
    attrs = area.get("identity_attributes") or {}
    candidate = {
        "county": area.get("county") or attrs.get("county"),
        "area_display_id": (area.get("source_identifiers") or {}).get("official_display_id"),
        "area_type": attrs.get("area_type"),
        "area_name": area.get("area_name") or attrs.get("area_name"),
    }
    return identity_fingerprint(candidate)


def find_identity_candidates(candidate: dict, registry_payload: dict) -> list[dict]:
    """Find exact fingerprint matches; callers must review zero/multiple matches."""
    fingerprint = identity_fingerprint(candidate)
    if fingerprint is None:
        return []
    matches = [
        area for area in registry_payload.get("areas", [])
        if _registry_area_fingerprint(area) == fingerprint
    ]
    return matches


def next_area_id(registry_payload: dict) -> int:
    """Return the next monotonic numeric ID without mutating the registry."""
    used = [int(a["area_id"]) for a in registry_payload.get("areas", []) if a.get("area_id") is not None]
    configured = int(registry_payload.get("next_area_id", 1))
    return max(configured, max(used, default=0) + 1)


def build_identity_record(candidate: dict, registry_payload: dict, *, approved: bool = False) -> dict:
    """Build (but never persist) a new record after explicit identity approval.

    Missing optional attributes receive numeric sentinel 0 in missing_attribute_codes.
    The original attribute remains null/empty; sentinel 0 is not a guessed value.
    """
    if not approved:
        raise ValueError("new identity requires explicit review/approval")
    county = str(candidate.get("county") or "").strip()
    if not county:
        raise ValueError("county is required before assigning an area identity")
    portal_id = str(candidate.get("area_portal_id") or "").strip() or None
    if portal_id and any(
        str((area.get("source_identifiers") or {}).get("portal_area_id") or "") == portal_id
        for area in registry_payload.get("areas", [])
    ):
        raise ValueError(f"portal ID {portal_id!r} is already registered; do not allocate a new identity")
    existing_matches = find_identity_candidates(candidate, registry_payload)
    if existing_matches:
        raise ValueError(
            f"identity fingerprint already matches {len(existing_matches)} registered area(s); "
            "resolve/review the existing identity instead of allocating a new ID"
        )
    area_id = next_area_id(registry_payload)
    uid = f"ALG-AREA-{area_id:06d}"
    display_id = str(candidate.get("area_display_id") or "").strip() or None
    area_type = str(candidate.get("area_type") or candidate.get("area_type_label") or "").strip() or None
    area_name = str(candidate.get("area_name") or "").strip() or None
    afo_name = str(candidate.get("afo_name") or "").strip() or None
    attrs = {
        "county": county,
        "afo_name": afo_name,
        "area_type": area_type,
        "official_display_id": display_id,
        "area_name": area_name,
    }
    missing_codes = {
        key: MISSING_ATTRIBUTE_CODE
        for key, value in attrs.items()
        if value is None
    }
    key_suffix = display_id or area_name or f"unresolved-{area_id:06d}"
    county_slug = re.sub(r"[^a-z0-9]+", "-", county.casefold()).strip("-")
    record = {
        "area_id": area_id,
        "area_uid": uid,
        "area_key": f"{county_slug}-{re.sub(r'[^a-zA-Z0-9-]+', '-', key_suffix).strip('-').lower()}",
        "source_system": "lansstyrelsen_algdata",
        "source_identifiers": {
            "portal_area_id": portal_id,
            "official_display_id": display_id,
        },
        "identity_attributes": attrs,
        "missing_attribute_codes": missing_codes,
        "identity_fingerprint": identity_fingerprint(candidate),
        "area_name": area_name,
        "area_name_status": "observed_name" if area_name else "unknown",
        "county": county,
        "afo_name": afo_name,
        "boundary_mode": candidate.get("boundary_mode") or "unknown",
        "identity_status": "provisional",
        "first_observed_snapshot": candidate.get("snapshot_date"),
        "last_observed_snapshot": candidate.get("snapshot_date"),
        "aliases": [],
        "boundary_versions": [],
        "notes": "Repository-assigned identity. Missing attributes use sentinel code 0 and remain explicitly unknown; verify identity continuity and geography separately.",
    }
    return record


def load_registry(registry_path: Path | None = None) -> dict[str, dict]:
    path = registry_path or DEFAULT_REGISTRY
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("schema_version") not in {1, 2} or not isinstance(payload.get("areas"), list):
        raise ValueError(f"{path}: unsupported or malformed area identity registry")
    by_portal_id: dict[str, dict] = {}
    seen_uids: set[str] = set()
    seen_keys: set[str] = set()
    for area in payload["areas"]:
        uid = str(area.get("area_uid", ""))
        portal_id = str((area.get("source_identifiers") or {}).get("portal_area_id") or "")
        key = str(area.get("area_key", ""))
        if not UID_RE.fullmatch(uid):
            raise ValueError(f"{path}: invalid area_uid {uid!r}")
        if uid in seen_uids or (portal_id and portal_id in by_portal_id) or key in seen_keys:
            raise ValueError(f"{path}: duplicate identity key for {portal_id!r}")
        if portal_id:
            by_portal_id[portal_id] = area
        seen_uids.add(uid)
        seen_keys.add(key)
    return by_portal_id


def _portal_alias_matches(portal_id: str, registry_payload: dict) -> list[dict]:
    matches = []
    for area in registry_payload.get("areas", []):
        for alias in area.get("aliases") or []:
            if isinstance(alias, dict) and str(alias.get("portal_area_id") or "") == portal_id:
                matches.append((area, alias))
    return matches


def approve_portal_alias(
    candidate: dict,
    registry_payload: dict,
    *,
    approved: bool = False,
    evidence: str = "",
    approval_ref: str = "",
) -> dict:
    """Return a copied registry with a reviewed source portal ID attached as an alias.

    This is an explicit proposal/approval operation. It never writes a file.
    A unique normalized fingerprint is required; ambiguous or absent matches fail closed.
    """
    import copy

    if not approved:
        raise ValueError("portal alias requires explicit review/approval")
    portal_id = str(candidate.get("area_portal_id") or "").strip()
    if not portal_id or not portal_id.isdigit():
        raise ValueError("a non-empty numeric portal ID is required for an alias")
    if not evidence.strip() or not approval_ref.strip():
        raise ValueError("alias evidence and approval_ref are required")

    for area in registry_payload.get("areas", []):
        current = str((area.get("source_identifiers") or {}).get("portal_area_id") or "")
        if current == portal_id:
            raise ValueError(f"portal ID {portal_id!r} is already a primary identifier")
    existing_aliases = _portal_alias_matches(portal_id, registry_payload)
    if existing_aliases:
        raise ValueError(f"portal ID {portal_id!r} is already registered as an alias")

    matches = find_identity_candidates(candidate, registry_payload)
    if len(matches) != 1:
        raise ValueError(
            f"portal alias requires exactly one fingerprint match; found {len(matches)}"
        )
    area = matches[0]
    if normalize_identity_value(candidate.get("county")) != normalize_identity_value(area.get("county")):
        raise ValueError("candidate county differs from fingerprint-matched identity")
    registered_display = (area.get("source_identifiers") or {}).get("official_display_id")
    candidate_display = candidate.get("area_display_id")
    if registered_display and candidate_display and (
        normalize_identity_value(registered_display) != normalize_identity_value(candidate_display)
    ):
        raise ValueError("official display ID differs from fingerprint-matched identity")

    updated = copy.deepcopy(registry_payload)
    target = next(x for x in updated["areas"] if x.get("area_uid") == area.get("area_uid"))
    target.setdefault("aliases", []).append({
        "portal_area_id": portal_id,
        "source_system": candidate.get("source_system") or "lansstyrelsen_algdata",
        "valid_from": candidate.get("snapshot_date"),
        "valid_to": None,
        "status": "approved",
        "evidence": evidence.strip(),
        "approval_ref": approval_ref.strip(),
    })
    return updated


def resolve_candidate_identity(candidate: dict, registry_path: Path | None = None) -> dict:
    portal_id = str(candidate.get("area_portal_id") or candidate.get("area_id") or "").strip()
    registry_payload = json.loads((registry_path or DEFAULT_REGISTRY).read_text(encoding="utf-8"))
    registry = load_registry(registry_path)
    identity = registry.get(portal_id) if portal_id else None
    match_kind = "primary_portal_id" if identity else None

    if identity is None and portal_id:
        aliases = _portal_alias_matches(portal_id, registry_payload)
        approved_aliases = [(area, alias) for area, alias in aliases if alias.get("status") == "approved"]
        if len(approved_aliases) > 1:
            raise ValueError(f"{portal_id}: portal ID alias is ambiguous across registered identities")
        if len(approved_aliases) == 1:
            identity, _alias = approved_aliases[0]
            match_kind = "approved_portal_alias"
        elif aliases:
            raise ValueError(f"{portal_id}: portal ID alias exists but is not approved")
    if identity is None:
        if not portal_id:
            raise ValueError(
                "portal area ID is missing; fingerprint lookup may identify review candidates, "
                "but source selection requires a portal ID and explicit review"
            )
        raise ValueError(
            f"Unknown portal area ID {portal_id!r}; identity must be matched or reviewed before assignment."
        )

    if normalize_identity_value(candidate.get("county")) != normalize_identity_value(identity.get("county")):
        raise ValueError(f"{portal_id}: county differs from registered identity")
    candidate_display = str(candidate.get("area_display_id") or "").strip()
    registered_display = str((identity.get("source_identifiers") or {}).get("official_display_id") or "").strip()
    if candidate_display and registered_display and normalize_identity_value(candidate_display) != normalize_identity_value(registered_display):
        raise ValueError(
            f"{portal_id}: official display ID changed from {registered_display!r} "
            f"to {candidate_display!r}; review alias/identity continuity before proceeding"
        )
    if match_kind == "primary_portal_id" and candidate_display:
        computed_key = candidate_area_key(candidate)
        if computed_key != identity.get("area_key"):
            raise ValueError(
                f"{portal_id}: legacy area_key mismatch ({computed_key!r} != {identity.get('area_key')!r})"
            )
    if match_kind == "approved_portal_alias":
        if identity_fingerprint(candidate) != _registry_area_fingerprint(identity):
            raise ValueError(f"{portal_id}: approved alias fingerprint no longer matches registered identity")
    existing_uid = candidate.get("area_uid")
    if existing_uid and existing_uid != identity["area_uid"]:
        raise ValueError(f"{portal_id}: candidate area_uid conflicts with registry")
    return identity


def enrich_candidates(candidates: Iterable[dict], registry_path: Path | None = None) -> list[dict]:
    enriched = []
    seen_uids: set[str] = set()
    for candidate in candidates:
        identity = resolve_candidate_identity(candidate, registry_path)
        uid = identity["area_uid"]
        if uid in seen_uids:
            raise ValueError(f"duplicate area_uid in selected candidate set: {uid}")
        seen_uids.add(uid)
        enriched.append({**candidate, "area_uid": uid, "area_id": identity.get("area_id")})
    return enriched

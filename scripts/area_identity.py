#!/usr/bin/env python3
"""Resolve stable repository-owned IDs for known regional Älgdata entities."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REGISTRY = ROOT / "data" / "regional_area_identity_registry.json"
UID_RE = re.compile(r"^ALG-AREA-\d{6}$")


def candidate_area_key(candidate: dict) -> str:
    county = re.sub(r"[^a-z0-9]+", "-", str(candidate["county"]).casefold()).strip("-")
    display_id = str(candidate.get("area_display_id") or candidate["area_portal_id"])
    stable = re.sub(r"[^a-zA-Z0-9-]+", "-", display_id).strip("-").lower()
    return f"{county}-{stable}"


def load_registry(registry_path: Path | None = None) -> dict[str, dict]:
    path = registry_path or DEFAULT_REGISTRY
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("schema_version") != 1 or not isinstance(payload.get("areas"), list):
        raise ValueError(f"{path}: unsupported or malformed area identity registry")
    by_portal_id: dict[str, dict] = {}
    seen_uids: set[str] = set()
    seen_keys: set[str] = set()
    for area in payload["areas"]:
        uid = str(area.get("area_uid", ""))
        portal_id = str((area.get("source_identifiers") or {}).get("portal_area_id", ""))
        key = str(area.get("area_key", ""))
        if not UID_RE.fullmatch(uid):
            raise ValueError(f"{path}: invalid area_uid {uid!r}")
        if uid in seen_uids or portal_id in by_portal_id or not portal_id or key in seen_keys:
            raise ValueError(f"{path}: duplicate or missing identity key for {portal_id!r}")
        seen_uids.add(uid)
        seen_keys.add(key)
        by_portal_id[portal_id] = area
    return by_portal_id


def resolve_candidate_identity(candidate: dict, registry_path: Path | None = None) -> dict:
    portal_id = str(candidate.get("area_portal_id") or candidate.get("area_id") or "")
    registry = load_registry(registry_path)
    identity = registry.get(portal_id)
    if identity is None:
        raise ValueError(
            f"Unknown portal area ID {portal_id!r}; refusing to create or guess an area_uid. "
            "Review the entity and add it to the identity registry first."
        )
    if str(candidate.get("county", "")) != str(identity.get("county", "")):
        raise ValueError(f"{portal_id}: county differs from registered identity")
    candidate_display = str(candidate.get("area_display_id") or "").strip()
    registered_display = str((identity.get("source_identifiers") or {}).get("official_display_id") or "").strip()
    if candidate_display and registered_display and candidate_display != registered_display:
        raise ValueError(
            f"{portal_id}: official display ID changed from {registered_display!r} "
            f"to {candidate_display!r}; review alias/identity continuity before proceeding"
        )
    computed_key = candidate_area_key(candidate)
    if computed_key != identity.get("area_key"):
        raise ValueError(
            f"{portal_id}: legacy area_key mismatch ({computed_key!r} != {identity.get('area_key')!r})"
        )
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
        enriched.append({**candidate, "area_uid": uid})
    return enriched

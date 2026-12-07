# Regional Älgdata identity registry

## Purpose

The repository-owned `area_uid` is the durable identity used to connect observations for a tracked Älgdata reporting entity. It is independent of Länsstyrelsen's portal ID, official display ID, area name, county label, and the legacy storage key.

## Current baseline

`data/regional_area_identity_registry.json` contains the 30 entities present in the committed regional pilot dashboard baseline (latest snapshot 2026-12-06). The identifiers are assigned once in this repository and are not computed from source identifiers.

All 30 records initially have `identity_status: provisional`. This means the registry establishes a stable internal reference for the observed reporting entity; it does not certify legal continuity or unchanged geography.

## Identity rules

- Never regenerate or renumber an existing `area_uid`.
- Never derive `area_uid` from portal IDs, official IDs, names, county/AFO labels, or geometry.
- Keep `area_key` as a legacy storage/path key during migration. Do not silently rename existing snapshot folders.
- Treat portal IDs and official display IDs as source identifiers. If one changes, add a dated, evidenced alias/history entry; do not overwrite the old identifier.
- A missing name stays unresolved. Never interpret a trailing code suffix (for example `A`) as a name without source evidence.
- An `area_uid` identifies a reporting entity, not an immutable polygon. Store boundary versions separately.
- A verified split or merger creates new entity identities and explicit lineage links. Do not merge historical series based only on matching names, codes, or area totals.
- A missing portal selection or incomplete run is not evidence that an entity ceased to exist.

## Migration plan

This first step is additive: it introduces the registry and its validator without changing candidate selection, daily polling, archive paths, snapshots, dashboard output, or workflow configuration. A later reviewed change can attach `area_uid` to selected candidates and snapshot metadata while preserving every existing `area_key`.

## Validation

Run:

```bash
python scripts/validate_area_identity_registry.py
python -m unittest tests.test_area_identity_registry
```

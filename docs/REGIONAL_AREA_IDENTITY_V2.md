# Regional Älgdata identity model v2 (proposal)

## Scope and rollout

This is an additive v2 design for national scale-up. The existing v1 registry,
30 area UIDs, legacy `area_key` values, snapshot paths and daily pilot remain
unchanged until a separate migration review and approval. The v2 migration
script writes a preview file; it does not overwrite the source registry.

## Three distinct concepts

1. **Entity identity**: repository-owned, immutable positive integer
   `area_id`, exposed as the compatibility string `ALG-AREA-NNNNNN`.
   Existing IDs are preserved. IDs are never reused, including retired IDs.
2. **Attribute codes**: append-only numeric surrogate codes for dimensions such
   as county, AFO, area type, official display ID and area name.
3. **Source identifiers**: portal IDs and official identifiers are external,
   time-bounded identifiers. Keep aliases and evidence rather than replacing
   historical values.

An attribute code is not an entity ID. A change to an attribute code or value
must never change `area_id`.

## Missing and unresolved attributes

Each dimension uses numeric code `0` for a missing/unresolved value. The
corresponding `attribute_status` distinguishes at least:

- `not_reported`: source did not provide the value;
- `not_applicable`: the dimension does not apply;
- `unresolved`: a value may exist but has not been established;
- `observed`: a source-backed value is available.

Code 0 is shared by all missing values in that dimension. It is not a unique
placeholder for an area and must not be used to match two entities. When a
value later becomes known, allocate or reuse its dimension-specific code and
record the observation/effective date; preserve the entity ID.

## Composite matching and fingerprints

Normalize text conservatively (Unicode NFKC, case folding, whitespace
normalization). Do not remove digits or punctuation from official identifiers
without a source-specific rule. Generate a SHA-256 fingerprint from normalized
attributes, their numeric codes and statuses. The fingerprint is a candidate
lookup aid only, never proof of identity.

Matching order:

1. Exact current source identifier or a dated alias with evidence.
2. Exact official display identifier plus consistency checks.
3. Complete composite of county + AFO + area name (and area type when
   observed), with uniqueness check.
4. Geometry/area/boundary history as corroborating evidence, never as sole
   proof of continuity.
5. If no unique strong match exists, return review status. Do not silently
   create or merge a live identity.

Missing values are ignored for candidate comparisons, not treated as equal.
A candidate with only county known cannot match another entity merely because
both have missing AFO/name/type.

## New identity allocation

The next positive integer is max(existing IDs, including retired IDs) + 1.
Allocation occurs only after explicit identity approval. A proposed ID is not
persisted or attached to snapshots before approval. Existing IDs and legacy
storage keys remain untouched.

## Split, merger and boundary changes

An area UID identifies a reporting entity, not an immutable polygon. Store
dated boundary versions separately. Verified splits/mergers create new entity
IDs and explicit lineage links. Do not infer continuity from equal names,
area totals or similar geometries.

## Validation and rollout

Run:

```bash
python scripts/area_identity_v2.py --output /tmp/area-identity-v2-preview.json
python -m unittest tests.test_area_identity_v2
```

Review the preview for 30/30 preserved UIDs, unique numeric IDs, codebook
stability and missing-value statuses. Only then consider a separately
reviewed schema migration and integration into the daily pilot.

## Current catalog observation

The committed national catalog snapshot inspected during design contains 6,478
rows and no blank values in county, AFO, portal ID, official display ID or area
name. Portal ID `719375` is not present in that catalog snapshot. This does
not explain which runtime catalog supplied the failing candidate; that source
provenance must be checked separately. The v2 model nevertheless supports
missing fields for future sources and partial observations.

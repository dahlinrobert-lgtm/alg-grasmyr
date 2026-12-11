# Regional Älgdata identity model v2

## Scope and rollout

The v2 identity model is implemented additively in this PR. It preserves all 30
existing repository-owned identifiers and legacy storage keys. The daily pilot
remains strict: unknown or changed source identifiers are not silently inserted
into the registry or snapshots.

## Three distinct concepts

1. **Entity identity**: permanent repository-owned positive integer
   `area_id`, with compatibility identifier `ALG-AREA-NNNNNN`. Existing
   values 1–30 are retained; future IDs are monotonic and never reused.
2. **Identity fingerprint**: a normalized candidate lookup key, not an ID and
   not proof of legal or geographic continuity.
3. **Source attributes and identifiers**: portal ID, official display ID,
   county, AFO, area type, area name and geometry. These can be missing,
   corrected or time-dependent and must not redefine an existing entity ID.

## Numeric representation of missing attributes

For an optional attribute that is not available, the record keeps the actual
attribute null/empty and records numeric sentinel `0` in
`missing_attribute_codes`. The sentinel means only “unknown/not supplied”.
It is not a real value, not a unique area number and not evidence that two
areas are the same.

The permanent `area_id` is the unique numeric identifier for the area itself.
Do not allocate a different numeric code for each missing value: that would
invent information the source did not provide. If a missing attribute becomes
known later, update the observed attribute and its evidence/history while
preserving `area_id`.

## Matching policy

1. Exact known portal ID, with consistency checks.
2. If portal ID is missing or changed, normalized fingerprint candidate lookup:
   - preferred: county + official display ID;
   - fallback: county + area type + observed area name.
3. AFO, geometry and other mutable attributes are supporting evidence, not
   permanent fingerprint components.
4. Zero or multiple matches remain unresolved for review. A unique fingerprint
   may propose a candidate but cannot automatically merge identities.
5. If essential fields are missing, no fingerprint is produced. A new identity
   can be built only after explicit review approval, with missing attributes
   retaining sentinel code 0.

Normalization uses Unicode NFKC, case folding and conservative text
normalization. Do not remove meaningful digits or infer a name from a code
suffix.

## New identity allocation

The next ID is max(`next_area_id`, max(existing area IDs) + 1). Retired IDs
remain occupied. `build_identity_record` requires `approved=True` and only
builds a proposed record; it does not persist the registry. A reviewed registry
change is required before a new identity can enter the daily pilot.

## Boundary changes, splits and mergers

An area ID identifies a reporting entity, not an immutable polygon. Store dated
boundary versions separately. Verified splits and mergers create new IDs and
explicit lineage links. Do not infer continuity from equal names, area totals
or similar geometries.

## Validation

The PR CI runs the existing geographic-pilot tests and expanded identity
registry/integration tests. The schema validator accepts v1 and v2, validates
unique positive numeric IDs and ensures `next_area_id` is above all assigned
IDs.

## Catalog observation during this investigation

The committed national catalog snapshot inspected during implementation
contains 6,478 rows and no blank county, AFO, portal ID, official display ID or
area name values. Portal ID `719375` is absent from that committed snapshot.
This does not identify which runtime catalog supplied the failing candidate;
that provenance remains a separate diagnostic task.

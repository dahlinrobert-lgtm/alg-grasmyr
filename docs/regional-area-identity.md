# Regional Älgdata identity registry

## Purpose

The repository-owned numeric `area_id` and formatted `area_uid` are permanent internal identifiers. They are independent of Länsstyrelsen portal IDs, official display IDs, names, county/AFO labels, geometry and legacy storage keys.

## Registry v2 baseline

The registry contains 30 existing entities. Their existing `area_uid` values are preserved byte-for-byte and the numeric `area_id` is the integer suffix of each existing UID (1–30). `next_area_id` is 31. New IDs are monotonic, never renumbered and never reused.

## Missing attributes and numeric sentinel

A missing optional attribute is represented in `missing_attribute_codes` with numeric code `0`. Code 0 means only **unknown/not supplied**. It is not a real area type, name, AFO or county, and it is not evidence that two records describe the same area. The original attribute remains null/empty; we never fabricate a name, type, AFO, official code or portal ID.

The sentinel is deliberately shared across missing values. Giving every missing field a unique number would falsely imply that the missing source value had been observed. The permanent `area_id` is the unique numeric identifier for the area itself.

## Matching policy

1. Exact known portal ID is checked first, with consistency checks.
2. If the portal ID is missing or changed, a normalized identity fingerprint may be used as a candidate lookup:
   - preferred: county + official display ID;
   - fallback: county + area type + observed area name.
3. AFO, area, geometry and portal ID are supporting/time-dependent attributes, not permanent fingerprint components. They can change and must be retained as history/evidence.
4. A fingerprint is a search key, not an area ID and not proof of legal/geographic continuity.
5. Exactly one candidate may be proposed for review. Zero matches or multiple matches remain unresolved; no automatic identity merge is allowed.
6. If essential fields are missing, no fingerprint is produced. The entity can receive a new numeric ID only after explicit review/approval, and its missing fields retain sentinel code 0.
7. Verified splits/mergers create new identities and explicit lineage links. Boundary versions are stored separately.

## Registration and production safety

`build_identity_record` only builds a proposed record and requires `approved=True`; it does not write the registry. It allocates `max(next_area_id, max(existing area_id)+1)`. The current daily pilot remains strict: unknown IDs are not silently registered and cannot enter snapshots until a reviewed registry change is merged. This PR does not alter daily workflow scheduling, archive paths, snapshots, dashboard output or customer publication.

## Validation

Run:

```bash
python scripts/validate_area_identity_registry.py
python -m unittest tests.test_area_identity_registry
python -m unittest tests.test_area_identity_integration
```


## Reviewed portal-ID aliases

A source portal ID may change while the tracked reporting entity remains the same. The old ID is retained as history and the new ID is added to the existing registry record only through an explicit reviewed alias entry. Each alias records the portal ID, source system, validity start, status, evidence and approval reference.

Alias registration requires exactly one normalized fingerprint match and consistency of county and official display ID where supplied. Zero or multiple matches fail closed. Alias approval returns a proposed registry payload; it does not write the registry. The registry validator rejects duplicate IDs across primary identifiers and aliases, and requires evidence and an approval reference. Resolution accepts only an approved alias and rechecks the fingerprint and available attributes on every use.

A missing portal ID is different from a missing optional descriptive attribute. The internal identity can be investigated by fingerprint, but source-statistics retrieval still requires a source portal ID. Fingerprint-only matches therefore remain review candidates and never silently resolve production source selection. Missing optional attributes remain null/empty with sentinel code 0; code 0 is not part of the fingerprint.

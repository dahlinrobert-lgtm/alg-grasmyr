# Portal area identity diagnostic

This workflow is a manual, read-only investigation of portal identifiers that
are present in a fresh selector crawl but are not yet represented in the
repository-owned identity registry.

## Scope

- Refreshes the same six counties used by the daily regional pilot.
- Inspects requested portal IDs against the fresh current/historical selector
  observations and the committed identity registry.
- Reports exact portal-ID matches and normalized fingerprint candidates.
- A fingerprint match is a review candidate only; it never authorizes an
  automatic merge or identity allocation.

## Safety

The workflow does not download hunting statistics, write the identity registry,
allocate an `area_id`, alter snapshots, update the dashboard, or publish
customer-facing data. The selector catalogue and sanitized diagnostic report
are retained as a 30-day Actions artifact for provenance and review.

Run manually with `confirm_read_only=true`.

## Run 1 investigation (2026-12-11)

The first manual dispatch successfully ran the regression tests (23 passed) and
refreshed the six-county selector catalogue (3,714 observations, 1,857 unique
portal IDs, 1,857 current and 1,857 historical observations, zero missing
core fields). The diagnostic CLI then failed before producing its report
because direct execution set Python's import path to `scripts/`, making
`from scripts.area_identity import ...` unavailable. The uploaded artifact
therefore contains the CSV and catalogue JSON but no diagnostic JSON.

The refreshed catalogue does not contain portal ID `719375`. This is a
catalogue observation only; it does not prove whether the ID appeared in a
transient selector response or another runtime catalogue. The earlier daily
run #44 reported 1,860 unique IDs, three more than this manual refresh. That
difference must be investigated without allocating IDs or changing snapshots.

The CLI now adds the repository root to `sys.path`, the workflow invokes it
as a module, and a subprocess regression test verifies that a missing requested
portal ID produces a successful diagnostic report with
`missing_requested_portal_ids` rather than failing the workflow.


## Run 2 result (2026-12-11)

Manual diagnostic run [#2](https://github.com/dahlinrobert-lgtm/alg-grasmyr/actions/runs/48754056584) completed successfully after the CLI import-path correction. Its tests passed, and the six-county selector crawl returned 3,714 observations / 1,857 unique portal IDs (1,857 current and 1,857 historical), 92 AFO combinations, and zero discovery errors.

The requested portal ID `719375` had zero observations in the fresh catalogue and is listed in `missing_requested_portal_ids`. The report records registry schema v2 with 30 areas and confirms zero identity allocations, registry writes, statistics downloads, and snapshot writes. This is evidence that the ID was absent from this particular crawl; it does not establish why daily run #44 encountered it.

## Daily run #44 discrepancy and evidence retention

Daily run [#44](https://github.com/dahlinrobert-lgtm/alg-grasmyr/actions/runs/48694237510) used the same `discover_national_areas.py` and daily workflow file revisions as diagnostic run #2, but its selector crawl reported 3,717 observations / 1,860 unique portal IDs. Its artifact did not include the selector catalogue, so the three additional observations cannot be identified retrospectively. The available evidence does not establish whether the difference came from transient source options, selector timing/state, or another runtime condition.

PR [#97](https://github.com/dahlinrobert-lgtm/alg-grasmyr/pull/97) adds the selector CSV and JSON to every daily pilot artifact, including failed runs. Future failures will therefore preserve the exact catalogue used by the run for comparison.

Do not infer that `719375` is a new or historical area, and do not allocate an identity, from these counts alone. Keep the production identity gate in place until an observed source record can be reviewed and the discrepancy is better understood.


## Pilot sample identity audit

The diagnostic workflow also reviews the exact bounded candidate sample produced
by `scripts.run_geographic_pilot.select_candidates` (same six counties,
current boundary mode, minimum end-season year 2026, five candidates per county).
For every selected candidate it reports exact portal-ID resolution, normalized
fingerprint candidates, and attribute/key mismatches. It summarizes candidates
that require review rather than silently allocating identities.

This audit is read-only. A unique fingerprint is only a review lead, not approval
to merge an identity or assign an `area_id`. The daily workflow remains
fail-closed until every selected candidate resolves to an approved registry
identity. A committed catalogue is a reproducible fixture, not a substitute
for the next fresh live selector crawl.


## Run 3 result (2026-12-11) – exact daily pilot sample resolves 30/30

Manual diagnostic run [#3](https://github.com/dahlinrobert-lgtm/alg-grasmyr/actions/runs/48758010470)
completed successfully on main commit `949a15e99ccf63f8507b3438b6058a2f1255d090`.
All diagnostic regression tests, the six-county live selector crawl, the
identity audit and artifact upload passed. Artifact
[16507483477](https://github.com/dahlinrobert-lgtm/alg-grasmyr/actions/runs/48758010470/artifacts/16507483477)
contains the CSV, catalogue JSON and diagnostic JSON.

The fresh catalogue again contained 3,714 observations: 1,857 unique portal
IDs, with 1,857 current and 1,857 historical observations. The requested
portal ID `719375` had zero observations and remains listed in
`missing_requested_portal_ids`.

Crucially, the diagnostic invoked the production selector function
`scripts.run_geographic_pilot.select_candidates` for the exact bounded
daily sample (the six configured counties, current boundary mode, minimum
end-season year 2026, five areas per county). It selected 30 candidates:
- 30/30 resolved as `exact_registry_match`, including successful
  `resolve_candidate_identity` validation.
- 0 candidates require identity review.
- No counties were missing and no portal-ID collisions were reported.
- Registry schema v2 contains 30 areas.
- Identity allocations, registry writes, statistics downloads and snapshot
  writes were all zero.

The run #2 and run #3 catalogue CSVs contain the same 3,714 core observation
rows (county, AFO, boundary mode, seasons, portal ID, official display ID,
area name and raw label). This confirms that the two manual crawls agree on
the observed six-county selector catalogue.

### Correction to the preliminary five-area sample estimate

A preliminary local reconstruction had reported five selected areas without
exact registry portal-ID matches. That reconstruction did not call the
production `select_candidates` function and is superseded by run #3. The
five portal IDs (`719294`, `718472`, `717749`, `724528`, `772020`)
are present in the fresh catalogue but are not part of the actual 30-candidate
sample selected by the production function. They must not be treated as five
missing identities in the current daily sample or allocated on that basis.

### Remaining production gate: portal ID 719375 and daily run #44

Run #3 confirms that the current exact 30-area sample is fully represented in
the registry. It does not explain why daily run
[#44](https://github.com/dahlinrobert-lgtm/alg-grasmyr/actions/runs/48694237510)
previously encountered portal ID `719375` and reported 1,860 unique IDs,
whereas runs #2 and #3 each observed 1,857. Run #44 did not retain its
selector catalogue, so its three additional IDs cannot be reconstructed.

Keep the unknown-ID gate fail-closed. Do not allocate an identity for
`719375` or change the registry based on its absence from these two crawls.
The daily workflow now retains the exact selector catalogue in future run
artifacts; if the discrepancy recurs, compare that artifact before any
identity or history change.

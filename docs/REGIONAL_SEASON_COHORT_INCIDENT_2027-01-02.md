# REGIONAL-SEASON-COHORT-001 – regional incident och avgränsad rättningskandidat

## Reproducerad orsak (2027-01-02)

Bas alg-grasmyr main a1ce3edbd6ed78693dea7f9a9e5dbea15e460575, registry blob 839878a20f053b393db3a5045312752a4f3b439a. Read-only GitHub Actions evidence, no source requests. Both retained ZIPs were read locally with exact provider SHA-256, CRC and no duplicate members:

| Run | Artifact | Bytes / members | SHA-256 | Catalogue rows |
|---|---|---|---|---|
| [#65](https://github.com/dahlinrobert-lgtm/alg-grasmyr/actions/runs/53001621607) | 18345063565 | 15763135 / 2941 | 6bdfb1d94c4471f0c3ec4af51b7aafa47d0284d36ab51daf66353e16758bf2b2 | 3712 for 2026/2027 + 2 for 2024/2025 |
| [#66](https://github.com/dahlinrobert-lgtm/alg-grasmyr/actions/runs/53169077010) | 18413498707 | 15428037 / 2879 | fc949553fd37421ef294b7b84340fe9cd81191506d2495ec8036efe203cc50b4 | 3682 for 2027/2028 + 2 for 2024/2025 |

Latest enabled start/end is not the fixed historical series' season. The old selector accepted >=2026, whereas downstream validation and archive require 2026/2027.
Run #65 selected 30/30 exact known identities and the replayed set matched selected_candidates.json. The summary records 30 successful reports; no independent full per-report audit in this incident.
Run #66 selected 30 future-season (2027/2028) candidates, 29 familiar IDs and 718544 instead of 718542. Both appear already in #65's catalogue in the same Dalarna AFO, but 718542 (20-29-03-028-A, Digerberget-Helgbo) is absent from #66's observed catalogue, while 718544 (20-29-03-044-Ä, Harbergets ÄSO) is present in both. The latter is not new to the catalogue, has no exact registry match or fingerprint match, and must not be assigned the former UID or automatically inserted. Offline replay reproduces Unknown portal area ID '718544'. No proof that the old area was removed from the source, only absence from the sampled different-season catalogue. The run log (job 164646798993) shows the report step failed before downloads, validation/archive/history/publish skipped, diagnostics upload success. Existing historic 14/14 baseline 15–28 December does not change.

## Candidate

- An opt-in exact start/end label and unique enabled option-value selection for daily discovery, followed by checked-option readback. Missing/ambiguous options remain per-AFO discovery errors. No guess of option value or latest fallback in this mode. Generic national selector behavior remains unchanged by default.
- Daily mode uses all 30 reviewed primary portal IDs from the existing registry, exact five per county, current boundaries and exact 2026/2027 start/end; duplicate/missing IDs, county/AFO mismatch, identity mismatch or changed scope fail before any report download. No automatic alias or registry allocation; the existing identity gate is retained. A selection_failure.json HOLD diagnostic is uploaded on failure. Registry scope intentionally must be coordinated with any future expansion.
- Daily-only downloader flag uses the same exact season selection and checks season/area selection before every report attempt. Existing report/archive validation and immutable history are unchanged. Existing separate geographic preview becomes manual-only, so a branch or main code push will not initiate extra source acquisition. Scheduled daily scope/cadence and national workflows unchanged.
- No new source fetch, no live test/dispatch, no production data, registry, history, dashboard, or rights changes. No backfill for January 1.

## Offline verification

77/77 tests locally (10 new, 67 pre-existing), compile and YAML parse PASS. Command:
`python -m unittest tests.test_algdata_connectivity_probe tests.test_area_identity_catalog_diagnostic tests.test_area_identity_integration tests.test_area_identity_registry tests.test_geographic_pilot tests.test_current_season_pilot tests.test_geographic_pilot_validation tests.test_regional_pilot_snapshots tests.test_download_statistics tests.test_regional_dashboard_export -q`.
Exact retained #65 catalogue: new cohort gate passes 30. Exact #66 catalogue: HOLD, 30 missing exact-season members; none can enter the report stage. This is correct rejection of the wrong-season historical artifact, not proof that the new discovery code can retrieve the real old-season cohort after January 1. Browser selector tests use mocks, not live pages. Provider option availability and actual full daily run remain unverified.

## Next decision

Review hosted offline CI and merge only after owner approval. Verify the next ordinary scheduled run against exact season and 30/30 IDs, report/CSV identities, snapshot/history validation and artifact evidence. If actual 2026/2027 is unavailable for any registered member, keep HOLD, report missing IDs and consider bounded separately approved source diagnosis; do not silently substitute a member or rerun the entire collection. The separate R5 targeted recovery, 60/120-area expansion, national workflow and known label/parser issues retain their prior gates.

## PR #150 publication follow-up (trigger isolation)

Initial head 34607019cf281c8e905716f097a288d3f1ce9faf was published on a review branch, not main. The intended geographic preview push was disabled, but four pre-existing historical workflows also watched scripts/download_statistics.py and unexpectedly started on the branch push: 53278799544, 53278799538, 53278799549 and 53278799604. Two had entered historical download steps when identified, two were installing Playwright. Exact source request counts/outcomes were not yet verified. These workflows are read-only with respect to repository contents, but live source traffic is an unintended side effect. Owner notified immediately for cancellation; no direct cancellation tool available and no repeat/dispatch authorized. The claims above about no source requests apply to offline investigation/tests before publication, not to this unintended hosted side effect.

The corrective candidate additionally makes those four existing historical live workflows manual-dispatch-only, in the same commit, to prevent another automatically started collection on branch push or subsequent merge. This is a proposed trigger change for owner review, not a change to main or cancellation of already started runs. Daily and national scheduled workflows are unchanged in cadence. Keep the existing PR unmerged until trigger isolation, terminal status of inadvertently started runs and offline CI are reviewed. Workstream handover update in Skog is held while PR #2819 overlaps docs/handover/algdata.md; do not overwrite or auto-merge it.

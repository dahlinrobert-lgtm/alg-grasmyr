# Regional Älgdata pilot — 30 to 60 area expansion preflight

Owner decision 2026-12-30: proceed with a staged expansion to ten areas per county
in the existing six counties. Keep the existing daily cadence and history.
This approves preparation of the regional pilot, not a bypass of the source
load/rights gates or a change to the separate national ÄFO workflow.

## Verified evidence

- Baseline pinned to `alg-grasmyr` main commit `fba3c27d73e8f0d32d74d1e5871fed387dc270ff`.
- Daily regional runs #48–#63 passed; 16 successful scheduled runs over 15
  distinct dates (2026-12-15–29, two runs on December 16). Run #47 failed on
  December 14. [Latest regional run #63](https://github.com/dahlinrobert-lgtm/alg-grasmyr/actions/runs/52566881447).
- Pinned dashboard confirms 30/30 areas on each of the 15 dates (450 area-day
  observations). Five areas have missing-name flags; these are not invented names.
- Pinned committed catalogue blob `fdbea04e444f2c7092857d1eaf11b6a8b9da1926` and
  registry blob `839878a20f053b393db3a5045312752a4f3b439a` were reviewed offline using
  the production selection function, not a live portal request.
- 60 candidates selected, ten in each county, all 30 baseline portal IDs
  retained; 30 additions with no registry match, zero portal-ID collisions in
  the selection. All new identities require individual evidence and review.
- Both the existing diagnostic/selection tests and the added expansion regression
  passed locally (11 tests); the diagnostic module compiles.
- The separate national ÄFO workflow failed on December 28 and recovered on
  December 29–30; no national scale change is included.

## Reproduce the offline review

```sh
python -m scripts.diagnose_area_identity_catalog --expansion-review --out out/regional-expansion-review.json
python -m unittest tests.test_area_identity_catalog_diagnostic tests.test_geographic_pilot -v
```

This checks retention, county coverage, collisions and exact registry resolution.
A missing or changed selector ID is a blocker, not a deletion or a new identity
assignment. The diagnostic reports activation_allowed=false in every case.
It writes only the requested local diagnostic file, no statistics, registry,
snapshot, dashboard, or customer data. A committed catalogue is not fresh
selector evidence; use the existing selector artifact from a recent ordinary
daily run to repeat the check before approving identities.

## Staged activation gates (HOLD)

1. Verify the fresh retained selector artifact from an existing scheduled run;
   select the same 60 candidates, reconcile the 30 existing identities and
   individually review the 30 additions, duplicates, alias/lineage, and scope.
2. Establish the source-load envelope before extra report retrieval: supplier
   limits/minimum interval remain unknown; inspect existing elapsed time,
   retry/backoff, stop conditions, and combined traffic of the separate
   workflows. Do not equate client retry limits with provider authorization.
3. Stage registry proposals and test strict identity resolution, exact
   10-per-county membership, immutable history, no false deletions and
   first-baseline no historical alerts. Do not assign new UIDs from this report.
4. Only after the gates pass, propose a bounded first expanded run and reviewed
   changes to the existing regional workflow (never a parallel collector).
   Keep the currently scheduled 30-area flow unchanged until approved.
   No higher cadence or parallelism; preserve partial/failure evidence.
5. Verify the 60-area archive and run 14 distinct complete daily dates before
   reconsidering the next expansion. No customer release or rights changes.

No workflow schedule, registry, snapshots, dashboard or production source
requests are changed by this preflight.

## After PR #106 merged (2026-12-30)

PR #106 merged at `a19df085f65118e645dac3c8abc9a46957fac136`.
The geographic-pilot CI workflow had a pre-existing malformed literal escaped
newline in its path filter, causing run [#65](https://github.com/dahlinrobert-lgtm/alg-grasmyr/actions/runs/52767626204)
(before merge) and [#67](https://github.com/dahlinrobert-lgtm/alg-grasmyr/actions/runs/52768086530)
(after merge) to fail with no jobs. Local YAML parsing reproduces the failure.
Repair the path list without changing test commands or the daily collection.

Ordinary regional run #63 succeeded on 29 December: selector refresh 189 s,
30-report download step 205 s, snapshot archive validation and commit passed.
Its retained artifact [18164671201](https://github.com/dahlinrobert-lgtm/alg-grasmyr/actions/runs/52566881447/artifacts/18164671201)
is 15,068,740 bytes and unexpired at preflight. Those timings are observations,
not provider limits, a forecast of the 60-area run, or source-load clearance.

A one-shot, read-only GitHub Actions replay verifies that exact run and
artifact metadata; it downloads the existing artifact from GitHub, reads only
the retained selector CSV and existing registry for the expansion diagnostic,
and uploads only the review JSON. No new portal request, registry mutation,
statistics report retrieval, schedule, or dashboard write is authorized.
A technically successful replay is not identity approval: inspect the report
and hashes, reconcile the 30 existing identities and individually review each
addition. Retire the temporary replay workflow after the evidence is reviewed.
If the artifact is missing or expired, HOLD rather than making a replacement
live source request. No expanded collection until the separate load gate passes.

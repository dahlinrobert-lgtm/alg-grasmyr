# N2 — retained national and regional report comparison

N1 PR [#108](https://github.com/dahlinrobert-lgtm/alg-grasmyr/pull/108)
merged at `4e80dadb30008a1bcb5c7ade2c151212ce99b0ab`.
[Run #2](https://github.com/dahlinrobert-lgtm/alg-grasmyr/actions/runs/52771492907)
established exact 3,237/3,237 observed portal IDs, zero geographical scope
or season mismatches, and 120 display-only discrepancies for 30 December
report-3 and the 28 December selector catalogue. N2 does not modify any
identity; it reports exact observed display-ID suffix patterns and other
differences without making them aliases.

Compare all 30 retained regional report-4 snapshots on 29 December against
the report-3 national archive of the same date. Use the actual 29 December
dashboard pinned to commit `55a91e787ac9ece2ffd1ec840b4dde1f3d239c14`,
blob `6de0d142499169c48b4aa98f464587b3ca3117f2`. Validate 129 ÄFO, exact
cohort portal IDs, regional metadata, SHA-256 for each CSV, scope, observed
registration, and 23 mapped numeric/status fields. No unavailable values
become zero. Compare canonical numeric values using exact decimals and
explicit Swedish number separators; retain both raw values when different.

Observation windows are deliberately separate:
- report-3 [run 52525355036](https://github.com/dahlinrobert-lgtm/alg-grasmyr/actions/runs/52525355036),
  collection 12:57:26–13:05:15 UTC (29 December);
- report-4 [run 52566881447](https://github.com/dahlinrobert-lgtm/alg-grasmyr/actions/runs/52566881447),
  report retrieval 16:48:29–16:51:54 UTC (29 December).

GitHub step timestamps have whole-second precision; the final reported
second is included through 16:51:54.999999 UTC. The retained final
observation is 16:51:54.913903 UTC; its later capture time is distinct.
A timestamp in the next second is rejected by regression coverage.

Audit run 52775513529 matched all 30 portal IDs and observed only 120
appended -A suffixes. It identified 84 invalid comparisons confined to five
percentage fields. Retained real pair 718551 confirms both reports encode
explicit percentages (58%, 42%, 96%, 106%, 100%). The comparison now
requires a percent suffix only for those five mapped fields; retains values
over 100%; rejects ambiguous unitless and malformed values. Other fields
remain strict decimals/status. The corrected full replay is required.

Same-day differences are not automatically parser errors, and equality is
cohort evidence, not proof of all report-4 values nationally. A single
retained real pair (portal ID 717433) was checked locally: 17 equal values,
six unavailable in both, observed source registration matches. This is
not the full 30-area result. All 17 targeted local tests passed; the hosted
run must be inspected for N2 counts, discrepancies and source hashes.

The one-shot workflow reads only GitHub checkout contents; no new portal
requests, registry changes, production storage, schedule, or dashboard
updates. It uploads review evidence only. No activation or customer rights
are inferred.

Next N3: build an inert national derived snapshot candidate based on
validated report-3 rows and retained provenance. Review all N2 differences
first; keep separate observed catalogue and report registration codes.
Suppress deletion inference, missing-as-zero and first-baseline alerts.
N4: test historical replay with complete dates before recurring internal
building or any production/cost/customer release decision.

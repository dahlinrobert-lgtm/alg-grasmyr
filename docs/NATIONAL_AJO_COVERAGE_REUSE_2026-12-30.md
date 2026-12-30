# National ÄJO reuse: coverage and field availability (N1)

Owner approved accelerating the national snapshot route on 2026-12-30.
Do not start a parallel production collector or grow the regional sample as
a prerequisite for this offline route. Keep the existing 30-area regional
pilot as a report-4 validation cohort; the separate 60-area proposal remains
HOLD pending identity and provider-load review.

## Baseline and evidence

- The retained report-3 dashboard on alg-grasmyr main
  `ffbcc0daecad8e9ba29232d044f79054432fb944` records 129/129 ÄFO on
  2026-12-30 and 3,237 underlying rows. The committed report-4 catalogue from
  2026-12-28 contains 3,239 current-boundary portal observations, of which
  3,237 have both from/to year 2026/2027. Two older-season rows are explicitly
  excluded. Gotland is recorded as not applicable in the catalogue metadata.
- Counts alone do not prove exact IDs, same scope, or equality of report
  values. These are catalogue observations two days before the snapshots.
- Reuse the stable row-ID extractor and archive validation in
  `scripts/compare_national_ajo_snapshots.py`. The N1 audit compares exact
  portal-ID membership, duplicates across ÄFO, county/AFO portal values and
  official display ID, field presence/nonblank and row season. Missing rows
  remain unconfirmed; no deletion, zero substitution, or baseline alerts.
- Audit validates the date-specific archive AFO set against the complete
  dashboard and requires count/season/boundary/report agreement, with source
  SHA-256 evidence per input. It never writes original data. It reports
  activation_allowed=false and report4_value_parity_verified=false.
- Six existing diff tests and six new synthetic tests passed locally. The
  separate hosted audit reads archived files only: no Älgdata source traffic,
  no new raw collection, no customer release. Success means the audit ran,
  not necessarily that the result has exact membership.

## Execution

```sh
python -m unittest tests.test_national_ajo_snapshot_diff tests.test_national_ajo_coverage -v
python -m scripts.audit_national_ajo_coverage --date 2026-12-30 --out out/national-ajo-coverage.json
```

The output must be new and outside source data; for a different date use the
commit whose retained dashboard and catalogue match that date/window. Report
only aggregate field availability, discrepancies, and input hashes. A
nonblank field is not a validated value.

## Remaining work in order

1. N1: inspect the hosted coverage report, check counts, exact IDs, and
   geography/display discrepancies; no silent matching or exclusion.
2. N2: compare the existing regional report-4 cohort (30 areas, same
   observation date where available) with report-3 rows using source IDs,
   exact scope and canonical numeric/status fields. Preserve timestamps,
   reporting lags and original values; classify disagreements rather than
   assume either source is wrong. Use already retained inputs only.
3. N3: build an inert derived national snapshot candidate from validated
   report-3 rows, with provenance, explicit no-data/missing semantics,
   immutable source hashes and no historical alarms. Reject a partial day
   or ambiguous identity; no writes to the original archive or dashboard.
4. N4: replay multiple existing complete consecutive dates, verify
   historical diffs, field parity and failure behavior. Only then propose a
   reviewed internal recurring build and storage/rights/cost gates.
5. N5: use fallback report-4 queries only where a documented gap warrants
   them, after provider load/rate/retry limits are cleared. Production and
   customer presentation require separate approval.

No current schedule, registry, collected source data or production status
is changed by N1.

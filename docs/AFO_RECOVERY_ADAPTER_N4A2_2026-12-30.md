# N4a.2 — separately callable report-3 recovery adapter, review only

Merged N3 #110 and N4a #111; Skog #2692 merged. This work connects the
existing report-3 capture function to the staged recovery contract. The legacy
scheduled call and workflow remain unchanged, with the original default mode.
No new CLI, browser launch, real source calls, storage grants or publishing route.
The caller-injected browser/callback is exercised with fake pages and responses.

- Freeze current season, catalogue bytes and metadata hash, scope, exact
  per-ÄFO member IDs and separately supplied expected ÄFO roster. Historical
  season rows excluded; duplicate or changed membership is not silently repaired.
- Opt-in capture mode verifies the report config, county/ÄFO selector values
  and readback, both season selectors and current-boundary radio. It matches
  the HTTPS origin and report-path response and POST method; actual live
  endpoint behavior is not yet attested.
- Capture locally observed receipt time after decoding the JSON response;
  this is not publisher observation time. Validate raw response report title
  against county/ÄFO/season plus exact member IDs and independently sum totals.
  Retain parsed response object and HTML tables in private review evidence,
  not claimed byte-exact HTTP body. Capture time must be in the frozen window
  and start/result receipt interval. Recompute record during checkpoint replay.
- 408/502/504 and known per-area Playwright timeout are candidate transient
  classes; 401/403/429/503 and otherwise unclassified HTTP/portal/runtime
  failures are global HOLD. An unavailable area selector or invalid captured
  area report is review only; preserve rejected capture and digest for
  explicit targeted repair. Close failed page; don't automatically retry
  unknown errors. No request on scope mismatch; no repeated query for success.
- Adapter is invoked only by a separately qualified caller. Deadline and
  local writer lock are not proof of process-tree cancellation, host-loss
  custody, authenticated response time, wire byte limits or provider rights.
  Preparation and capture are bounded by the frozen remaining time at the
  await level; page cleanup and host-level deadline still need qualification.

First retained run 52784881816: 127/129 ÄFO, 3,213/3,237 ÄJO passed;
06-003 (18 rows) had two spaces before the season delimiter and 17-010
(6 rows) two spaces inside its area name, verified directly in pinned JSON.
Accept these exact observed title variants only for the exact ÄFO/county/name,
with exact season and member checks unchanged. No fuzzy ID mapping.

Dedicated offline CI exercises existing parser, checkpoint and actual
collect-one capture seam through fake Playwright objects. A separate retained
archive check compares raw title and exact membership for 129 ÄFO on 30 Dec
using pin 5a9d825a4a95e4b3e0cff0a7242ed64b42ef6690. The archive's dashboard is
historical roster evidence, not a new independent boundary query. It does not
fabricate live selector values or actual capture times for old records.

Next: N4a.3 select and verify private persistent checkpoint/storage adapter
against Skog's PM-033 DurableStagingProvider identity, create-only payload plus
readback receipt and atomic checkpoint CAS; verify failed-host resume and
separate live request/deadline/rights/cost scope before activation. N4b
historical replay remains executable offline. Proposed general snapshot
principle: source-specific partitioning and bounded recovery, complete
publication gate distinct from retained partial evidence. No automatic
migration of other sources or override of existing source policy.

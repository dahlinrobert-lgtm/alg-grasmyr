# N4a — targeted recovery contract, synthetic only

Owner decision 30 Dec: finish the first pass, retain successful ÄFO responses,
repair remaining failures individually and resume without re-querying accepted
areas. The report-3 production collector currently loops through areas and
attempts each up to 3 times but retains successes in memory and rejects the
whole batch on any remaining failure. Its scheduled artifact is not a new
partial checkpoint. Report-4 batch recovery is a separate implementation.

This PR stages an injectable sequential collector contract, tested with
synthetic responses only, not a second live portal client. Freeze collection
ID, UTC day, time window (proposed maximum 90 minutes), current season,
report-3, catalogue hash, exact ÄFO and ÄJO membership and per-ÄFO scope.
Each start is written before invoking the callback, then an immutable receipt
with its hash and exact accepted record digest. Interrupted starts count
against the budget; accepted records are independently validated again on
resume. Rejected returned records are kept in local review custody for repair,
not as successful source rows.

- Continue other areas after a classified transient or area-specific review error.
- Retry only failed transient/pending areas after the first pass, proposed
  60-second delay between passes, at most three total attempts per area in
  the frozen collection, including interrupted attempts.
- Schema/scope errors are review states. Explicit repaired IDs can be retried
  within the original time and attempt budget only; no automatic retry.
- Global access/rate/system HOLD blocks new calls including automatic restart;
  unknown exceptions conservatively stop the collection.
- Do not let a later UTC day or extended time window repair an old snapshot
  invisibly. A late response is not a completed observation. Do not mix
  collection IDs or overwrite prior receipts. No deletion or historical alert.
- Preserve successful data after a partial pass, do not advance production
  until full independent coverage and reconciliation.

Six isolated tests cover first-pass order, targeted retries, explicit repair,
retained rejected evidence, global HOLD, interrupted-start recovery, attempts
budget, expiry and tamper/basis change. No network, no Azure, no schedule change,
no real data in these tests. The local checkpoint directory is not yet a
cross-runner durable store. A stale writer lock requires explicit custody
review, not automatic deletion. Files are create-only and process interruption
is tested; sudden host/disk loss and distributed locking are not certified.

## Next N4a.2 integration

Wire a specifically reviewed adapter from `snapshot_national_afo.py` to this
contract (not the scheduled default initially): classify HTTP 401/403/429/rate
limit as global HOLD; classify known transient timeout/transport errors; keep
schema and identity differences for per-area review. Verify source response
scope and source capture timestamps, exact frozen current selector membership,
and independent aggregate reconciliation. Preserve source evidence from failed
parses where available. Confirm provider load/cooldown and durable private
checkpoint custody before activating across runners. The synthetic timing and
retry limits here are proposals, not new live provider-load authorization.
N4b historical replay remains separate.

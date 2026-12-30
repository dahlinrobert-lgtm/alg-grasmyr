# N4a.3 / N4b — durable receipt and continuity rehearsal (offline)

After merged #112 (652f35521c3005da6dd6dda662266fec8355f583) and Skog #2696, add
a narrow storage seam at every receipt write. Existing default collector,
report-4 Azure paths, schedules and publication routes remain unchanged.

## N4a.3 — recovery journal

- Before issuing a source request, commit its create-only start receipt to
  the journal; commit its immutable result before any further fetch.
- SQLite FULL synchronous transaction binds receipt bytes/hash, sequence,
  previous hash and updated head; optimistic CAS rejects stale heads.
  Post-commit readback precedes acknowledgement. Revalidate exact chain and
  frozen basis before reconstructing a fresh disposable working directory;
  existing recovery logic revalidates receipt, capture, membership and totals.
- Explicit initialization is mandatory; a missing journal on resume is HOLD,
  never a new collection. A separate local SQLite writer gate covers restore
  and all fetches; process death releases its transaction. The gate and journal
  live on the same local filesystem; neither may be replaced during use.
- Tests include actual child process exit during an area fetch, restart with
  already approved area untouched, attempt accounting, persistence transaction
  failure, missing database, deleted/tampered receipts, stale head, competing
  writer and persisted global HOLD. A failure to persist stops further calls.
  A start with no result is an ambiguous interrupted attempt; the present
  offline recovery rule counts it and permits a bounded retry. A live operator
  must review unknown outcome/access/rate conditions before resuming.
- SQLite is **not a production storage selection**. No actual machine/disk
  loss, independent anti-rollback witness, cloud lease, remote storage or
  authentication exercised. A complete consistent rollback of both journal
  and head is not detectable here. Crash after explicit initialization but
  before schema commit needs operator review, not automatic reset.
- The existing report-4 Azure checkpoint store and pointer implement separate
  immutable package and ETag pointer contracts. They are not automatically a
  report-3 journal: existing upload readback is metadata/size, existing restore
  is package-level, and CAS alone is not writer fencing.
  Reuse PM-033's identity/create-only/readback/CAS principles; do not use the
  existing report-4 prefix or assume production credentials are authorized.
  Next: nominate exact private report-3 namespace, read/write/lease and
  retention permissions, bounded cost, provider-verified byte readback and
  separate runner resume. Require explicit live scope before any source call.

## N4b — historical continuity

Review-only reducer compares independently validated frozen-scope report-3
records with exact per-area membership and titles, using the existing raw-row
comparison. A first complete baseline produces no alert; partial input never
replaces it, and an exact replay is a no-op. Changed scope, late or conflicting
same-day input is HOLD; complete comparable newer input yields diagnostic
counts only. Not a production event generator or persisted baseline service.

CI uses pinned 29/30 Dec retained inputs (5a9d825a4a95e4b3e0cff0a7242ed64b42ef6690)
and the existing archived catalogue/dashboard roster; no new portal capture.
It intentionally omits one area from the later day before admitting the full
day. It asserts 129 ÄFO and 3,237 ÄJO each day, 128 ÄFO in the omitted-area
rehearsal, zero deletions and historical alerts. Exact results pending hosted CI.
No retained source rows, local DB or customer data uploaded as artifacts.

29 local tests (9 new + 20 prior) pass. Next: if hosted replay confirms, move
directly to the private provider/runner qualification and explicit bounded
national live review, not an additional 60-area report-4 ramp. Continue the
existing 30-area quality pilot. National release and regular schedule remain
HOLD until fresh complete candidate, independent coverage, deadline, custody and
rights/policy gates pass.

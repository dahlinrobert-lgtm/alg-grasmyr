# N4c.2a — packed cloud journal, offline composition

Skog #2713 merged and alg-grasmyr #115 merged. This PR combines the
compact canonical row codec with the prior leased head/ETag CAS pattern
in a separate synthetic-only Azure-shaped object adapter. It accepts
only an explicitly injected offline fixture account/container and
compact-fixture collection. No real SDK credential, provider, source,
publisher, timer, production namespace or schema change.

## Contract

- One immutable compressed content-addressed pack per receipt, containing
  canonical manifest and only new row objects for the corresponding ÄFO.
  No blob per row; row lookup is scoped to the partition and collection.
  Per-row hashes, exact ordered references, full receipt hash, predecessor,
  frozen basis, generation, path and duplicate/unreferenced row checks.
  Restore verifies the full chain and reconstructs original canonical JSON
  before existing recover. Original parsed capture is preserved, not HTTP
  wire bytes; no cross-collection deduplication implemented here.
- Leased mutable head is sole commit point: create pack, readback, verify
  reconstruction, fenced CAS, readback head. Lost/failed CAS or corrupt
  chain leaves lease held; no automatic break, cleanup or retry. Controlled
  handoff passes digest of entire head (including granted budget) to
  fresh runner. Explicit new collection only, no silent reinitialization.
- Revalidate frozen scope, member set, season, max three attempts per
  partition and <=90-minute UTC window. The existing recovery state machine
  persists start before fetch, validates outcomes and skips successes.
  Exact fixture basis only; report-3 live adapter extension not yet admitted.
- 8 MiB canonical logical receipt, 16 MiB compressed and decoded pack
  bounds, 512 MiB cumulative canonical receipt bytes per collection,
  max 800 entries. Reserve outcome, review and close before new start.
  Up to three sessions, each precharged full grant <=2,000 logical storage
  operations; reserved total <=6,000. Count calls before invocation;
  uncertain grant CAS leaves lease locked. A budget pause before next
  start allows guarded close and exact handoff. This is conservative
  session accounting, not an exact persistent counter of all attempted
  calls before lease/grant (failed bootstrap/denied attempts not charged
  to head), nor a true network/time/RSS/SEK cap. No auto retry. Restore
  needs enough grant for entire chain; a failed restore is HOLD.
  Browser request classes, hard wall-clock limit, real SDK retries and
  independent current boundary authority still need separate qualification.

## Local verification

Python 3.12.16: 33/33 tests PASS (13 new, 20 compact/cloud regressions).
Two fixture runners processed 129 fictional ÄFO and 3,237 fictional ÄJO;
first runner paused after committed start of area 65, second restored
and finished only pending areas; 129 total successful fake fetches, no
previous success fetched again. 261 packed receipts (includes interrupted
start), 3,237 row objects, 793,967 compressed pack bytes excluding head
and storage overhead; 658 + 791 = 1,449 logical fake storage operations,
4,000 precharged across two grants. UUID/compression bytes can slightly
vary. No real data or cost inference. Tests for three bounded sessions
and pause, explicit repaired area reusing exact rows, wrong/missing
witness, missing/corrupt pack, CAS fail/ambiguous ack, competing writer,
unclean interruption, byte and scope/attempt limits, global HOLD,
compression and no false deletes/historical alerts.
Earlier #115 cross-day local codec regression retained separately.

## Remaining before actual national one-shot

Map new narrow namespace and packed objects to actual Azure SDK with
bounded download/upload, exact conditional semantics and owner-scoped
permissions. No per-row calls. Qualify against fake transport with
actual Report3Adapter, strict selected season labels/readback/response
and independent current roster before first source attempt, bounded
source request counters (wire caveat), candidate admission and explicit
operator review for oversize/ambiguous outcomes. This test double does
not prove actual provider behavior, machine crash restoration or source
fencing after administrator break. Restore currently holds envelopes and
reconstructed receipts in memory; no RSS qualification. Cross-day durable
pack index/reuse across complete observations and periodic checkpoints
remain separate; do not make partial evidence a baseline or infer
deletions. Retain all original data and receipts, no GC.
Then separate owner approval for one bounded synthetic Azure qualification
if needed and real N4c.2b private national candidate. N5 only after complete
fresh candidate and explicit promotion/daily schedule decision.

# R5c.1 — source-wide fenced budget and per-area checkpoint fixture

#148/#2816 merged. Reuse existing PackedObjects offline seam, compressed
content-addressed pack codec, create-only pack + exact readback, leased
head/ETag CAS + exact readback and renewed fence before a charge receipt.
Fixed synthetic collection and six fictional lane/area keys (report3,
report4, other, discovery, connectivity), independent handoff head digest.
One policy across lanes, rolling minute/hour/24h counts as in existing
SQLite budget (parity checked); no reset across midnight, process restart
or unsuccessful area. Exact UTC window and per-attempt cap <=30; one
report for report3/4 fixture only. Request IDs namespaced by unique
ticket ID; replay/duplicate ticket or digest denied across runners.
No refund; controlled terminal outcome stores digest only, excludes
completed area from future claims. Failed area may only be explicitly
reviewed for one further attempt with new ticket and distinct review
digest matching prior failed evidence; supplied digests not authenticated.
Global uncertainty/throttle/clock regression persisted as stop; incomplete
active attempt cannot hand off, even after simulated administrative break.
No auto-break, reinitialization of existing head, auto-resume, GC or
automatic retry. No raw/cookie/URL evidence, no source/publish authority.

Disk-backed SQLite Azure-shaped test double, two independent processes
restore one shared fixture store with persisted fence and committed events;
also prior memory double for CAS failure/lost acknowledgment/corrupt pack.
Independent observer checks committed charge before synthetic arrival.
Real Azure not contacted, no credential/provider entrypoint; no new
production collector integration, changes to schedule/history/storage,
rights or IAM. Existing private Azure qualification is not authority for
new access. Storage inventory read; current private inventory not fetched
or assumed. This is a local persistent test of modeled lease/CAS semantics,
not yet cloud durability or physical source-send fencing.

Conservative bounds: 256 immutable events, up to three 2,000 logical-call
session grants, precharged sessions persisted (not exact cloud wire usage).
One event per claim/charge/finish/denial tick; eight modeled storage calls
per append incl guard/readbacks, plus restore and guarded release.
O(n) replay and bounded grants: not national throughput qualification.
Next R5c.2 optimize compact/checkpointed active window and immutable
history, qualify bounded SDK transport and source-wide no-bypass wiring
including actual source-send/lease fencing and private custody/owner gate;
measure capacity/cost before rollout. Do not silently drop old charges or
reopen unresolved attempts. A real network send cannot be atomically
fenced by this receipt alone if an administrator breaks the lease.
Keep R5b.3g actual-source containment independently gated; one-area
R5b.4 requires explicit approval after both prerequisites. R6 90; R7 120,
retain 30-area baseline, no automatic extra 14-day wait.

Local 55/55 (18 new tests plus prior budget/packed/cloud regressions)
on reviewed main dependencies; compile/YAML PASS. Hosted PR CI pending.

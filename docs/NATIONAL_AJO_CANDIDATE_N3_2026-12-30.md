# N3 — national ÄJO candidate and isolated recovery

N2 PR #109 merged at `cabe1e286b581c427f80806a90cedca5f32e85c6`;
Skog #2690 merged. N1 verified 3,237/3,237 portal IDs, N2 30/30 regional
pairs (611 equal, 79 both unavailable), 120 appended -A display differences.
Neither proves national report-4 value parity or permanent identity.

N3 projects the retained 30 December report-3 snapshot, not a new portal run.
Pinned input checkout contains the 129 expected ÄFO archives, dashboard and
catalogue. Each area is validated independently for scope, season, exact
selector membership, the 23 fields, totals, and original source SHA-256.
Values are exact decimal strings or null with explicit availability; raw Text
values, observed registration and catalogue code remain separate. The original
raw cell objects remain in the unchanged archive, linked by hash. A different
or unreviewed display code is held, never treated as an alias. Final N1 audit
requires exact membership, scope and nonblank core fields.

Each validated ÄFO produces an immutable local shard; an individual bad or
missing input is recorded and processing continues. A later pass against the
same frozen basis revalidates source bytes and reuses identical shards. It
rejects changed previously accepted shards or changed scope rather than
overwriting them. Missing observations remain unconfirmed. Every attempt
gets a separate receipt. A national candidate is generated only when all
expected IDs match, all source hashes match and no failures remain. A previous
complete file is historical evidence only, not proof of a later failed attempt.
Candidate and shard rows are not committed or uploaded by CI (public repo);
only summary receipts with candidate digest are uploaded. Build twice to
verify deterministic output and identical 129-shard reuse. No source requests,
no customer, production, identity, alert, or deletion writes.

## Owner decision: isolate and repair failed regions, not restart the entire run

Current live report-3 producer `scripts/snapshot_national_afo.py` already
tries each failed ÄFO on a fresh page up to three times and continues the
loop. It holds all successful records in process memory and raises after
the loop if any failed. The scheduled job commits only on success; its
always-upload artifact contains the existing archive, not successful
in-memory records from an incomplete batch. There is also a distinct
report-4 national batch runner with frozen manifests and retry-failed
support; do not assume that mechanism is already wired to report-3.

**N4a:** stage a testable report-3 collection-level checkpoint outside
production data. Freeze scope, season, UTC date and collection ID, verify
each captured area before persisting, persist per-area receipt and observation
time, and preserve successes byte-for-byte. Finish the first pass, then retry
only pending/failed IDs with bounded retry/backoff; do not endlessly retry
permanent errors, systemic errors, rate limits, or access denial. Classify
transient versus schema/identity errors; fix persistent cases by targeted
review and reprocessing preserved raw evidence where possible. Record every
attempt. An interrupted or partial batch must never advance the complete
dashboard or emit historical alerts/deletions. Do not mix across dates or
silently extend collection windows. Reuse across runners requires verified
durable custody and separate activation of the workflow; local N3 shard
reuse is not yet a live resume implementation.

**N4b:** historical complete/partial replay and first-baseline suppression,
then separately reviewed activation of recurring internal construction.
No extra portal calls or schedule change authorized by N3.

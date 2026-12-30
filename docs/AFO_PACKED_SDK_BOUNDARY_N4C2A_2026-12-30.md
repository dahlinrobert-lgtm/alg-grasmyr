# N4c.2a — packed storage SDK boundary (offline)

Base alg-grasmyr fc3eb28190bba67b13558c6c874ccf100a5f4a95 (#116 merged);
Skog #2717 modular workstream handover merged. Implements the next bounded
SDK request-construction seam without changing the existing packed journal,
real N4a.4 smoke, portal, daily workflow, schema or production code.

## Contract

- Existing PackedJournal still requires the exact synthetic fixture basis
  and logical offline-packed-fixture collection prefix. A separate SDK
  object adapter maps that identity to one physical candidate prefix
  national-algdata/report3-recovery-n4-packed-synthetic/compact-fixture-ID/.
  Only head.json and SHA-256-addressed pack files allowed, no listing,
  row-by-row blobs, delete, cleanup, container creation, lease break or retry.
- Actual SDK factory is **inert for live Azure**: fixed anonymous
  https://offlinepackedfixture.invalid/national-algdata endpoint, explicit
  injected test transport, no credentials or real account accepted. This
  path shape is proposed for a later private synthetic scope, NOT an
  authorized real Azure prefix. A separate later owner-scoped adapter and
  approval are required before any actual service use.
- Create-only SDK upload with explicit length, one upload worker and
  max_single_put_size matching 16 MiB pack maximum. Head max 4096 bytes.
  Check canonical JSON / content-addressed compressed envelope before write
  and after read. Request exactly object limit + 1 via range, consume chunks
  with cumulative byte rejection, same-download strong ETag. SDK single
  GET/chunk sizes limited to pack maximum + 1; SDK internals and wire/RSS
  bounds are not independently proven on actual provider responses.
- Head CAS only with same-adapter active lease and strong ETag, using actual
  MatchConditions.IfNotModified, explicit length and one worker. Infinite
  lease; no auto-release after exception, no auto break. A failed or unknown
  commit/renew/release leaves HOLD. New runner needs existing journal's
  independent whole-head witness and restores completed areas, not refetch.
- Count logical operation before invocation, including failing calls.
  Existing persistent conservative grant (<=2000/session, <=3 sessions)
  inherited; no hard actual service/network/time/SEK cap. SDK config sets
  all four retry counts to zero, secondary retry off, server/connection/read
  10s; no credentials, endpoint fallback or other source operations.
  Package range matches prior synthetic SDK workflow; hosted logs must
  record exact installed azure-core/storage versions.
- Actual SDK wire tests use a custom HttpTransport which aborts at send
  instead of opening any socket. Assert create-only If-None-Match,
  bounded range GET, actual If-Match/lease headers, lease acquire/renew/
  release and single failed connection attempt with retries disabled.
  Lease handle is constructed with an inert UUID for header tests, not
  acquired from a service. Successful response and full journal replay
  use a separate SDK-shaped in-memory double. Neither tests provider
  response semantics, actual Azure IAM, WORM, crash recovery or real source.

References (documentary only):
- https://learn.microsoft.com/en-us/azure/storage/blobs/storage-blob-upload-python
- https://learn.microsoft.com/en-us/azure/storage/blobs/storage-retry-policy-python

## Verification and next gate

Local Python 3.12.16 standard-library tests use exact prior main code
blobs. Azure SDK not installed locally; three actual wire tests are skipped
locally and must execute in new offline hosted PR workflow (explicit import
before test, no Azure login). Existing 33 regression tests retained.
The new SDK-shaped test includes 129 fictional ÄFO and 3237 fictional ÄJO,
two runner controlled handoff after start area 65, content-addressed packs
retained and zero deletion/historical alerts. Exact current test evidence
is recorded in PR after execution; local fake metrics do not imply cloud
bytes/cost/provider proof. No source/Azure operations performed.

Next: strict real Report3Adapter composition with fake portal transport,
independent current roster before first attempt, selected season label/value
and response replay, persistent source request/time budget and complete
candidate admission. Separate approval for actual bounded private synthetic
Azure qualification (including effective scope and owner-reviewed limits),
and separately N4c.2b real national candidate. Cross-day durable pack reuse
and checkpointing before N5, N4c.3 complete fresh candidate atomically
admitted before baseline/promotion. No historical alerts from first baseline
or false deletions on incomplete observations.

Local result: 44 discovered, 41 passed (8 new boundary + 33 existing),
3 actual-SDK tests skipped due missing package; 17.911 seconds.
New SDK-shaped national fixture: 129 areas, 261 packs, 793968 compressed
pack bytes, 658 + 791 logical calls, 4000 precharged; 3237 synthetic rows,
zero deletion/historical alerts. Pack byte totals can vary slightly with
UUID/compression. Python compile and YAML parse passed. Actual SDK HTTP
header evidence remains pending hosted CI.

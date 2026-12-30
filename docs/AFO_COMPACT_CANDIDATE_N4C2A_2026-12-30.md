# N4c.2a — compact national report-3 candidate rehearsal

Skog #2710 merged; N4c.1 retained roster 129 ÄFO / 3,237 ÄJO. Adapt the
verified harvest principles: full reference map, compressed immutable data,
only new changed payloads, exact replay and no destructive interpretation
of absence. See Skog main f4d78e7d7035bc2e68c365ef094919530b39bba9,
docs/NATIONAL_HARVEST_ARCHIVE_STORAGE_DESIGN.md,
docs/COMPLETED_HARVEST_NATIONAL_STORAGE_DESIGN.md,
scripts/harvest_disk_payload.py and scripts/harvest_payload_delta.py.
The operational harvest design uses full/checkpoint/delta; the latter
content-addressed payload implementation is an isolated local precedent,
not a shared cloud production module.

## Implemented offline only

- New disposable SQLite compact journal; exact canonical receipt SHA-256,
  per-collection hash chain and atomic start/outcome/row/head transaction,
  post-commit readback, create-only initialization, explicit independent
  expected head on resume; separate writer gate for entire recovery session.
  No Azure SDK, source/browser transport, production wiring or publisher.
- Only fixed Synthetic county and compact-fixture collection namespace,
  max 129 partitions. Existing recovery callback/persist seam unchanged.
  Separate dated manifests hold complete row reference lists in original
  order, including repeated rows; exact canonical row objects compressed
  with zlib and addressed by SHA-256. Extract only nominated raw row lists
  (parsed raw_area_rows and capture TableDataFormatted, including rejected
  evidence). Preserve other fields, dates, nested data and unknown fields.
  Rebuild exact canonical JSON before existing recovery/replay. This is
  preservation of supplied parsed capture/receipt bytes, not original
  HTTP wire bytes (the producer does not retain those).
- Local shared object store preserves unchanged rows across separate
  observations and within both copies of a capture. No deletion, garbage
  collection, replacement of old manifests, synthetic-to-real migration or
  customer output. Partial receipts are evidence, not admitted snapshots.
- Reserve a maximum 8 MiB result plus 128 KiB review and 2 entries before
  committing a new start; enforce 8 MiB logical object, 512 MiB canonical
  receipt bytes per collection, 800 entries, 3 sessions, max 10,000 row
  references per receipt. Existing area-attempt and UTC window limits
  remain. Uncertain/oversized outcome stops without succeeding; start
  persists. Actual operator review before any retry of such an outcome is
  still required for live integration. Local logical bounds are not RSS,
  physical DB, network, cross-collection retention or Azure billing caps.

## Actual local rehearsal (Python 3.12.16)

18/18 tests PASS (10 new, 8 durable regressions), 23.893 s locally.
129 fictitious ÄFO / 3,237 fictitious ÄJO per day, 3 days, 387 logical
successful synthetic area fetches, 260 journal entries/day, largest
fixture row includes 700,000 hex chars from deterministic pseudo-random
bytes, duplicated in report + capture. Days are generated observations,
not actual retained data. First day 3,237 row objects, 900,885 compressed
row bytes. Unchanged second day zero new row objects/bytes, only 251,406
compressed manifest bytes. Changed third day exactly one new row object
(large fixture intentionally changed), 399,468 more compressed row bytes.
After 3 days, 3,238 unique row objects; 780 receipts. Earlier first day
reverified after third, exact canonical roundtrip. Full independently
zlib-compressed receipts 3,056,554 bytes vs compact row+manifest codec
2,054,435 bytes (32.8% lower in this fixture). SQLite file 3,608,576 bytes,
including indexes/page overhead; codec saving is not physical SQLite or
Azure cost saving. Manifest size may vary slightly due to UUID receipt
keys. No extrapolation to real compression rate. Interruption controlled
with BaseException; exact predecessor witness mismatch, budget,
corrupt/missing object, oversized receipt, repeated row/order,
global HOLD, no first-area refetch, explicit session limit checked.

## Next combined implementation before N4c live

Do not replace fixed N4a.4 synthetic namespace or current daily/report-4
collector. This proves compact representation and local atomic
recovery only. Real cloud journal must pack changed row objects into
bounded per-partition immutable bundles (do not create one Azure blob or
wire call per ÄJO row); independently verify reference manifest,
content hashes, packed byte bounds and readback after CAS, persistent
cross-run source/request/storage counters and reserve safe outcome and
close. Compare actual provider call/volume budgets to N4c.1 6,000
logical operations and 90-minute window; no cap claim now. Test capture
season readback, exact current membership and full candidate gate in the
composed adapter; retain whole original source capture and do not infer
deletions from partial runs. Same scope/schema/season only for logical
delta/reference reuse; preserve original bases, no automatic cleanup,
periodic independently restorable checkpoint policy to be evaluated
against actual change rate and cost (harvest uses 30-day starting rule).
Provider authorization/retention/private scope and one live national
candidate require separate owner decision after offline/cloud readiness.
No live or schedule change authorized.

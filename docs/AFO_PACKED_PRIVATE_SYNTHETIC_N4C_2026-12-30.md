# N4c.2a — nominated private packed national synthetic qualification

**HOLD for actual Azure** until offline hosted CI passes, the PR is merged, fresh
read-only owner IAM/retention review is recorded, and the owner explicitly approves
one run at the exact current main SHA. Previous one-run approval and run
52801405125 applied to the three-area uncompressed synthetic smoke only.
No dispatch or Azure calls occurred in preparing this change.

## Exact proposed scope

- Existing account stskogkolldata, existing private container national-algdata.
  Blob prefix `national-algdata/report3-recovery-n4-packed-synthetic/compact-fixture-n4c-<runID>-1/`.
  Only `head.json` and immutable content-addressed `packs/<sha256>.bin`.
- One manually owner-dispatched first-attempt workflow on main,
  `afo-packed-private-synthetic-smoke.yml`. Inputs: confirmation
  `N4C-PACKED-NATIONAL-SYNTHETIC-ONCE` and exact approved 40-character main SHA.
  No schedule, automated dispatch or rerun. Do not dispatch a new run ID again
  without separate approval; the input is not a technical one-use token.
- Two independent GitHub hosted jobs, each up to 20 minutes; each SDK gate permits
  at most 15 minutes from gate creation and 2,000 logical operations plus a separate
  2,000 attempted SDK transport sends. Total at most 4,000 each. First and second
  share exact head witness and UTC origin; 90-minute same-UTC-day window, no
  start within 90 minutes of UTC midnight. Infinite fenced head lease,
  release only upon acknowledged completion/handoff, no break/delete/cleanup.
- Existing fictional national fixture: 129 synthetic ÄFO, 3,237 synthetic ÄJO,
  fake browser only. Controlled pause before area 65; first 64 successful fake
  clicks, second only remaining 65, all restored; 130 durable reserved source
  attempts, no deletions or historical alerts. Independent roster is a fixture,
  not proof of fresh source coverage. No request to Älgdata, no real source payload,
  no production snapshot or customer output.
- SDK send gate accepts exact HTTPS host, fixed prefix and object keys,
  create-only PUT, leased exact strong ETag head CAS, head lease acquire/renew/release,
  bounded ranged GET only; rejects list, delete, break, other destinations/query.
  Cap head 4 KiB, pack 1 MiB, attempted PUT bytes 8 MiB/job, requested GET ranges
  512 MiB/job (16 MiB and 1 GiB total respectively); no automatic SDK retry policy,
  10-second server/connection/read timeout configuration. These are conservative
  application/SDK accounting limits, not provider-billed wire bytes or a hard
  storage/currency cap. CLI/OIDC, GitHub setup and SDK internals are not a
  provider-level firewall. Existing metered Azure operations, retained versions
  and Actions minutes can incur cost; no price or zero-cost assertion.
- No new storage resource, roles, IAM changes, retention changes, production writes,
  schedule, customer release, or commercial-rights decision. No cleanup or lease
  breaking on failure; HOLD for review, preserve checkpoint.

## Required fresh read-only review before dispatch

Confirm current account and private container identity, anonymous access off, exact
federated principal and effective role assignments/scope, versioning, blob/container
soft delete and periods, lifecycle/immutability and cost/retention implications.
Earlier evidence from N4a.4s: anonymous off, versioning on, 14-day blob/container
soft delete, no lifecycle/immutability, inherited account-level Storage Blob Data
Contributor (broader than prefix; includes delete). This is historical, not a
current authorization or a technical prefix IAM guarantee. If changed, unknown or
owner does not accept broad role for this exact synthetic-only probe: HOLD. No
settings/role modifications in this stage. Owner must explicitly approve run
scope, time, budgets and potentially metered existing charges after review.

## Offline evidence

The private-shaped non-networking fixture test exercises the same run entry
composition across two independent objects sharing the fixture store. Local:
6 passing, 1 SDK-dependent test skipped (SDK not installed); 658 + 791 logical
calls, 137,126,216 + 274,493,900 requested read bytes, 261 immutable packs,
825,309 packed bytes and maximum pack 425,205 bytes in this local replay.
Compression totals may vary slightly with IDs/ETags. Dedicated hosted offline
CI installs exact SDK versions and captures eight real SDK request constructions
with an aborting transport; no Azure login or storage access. CI must pass before
nomination advances. Actual provider response, lease and retention behavior remain unverified.

After terminal actual synthetic success, record run ID/SHA, phases, witness, limits,
version/retention evidence; otherwise preserve candidate and investigate targeted
failure. N4c real-data offline preflight and separate real-source owner gate
remain; synthetic success never authorizes national live collection or N5.

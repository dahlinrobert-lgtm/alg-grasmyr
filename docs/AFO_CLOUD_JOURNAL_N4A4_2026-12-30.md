# N4a.4 — report-3 private synthetic cloud qualification

Merged #113 / Skog #2699: local journal plus national historical replay.
This PR adds an isolated Azure SDK object adapter and an inert fixed synthetic
journal. No production collector, daily schedule, portal, registry or output
path changes. Existing report-4 Azure storage code remains unchanged.

## Contract
- Exact fixed three-area synthetic basis only. Proposed existing private
  stskogkolldata/national-algdata container; prefix
  national-algdata/report3-recovery-n4-synthetic/synthetic-n4-RUNID-ATTEMPT/.
  No container creation, enumeration, deletion, or other namespace access.
- Immutable content-addressed entry with canonical payload digest, generation,
  basis and predecessor. Upload create-only; download actual bytes and compare.
  Commit small head with same-download ETag + exclusive blob lease; verify
  committed bytes readback. A failed CAS leaves an uncommitted orphan, not a
  successful area. Restore only the exact committed chain, validate hashes,
  unique paths and scope, reconstruct fresh local workspace, reuse N4 recovery.
- Infinite lease deliberately avoids automatic expiry/takeover during a
  request. Renew and compare head before injected fetch. Clean controlled
  synthetic handoff releases the lease, supplies the exact independent head
  hash to the second runner; second runner refuses mismatch and skips the
  committed first area. No automatic break on crash, failed storage write or
  ambiguous acknowledgement; retain lease and review exact head/runner
  termination before any operator lease action. Do not retry failed workflow.
  Actual source request fencing across an administrator break is not proved.
- No separate runtime SDK credentials in offline tests. Azure SDK mapping uses
  existing OIDC login and AzureCliCredential only in explicit manual workflow.
  Fake Blob container tests verify create-only, stale CAS, competing lease,
  missing/corrupt receipt, ambiguous CAS, orphan, budget, clean handoff,
  and uncontrolled interruption with lease retained. 39 local tests (10 new,
  29 regression). SDK/provider behavior still requires actual qualification.

## N4a.4 live synthetic nomination (HOLD)
Separate owner approval before any cloud dispatch. Proposed existing OIDC
principal on alg-grasmyr main only; verify current effective data-plane rights
for exact prefix including create/read blob, lease acquire/renew/release, and
conditional overwrite of head. No role/policy/container changes. Existing
report-4 smoke configuration is evidence of prior setup, not current rights
or permission for this new prefix. No public artifacts or real data.
One fresh manual workflow run, two serial hosted jobs, max 10 minutes each,
max 100 logical storage operations per job, 24 immutable entries max, 128 KiB
per object (at most about 3.2 MiB logical object payload at once, not billed
storage or version history). SDK retries disabled, storage operation server
timeout 10 s, connection/read timeout 10 s; neither operation counters nor
these timeouts are hard wire/credential/host deadlines. No rerun, delete,
cleanup, automatic lease break or production write. Actual Azure and Actions
billing must be accepted by owner; no technical SEK cap, no new resources,
no cost estimate asserted. Use exact prefix and check existing container
retention/versioning/lifecycle eligibility before dispatch. Retain the tiny
synthetic proof according to existing authorized policy; no retention change.

Manual workflow: afo-cloud-synthetic-smoke.yml, main only, exact confirmation
N4-SYNTHETIC-ONCE, first attempt only, no schedule. First runner commits
basis, first success and second start, then intentionally pauses before
second synthetic fetch returns and releases lease. Second receives only
head hash through job output, independently restores and completes areas
2 and 3; no raw payload passed between runners. A hard machine loss retains
infinite lease and remains manual HOLD; this clean two-runner handoff is not
a destructive crash/cloud anti-rollback test. Independent handoff head detects
mismatch in this exact planned sequence, not arbitrary future consistent rollback.

After success, separate review for real-data journal bounds, current catalogue
membership, live report-3 adapter request/time/rights budget and explicit N4c
national one-shot. No report-4 ramp or additional regional 60 pilot required.
N5 only after complete verified fresh candidate and atomic promotion decision.

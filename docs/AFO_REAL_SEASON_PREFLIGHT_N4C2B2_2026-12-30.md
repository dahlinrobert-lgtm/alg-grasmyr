# N4c.2b2 — independently observed ÄFO roster and report-3 selector metadata nomination

## Verified real roster, not season or report coverage
Owner-dispatched [run 52847969579](https://github.com/dahlinrobert-lgtm/alg-grasmyr/actions/runs/52847969579),
attempt 1, exact main 18d855368abea9f47eb168b56f5c122fb05e073e,
completed success 21:55:54–21:56:09 UTC, job 163598113014 actual source step success
and 9/9 offline preflight tests. The retained catalogue + metadata hashes match.
One boundary ID-only request, 4725 bytes; exact independent 129 ÄFO equality,
observed 2026-12-30 21:56:07.053115 UTC. The 3237 ÄJO and 20 counties
are retained catalogue evidence, not freshly observed ÄJO membership.
PASS_ROSTER_ONLY, season_selector_verified=false,
national_collection_authorized=false. The committed aggregate receipt is a
transcription of the reviewed run log, not a signed provider receipt.
No raw response, ID list or statistics newly published.

## Prepared one-shot metadata probe — HOLD
After review/green CI, merge, confirm exact current main, separately approve one
owner first-attempt dispatch of afo-season-metadata-probe.yml with confirmation
N4C-REPORT3-SEASON-METADATA-ONCE and approved_sha. No automatic repeat;
the owner and SHA checks are not a technical single-use token.
Existing roster witness is valid for this probe only through 2026-12-31
21:56:07.053115 UTC; stale witness HOLD, no automatic refresh.
Reject changed catalogue/hash, counts or witness and wrong owner/revision.
Install pinned Playwright 1.56.0 and its Chromium in a 10-minute hosted job;
installation network and Actions minutes are additional to portal scope.
No Azure credentials, writes, report request or report click, county/area
selection, production/schedule/customer changes.

The existing producer uses exact report ID 3, Name ÄFO, HuntingArea 0 and
from/to selects at positions 3 and 4. The probe opens the existing portal root,
selects only the report and season choices, asserts unique enabled exact label
2026/2027 and actual value readback for both. It records only those choices,
aggregate witness digests, time and counters. No claim that choices are valid
for every area: later real collection must recheck per-area selector/readback.
Only one root GET and same-origin under-root .js/.css static GETs without query
strings; no XHR/fetch, dynamic lookup endpoints, POST, redirect, cookies sent
by the Python opener, or any other destinations through the intercepted path.
Images/font/media GETs are aborted, WebSockets blocked, service workers blocked.
All application requests failed closed except intentionally aborted passive
resources. A script requiring versioned query strings or dynamic metadata may
therefore yield HOLD. Unknown paths are not inferred safe and not queued for
retry. The real browser/portal behavior is not yet verified by offline tests.
No root/asset calls performed in development.

Application reservation: max 24 attempts, 1 MiB per body, 4 MiB total accepted
bodies (at most one extra byte to detect overflow), 60s application deadline,
10s maximum I/O timeout and 75s process + 3s kill grace. Browser route and
Python streaming checks are not an OS network firewall, hard wire-byte/cost cap,
or guarantee against browser-originated background traffic. No report
submissions via permitted application transport. Existing public technical
access only, no commercial rights conclusion. Dataset-specific terms/API limits
and actual browser setup/route behavior remain review items before broad run.
On blocked dynamic resource or missing selector: HOLD, no scope expansion,
repeat, or production run. If PASS_SEASON_ONLY, use exact observed values in
separately qualified real adapter and transport; no national authorization.

## Next larger milestone
N4c.2b3: bind real catalogue/roster/season/readback to strict real packed
candidate; set actual report, bootstrap, retry and cloud budget; retain successful
partitions and reconcile only failures. Separate approval before actual source
or private Azure work. N4c.3 completeness and atomic internal baseline promotion
(no historical alarms/deletions), cross-day continuity; N5 daily cadence decision.

Local 9 new pure tests and 9 existing roster tests passed; the actual synthetic
Chromium fixture (two tests: selector success and blocked report POST) is
staged in hosted CI. Local Chromium launch failed because its binary is absent,
not a portal or fixture result. Require hosted fixture success before nomination.

Initial hosted CI 52849287487: 18/18 pure tests PASS. Chromium installation
failed before browser test execution because ubuntu-latest resolved to
Ubuntu 26.04, unsupported by Playwright 1.56.0. Pin both dedicated workflows
to ubuntu-24.04; do not alter existing producer workflows or change Playwright.

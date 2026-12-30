# N4c.2b2 — second owner season metadata HOLD; static resource budget correction

[Run 52855771165](https://github.com/dahlinrobert-lgtm/alg-grasmyr/actions/runs/52855771165)
on exact main 48b0812263d8a6e39ca4f4d18c5e5663c66b90dd, workflow run number 2,
first attempt, actor and triggering actor owner; job 163624521566 completed/failure.
Owner/revision/freshness, 13 pure tests, and Playwright/Chromium setup passed.
Actual application step 22:46:10–22:46:21 UTC:
```json
{"status":"HOLD","reason":"TRANSPORT_HOLD","stage":"TRANSPORT_CHECK","source_gets":11,"body_bytes":386102,"blocked_requests":0,"passive_blocked":5,"route_failure_counts":{"BODY_CAP":1},"option_counts":{"REPORT_OPTIONS":39,"FROM_OPTIONS":46,"TO_OPTIONS":46},"national_collection_authorized":false}
```
The pinned code reaches TRANSPORT_CHECK only after exact report config and
both enabled 2026/2027 options and readbacks pass. Exact from/to values not
logged on HOLD; no complete PASS_SEASON_ONLY receipt. No evidence that
county/area choice is needed for this particular selector context.
One BODY_CAP route error, no policy denials, identical counts/bytes to prior
run. Because counted body bytes are below old 1 MiB single-response cap,
a streamed overflow is inconsistent with this receipt: the old declared
Content-Length branch is implicated (nondecimal or above cap). The failed
resource type, exact length and URL were not logged, so not proven oversized
or a particular script. No new source/report/Azure authorization.

## Correction (offline only)
For already allowed same-origin under-root .js/.css GET resources only,
allow each to use remaining existing 4 MiB aggregate budget; root HTML
retains 1 MiB cap. No additional URL, method, query, redirect, resource type,
dynamic lookup, county/area selection, report click, retry or authentication.
Retain 24 GET attempts, 4 MiB aggregate counted body bytes plus at most one
global overflow detection byte, 60s application, max 10s I/O, 75s process
+3s grace, 10min hosted job and no Azure. No new source calls in development.
Separate malformed/duplicate non-ASCII Content-Length, declared over cap
and streamed cap errors, plus aggregate fixed resource-type failure counters
and selector-readback-complete flag. Do not log raw values/URLs on HOLD.
Malformed declarations, larger-than-remaining resources and transport
failures still HOLD. No additional provider/wire-byte or hard cost guarantee.
This change may permit a larger individual static response but does NOT
increase aggregate allowance; explicit new owner GO required, not the
previous token. The live task remains workflow_dispatch, main exact SHA and
first owner attempt; confirmation N4C-REPORT3-SEASON-STATIC-BUDGET-ONCE.

19 pure diagnostic/transport tests and 9 retained roster regression tests
PASS locally, compile PASS. Seven hosted Chromium synthetic fixtures
required, including actual bounded fetch through fake opener with 2 MiB
static JS body, no actual source socket. Require green CI, merge, fresh
current main, separate new owner scope approval and roster witness freshness
through 2026-12-31T21:56:07.053115Z. If unchanged scope still HOLD, do not
automatically repeat or expand. No season value assumed; N4c.2b3 real adapter
can proceed only after qualified selector evidence; N4c.3 completeness and
atomic baseline; N5 separate schedule decision. No customer/production/rights
change. Existing daily snapshot producer unchanged.

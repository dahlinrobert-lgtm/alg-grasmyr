# N4c.2b2 — third live probe, separate selector observation from transport

Owner-dispatched [run 52935660826](https://github.com/dahlinrobert-lgtm/alg-grasmyr/actions/runs/52935660826)
on exact main 1efdc71e65b6ca3ad202c34337fa1fe9d862b21c, run number 3,
attempt 1, job 163889131700 completed/failure. Owner/revision/freshness, 19 pure
tests and setup passed. Application 08:59:57–09:00:07 UTC:
```json
{"status":"HOLD","reason":"TRANSPORT_HOLD","stage":"TRANSPORT_CHECK","source_gets":11,"body_bytes":1440232,"blocked_requests":3,"passive_blocked":5,"route_failure_counts":{"REQUEST_SCOPE":3},"option_counts":{"REPORT_OPTIONS":39,"FROM_OPTIONS":46,"TO_OPTIONS":46},"route_failure_resource_counts":{"other:REQUEST_SCOPE":3},"selector_readback_complete":true,"national_collection_authorized":false}
```
Static resource size issue no longer reported, under 4 MiB aggregate.
Both exact season readbacks succeeded again; values not emitted on HOLD.
Three intercepted requests denied before permitted network dispatch. The
old "other" category cannot identify method/path/resource; no proof they
are metadata or safe. Retained inspect_portal.py documents prior public JSON
Home endpoints, and project overview/producer documents LoadData/GetData
report POST, but neither establishes that these three actual requests are
those endpoints. No allowlist expansion or automatic retry.

## Correction
Keep exact same permitted root/static requests, all budget caps, report
and area selection restrictions, owner/SHA/roster gates and top-level
HOLD exit code. Add finite blocked categories: active stage, method,
resource type, origin/path family (Home, LoadData, known exact report
endpoint, static, other), query presence. Do not emit raw URLs, hostnames,
queries, bodies, headers, arbitrary exception messages, or DOM.
Check final transport after browser closes to include late interceptions.

Separate optional nested OBSERVED_SELECTOR_ONLY receipt under top-level
HOLD if both exact enabled season choices/readbacks passed, only scope
denials occurred, counts reconcile, deadline/roster freshness and budget
hold, safe bounded numeric/year-shaped values, and no blocked known
report endpoint. Bind timestamp, exact run ID, head SHA and roster hashes.
No raw values outside the two exact public selector choices; values not
matching conservative format remain omitted. Transport_qualified=false,
national_collection_authorized=false always. This is a literal observation,
not proof of functional source transport, not PASS_SEASON_ONLY, not a
real candidate freeze or permission to submit any report. Can inform
offline adapter development; verify every area selector again. Unknown
blocked calls remain blocked; never automatically permit Home/LoadData
or any path family. Need separate owner review of exact endpoints,
purpose and request budgets before real source implementation/activation.

22/22 local pure tests, 9/9 roster regression, compile PASS. Eight
Chromium synthetic cases staged; includes blocked lookup with preserved
selector observation and report POST suppression. No actual portal/Azure
operations in development. Explicit new GO for one run only after green CI,
merge, exact current main, witness still fresh (through 2026-12-31T21:56:07Z).
New confirmation N4C-REPORT3-SEASON-OBSERVATION-ONCE; old approvals consumed.
No new area/report calls, data publication/customer/production/schedule
changes. Full real transport/collection still HOLD; N4c.2b3 offline adapter
can use scoped observed values once obtained and reviewed, but not live
until separately qualified.

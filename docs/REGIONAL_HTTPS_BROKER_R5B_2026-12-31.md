# R5b.3c — isolated browser / metered HTTPS broker fixture

#144/#2801 merged; retained actual candidate 716238 / ALG-AREA-000023,
30 recorded requests / 24 signatures (previous evidence, not provider limit).
This qualification is synthetic only: an invented HTTPS server on 127.0.0.1
in the parent namespace; Chromium with only lo in a separate Linux namespace.
A private Unix socket bridges the namespaces. A direct TCP negative control
from the isolated child to parent server must fail. Broker origin cannot be
changed to a real domain. No provider data, access, source calls or writes.

Broker serializes requests, binds fixed document + report shape/values,
private random token and exactly one arm action. SQLite commits before
HTTPSConnection sends; zero retry/redirect handling, TLS hostname and CA
verification enabled; non-2xx/HOLD cannot reach rendered content. Bounded
framing and response body; rejects malformed or duplicate keys, uncertain
transport, unknown scope and exhausted budget. The browser only fulfills
admitted response or aborts, never continues; websocket closes, service workers
blocked. Independent server checks committed charge, cookie and report body.
One Secure HttpOnly cookie is delivered by actual browser navigation and sent
back by its normal UI click; never logs values. Browser-only synthetic selector
readback, no stale result, one click. Witness header and token are synthetic,
not proposed source headers. Bad TLS charged attempt can have zero HTTP
arrivals, no refund. No generic proxy, source adapter or live dispatch.

Local 55 discovered: 40 passed / 15 dedicated skips, compile/YAML PASS.
Hosted distinct-namespace actual HTTPS fixture pending: success, redirect,
throttle, untrusted TLS, missing cookie, duplicate, other origin and websocket.
Network namespace capability not available locally as proven in #144; no
substitution outside isolation.

Next: if PASS, use existing exact retained selector/identity/readback
and 24-signature/30-total cap in a separate source-specific normal-UI adapter
with conservative supported headers/cookies/encoding and full scope checks,
no direct backend calls. Actual portal TLS/session compatibility not yet
verified, unsupported formats must HOLD. Nominate exact immutable owner
approval workflow and bounded time before any actual dispatch. A distinct
shared fenced cross-runner ledger and safe publication remain R5c; R6 measured
combined demand/allowed rates/quiet window/90 identity reviews; R7 120. Keep
prior successful 30-area baseline, per-area recovery, no new 14-day wait.

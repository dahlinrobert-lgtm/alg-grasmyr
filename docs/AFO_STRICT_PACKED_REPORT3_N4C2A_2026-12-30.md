# N4c.2a — strict Report3Adapter / packed journal composition, offline

Base alg-grasmyr 72243c07819b3c7926efda0cf98496cba1d73f5d (#117 merged),
Skog #2719 merged. New opt-in strict fixture schema combines actual
Report3Adapter.fetch and collect_one with the packed journal and SDK-shaped
storage fixture. No portal launch, live data, credentials, Azure, schedule,
production publisher or rights change.

## Contract

- Independently supplied fixture boundary roster (exact sorted distinct ÄFO
  IDs, observed UTC <= opened and no more than 24h old) must equal exact
  synthetic catalogue roster (<=129), with global unique expected ÄJO IDs.
  Catalogue digest is canonical synthetic candidate-list hash, not actual
  downloaded CSV hash. Bind full roster, its digest, exact season label and
  expected enabled selector values, source attempt ceiling and window into
  immutable basis. Freeze revalidation precedes storage/portal work. Actual
  fresh independent national roster/catalogue authority is still unqualified.
- Strict opt-in collect_one mode checks both season options before selection
  and again before click: one exact enabled label/value, no duplicate
  label/value, observed selected value must match. Labels are trimmed by
  existing selector_options (not raw DOM bytes). Report/county/ÄFO/current
  boundary checks and exact response POST origin/path retained. Wrong
  season scope/response title/row or membership fails closed; rejected
  response retained for explicitly repaired area. No fuzzy matching or
  relaxed count interpretation.
- Use actual Report3Adapter with explicit injected fixture preparation and
  actual collect_one against non-networking fake pages. Strict fixture
  markers are a development contract not independent access-control
  security. No default real browser entry. Legacy and previous recovery
  defaults unchanged; strict schema only admitted by explicit packed
  validation. Successful record recomputed from captured parsed response
  before commit and again on restore with capture timestamp inside
  start/outcome interval and strict season evidence, even if a record digest
  was recomputed. Not proof of response authenticity, actual HTTP body
  bytes or request-body correlation.
- Each durable start reserves one logical source attempt before callback,
  including interrupted/missing result, max three per area and frozen total
  <=3*roster. On restart derive count from all persisted starts; ceiling
  cannot reset, exhausted partial candidate cannot admit baseline.
  One report click per actual collect_one invocation, not a wire request
  counter or hard process deadline: setup, page subresources, retries inside
  provider/client, cancellation/close, actual network/RSS/SEK caps need
  separate qualification. Existing UTC deadline/await bounds retained.
  Global HOLD is durable; review requires explicit targeted repair,
  successful areas never refetched; receipt complete only if all frozen
  per-area records validate. No promotion or change-event writer.
- SDK namespace remains fixed anonymous .invalid; head lease/ETag, packs
  and operation grants unchanged. Actual private synthetic Azure proof
  for this new packed scope still requires explicit separate approval.
  Production daily/report-4 workflows untouched; dedicated PR CI uses
  Playwright Python package only, no browser install or portal request.
  Seven existing relevant PR tests also run by path; prior retained
  GitHub-pinned data replay may read existing repository data, not source.

## Verification

Python 3.12.16: 84 discovered, 81 PASS incl 11 new strict tests, three
actual SDK wire tests skipped locally (package absent; existing SDK CI
runs those); 21.566s. Current main regression inputs verified by Git
blob. Local strict national fixture 129/3237, pause after start 65,
129 successful fictional clicks, 130 reserved logical attempts (one
interrupted), 261 packs/825262 compressed bytes (UUID variation),
658+791 logical fake storage operations, 4000 precharged, no false
deletion/historical alerts. Exact earlier successful packs preserved.
Wrong/stale roster, wrong/ambiguous label/value/no click, wrong-season
response targeted repair, global HOLD, aggregate ceiling on normal and
interrupted resume, expired deadline, forged record digest with changed
season on restore tested. CI evidence to be recorded after execution.

## Next
Review actual proof scope: independently qualified current real roster and
exact season control evidence (not fake selector values), bounded source
transport/request accounting and process/network limits, exact private
packed namespace and effective IAM/retention. Stage separate actual
synthetic Azure N4c packed two-runner qualification with owner-approved
scope and cost/time ceiling before dispatch; no older one-shot approval
reuse. Then separately owner-approved N4c.2b real national candidate,
N4c.3 completeness and atomic internal baseline/promotion, cross-day
durable pack reuse/checkpoints before recurring N5 and separate schedule.

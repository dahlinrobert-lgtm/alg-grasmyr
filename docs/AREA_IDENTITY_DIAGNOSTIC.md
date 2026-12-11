# Portal area identity diagnostic

This workflow is a manual, read-only investigation of portal identifiers that
are present in a fresh selector crawl but are not yet represented in the
repository-owned identity registry.

## Scope

- Refreshes the same six counties used by the daily regional pilot.
- Inspects requested portal IDs against the fresh current/historical selector
  observations and the committed identity registry.
- Reports exact portal-ID matches and normalized fingerprint candidates.
- A fingerprint match is a review candidate only; it never authorizes an
  automatic merge or identity allocation.

## Safety

The workflow does not download hunting statistics, write the identity registry,
allocate an `area_id`, alter snapshots, update the dashboard, or publish
customer-facing data. The selector catalogue and sanitized diagnostic report
are retained as a 30-day Actions artifact for provenance and review.

Run manually with `confirm_read_only=true`.

## Run 1 investigation (2026-12-11)

The first manual dispatch successfully ran the regression tests (23 passed) and
refreshed the six-county selector catalogue (3,714 observations, 1,857 unique
portal IDs, 1,857 current and 1,857 historical observations, zero missing
core fields). The diagnostic CLI then failed before producing its report
because direct execution set Python's import path to `scripts/`, making
`from scripts.area_identity import ...` unavailable. The uploaded artifact
therefore contains the CSV and catalogue JSON but no diagnostic JSON.

The refreshed catalogue does not contain portal ID `719375`. This is a
catalogue observation only; it does not prove whether the ID appeared in a
transient selector response or another runtime catalogue. The earlier daily
run #44 reported 1,860 unique IDs, three more than this manual refresh. That
difference must be investigated without allocating IDs or changing snapshots.

The CLI now adds the repository root to `sys.path`, the workflow invokes it
as a module, and a subprocess regression test verifies that a missing requested
portal ID produces a successful diagnostic report with
`missing_requested_portal_ids` rather than failing the workflow.

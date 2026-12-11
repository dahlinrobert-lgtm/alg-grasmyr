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

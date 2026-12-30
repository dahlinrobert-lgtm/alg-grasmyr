"""Review-only continuity rehearsal; never emits or writes customer events."""
from __future__ import annotations

from collections import Counter
import hashlib
import json

from .afo_recovery_checkpoint import digest, validate_record, ReviewAreaError
from .afo_recovery_adapter import report_title_matches
from .compare_national_ajo_snapshots import compare_afo, row_fields, stable_ajo_id


def review_day(root, basis, *, omitted_ids=()):
    """Validate retained files without fabricating a live capture receipt."""
    candidates = basis["candidates"]
    omitted = set(omitted_ids)
    if not omitted <= set(candidates):
        raise ValueError("Unknown omitted area")
    day = basis["snapshot_date"]
    observed = {p.parent.name: p for p in root.glob(f"*/{day}.json")}
    accepted, hashes, rejected = {}, {}, {}
    for afo, item in sorted(candidates.items()):
        if afo in omitted or afo not in observed:
            rejected[afo] = "missing"
            continue
        try:
            raw = observed[afo].read_bytes()
            record = json.loads(raw)
            validate_record(item, record, basis)
            if not report_title_matches(item, record.get("report_name_from_api")):
                raise ReviewAreaError("Title mismatch")
            fields = [row_fields(r) for r in record["raw_area_rows"]]
            accepted[afo] = {"rows": {stable_ajo_id(f): f for f in fields}}
            hashes[afo] = hashlib.sha256(raw).hexdigest()
        except (OSError, ValueError, KeyError, TypeError, AttributeError, ReviewAreaError) as exc:
            rejected[afo] = type(exc).__name__
    extras = sorted(set(observed) - set(candidates))
    scope = digest({k: basis[k] for k in ("catalogue_sha256", "hunting_season", "boundary_mode", "report_id", "candidates")})
    return {"day": day, "scope_sha256": scope, "complete": not rejected and not extras,
            "areas": accepted, "hashes": hashes, "rejected": rejected, "extra_ids": extras}


def admit(previous, observation):
    """Pure review reducer; incomplete input cannot replace a complete baseline.

    Only comparable, strictly newer complete days yield a diagnostic diff.
    No publication path; raw field changes are not interpreted as customer events.
    """
    result = {"deletion_events": 0, "historical_alerts": 0, "production_write": False,
              "activation_allowed": False, "diagnostic_diff": None}
    if not observation["complete"]:
        return previous, {**result, "status": "quarantined_partial"}
    if previous is None:
        return observation, {**result, "status": "first_baseline"}
    if previous["scope_sha256"] != observation["scope_sha256"]:
        return previous, {**result, "status": "hold_scope_changed"}
    if observation["day"] <= previous["day"]:
        exact = (observation["day"] == previous["day"] and observation["hashes"] == previous["hashes"])
        return previous, {**result, "status": "exact_replay" if exact else "hold_late_or_conflicting"}
    counts = Counter()
    for afo, old in previous["areas"].items():
        diff = compare_afo(old, observation["areas"][afo])
        counts["added"] += len(diff["added_rows"])
        counts["missing_unconfirmed"] += len(diff["missing_rows_unconfirmed"])
        counts["changed"] += len(diff["changed_rows"])
        counts["unchanged"] += diff["unchanged_row_count"]
    return observation, {**result, "status": "complete_diagnostic",
                         "diagnostic_diff": dict(counts)}

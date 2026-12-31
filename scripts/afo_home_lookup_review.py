"""N4c.2b3c2a: retain partial observed lookup shape without another probe.

Historical, non-executable review only. No request construction, network,
storage, credentials, guessed fourth field or transport authority.
"""
from pathlib import Path
import json

from . import afo_home_request_shape as shape
from . import afo_real_report3_review as scope
from . import afo_season_metadata as s

EVIDENCE = Path("docs/evidence/n4c-home-shape-52965148736.json")
EVIDENCE_SHA256 = "94d7151079779fc8cc33d16d924ceb60b5028927b34a3398c276c7cf790ef249"
RUN = "52965148736"
HEAD = "daad8d366b05ccce4b0d7f005e4a29fcc8433618"
OBSERVED = "2026-12-31T12:32:19.728347+00:00"


def review(raw, meta, roster, season, action, evidence):
    """Bind the exact reviewed transcript and independently pinned prerequisites."""
    if s.digest(evidence) != EVIDENCE_SHA256:
        raise ValueError("Unreviewed lookup shape receipt")
    previous = scope.review_scope(raw, meta, roster, season)
    prior = shape.validate_prior(action, previous)
    receipt = json.loads(evidence)
    obs = receipt["selector_observation"]
    expected = {
        "status": "HOLD", "reason": "TRANSPORT_HOLD", "stage": "TRANSPORT_CHECK",
        "source_gets": 11, "body_bytes": 1440232, "blocked_requests": 3,
        "passive_blocked": 5, "route_failure_counts": {"REQUEST_SCOPE": 3},
        "option_counts": {"REPORT_OPTIONS": 39, "FROM_OPTIONS": 46, "TO_OPTIONS": 46},
        "route_failure_resource_counts": {"other:REQUEST_SCOPE": 3},
        "selector_readback_complete": True,
        "blocked_request_classes": previous["blocked_request_classes"],
        "national_collection_authorized": False, "transport_qualified": False,
        "post_submissions_via_guard": 0, "endpoint_purpose_verified": False,
        "request_values_retained": False, "request_shape_status": "HOLD",
        "action_diagnostic_status": "ENDPOINT_ACTIONS_OBSERVED_ONLY",
        "action_observations": prior["action_observations"],
        "prior_action_run_id": shape.RUN, "prior_action_sha256": shape.EVIDENCE_SHA256,
        "prior_diagnostic_run_id": prior["prior_diagnostic_run_id"],
        "prior_diagnostic_sha256": prior["prior_diagnostic_sha256"],
    }
    if set(receipt) != set(expected) | {"selector_observation", "request_shape_observations"}:
        raise ValueError("Unexpected receipt fields")
    if any(scope.canonical(receipt[k]) != scope.canonical(v) for k,v in expected.items()):
        raise ValueError("Receipt facts changed")
    expected_obs = dict(prior["selector_observation"], run_id=RUN, head_sha=HEAD,
                        observed_utc=OBSERVED)
    if scope.canonical(obs) != scope.canonical(expected_obs):
        raise ValueError("Selector observation changed")
    roster_sha = s.qualify_witness(raw, meta, json.loads(roster), s.utc(OBSERVED))
    if obs["roster_sha256"] != roster_sha or obs["roster_receipt_sha256"] != s.digest(roster):
        raise ValueError("Historical roster mismatch")
    fields = [{"name": "AfoId", "value_kind": "INTEGER"},
              {"name": "HuntingSeasonEnd", "value_kind": "EXACT_OBSERVED_SEASON"},
              {"name": "HuntingSeasonStart", "value_kind": "EXACT_OBSERVED_SEASON"}]
    expected_rows = [
        {"stage": stage, "shape_status": "HOLD", "media_type": "application/json",
         "fields": fields, "unknown_field_count": 1, "structured_field_count": 0,
         "request_body_bytes": 92, "field_count": 4,
         "reason": "REDACTED_OR_STRUCTURED_FIELDS", "transmitted": False}
        for stage in shape.d.STAGES
    ]
    if scope.canonical(receipt["request_shape_observations"]) != scope.canonical(expected_rows):
        raise ValueError("Partial request shape changed")
    return {
        "schema": "afo_home_lookup_partial_review_v1",
        "status": "REVIEW_PARTIAL_SHAPE_ONLY",
        "run_id": RUN, "head_sha": HEAD, "observed_utc": OBSERVED,
        "evidence_sha256": EVIDENCE_SHA256, "prior_action_sha256": shape.EVIDENCE_SHA256,
        "candidate_sha256": previous["candidate_sha256"], "roster_sha256": roster_sha,
        "afo": previous["afo"], "ajo": previous["ajo"], "counties": previous["counties"],
        "action": shape.ACTION, "media_type": "application/json", "method": "POST",
        "fields": fields, "unknown_field_count": 1, "observation_count": 3,
        "unknown_field_name": None, "unknown_field_kind": None,
        "parameter_semantics_verified": False, "response_schema_verified": False,
        "endpoint_purpose_verified": False, "transport_qualified": False,
        "national_collection_authorized": False, "executable": False,
        "membership_fresh_source": False, "request_values_retained": False,
        "post_submissions_via_guard": 0,
    }


def validate(candidate, *inputs):
    if scope.canonical(candidate) != scope.canonical(review(*inputs)):
        raise ValueError("Edited or incomplete review")

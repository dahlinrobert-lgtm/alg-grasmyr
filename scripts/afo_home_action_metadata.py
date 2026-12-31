"""N4c.2b3b2: bounded denied action metadata independent of static literals.

The unchanged transport guard denies all POSTs. Name observation is not
endpoint qualification. No raw URL, header, request body or response is logged.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from . import afo_home_endpoint_diagnostic as d
from . import afo_season_metadata as s

CONFIRM = "N4C-REPORT3-DENIED-ACTION-METADATA-ONCE"
EVIDENCE = Path("docs/evidence/n4c-home-names-52943500950.json")
EVIDENCE_SHA256 = "8ae7bb5ee3e985f6c14980f6d48cffff26570be4abadf1c3f7959b3acceed717"
HEAD = "d02166f54b4709937a2e57a8ff6f2b4250a58cb5"
RUN = "52943500950"
# Conventional MVC action shape: alphabetic identifier, optional underscores,
# recognizable verb + Pascal/camel/underscore noun, or a few generic actions.
# No digit-bearing identifiers, opaque path segments, or user-supplied values.
ACTION = re.compile(r"[A-Za-z][A-Za-z_]{2,47}")
ROUTINE = re.compile(r"(?i:Get|Load|List|Select|Set|Update|Change|Init|Filter|Find|Fetch|Read|Render|Populate|Reset|Save|Refresh|Validate|Search|Check|Apply|Clear|Bind|Build|Create|Remove|Delete|Post|On|Handle|Request|Fill)(?:[A-Z][A-Za-z_]*|_[A-Za-z][A-Za-z_]*)")
GENERIC = {"index", "initialize", "init", "filter", "search", "select", "change", "update", "refresh", "settings"}
# Session can be a conventional action noun; actual token/credential-like
# action names are suppressed even if conventional. No values are captured.
SENSITIVE = re.compile(r"token|password|secret|cookie|credential|auth|apikey|privatekey|bearer", re.I)


def classify(method, url, resource, stage):
    """Observe conventional public action identifier, never arbitrary URL."""
    if method != "POST" or resource != "xhr" or stage not in d.STAGES:
        return "UNEXPECTED_CLASS", None
    if not isinstance(url, str) or not url.startswith(s.ROOT+"Home/"):
        return "OUTSIDE_EXACT_HOME", None
    action = url[len(s.ROOT+"Home/"):]
    if not ACTION.fullmatch(action):
        return "ACTION_GRAMMAR_REJECTED", None
    if SENSITIVE.search(action):
        return "SENSITIVE_NAME_REDACTED", None
    if action.casefold() not in GENERIC and not ROUTINE.fullmatch(action):
        return "ACTION_SHAPE_REJECTED", None
    return "DENIED_ACTION_OBSERVED", action


class ActionBudget(d.NamesBudget):
    """Keep normal route guard and prior literal witness; record only safe action names."""
    def __init__(self, clock=s.time.monotonic):
        super().__init__(clock)
        self.action_rows = []

    def reserve(self, method, url, resource):
        try:
            return super().reserve(method, url, resource)
        except s.ProbeHold as exc:
            if exc.reason is s.Reason.REQUEST_SCOPE and len(self.action_rows) < len(d.STAGES):
                status, action = classify(method, url, resource, self.stage)
                self.action_rows.append((self.stage, status, action))
            raise


def validate_prior(raw, previous):
    if s.digest(raw) != EVIDENCE_SHA256:
        raise ValueError("Unreviewed names-only run evidence")
    receipt = json.loads(raw)
    obs = receipt["selector_observation"]
    if (receipt["status"] != "HOLD" or receipt["reason"] != "TRANSPORT_HOLD"
            or receipt["endpoint_diagnostic_status"] != "HOLD"
            or receipt["endpoint_observations"] != []
            or receipt["endpoint_purpose_verified"] is not False
            or receipt["post_submissions_via_guard"] != 0
            or receipt["transport_qualified"] is not False
            or receipt["national_collection_authorized"] is not False
            or receipt["blocked_request_classes"] != d.EXPECTED_CLASSES
            or obs["head_sha"] != HEAD or obs["run_id"] != RUN
            or obs["choices"] != previous["season_choices"]
            or obs["roster_sha256"] != previous["roster_sha256"]
            or obs["roster_receipt_sha256"] != previous["roster_receipt_sha256"]):
        raise ValueError("Prior names-only receipt mismatch")
    return receipt


def owner(env):
    if env.get("N4C_SEASON_CONFIRMATION") != CONFIRM:
        raise ValueError("Separate action metadata owner approval required")
    s.owner(dict(env, N4C_SEASON_CONFIRMATION=s.CONFIRM))


def precheck(env, at):
    owner(env)
    previous, roster_sha, roster_receipt = d.precheck(dict(env, N4C_SEASON_CONFIRMATION=d.CONFIRM), at)
    validate_prior(EVIDENCE.read_bytes(), previous)
    return previous, roster_sha, roster_receipt


def result(budget, exc, roster, roster_receipt, at, env, previous):
    out = s.hold_receipt(budget, exc)
    out.update({"action_diagnostic_status": "HOLD", "action_observations": [],
                "prior_diagnostic_run_id": RUN, "prior_diagnostic_sha256": EVIDENCE_SHA256,
                "transport_qualified": False, "national_collection_authorized": False,
                "post_submissions_via_guard": 0, "endpoint_purpose_verified": False})
    partial = s.partial_observation(budget, exc, roster, roster_receipt, at, env)
    if partial is not None:
        out["selector_observation"] = partial
    if (partial is None or partial["choices"] != previous["season_choices"]
            or previous["blocked_request_classes"] != d.EXPECTED_CLASSES
            or budget.blocked_request_classes != d.EXPECTED_CLASSES
            or budget.name_overflow or len(budget.action_rows) != len(d.STAGES)
            or len(budget.denied_names) != len(d.STAGES)
            or sorted(x[0] for x in budget.action_rows) != sorted(d.STAGES)
            or sorted(x[0] for x in budget.denied_names) != sorted(d.STAGES)):
        return out
    old = dict(budget.denied_names)
    for stage, status, action in budget.action_rows:
        prior_name = old[stage]
        witness = budget.literals.get(prior_name)
        static_status = ("STATIC_LITERAL_LIMIT" if budget.literal_overflow else
                         "PRIOR_NAME_REJECTED" if prior_name is None else
                         "CORROBORATED" if witness is not None else "NO_EXACT_LITERAL")
        row = {"stage": stage, "method": "POST", "resource": "xhr",
               "action_status": status, "prior_static_status": static_status,
               "transmitted": False}
        if action is not None:
            row.update(action=action, controller="Home", evidence="DENIED_ROUTE_METADATA_ONLY")
            if witness is not None and prior_name == "Home/"+action:
                row["static_literal"] = witness
        elif witness is not None and not budget.literal_overflow and status != "SENSITIVE_NAME_REDACTED":
            # Previously admissible exact public literal is independent evidence.
            row.update(action=prior_name[5:], controller="Home",
                       evidence="STATIC_LITERAL_CORROBORATED", static_literal=witness)
        out["action_observations"].append(row)
    if all("action" in row for row in out["action_observations"]):
        out["action_diagnostic_status"] = "ENDPOINT_ACTIONS_OBSERVED_ONLY"
    return out


def main():
    previous, roster, receipt = precheck(os.environ, s.now_utc())
    budget = ActionBudget()
    try:
        s.observe(budget)
    except Exception as exc:
        out = result(budget, exc, roster, receipt, s.now_utc(), os.environ, previous)
    else:
        out = {"status": "HOLD", "action_diagnostic_status": "HOLD",
               "reason": "EXPECTED_DENIALS_NOT_OBSERVED", "action_observations": [],
               "source_gets": budget.gets, "body_bytes": budget.bytes,
               "transport_qualified": False, "national_collection_authorized": False}
    print(json.dumps(out))
    if out["action_diagnostic_status"] != "ENDPOINT_ACTIONS_OBSERVED_ONLY":
        raise SystemExit(1)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        print(json.dumps({"status": "HOLD", "action_diagnostic_status": "HOLD",
                          "reason": "PRECHECK_FAILED", "national_collection_authorized": False}))
        raise SystemExit(1)

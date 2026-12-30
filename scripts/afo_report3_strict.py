"""Strict offline report-3 composition. No live portal/SDK factory or CLI."""
from __future__ import annotations

import copy
import re
from datetime import datetime, timedelta

from .afo_recovery_checkpoint import (
    freeze, digest, utc, ReviewAreaError, GlobalHold,
)
from .afo_recovery_adapter import ADAPTER_SCHEMA, Report3Adapter, make_record

STRICT_SCHEMA = "afo_report3_strict_fixture_v1"
ROSTER_SCHEMA = "independent_boundary_fixture_v1"


def _season_contract(season, choices):
    if (not isinstance(choices, dict) or set(choices) != {"from", "to"}
            or not re.fullmatch(r"[0-9]{4}/[0-9]{4}", season)):
        raise ValueError("Invalid fixture season contract")
    for option in choices.values():
        if (not isinstance(option, dict) or set(option) != {"label", "value"}
                or option["label"] != season
                or not isinstance(option["value"], str)
                or not option["value"] or len(option["value"]) > 128):
            raise ValueError("Exact season label/value required")


def freeze_strict(collection, candidates, roster, choices, opened, *,
                  source_attempt_limit=None, max_attempts=3, window_minutes=90):
    """Bind independent fixture roster, exact catalogue, season and attempt ceiling.

    Roster and catalogue are separately supplied fixture inputs, not evidence
    of a fresh real boundary query; no actual source transport is admitted.
    """
    opened = utc(opened)
    if (not isinstance(collection, str)
            or not re.fullmatch(r"compact-fixture-[a-zA-Z0-9_-]{1,48}", collection)
            or not isinstance(candidates, list) or not 1 <= len(candidates) <= 129
            or type(max_attempts) is not int or type(window_minutes) is not int):
        raise ValueError("Invalid strict fixture scope")
    candidates = sorted(copy.deepcopy(candidates), key=lambda x:x["afo_id"])
    season = candidates[0]["hunting_season"]
    _season_contract(season, choices)
    for item in candidates:
        if (set(item) != {"afo_id","county","county_portal_value","afo_name",
                          "afo_portal_value","hunting_season","expected_ajo_ids"}
                or item["county"] != "Synthetic"
                or not re.fullmatch(r"[0-9]{1,2}", item["county_portal_value"])
                or not re.fullmatch(r"[0-9]{1,3}", item["afo_portal_value"])
                or item["afo_id"] != f'{int(item["county_portal_value"]):02d}-{int(item["afo_portal_value"]):03d}'):
            raise ValueError("Exact synthetic geographic scope required")
    if (not isinstance(roster, dict) or set(roster) != {"schema","observed_utc","afo_ids"}
            or roster["schema"] != ROSTER_SCHEMA or not isinstance(roster["afo_ids"], list)
            or roster["afo_ids"] != [item["afo_id"] for item in candidates]
            or len(set(roster["afo_ids"])) != len(candidates)):
        raise ValueError("Independent boundary roster mismatch")
    observed = utc(datetime.fromisoformat(roster["observed_utc"]))
    if not opened-timedelta(hours=24) <= observed <= opened:
        raise ValueError("Independent fixture roster stale or future")
    maximum = len(candidates)*max_attempts
    if source_attempt_limit is None:
        source_attempt_limit = maximum
    if type(source_attempt_limit) is not int or not 1 <= source_attempt_limit <= maximum:
        raise ValueError("Invalid cumulative source attempt ceiling")
    b = freeze(collection, opened.date().isoformat(), season, candidates,
               digest(candidates), opened, max_attempts=max_attempts, window_minutes=window_minutes)
    b.update(adapter_schema=STRICT_SCHEMA, independent_roster=copy.deepcopy(roster),
             roster_sha256=digest(roster), season_choices=copy.deepcopy(choices),
             source_attempt_limit=source_attempt_limit)
    return b


def validate_basis(b):
    opened = utc(datetime.fromisoformat(b["opened_utc"]))
    deadline = utc(datetime.fromisoformat(b["deadline_utc"]))
    seconds = (deadline-opened).total_seconds()
    minutes = int(seconds/60)
    if seconds != minutes*60 or not 1 <= minutes <= 90:
        raise ValueError("Strict window outside bound")
    expected = freeze_strict(b["collection_id"], list(b["candidates"].values()),
                             b["independent_roster"], b["season_choices"], opened,
                             max_attempts=b["max_attempts"], window_minutes=minutes,
                             source_attempt_limit=b["source_attempt_limit"])
    if b != expected:
        raise ValueError("Strict frozen basis mismatch")


def validate_season_capture(basis, capture):
    observed = capture.get("strict_season_readback")
    if (observed != basis["season_choices"]
            or not isinstance(capture.get("selector_readback"), dict)
            or any(capture["selector_readback"].get(k) != v["value"]
                   for k,v in basis["season_choices"].items())):
        error = ReviewAreaError("Strict observed season label/value mismatch")
        error.evidence = capture
        raise error


def validate_success(item, basis, record, start, end):
    """Replay exact captured report with independent scope and a bounded interval."""
    capture = record["source_capture"]
    validate_season_capture(basis, capture)
    received = utc(datetime.fromisoformat(capture["received_at_utc"]))
    if not start <= received <= end or make_record(item, basis, capture) != record:
        raise ReviewAreaError("Strict accepted capture/record replay mismatch")


async def run_strict_packed(objects, basis, browser, now, sleep, *, prepare,
                            initialize=False, expected_head=None, controlled_handoff=False,
                            repaired_ids=(), **limits):
    """Only explicit injected fixture pages are admitted; no default browser setup."""
    from . import snapshot_national_afo as producer
    from .afo_packed_cloud_candidate import recover_packed
    validate_basis(basis)
    # This marker is a fixture contract, not an access-control boundary.
    if getattr(browser, "offline_fixture", None) is not True:
        raise ValueError("Explicit offline browser fixture required")
    async def fixture_prepare(b):
        page = await prepare(b)
        if getattr(page, "offline_fixture", None) is not True:
            raise GlobalHold("Explicit offline page fixture required")
        return page
    async def capture(page, item, season, **kwargs):
        result = await producer.collect_one(page, item, season,
                                           strict_season=basis["season_choices"], **kwargs)
        validate_season_capture(basis, result)
        return result
    adapter = Report3Adapter(browser, dict(basis, adapter_schema=ADAPTER_SCHEMA), now,
                             prepare=fixture_prepare, capture=capture)
    try:
        return await recover_packed(objects, basis, adapter.fetch, now, sleep,
                                    initialize=initialize, expected_head=expected_head,
                                    controlled_handoff=controlled_handoff,
                                    repaired_ids=repaired_ids, **limits)
    finally:
        await adapter.close()

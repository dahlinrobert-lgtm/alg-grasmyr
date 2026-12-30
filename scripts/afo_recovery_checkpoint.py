"""Staged, injectable report-3 recovery contract. No network or production writer."""
from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path

SCHEMA = "afo_recovery_v1"
ID = re.compile(r"[0-9]{2}-[0-9]{3}")


class TransientAreaError(Exception):
    """Retry a single area on a later pass, within the frozen budget."""


class ReviewAreaError(Exception):
    """Requires targeted repair/review rather than an automatic extra request."""


class GlobalHold(Exception):
    """Rate limit, access denial, systemic issue: no further requests."""


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def digest(value):
    return hashlib.sha256(encoded(value)).hexdigest()


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def create(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temp.open("xb") as f:
            f.write(encoded(value))
            f.flush()
            os.fsync(f.fileno())
        os.link(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def utc(value):
    if value.tzinfo is None or value.utcoffset() != timedelta(0):
        raise ValueError("UTC timestamp required")
    return value


def freeze(collection_id, day, season, candidates, catalog_sha256, opened,
           max_attempts=3, window_minutes=90):
    """Freeze caller's authorized envelope; defaults are proposed offline bounds."""
    opened = utc(opened)
    if (opened.date().isoformat() != day or not re.fullmatch(r"[a-zA-Z0-9_-]+", collection_id)
        or not re.fullmatch(r"[0-9a-f]{64}", catalog_sha256)
        or not 1 <= max_attempts <= 3 or not 1 <= window_minutes <= 90):
        raise ValueError("Invalid collection envelope")
    expected = {c["afo_id"]: c for c in candidates}
    if not expected or len(expected) != len(candidates) or not all(ID.fullmatch(k) for k in expected):
        raise ValueError("Invalid frozen candidate set")
    all_ajo = []
    for c in candidates:
        if c.get("hunting_season") != season:
            raise ValueError("Candidate season mismatch")
        if not all(isinstance(c.get(k), str) and c[k].strip() for k in ("county", "county_portal_value", "afo_name", "afo_portal_value")):
            raise ValueError("Missing frozen geographic scope")
        ids = c.get("expected_ajo_ids")
        if not isinstance(ids, list) or not ids or not all(isinstance(x, str) and x.isascii() and x.isdigit() for x in ids):
            raise ValueError("Invalid expected ÄJO membership")
        all_ajo.extend(ids)
    if len(all_ajo) != len(set(all_ajo)):
        raise ValueError("Duplicate frozen ÄJO membership")
    deadline = min(opened + timedelta(minutes=window_minutes),
                   opened.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1))
    return {"schema": SCHEMA, "collection_id": collection_id, "snapshot_date": day,
            "hunting_season": season, "boundary_mode": "current", "report_id": "3",
            "catalogue_sha256": catalog_sha256, "opened_utc": opened.isoformat(),
            "deadline_utc": deadline.isoformat(), "max_attempts": max_attempts,
            "candidates": expected}


def validate_record(item, record, basis):
    """Bind the fetched report, exact member set, scope and non-missing counts."""
    from .compare_national_ajo_snapshots import row_fields, stable_ajo_id
    for k in ("afo_id", "county", "county_portal_value", "afo_name", "afo_portal_value", "hunting_season"):
        if record.get(k) != item.get(k):
            raise ReviewAreaError(f"Scope mismatch: {k}")
    if (record.get("snapshot_date"), record.get("boundary_mode"), str(record.get("report_id")),
        record.get("data_status")) != (basis["snapshot_date"], "current", "3", "area_rows_available"):
        raise ReviewAreaError("Record date/report/boundary/status mismatch")
    rows = record.get("raw_area_rows")
    if not isinstance(rows, list) or not rows or len(rows) != record.get("source_row_count"):
        raise ReviewAreaError("Missing or incomplete source rows")
    observed = {}
    for raw in rows:
        try:
            fields = row_fields(raw)
            pid = stable_ajo_id(fields)
        except ValueError as exc:
            raise ReviewAreaError("Malformed source row") from exc
        if pid in observed or fields.get("Season") != basis["hunting_season"]:
            raise ReviewAreaError("Duplicate or wrong-season row")
        observed[pid] = fields
    expected = item["expected_ajo_ids"]
    if len(expected) != len(set(expected)) or set(observed) != set(expected):
        raise ReviewAreaError("Wrong or incomplete area membership")
    for raw_key, total_key in (("ShotTotal", "fallda_totalt"), ("AssignedTotal", "avskjutningsmal_totalt")):
        values = [r.get(raw_key, "").strip() for r in observed.values()]
        if any(not re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?:[ \u00a0\u202f][0-9]{3})+)(?:[,.]0+)?", v) for v in values):
            raise ReviewAreaError(f"Invalid count: {raw_key}")
        from decimal import Decimal
        numbers = [Decimal(re.sub(r"[ \u00a0\u202f]", "", v).replace(",", ".")) for v in values]
        if sum(numbers) != record.get(total_key):
            raise ReviewAreaError(f"Aggregate mismatch: {total_key}")


def area_state(root, basis, afo_id):
    """Revalidate all durable receipts, including accepted payload hash and scope."""
    area = root / "areas" / afo_id
    starts = sorted(area.glob("*.start.json"))
    outcomes = sorted(area.glob("*.result.json"))
    if len(starts) > basis["max_attempts"]:
        raise ValueError("Attempt budget corrupted")
    latest = "pending"
    record = None
    own = basis["candidates"][afo_id]
    for i, path in enumerate(starts, 1):
        expected_name = f"{i:02d}.start.json"
        s = read(path)
        if path.name != expected_name or s.get("attempt") != i or s.get("basis_sha256") != digest(basis) or s.get("afo_id") != afo_id:
            raise ValueError("Start receipt mismatch")
        start = datetime.fromisoformat(s["started_utc"])
        if not datetime.fromisoformat(basis["opened_utc"]) <= utc(start) < datetime.fromisoformat(basis["deadline_utc"]):
            raise ValueError("Attempt time outside envelope")
        p = area / f"{i:02d}.result.json"
        if not p.exists():
            latest = "interrupted"
            continue
        r = read(p)
        if r.get("start_sha256") != digest(s):
            raise ValueError("Outcome receipt mismatch")
        end = utc(datetime.fromisoformat(r["finished_utc"]))
        if end < start:
            raise ValueError("Outcome timestamp precedes start")
        latest = r["status"]
        if "rejected_record" in r and r.get("rejected_record_sha256") != digest(r["rejected_record"]):
            raise ValueError("Rejected record digest mismatch")
        if "rejected_capture" in r and r.get("rejected_capture_sha256") != digest(r["rejected_capture"]):
            raise ValueError("Rejected capture digest mismatch")
        if latest == "success":
            if i != len(starts) or end >= datetime.fromisoformat(basis["deadline_utc"]):
                raise ValueError("Success not final or outside envelope")
            record = r["record"]
            if r.get("record_sha256") != digest(record):
                raise ValueError("Record digest mismatch")
            validate_record(own, record, basis)
            if basis.get("adapter_schema") == "afo_report3_recovery_adapter_v1":
                from .afo_recovery_adapter import make_record
                capture = record["source_capture"]
                received = utc(datetime.fromisoformat(capture["received_at_utc"]))
                if not start <= received <= end or make_record(own, basis, capture) != record:
                    raise ValueError("Accepted response capture/replay mismatch")
            if basis.get("adapter_schema") == "afo_report3_strict_fixture_v1":
                from .afo_report3_strict import validate_success
                validate_success(own, basis, record, start, end)
        elif latest not in {"transient", "review", "global_hold", "deadline"}:
            raise ValueError("Unknown attempt state")
    if any(not (area / p.name.replace(".result.json", ".start.json")).exists() for p in outcomes):
        raise ValueError("Outcome without start")
    return latest, len(starts), record


async def recover(root: Path, basis, fetch, now, sleep, *, repaired_ids=(), persist=None):
    """Sequential first pass; retry only pending/transient areas. Preserve receipts.

    fetch is an injected async callback, never invoked on an already successful area.
    A repaired ID is an explicit operator decision, not an automatic retry of schema errors.
    """
    def save(path, value):
        # Durable receipt must commit before its local working copy and before
        # any subsequent fetch. A persistence exception is never a source error.
        if persist is not None:
            persist(path.relative_to(root).as_posix(), value)
        create(path, value)

    strict = basis.get("adapter_schema") == "afo_report3_strict_fixture_v1"
    if strict:
        from .afo_report3_strict import validate_basis, validate_success
        validate_basis(basis)
    root.mkdir(parents=True, exist_ok=True)
    lock = root / ".writer-lock"
    lock.mkdir()  # Single local writer; stale lock requires explicit custody review.
    try:
        frozen = root / "basis.json"
        if frozen.exists():
            if read(frozen) != basis:
                raise ValueError("Frozen collection changed")
        else:
            save(frozen, basis)
        ids = sorted(basis["candidates"])
        repaired = set(repaired_ids)
        if not repaired.issubset(ids):
            raise ValueError("Unknown repaired ID")
        states = {a: area_state(root, basis, a) for a in ids}
        # A previous global HOLD cannot be bypassed by a restart.
        global_hold = any(s[0] == "global_hold" for s in states.values())
        deadline = datetime.fromisoformat(basis["deadline_utc"])
        def source_budget_exhausted():
            return strict and sum(s[1] for s in states.values()) >= basis["source_attempt_limit"]
        if strict and sum(s[1] for s in states.values()) > basis["source_attempt_limit"]:
            raise ValueError("Persisted source attempt ceiling exceeded")
        while not global_hold and utc(now()) < deadline and not source_budget_exhausted():
            eligible = [a for a in ids if states[a][1] < basis["max_attempts"] and
                        (states[a][0] in {"pending", "transient", "interrupted"}
                         or (states[a][0] == "review" and a in repaired))]
            if not eligible:
                break
            for afo_id in eligible:
                if utc(now()) >= deadline or global_hold or source_budget_exhausted():
                    break
                repaired.discard(afo_id)
                attempt = states[afo_id][1] + 1
                item = basis["candidates"][afo_id]
                area = root / "areas" / afo_id
                start = {"basis_sha256": digest(basis), "afo_id": afo_id,
                         "attempt": attempt, "started_utc": utc(now()).isoformat()}
                save(area / f"{attempt:02d}.start.json", start)
                result = {"start_sha256": digest(start)}
                record = None
                try:
                    record = await fetch(item)
                    validate_record(item, record, basis)
                    if utc(now()) >= deadline:
                        result["status"] = "deadline"
                    else:
                        if strict:
                            validate_success(item, basis, record,
                                             datetime.fromisoformat(start["started_utc"]), utc(now()))
                        result.update(status="success", record=record, record_sha256=digest(record))
                except GlobalHold as exc:
                    result.update(status="global_hold", diagnostic=str(exc)[:300])
                    global_hold = True
                except TransientAreaError as exc:
                    result.update(status="transient", diagnostic=str(exc)[:300])
                except ReviewAreaError as exc:
                    result.update(status="review", diagnostic=str(exc)[:300])
                    if isinstance(record, dict):
                        result.update(rejected_record=record, rejected_record_sha256=digest(record))
                    evidence = getattr(exc, "evidence", None)
                    if isinstance(evidence, dict):
                        result.update(rejected_capture=evidence, rejected_capture_sha256=digest(evidence))
                except Exception as exc:
                    # Unknown errors are not presumed safe for more source calls.
                    result.update(status="global_hold", diagnostic=type(exc).__name__)
                    global_hold = True
                result["finished_utc"] = utc(now()).isoformat()
                save(area / f"{attempt:02d}.result.json", result)
                states[afo_id] = area_state(root, basis, afo_id)
            if global_hold or utc(now()) >= deadline or source_budget_exhausted():
                break
            if any(s[0] in {"transient", "interrupted"} and s[1] < basis["max_attempts"] for s in states.values()):
                if (deadline - utc(now())).total_seconds() <= 60:
                    break
                await sleep(60)
            else:
                break
        states = {a: area_state(root, basis, a) for a in ids}
        records = {a: s[2] for a, s in states.items() if s[0] == "success"}
        receipt = {"collection_id": basis["collection_id"], "basis_sha256": digest(basis),
                   "complete": len(records) == len(ids), "success_ids": sorted(records),
                   "pending": {a: {"status": s[0], "attempts": s[1]} for a, s in states.items() if s[0] != "success"},
                   "production_write": False, "deletion_events": 0, "historical_alerts": 0,
                   "global_hold": global_hold}
        if strict:
            receipt.update(source_attempts_reserved=sum(s[1] for s in states.values()),
                           source_attempt_limit=basis["source_attempt_limit"],
                           source_budget_exhausted=bool(source_budget_exhausted() and not receipt["complete"]))
        save(root / "reviews" / f"{uuid.uuid4().hex}.json", receipt)
        return receipt
    finally:
        lock.rmdir()



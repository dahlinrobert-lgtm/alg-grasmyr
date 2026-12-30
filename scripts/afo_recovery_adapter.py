"""N4a.2 review-only report-3 adapter; no CLI, portal launch, schedule or publisher."""
from __future__ import annotations

import asyncio
import csv
import hashlib
import io
import json
from datetime import datetime, date
from pathlib import Path

from playwright.async_api import TimeoutError as PlaywrightTimeout

from . import snapshot_national_afo as producer
from .afo_recovery_checkpoint import (
    GlobalHold, ReviewAreaError, TransientAreaError, freeze, recover, utc, validate_record,
)

ADAPTER_SCHEMA = "afo_report3_recovery_adapter_v1"


def catalogue_basis(path, metadata_path, boundary_ids, collection_id, opened, *,
                    expected_afo_count=129, max_attempts=3, window_minutes=90):
    """Use a frozen, already authorized catalogue and independently supplied boundary roster."""
    opened = utc(opened)
    raw, metadata_raw = path.read_bytes(), metadata_path.read_bytes()
    meta = json.loads(metadata_raw)
    records = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig")), delimiter=";"))
    age = (opened.date() - date.fromisoformat(meta["catalogued_at_utc"][:10])).days
    if (str(meta.get("report_id")) != "4" or meta.get("errors") != []
        or meta.get("county_audit", {}).get("complete") is not True
        or meta.get("area_observations") != len(records) or not 0 <= age <= 14):
        raise ValueError("Catalogue is not qualified for frozen review scope")
    # Use the same ID composition as the existing producer; bind individual ÄJO IDs.
    candidates = {}
    for row in records:
        if (row["boundary_mode"], row["from_year"], row["to_year"]) != ("current", producer.SEASON, producer.SEASON):
            continue
        county, afo = row["county_portal_value"], row["afo_portal_value"]
        afo_id = f"{int(county):02d}-{int(afo):03d}"
        item = {"afo_id": afo_id, "county": row["county"], "county_portal_value": county,
                "afo_name": row["afo_name"], "afo_portal_value": afo, "hunting_season": producer.SEASON}
        if afo_id not in candidates:
            candidates[afo_id] = {**item, "expected_ajo_ids": []}
        if any(candidates[afo_id][k] != v for k, v in item.items()):
            raise ValueError("Conflicting catalogue area scope")
        candidates[afo_id]["expected_ajo_ids"].append(row["area_portal_id"])
    if len(candidates) != expected_afo_count or set(candidates) != set(boundary_ids):
        raise ValueError("Independent boundary roster and catalogue mismatch")
    if {r["county"] for r in candidates.values()} != set(meta["county_audit"]["seen_counties"]):
        raise ValueError("Catalogue county scope mismatch")
    for item in candidates.values():
        item["expected_ajo_ids"].sort()
    basis = freeze(collection_id, opened.date().isoformat(), producer.SEASON,
                   list(candidates.values()), hashlib.sha256(raw).hexdigest(),
                   opened, max_attempts=max_attempts, window_minutes=window_minutes)
    basis.update(adapter_schema=ADAPTER_SCHEMA,
                 catalogue_metadata_sha256=hashlib.sha256(metadata_raw).hexdigest(),
                 source_url=producer.PORTAL_URL)
    return basis


def report_title(item):
    return ("Avskjutning med mål - Förvaltningsområde - Nuvarande gränser - "
            + item["county"] + "\\" + item["afo_name"] + " - " + item["hunting_season"])


def report_title_matches(item, observed):
    expected = report_title(item)
    if observed == expected:
        return True
    # Retained 30 December evidence: only these two exact whitespace variants.
    # No fuzzy geographical match, no identity alias or global normalization.
    variants = {
        ("06-003", "Jönköpings län", "ÄFO 3 Centrala Väster-E4"):
            ("ÄFO 3 Centrala Väster-E4 - ", "ÄFO 3 Centrala Väster-E4  - "),
        ("17-010", "Värmlands län", "Vänern-Möckeln ÄFO"):
            ("Vänern-Möckeln ÄFO - ", "Vänern-Möckeln  ÄFO - "),
    }
    key = (item["afo_id"], item["county"], item["afo_name"])
    pair = variants.get(key)
    return bool(pair and observed == expected.replace(*pair, 1))


def validate_capture(item, basis, capture):
    """Validate response-derived geographic title and observed controls, not echoed metadata."""
    observed = capture["selector_readback"]
    if (observed.get("county"), observed.get("afo"), observed.get("current_boundary"),
        str(observed.get("report_id"))) != (item["county_portal_value"], item["afo_portal_value"], True, "3"):
        raise ReviewAreaError("Observed controls not in frozen scope")
    if not all(isinstance(observed.get(k), str) and observed[k] for k in ("from", "to")):
        raise ReviewAreaError("Season selector readback missing")
    received = utc(datetime.fromisoformat(capture["received_at_utc"]))
    if not datetime.fromisoformat(basis["opened_utc"]) <= received < datetime.fromisoformat(basis["deadline_utc"]):
        raise ReviewAreaError("Receipt outside frozen collection window")
    payload = capture["payload"]
    if not isinstance(payload, dict) or payload.get("Error") or payload.get("Errors"):
        raise GlobalHold("Unknown source error envelope")
    data = payload.get("Data")
    if not isinstance(data, dict) or not report_title_matches(item, data.get("ReportName")):
        raise ReviewAreaError("Response report title disagrees with frozen scope")
    return data


def make_record(item, basis, capture):
    try:
        data = validate_capture(item, basis, capture)
        parsed = producer.parse_afo_api_data(data, capture["tables"])
        record = {**{k: v for k, v in item.items() if k != "expected_ajo_ids"},
                  "snapshot_date": basis["snapshot_date"], "source": producer.SOURCE,
                  "source_url": producer.PORTAL_URL, "report_id": "3", "report_name": "ÄFO",
                  "boundary_mode": "current", "data_status": "area_rows_available",
                  "report_name_from_api": data["ReportName"], "source_capture": capture,
                  **parsed}
        validate_record(item, record, basis)
        return record
    except GlobalHold:
        raise
    except (ReviewAreaError, ValueError, TypeError, KeyError) as exc:
        # Keep parsed response and HTML evidence for targeted local repair.
        error = ReviewAreaError("Captured report needs review: " + str(exc)[:220])
        error.evidence = capture
        raise error from exc


class Report3Adapter:
    """Fresh page on an area error, reuse on success; one source attempt per callback.

    Browser construction/authorization, hard process deadline and durable private
    checkpoint storage remain external gates. This class has no live default entry.
    """
    def __init__(self, browser, basis, now, prepare=producer.prepare_portal_page, capture=producer.collect_one):
        if basis.get("adapter_schema") != ADAPTER_SCHEMA:
            raise ValueError("Expected the frozen report-3 adapter basis")
        self.browser, self.basis, self.now = browser, basis, now
        self.prepare, self.capture = prepare, capture
        self.page = None

    async def close(self):
        if self.page is not None:
            page, self.page = self.page, None
            try:
                await page.close()
            except Exception as exc:
                raise GlobalHold("Could not close failed portal page") from exc

    async def fetch(self, item):
        remaining = (datetime.fromisoformat(self.basis["deadline_utc"]) - utc(self.now())).total_seconds()
        if remaining <= 0:
            raise GlobalHold("Frozen deadline reached before portal setup")
        if self.page is None:
            try:
                self.page = await asyncio.wait_for(self.prepare(self.browser), timeout=remaining)
            except Exception as exc:
                raise GlobalHold("Portal initialization not qualified") from exc
        remaining = (datetime.fromisoformat(self.basis["deadline_utc"]) - utc(self.now())).total_seconds()
        if remaining <= 0:
            await self.close()
            raise GlobalHold("Frozen deadline reached before area request")
        try:
            capture = await asyncio.wait_for(self.capture(
                self.page, item, self.basis["hunting_season"], recovery_capture=True, clock=self.now
            ), timeout=remaining)
            return make_record(item, self.basis, capture)
        except PlaywrightTimeout as exc:
            await self.close()
            raise TransientAreaError("Area response/select timeout") from exc
        except asyncio.TimeoutError as exc:
            await self.close()
            raise GlobalHold("Frozen collection deadline exceeded") from exc
        except (GlobalHold, TransientAreaError, ReviewAreaError):
            await self.close()
            raise
        except RuntimeError as exc:
            await self.close()
            if str(exc).startswith("Portal option not found:"):
                raise ReviewAreaError("Frozen area selector unavailable") from exc
            raise GlobalHold("Unclassified portal runtime error") from exc
        except Exception as exc:
            await self.close()
            raise GlobalHold("Unclassified report capture failure") from exc


async def run_review(root: Path, basis, browser, now, sleep, *, repaired_ids=(),
                     prepare=producer.prepare_portal_page, capture=producer.collect_one):
    """Adapter composition entry for a separately reviewed caller, no publication."""
    adapter = Report3Adapter(browser, basis, now, prepare, capture)
    try:
        return await recover(root, basis, adapter.fetch, now, sleep, repaired_ids=repaired_ids)
    finally:
        await adapter.close()

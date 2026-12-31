"""Offline assessment of the existing report-4 normal UI collector output.

Never executes a browser, retries, or publishes. An empty table is not proof
of a valid no-data observation. The legacy collector has up to three clicks.
"""
from __future__ import annotations

import csv
from datetime import datetime
import io
import json
from pathlib import Path
import re
import tempfile

from scripts.download_statistics import CSV_FIELDS, REPORT_ATTEMPTS, URL, save_statistics_table

SEASON = "2026/2027"


def strict_json(raw):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("duplicate key")
            result[key] = value
        return result

    def reject(_):
        raise ValueError("nonfinite JSON")
    return json.loads(raw, object_pairs_hook=pairs, parse_constant=reject)


def assess(candidate, day, report_bytes, csv_bytes, *, exit_code, reserved_clicks):
    """Assess existing evidence only; even DATA_ROWS cannot authorize retry/publication."""
    def result(status, reason, count=None):
        return {"status": status, "reason": reason, "observed_click_attempts": count,
                "retry_allowed": False, "publish_allowed": False, "activation_allowed": False}

    def hold(reason, count=None):
        return result("HOLD", reason, count)

    if type(reserved_clicks) is not int or reserved_clicks not in range(1, REPORT_ATTEMPTS + 1):
        return hold("invalid_budget")
    if type(exit_code) is not int:
        return hold("unknown_process_outcome")
    if not isinstance(report_bytes, bytes) or not 0 < len(report_bytes) <= 2_000_000:
        return hold("missing_or_oversized_report")
    try:
        r = strict_json(report_bytes)
        if not isinstance(r, dict):
            return hold("malformed_report")
        attempts = r.get("report_attempts")
        if not isinstance(attempts, list) or not attempts or not all(isinstance(a, dict) for a in attempts):
            return hold("missing_attempt_evidence")
        count = len(attempts)
        if count > reserved_clicks or count > REPORT_ATTEMPTS:
            return hold("click_budget_exceeded", count)
        if any(type(a.get("attempt")) is not int or a["attempt"] != i or
               type(a.get("rendered_rows")) is not bool for i, a in enumerate(attempts, 1)):
            return hold("malformed_attempt_evidence", count)
        statuses = [a.get("response_status") for a in attempts]
        if any(type(s) is int and s in (401, 403, 429) for s in statuses):
            return hold("authorization_or_throttle", count)
        if any(type(s) is not int or not 200 <= s < 300 for s in statuses):
            return hold("transport_or_http_uncertain", count)
        if any(a.get("error") or a.get("render_wait_error") for a in attempts):
            return hold("transport_or_render_uncertain", count)
        if any(a["rendered_rows"] for a in attempts[:-1]):
            return hold("unexpected_extra_attempt", count)
        s = r["selected_area"]
        pid = candidate["area_portal_id"]
        observed = datetime.fromisoformat(r["inspected_at_utc"])
        if (not isinstance(pid, str) or not re.fullmatch(r"[0-9]+", pid)
                or s["area_id"] != pid or s["display_label"] != candidate["area_label_raw"]
                or r["county"] != candidate["county"] or r["afo"] != candidate["afo_name"]
                or candidate["boundary_mode"] != "current" or r["boundary_mode"] != "current"
                or candidate["from_year"] != SEASON or candidate["to_year"] != SEASON
                or r["hunting_year_from"] != SEASON or r["hunting_year_to_requested"] != SEASON
                or r["hunting_year_to_selected"] != SEASON or str(r["report_config"]["Id"]) != "4"
                or r["report_config"]["Name"] != "ÄJO" or r["source_url"] != URL
                or observed.utcoffset() is None or observed.utcoffset().total_seconds() != 0
                or observed.date().isoformat() != day):
            return hold("scope_or_identity_mismatch", count)
        if r.get("navigation_error") or not isinstance(r.get("errors"), list):
            return hold("navigation_or_missing_error_evidence", count)
        rows = r.get("data_csv_rows")
        if type(rows) is not int or rows < 0:
            return hold("invalid_row_count", count)
        if rows == 0:
            # There is no verified affirmative empty-state marker in the current
            # collector. Even 2xx and exact selectors do not establish valid empty.
            return hold("empty_unconfirmed", count)
        if exit_code != 0 or r["errors"] or not attempts[-1]["rendered_rows"]:
            return hold("process_or_render_failure", count)
        if (rows != 1 or r.get("data_status") != "data_rows" or not isinstance(csv_bytes, bytes)
                or not 0 < len(csv_bytes) <= 100_000 or r.get("data_csv_size_bytes") != len(csv_bytes)
                or not isinstance(r.get("data_csv"), str)
                or not re.fullmatch(r"[A-Za-z0-9_-]+\.csv", r["data_csv"])):
            return hold("invalid_data_payload", count)
        reader = csv.DictReader(io.StringIO(csv_bytes.decode("utf-8-sig"), newline=""), delimiter=";", strict=True)
        data = list(reader)
        if (reader.fieldnames != CSV_FIELDS or len(data) != 1 or None in data[0]
                or any(v is None for v in data[0].values())
                or data[0]["registreringsnummer"] != s["display_label"].split(" - ")[0]
                or data[0]["slutrapporterat"] not in {"Ja", "Nej"}):
            return hold("csv_schema_or_identity_mismatch", count)
        # Reuse the actual existing pure report table extractor, not a second parser.
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "recreated.csv"
            if save_statistics_table(r["after_stats"], out) != 1 or out.read_bytes() != csv_bytes:
                return hold("rendered_csv_parity_mismatch", count)
        return result("DATA_ROWS", "exact_rendered_row", count)
    except (ValueError, KeyError, TypeError, AttributeError, IndexError, OSError, csv.Error):
        return hold("malformed_report_or_csv")


def current_collector_click_envelope(reserved_clicks):
    """A reservation for one click cannot safely launch the unchanged downloader."""
    return {"max_clicks_per_process": REPORT_ATTEMPTS,
            "budget_compatible": type(reserved_clicks) is int and reserved_clicks >= REPORT_ATTEMPTS,
            "source_execution_allowed": False}

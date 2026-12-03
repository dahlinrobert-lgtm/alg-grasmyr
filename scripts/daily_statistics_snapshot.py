#!/usr/bin/env python3
"""Create a dated snapshot of cumulative Älgdata statistics for one management area.

The portal report is aggregated over the requested hunting-season range. Each
rendered row identifies a registered hunting area, not an individual season.
Changes therefore compare stable registration numbers and must not interpret
the Ja/Nej field "slutrapporterat" as a season key.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOWNLOADER = ROOT / "scripts" / "download_statistics.py"


def read_rows(path: Path) -> dict[str, dict[str, str]]:
    """Read report rows keyed by the portal's stable registration number."""
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter=";")
        if not reader.fieldnames or "registreringsnummer" not in reader.fieldnames:
            raise ValueError(
                f"{path}: missing required registreringsnummer column; "
                "the report rows identify registered hunting areas, not seasons"
            )
        rows: dict[str, dict[str, str]] = {}
        for line_number, row in enumerate(reader, start=2):
            key = str(row.get("registreringsnummer") or "").strip()
            if not key:
                raise ValueError(f"{path}: missing registreringsnummer at CSV line {line_number}")
            normalized = {str(k): str(v or "") for k, v in row.items() if k is not None}
            normalized["registreringsnummer"] = key
            if key in rows:
                raise ValueError(f"{path}: duplicate registreringsnummer {key!r}")
            rows[key] = normalized
        if not rows:
            raise ValueError(f"{path}: CSV contains no registered hunting-area rows")
        return rows


def compare(
    previous: dict[str, dict[str, str]], current: dict[str, dict[str, str]]
) -> list[dict]:
    """Compare cumulative report values by stable hunting-area registration number."""
    changes = []
    for record_key in sorted(set(previous) | set(current)):
        old = previous.get(record_key)
        new = current.get(record_key)
        if old is None:
            changes.append({
                "registreringsnummer": record_key,
                "change": "new_record",
                "current": new,
            })
        elif new is None:
            changes.append({
                "registreringsnummer": record_key,
                "change": "record_missing",
                "previous": old,
            })
        else:
            fields = {
                field: {"previous": old.get(field, ""), "current": new.get(field, "")}
                for field in sorted(set(old) | set(new))
                if old.get(field, "") != new.get(field, "")
            }
            if fields:
                changes.append({
                    "registreringsnummer": record_key,
                    "change": "values_changed",
                    "fields": fields,
                })
    return changes


def write_create_only(path: Path, content: bytes) -> bool:
    """Create a file once; allow an identical retry but never overwrite different data."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() == content:
            return False
        raise RuntimeError(
            f"Refusing to overwrite existing snapshot file with different content: {path}"
        )
    try:
        with path.open("xb") as handle:
            handle.write(content)
    except FileExistsError:
        if path.read_bytes() == content:
            return False
        raise RuntimeError(
            f"Concurrent create produced different content; refusing overwrite: {path}"
        )
    return True


def preserve_downloader_diagnostics(
    tmp_dir: Path, diagnostics_dir: Path, completed: subprocess.CompletedProcess
) -> dict:
    """Preserve downloader evidence before its temporary working directory is removed."""
    diagnostics_dir.mkdir(parents=True, exist_ok=True)
    stdout = completed.stdout or ""
    stderr = completed.stderr or ""
    (diagnostics_dir / "downloader.stdout.txt").write_text(stdout, encoding="utf-8")
    (diagnostics_dir / "downloader.stderr.txt").write_text(stderr, encoding="utf-8")

    report_files = sorted(tmp_dir.glob("download-report.json"))
    csv_files = sorted(tmp_dir.glob("*.csv"))
    summary = {
        "returncode": completed.returncode,
        "report_present": bool(report_files),
        "csv_files": [path.name for path in csv_files],
        "stdout_tail": stdout[-12000:],
        "stderr_tail": stderr[-12000:],
    }
    if report_files:
        report_path = report_files[0]
        shutil.copy2(report_path, diagnostics_dir / "download-report.json")
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
            summary.update({
                "data_status": report.get("data_status"),
                "data_csv_rows": report.get("data_csv_rows"),
                "data_csv_size_bytes": report.get("data_csv_size_bytes"),
                "selected_area": report.get("selected_area"),
                "report_config": report.get("report_config"),
                "errors": report.get("errors", []),
                "navigation_error": report.get("navigation_error"),
                "table_count": (
                    report.get("after_stats", {}).get("table_count")
                    if isinstance(report.get("after_stats"), dict) else None
                ),
                "response_endpoints": [
                    {"url": item.get("url"), "status": item.get("status"),
                     "content_type": item.get("content_type")}
                    for item in report.get("response_metadata", [])
                    if isinstance(item, dict) and "/Home/" in str(item.get("url", ""))
                ],
            })
        except (json.JSONDecodeError, OSError) as exc:
            summary["report_parse_error"] = f"{type(exc).__name__}: {exc}"
    (diagnostics_dir / "diagnostics.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--area-id", default="724577")
    parser.add_argument("--area-key", default="hornean")
    parser.add_argument("--afo-name", default="Sydöstra älgförvaltningsområdet")
    parser.add_argument("--from-year", default="2020/2021")
    parser.add_argument("--to-year", default="2026/2027")
    parser.add_argument("--boundary-mode", choices=("current", "historical"), default="current")
    parser.add_argument("--output-root", type=Path, default=ROOT / "data" / "daily_snapshots")
    parser.add_argument(
        "--diagnostics-dir", type=Path,
        help="Directory outside the repository where downloader diagnostics are preserved",
    )
    args = parser.parse_args()

    now = datetime.now(timezone.utc)
    snapshot_date = now.date().isoformat()
    out_dir = args.output_root / args.area_key
    out_dir.mkdir(parents=True, exist_ok=True)
    dated_csv = out_dir / f"{snapshot_date}.csv"
    dated_json = out_dir / f"{snapshot_date}.json"
    diagnostics_dir = args.diagnostics_dir or (
        Path(tempfile.gettempdir()) / f"algdata-diagnostics-{snapshot_date}-{args.area_key}"
    )

    with tempfile.TemporaryDirectory(prefix="algdata-snapshot-") as tmp:
        tmp_dir = Path(tmp)
        command = [
            sys.executable, str(DOWNLOADER),
            "--out", str(tmp_dir),
            "--area-id", args.area_id,
            "--afo-name", args.afo_name,
            "--from-year", args.from_year,
            "--to-year", args.to_year,
            "--boundary-mode", args.boundary_mode,
            "--report-id", "4",
        ]
        completed = subprocess.run(command, cwd=ROOT, text=True, capture_output=True)
        diagnostics = preserve_downloader_diagnostics(tmp_dir, diagnostics_dir, completed)

        if completed.returncode != 0:
            raise RuntimeError(
                f"Älgdata downloader failed (exit {completed.returncode}); "
                f"diagnostics_dir={diagnostics_dir}; "
                f"stdout={completed.stdout[-2000:]} stderr={completed.stderr[-4000:]}"
            )
        reports = list(tmp_dir.glob("download-report.json"))
        csv_files = list(tmp_dir.glob("*.csv"))
        if not reports:
            raise RuntimeError(
                "Downloader completed without report metadata; "
                f"csv_files={[path.name for path in csv_files]}; "
                f"diagnostics_dir={diagnostics_dir}; "
                f"stdout={completed.stdout[-2000:]} stderr={completed.stderr[-4000:]}"
            )
        if not csv_files:
            raise RuntimeError(
                "Downloader completed without CSV data; "
                f"data_status={diagnostics.get('data_status')!r}; "
                f"data_csv_rows={diagnostics.get('data_csv_rows')!r}; "
                f"errors={diagnostics.get('errors')!r}; "
                f"diagnostics_dir={diagnostics_dir}"
            )

        report = json.loads(reports[0].read_text(encoding="utf-8"))
        warnings = [message for message in report.get("errors", []) if message.startswith("Requested end year ")]
        fatal_errors = [message for message in report.get("errors", []) if message not in warnings]
        if fatal_errors:
            raise RuntimeError(
                "Älgdata report contains errors: " + "; ".join(fatal_errors)
                + f"; diagnostics_dir={diagnostics_dir}"
            )
        if not report.get("data_csv_rows"):
            raise RuntimeError(
                f"Älgdata report returned no data rows; diagnostics_dir={diagnostics_dir}"
            )

        raw_bytes = csv_files[0].read_bytes()
        digest = hashlib.sha256(raw_bytes).hexdigest()
        # Validate the actual source CSV before any dated snapshot file is created.
        current_rows = read_rows(csv_files[0])

    previous_files = sorted(
        p for p in out_dir.glob("*.csv") if p.name != dated_csv.name
    )
    previous_rows = read_rows(previous_files[-1]) if previous_files else {}
    changes = compare(previous_rows, current_rows)

    metadata = {
        "snapshot_date_utc": snapshot_date,
        "captured_at_utc": now.isoformat(),
        "source": "Länsstyrelsernas Älgdata statistikportal",
        "source_url": "https://algdata-apps.lansstyrelsen.se/algdata-apps-stat/",
        "area_key": args.area_key,
        "area_id": args.area_id,
        "afo": args.afo_name,
        "boundary_mode": args.boundary_mode,
        "report_id": "4",
        "report_name": "Avskjutning med mål — ÄJO",
        "requested_season_range": [args.from_year, args.to_year],
        "selected_season_end": report.get("hunting_year_to_selected"),
        "download_report": report,
        "warnings": warnings,
        "csv_file": dated_csv.name,
        "sha256": digest,
        "record_count": len(current_rows),
        "previous_snapshot": previous_files[-1].name if previous_files else None,
        "changes_since_previous_snapshot": changes,
        "comparison_key": "registreringsnummer",
        "interpretation": (
            "Rows identify registered hunting areas, not individual hunting seasons. "
            "Changes compare cumulative values in the requested report range and are "
            "not exact individual kill dates; reporting may be delayed."
        ),
    }
    metadata_bytes = (
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n"
    ).encode("utf-8")
    # Identical same-day retries are idempotent. Different data for an existing
    # date is retained as a failed run rather than overwriting the first snapshot.
    write_create_only(dated_csv, raw_bytes)
    write_create_only(dated_json, metadata_bytes)
    print(json.dumps({
        "snapshot_csv": str(dated_csv.relative_to(ROOT)),
        "snapshot_metadata": str(dated_json.relative_to(ROOT)),
        "sha256": digest,
        "record_count": len(current_rows),
        "changes_since_previous_snapshot": len(changes),
        "previous_snapshot": metadata["previous_snapshot"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

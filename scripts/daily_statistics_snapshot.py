#!/usr/bin/env python3
"""Create dated snapshots of cumulative Älgdata statistics by hunting season.

The report's exported CSV uses the source field "slutrapporterat" for the
hunting-season label (YYYY/YYYY), as verified in the archived portal exports.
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
    """Read report rows keyed by the hunting-season label."""
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter=";")
        rows: dict[str, dict[str, str]] = {}
        for line_number, row in enumerate(reader, start=2):
            key = (
                row.get("jaktsasong")
                or row.get("Jaktsäsong")
                or row.get("slutrapporterat")
                or row.get("Slutrapporterat")
            )
            season = str(key or "").strip()
            if not season:
                raise ValueError(
                    f"{path}: missing hunting-season value at CSV line {line_number}; "
                    "expected jaktsasong or slutrapporterat"
                )
            if len(season) != 9 or season[4] != "/" or not (
                season[:4].isdigit() and season[5:].isdigit()
            ):
                raise ValueError(
                    f"{path}: invalid hunting-season value {season!r} at CSV line {line_number}"
                )
            normalized = {str(k): str(v or "") for k, v in row.items() if k is not None}
            normalized["jaktsasong"] = season
            normalized.pop("slutrapporterat", None)
            normalized.pop("Slutrapporterat", None)
            if season in rows:
                raise ValueError(f"{path}: duplicate hunting season {season!r}")
            rows[season] = normalized
        if not rows:
            raise ValueError(f"{path}: CSV contains no hunting-season rows")
        return rows


def compare(
    previous: dict[str, dict[str, str]], current: dict[str, dict[str, str]]
) -> list[dict]:
    """Compare cumulative report values by hunting season."""
    changes = []
    for season in sorted(set(previous) | set(current)):
        old = previous.get(season)
        new = current.get(season)
        if old is None:
            changes.append({"season": season, "change": "new_season", "current": new})
        elif new is None:
            changes.append({"season": season, "change": "season_missing", "previous": old})
        else:
            fields = {
                field: {"previous": old.get(field, ""), "current": new.get(field, "")}
                for field in sorted(set(old) | set(new))
                if old.get(field, "") != new.get(field, "")
            }
            if fields:
                changes.append({"season": season, "change": "values_changed", "fields": fields})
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
                "report_attempts": report.get("report_attempts", []),
                "public_json_responses": report.get("public_json_responses", []),
                "table_count": (
                    report.get("after_stats", {}).get("table_count")
                    if isinstance(report.get("after_stats"), dict) else None
                ),
                "response_endpoints": [
                    {"url": item.get("url"), "status": item.get("status"),
                     "content_type": item.get("content_type")}
                    for item in report.get("response_metadata", [])
                    if isinstance(item, dict) and ("/Home/" in str(item.get("url", "")) or "/LoadData/GetData" in str(item.get("url", "")) )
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
    parser.add_argument("--official-display-id", default="24-01-02-342-Ä")
    parser.add_argument("--afo-name", default="Sydöstra älgförvaltningsområdet")
    parser.add_argument("--county", default="Västerbottens län")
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
            "--county", args.county,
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
        "official_display_id": args.official_display_id,
        "afo": args.afo_name,
        "county": args.county,
        "boundary_mode": args.boundary_mode,
        "report_id": "4",
        "report_name": "Avskjutning med mål — ÄJO",
        "requested_season_range": [args.from_year, args.to_year],
        "selected_season_end": report.get("hunting_year_to_selected"),
        "download_report": report,
        "warnings": warnings,
        "csv_file": dated_csv.name,
        "sha256": digest,
        "season_count": len(current_rows),
        "previous_snapshot": previous_files[-1].name if previous_files else None,
        "changes_since_previous_snapshot": changes,
        "comparison_key": "jaktsasong",
        "interpretation": (
            "Rows are keyed by the hunting-season label exported in the portal's "
            "slutrapporterat column. Changes compare cumulative values per season; "
            "they are not exact individual kill dates and reporting may be delayed."
        ),
    }
    metadata_bytes = (
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n"
    ).encode("utf-8")
    # A same-day retry is a no-op only when both existing files describe the
    # exact same CSV. Never replace or silently repair a partial/different pair.
    if dated_csv.exists() or dated_json.exists():
        if not (dated_csv.exists() and dated_json.exists()):
            raise RuntimeError(
                f"Incomplete existing snapshot pair for {snapshot_date}; refusing to overwrite"
            )
        existing_meta = json.loads(dated_json.read_text(encoding="utf-8"))
        existing_digest = hashlib.sha256(dated_csv.read_bytes()).hexdigest()
        if existing_digest != digest or existing_meta.get("sha256") != digest:
            raise RuntimeError(
                f"Different snapshot already exists for {snapshot_date}; refusing overwrite"
            )
        print(json.dumps({
            "snapshot_csv": str(dated_csv.relative_to(ROOT)),
            "snapshot_metadata": str(dated_json.relative_to(ROOT)),
            "sha256": digest,
            "season_count": len(current_rows),
            "status": "identical_existing_snapshot",
        }, ensure_ascii=False, indent=2))
        return 0

    write_create_only(dated_csv, raw_bytes)
    write_create_only(dated_json, metadata_bytes)
    print(json.dumps({
        "snapshot_csv": str(dated_csv.relative_to(ROOT)),
        "snapshot_metadata": str(dated_json.relative_to(ROOT)),
        "sha256": digest,
        "season_count": len(current_rows),
        "changes_since_previous_snapshot": len(changes),
        "previous_snapshot": metadata["previous_snapshot"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

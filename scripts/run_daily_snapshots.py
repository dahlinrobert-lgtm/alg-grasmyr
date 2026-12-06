#!/usr/bin/env python3
"""Run daily snapshots for explicitly enabled Älgdata areas.

Only status=active entries are queried. Historical/inactive identities are
retained as metadata and never interpreted as zero-valued daily data. Every
active area is attempted independently; any failure fails the overall run.
"""
from __future__ import annotations
import argparse, json, os, re, subprocess, sys, tempfile
from pathlib import Path
from typing import Any, Callable
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = ROOT / "config" / "daily_monitored_areas.json"
SEASON_RE = re.compile(r"^\d{4}/\d{4}$")
KEY_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")

def load_area_config(path: Path) -> list[dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("schema_version") != 1 or not isinstance(payload.get("areas"), list):
        raise ValueError("Unsupported or malformed daily area config")
    areas, keys, active_count = payload["areas"], set(), 0
    for index, area in enumerate(areas):
        if not isinstance(area, dict): raise ValueError(f"Area entry {index} must be an object")
        key = str(area.get("area_key", ""))
        if not KEY_RE.fullmatch(key): raise ValueError(f"Area entry {index} has invalid area_key: {key!r}")
        if key in keys: raise ValueError(f"Duplicate area_key: {key}")
        keys.add(key)
        status = area.get("status")
        if status not in {"active", "historical_only", "inactive"}:
            raise ValueError(f"{key}: unsupported status {status!r}")
        if status != "active": continue
        active_count += 1
        for field in ("source_name", "official_display_id", "portal_area_id", "county", "afo_name", "from_year", "to_year"):
            if not str(area.get(field, "")).strip(): raise ValueError(f"{key}: active area missing {field}")
        if not str(area["portal_area_id"]).isdigit(): raise ValueError(f"{key}: portal_area_id must contain digits only")
        if area.get("boundary_mode") not in {"current", "historical"}: raise ValueError(f"{key}: invalid boundary_mode")
        for field in ("from_year", "to_year"):
            if not SEASON_RE.fullmatch(str(area[field])): raise ValueError(f"{key}: invalid {field} season")
    if not active_count: raise ValueError("Daily area config contains no active areas")
    return areas

def execute_area_snapshots(areas: list[dict[str, Any]], run_command: Callable[..., Any] = subprocess.run):
    results = []
    for area in areas:
        if area["status"] != "active":
            results.append({"area_key": area["area_key"], "status": "skipped",
                            "reason": area.get("verification", {}).get("note", area["status"])})
            continue
        command = [sys.executable, str(ROOT / "scripts" / "daily_statistics_snapshot.py"),
                   "--area-key", area["area_key"], "--area-id", str(area["portal_area_id"]),
                   "--afo-name", area["afo_name"], "--county", area["county"], "--from-year", area["from_year"],
                   "--to-year", area["to_year"], "--boundary-mode", area["boundary_mode"],
                   "--official-display-id", area["official_display_id"],
                   "--diagnostics-dir", str(Path(os.environ.get("RUNNER_TEMP", tempfile.gettempdir())) / "algdata-diagnostics" / area["area_key"])]
        try:
            completed = run_command(command, cwd=ROOT, check=False)
            code = int(completed.returncode)
            results.append({"area_key": area["area_key"], "status": "success" if code == 0 else "failed", "returncode": code})
        except Exception as exc:
            results.append({"area_key": area["area_key"], "status": "failed", "returncode": 1,
                            "error": f"{type(exc).__name__}: {exc}"})
    return results, 1 if any(x["status"] == "failed" for x in results) else 0

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    args = parser.parse_args()
    areas = load_area_config(args.config)
    results, code = execute_area_snapshots(areas)
    print(json.dumps({"config": str(args.config), "areas": results,
                      "active_count": sum(x["status"] == "active" for x in areas),
                      "failed_count": sum(x["status"] == "failed" for x in results),
                      "exit_code": code}, ensure_ascii=False, indent=2))
    return code
if __name__ == "__main__": raise SystemExit(main())

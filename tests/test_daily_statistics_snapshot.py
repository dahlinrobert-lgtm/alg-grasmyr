import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts.daily_statistics_snapshot import (
    compare,
    preserve_downloader_diagnostics,
    read_rows,
    write_create_only,
)
from scripts.download_statistics import (classify_data_status, fatal_download_errors, has_rendered_report_rows)


class DailyStatisticsSnapshotTests(unittest.TestCase):
    def test_archived_portal_shape_uses_slutrapporterat_as_season(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.csv"
            path.write_text(
                "registreringsnummer;jaktomradesnamn;slutrapporterat;fallda_totalt\n"
                "24-01-02-342-Ä;Hörneåns älgskötselområde;2020/2021;120\n"
                "24-01-02-342-Ä;Hörneåns älgskötselområde;2021/2022;114\n"
                "24-01-02-342-Ä;Hörneåns älgskötselområde;2026/2027;88\n",
                encoding="utf-8-sig",
            )
            rows = read_rows(path)
            self.assertEqual(set(rows), {"2020/2021", "2021/2022", "2026/2027"})
            self.assertEqual(rows["2026/2027"]["jaktsasong"], "2026/2027")
            self.assertNotIn("slutrapporterat", rows["2026/2027"])
            self.assertEqual(rows["2026/2027"]["registreringsnummer"], "24-01-02-342-Ä")

    def test_jaktsasong_column_is_also_supported(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.csv"
            path.write_text(
                "registreringsnummer;jaktsasong;fallda_totalt\n"
                "24-01-02-342-Ä;2026/2027;88\n",
                encoding="utf-8-sig",
            )
            self.assertEqual(list(read_rows(path)), ["2026/2027"])

    def test_missing_season_column_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.csv"
            path.write_text(
                "registreringsnummer;jaktomradesnamn;fallda_totalt\n"
                "24-01-02-342-Ä;Hörneåns älgskötselområde;80\n",
                encoding="utf-8-sig",
            )
            with self.assertRaisesRegex(ValueError, "missing hunting-season value"):
                read_rows(path)

    def test_invalid_season_value_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.csv"
            path.write_text(
                "registreringsnummer;jaktomradesnamn;slutrapporterat;fallda_totalt\n"
                "24-01-02-342-Ä;Hörneåns älgskötselområde;Ja;80\n",
                encoding="utf-8-sig",
            )
            with self.assertRaisesRegex(ValueError, "invalid hunting-season value"):
                read_rows(path)

    def test_duplicate_season_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "duplicate.csv"
            path.write_text(
                "registreringsnummer;jaktomradesnamn;slutrapporterat;fallda_totalt\n"
                "24-01-02-342-Ä;Hörneåns älgskötselområde;2026/2027;80\n"
                "24-01-02-342-Ä;Hörneåns älgskötselområde;2026/2027;81\n",
                encoding="utf-8-sig",
            )
            with self.assertRaisesRegex(ValueError, "duplicate hunting season"):
                read_rows(path)

    def test_comparison_uses_season_key(self):
        previous = {"2026/2027": {"jaktsasong": "2026/2027", "fallda_totalt": "78"}}
        current = {"2026/2027": {"jaktsasong": "2026/2027", "fallda_totalt": "80"}}
        changes = compare(previous, current)
        self.assertEqual(len(changes), 1)
        self.assertEqual(changes[0]["season"], "2026/2027")
        self.assertEqual(changes[0]["change"], "values_changed")

    def test_same_content_create_only_retry_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "snapshot.csv"
            self.assertTrue(write_create_only(path, b"immutable data"))
            self.assertFalse(write_create_only(path, b"immutable data"))
            self.assertEqual(path.read_bytes(), b"immutable data")

    def test_different_content_cannot_overwrite_existing_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "snapshot.csv"
            write_create_only(path, b"first snapshot")
            with self.assertRaisesRegex(RuntimeError, "Refusing to overwrite"):
                write_create_only(path, b"changed snapshot")
            self.assertEqual(path.read_bytes(), b"first snapshot")

    def test_missing_csv_preserves_report_and_portal_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "work"
            diagnostics_dir = Path(tmp) / "diagnostics"
            work.mkdir()
            (work / "download-report.json").write_text(json.dumps({
                "data_status": "no_rendered_table",
                "data_csv_rows": 0,
                "errors": ["Portal rendered no result table"],
                "after_stats": {"table_count": 0},
                "response_metadata": [{"url": "https://example.test/Home/Report", "status": 200,
                                       "content_type": "application/json"}],
            }), encoding="utf-8")
            completed = subprocess.CompletedProcess(
                args=["python", "download_statistics.py"], returncode=0,
                stdout='{"data_status":"no_rendered_table"}', stderr=""
            )
            summary = preserve_downloader_diagnostics(work, diagnostics_dir, completed)
            self.assertTrue((diagnostics_dir / "download-report.json").exists())
            self.assertEqual(summary["data_status"], "no_rendered_table")
            self.assertEqual(summary["errors"], ["Portal rendered no result table"])
            self.assertEqual(summary["response_endpoints"][0]["status"], 200)
            self.assertTrue((diagnostics_dir / "diagnostics.json").exists())

    def test_report_data_endpoint_is_preserved_in_diagnostics(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "work"
            diagnostics_dir = Path(tmp) / "diagnostics"
            work.mkdir()
            (work / "download-report.json").write_text(json.dumps({
                "data_status": "no_rendered_rows",
                "data_csv_rows": 0,
                "errors": ["empty report after retries"],
                "after_stats": {"table_count": 1},
                "response_metadata": [{"url": "https://example.test/LoadData/GetData", "status": 200,
                                       "content_type": "application/json"}],
                "public_json_responses": [{"url": "https://example.test/LoadData/GetData",
                                           "status": 200, "json": {"rows": []}}],
                "report_attempts": [{"attempt": 1, "response_status": 200}],
            }), encoding="utf-8")
            completed = subprocess.CompletedProcess(args=["python"], returncode=0, stdout="", stderr="")
            summary = preserve_downloader_diagnostics(work, diagnostics_dir, completed)
            self.assertIn("/LoadData/GetData", summary["response_endpoints"][0]["url"])
            self.assertEqual(summary["report_attempts"][0]["response_status"], 200)
            self.assertEqual(summary["public_json_responses"][0]["json"], {"rows": []})

    def test_rendered_report_rows_require_body_rows(self):
        self.assertFalse(has_rendered_report_rows(None))
        self.assertFalse(has_rendered_report_rows({"tables": [{"rows": [["header"], ["group"]]}]}))
        self.assertTrue(has_rendered_report_rows({"tables": [{"rows": [["header"], ["group"], ["a", "b", "c", "d", "e"]]}]}))

    def test_empty_render_is_not_success(self):
        self.assertEqual(classify_data_status(0, {"tables": [{"rows": []}]}), "no_rendered_rows")

    def test_inventory_fails_when_area_is_missing_even_if_process_completed(self):
        errors = ["RuntimeError: Area ID 718148 unavailable under current AFO"]
        self.assertTrue(fatal_download_errors(errors, None, 0))

    def test_inventory_fails_when_area_exists_but_report_has_no_rows(self):
        self.assertIn("No report data rows were captured", fatal_download_errors([], {"area_id": "724577"}, 0))

    def test_disabled_requested_end_year_is_warning_not_failure(self):
        warning = "Requested end year 2026/2027 was disabled by the portal; using latest permitted year 2025/2026"
        self.assertEqual(fatal_download_errors([warning], {"area_id": "724577"}, 12), [])

    def test_missing_report_preserves_process_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "work"
            diagnostics_dir = Path(tmp) / "diagnostics"
            work.mkdir()
            completed = subprocess.CompletedProcess(
                args=["python", "download_statistics.py"], returncode=1,
                stdout="partial stdout", stderr="browser crashed"
            )
            summary = preserve_downloader_diagnostics(work, diagnostics_dir, completed)
            self.assertFalse(summary["report_present"])
            self.assertEqual(summary["stdout_tail"], "partial stdout")
            self.assertEqual(summary["stderr_tail"], "browser crashed")
            self.assertTrue((diagnostics_dir / "downloader.stderr.txt").exists())


if __name__ == "__main__":
    unittest.main()

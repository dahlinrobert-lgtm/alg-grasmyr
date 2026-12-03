import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts.daily_statistics_snapshot import (
    compare,
    preserve_downloader_diagnostics,
    read_rows,
)


class DailyStatisticsSnapshotTests(unittest.TestCase):
    def test_legacy_slutrapporterat_is_used_as_season_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "legacy.csv"
            path.write_text(
                "registreringsnummer;jaktomradesnamn;slutrapporterat;fallda_totalt\n"
                "24-01-02-342-Ä;Hörneåns älgskötselområde;2026/2027;80\n",
                encoding="utf-8-sig",
            )
            rows = read_rows(path)
            self.assertEqual(list(rows), ["2026/2027"])
            self.assertEqual(rows["2026/2027"]["jaktsasong"], "2026/2027")
            self.assertNotIn("slutrapporterat", rows["2026/2027"])

    def test_missing_season_column_does_not_fall_back_to_row_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.csv"
            path.write_text(
                "registreringsnummer;jaktomradesnamn;fallda_totalt\n"
                "24-01-02-342-Ä;Hörneåns älgskötselområde;80\n",
                encoding="utf-8-sig",
            )
            with self.assertRaisesRegex(ValueError, "missing hunting-season value"):
                read_rows(path)

    def test_comparison_uses_stable_season_key(self):
        previous = {"2026/2027": {"jaktsasong": "2026/2027", "fallda_totalt": "78"}}
        current = {"2026/2027": {"jaktsasong": "2026/2027", "fallda_totalt": "80"}}
        changes = compare(previous, current)
        self.assertEqual(len(changes), 1)
        self.assertEqual(changes[0]["season"], "2026/2027")
        self.assertEqual(changes[0]["change"], "values_changed")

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

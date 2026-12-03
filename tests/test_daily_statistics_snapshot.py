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


class DailyStatisticsSnapshotTests(unittest.TestCase):
    def test_rows_are_keyed_by_registration_number_not_slutrapporterat(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.csv"
            path.write_text(
                "registreringsnummer;jaktomradesnamn;slutrapporterat;fallda_totalt\n"
                "24-01-02-342-Ä;Hörneåns älgskötselområde;Ja;80\n"
                "24-01-02-343-Ä;Grannområdets älgskötselområde;Nej;42\n",
                encoding="utf-8-sig",
            )
            rows = read_rows(path)
            self.assertEqual(set(rows), {"24-01-02-342-Ä", "24-01-02-343-Ä"})
            self.assertEqual(rows["24-01-02-342-Ä"]["slutrapporterat"], "Ja")
            self.assertEqual(rows["24-01-02-343-Ä"]["slutrapporterat"], "Nej")

    def test_missing_registration_number_column_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.csv"
            path.write_text(
                "jaktomradesnamn;slutrapporterat;fallda_totalt\n"
                "Hörneåns älgskötselområde;Ja;80\n",
                encoding="utf-8-sig",
            )
            with self.assertRaisesRegex(ValueError, "missing required registreringsnummer"):
                read_rows(path)

    def test_missing_registration_number_value_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.csv"
            path.write_text(
                "registreringsnummer;jaktomradesnamn;slutrapporterat;fallda_totalt\n"
                ";Hörneåns älgskötselområde;Ja;80\n",
                encoding="utf-8-sig",
            )
            with self.assertRaisesRegex(ValueError, "missing registreringsnummer"):
                read_rows(path)

    def test_duplicate_registration_number_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "duplicate.csv"
            path.write_text(
                "registreringsnummer;jaktomradesnamn;slutrapporterat;fallda_totalt\n"
                "24-01-02-342-Ä;Hörneåns älgskötselområde;Ja;80\n"
                "24-01-02-342-Ä;Hörneåns älgskötselområde;Ja;81\n",
                encoding="utf-8-sig",
            )
            with self.assertRaisesRegex(ValueError, "duplicate registreringsnummer"):
                read_rows(path)

    def test_comparison_uses_registration_number(self):
        previous = {
            "24-01-02-342-Ä": {
                "registreringsnummer": "24-01-02-342-Ä",
                "slutrapporterat": "Ja",
                "fallda_totalt": "78",
            }
        }
        current = {
            "24-01-02-342-Ä": {
                "registreringsnummer": "24-01-02-342-Ä",
                "slutrapporterat": "Ja",
                "fallda_totalt": "80",
            }
        }
        changes = compare(previous, current)
        self.assertEqual(len(changes), 1)
        self.assertEqual(changes[0]["registreringsnummer"], "24-01-02-342-Ä")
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

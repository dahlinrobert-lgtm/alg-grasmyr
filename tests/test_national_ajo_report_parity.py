import csv
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from scripts.audit_national_ajo_report_parity import (
    MAPPING, PAIR_DAY, classify_display, compare_values, load_regional,
)


class ParityTests(unittest.TestCase):
    def test_display_pattern_not_identity_rewrite(self):
        self.assertEqual(classify_display("20-21-03-030", "20-21-03-030-A"),
                         "observed_appended_type_suffix")
        self.assertEqual(classify_display("01-02-03-Ä", "01-02-03"),
                         "catalogue_appended_type_suffix")
        self.assertEqual(classify_display("001-A", "001-B"), "other_difference")
        self.assertEqual(classify_display("001-A", "001-A"), "exact")
        self.assertEqual(classify_display("", "-A"), "other_difference")

    def test_numeric_comparison_preserves_missing_and_zero(self):
        self.assertEqual(compare_values("1 234,50", "1234.5"), "equal")
        self.assertEqual(compare_values("0", "0,0"), "equal")
        self.assertEqual(compare_values("-", "0"), "one_unavailable")
        self.assertEqual(compare_values("", "-"), "both_unavailable")
        self.assertEqual(compare_values("1 2", "12"), "invalid")
        self.assertEqual(compare_values("22", "23"), "different_observations")
        self.assertEqual(compare_values("Ja", "Nej", True), "different_observations")
        self.assertEqual(compare_values("maybe", "Ja", True), "invalid")

    def test_explicit_percentage_fields(self):
        self.assertEqual(compare_values("106%", "106,0 %", percentage=True), "equal")
        self.assertEqual(compare_values("58%", "58", percentage=True), "invalid")
        self.assertEqual(compare_values("58%", "58%"), "invalid")
        self.assertEqual(compare_values("-", "0%", percentage=True), "one_unavailable")
        self.assertEqual(compare_values("42%", "43%", percentage=True), "different_observations")
        self.assertEqual(compare_values("42%%", "42%", percentage=True), "invalid")

    def test_regional_snapshot_checksum_and_scope_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            area = {"area_key": "test-key", "area_uid": "ALG-AREA-000001",
                    "area_id": "900001", "county": "Example", "afo": "Example ÄFO"}
            p = root / "data/regional_pilot_snapshots/test-key"
            p.mkdir(parents=True)
            csv_path = p / f"{PAIR_DAY}.csv"
            values = list(MAPPING.values()) + ["registreringsnummer"]
            with csv_path.open("w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=values, delimiter=";")
                w.writeheader()
                w.writerow(dict.fromkeys(values, "0"))
            meta = {**area, "snapshot_date_utc": PAIR_DAY, "hunting_season": "2026/2027",
                    "boundary_mode": "current", "report_id": "4", "csv_file": f"{PAIR_DAY}.csv",
                    "row_count": 1, "captured_at_utc": f"{PAIR_DAY}T16:52:00+00:00",
                    "sha256": hashlib.sha256(csv_path.read_bytes()).hexdigest(),
                    "download_report": {
                        "selected_area": {"area_id": "900001"}, "report_config": {"Id": "4"},
                        "county": area["county"], "afo": area["afo"], "hunting_year_from": "2026/2027",
                        "hunting_year_to_selected": "2026/2027", "boundary_mode": "current",
                        "data_status": "data_rows", "data_csv_rows": 1, "errors": [],
                        "navigation_error": None, "inspected_at_utc": f"{PAIR_DAY}T16:49:00+00:00"}}
            meta_path = p / f"{PAIR_DAY}.json"
            meta_path.write_text(json.dumps(meta))
            original = meta_path.read_bytes(), csv_path.read_bytes()
            _, row, hashes = load_regional(root, area, PAIR_DAY)
            self.assertEqual(row["fallda_totalt"], "0")
            self.assertEqual(hashes["csv_sha256"], meta["sha256"])
            self.assertEqual(original, (meta_path.read_bytes(), csv_path.read_bytes()))
            meta["download_report"]["inspected_at_utc"] = f"{PAIR_DAY}T16:51:54.913903+00:00"
            meta_path.write_text(json.dumps(meta))
            load_regional(root, area, PAIR_DAY)
            meta["download_report"]["inspected_at_utc"] = f"{PAIR_DAY}T16:51:55+00:00"
            meta_path.write_text(json.dumps(meta))
            with self.assertRaisesRegex(ValueError, "observation time"):
                load_regional(root, area, PAIR_DAY)
            meta["download_report"]["inspected_at_utc"] = f"{PAIR_DAY}T08:00:00+00:00"
            meta_path.write_text(json.dumps(meta))
            with self.assertRaisesRegex(ValueError, "observation time"):
                load_regional(root, area, PAIR_DAY)
            meta_path.write_bytes(original[0])
            csv_path.write_bytes(original[1] + b"\n")
            with self.assertRaisesRegex(ValueError, "checksum"):
                load_regional(root, area, PAIR_DAY)


if __name__ == "__main__":
    unittest.main()

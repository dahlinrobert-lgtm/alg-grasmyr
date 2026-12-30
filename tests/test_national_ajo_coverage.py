import csv
import json
import tempfile
import unittest
from pathlib import Path

from scripts.audit_national_ajo_coverage import audit
from tests.test_national_ajo_snapshot_diff import raw_row, snapshot

DAY = "2026-12-30"
SEASON = "2026/2027"


class CoverageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.data = self.root / "data"
        self.catalog = self.data / "national_area_catalog/national_area_catalog.csv"
        self.catalog.parent.mkdir(parents=True)
        self.rows = []
        self.dashboard = {
            "snapshot_date": DAY, "hunting_season": SEASON,
            "boundary_mode": "current", "report_id": "3",
            "afo_count": 2, "areas_with_data": 2, "areas": [],
        }
        for i in (1, 2):
            pid = str(900000 + i)
            afo = f"01-00{i}"
            county = "Test county"
            self.rows.append({"boundary_mode": "current", "from_year": SEASON,
                              "to_year": SEASON, "area_portal_id": pid,
                              "county": county, "county_portal_value": "01",
                              "afo_portal_value": str(i), "area_display_id": "01-00-01-A"})
            row = raw_row(portal_id=pid)
            row.append({"Name": "Areal", "Text": "0"})
            value = snapshot(afo, DAY, [row])
            value.update({"county": county, "county_portal_value": "01",
                          "afo_portal_value": str(i), "report_id": "3",
                          "data_status": "area_rows_available"})
            path = self.snapshot_path(i)
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(value), encoding="utf-8")
            self.dashboard["areas"].append({"afo_id": afo, "county": county, "source_row_count": 1})
        (self.data / "national_afo_dashboard.json").write_text(json.dumps(self.dashboard), encoding="utf-8")
        self.write_catalog()

    def snapshot_path(self, i):
        return self.data / f"national_afo_snapshots/01-00{i}/{DAY}.json"

    def write_catalog(self):
        with self.catalog.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(self.rows[0]), delimiter=";")
            writer.writeheader()
            writer.writerows(self.rows)
        self.catalog.with_suffix(".json").write_text(json.dumps({
            "report_id": "4", "catalogued_at_utc": "2026-12-28T15:00:00Z",
            "errors": [], "area_observations": len(self.rows),
            "county_audit": {"complete": True, "seen_counties": ["Test county"]},
        }), encoding="utf-8")

    def rewrite_snapshot(self, i, update):
        p = self.snapshot_path(i)
        value = json.loads(p.read_text())
        update(value)
        p.write_text(json.dumps(value), encoding="utf-8")

    def test_exact_membership_does_not_authorize_activation_or_write_source(self):
        previous = {p: p.read_bytes() for p in self.data.rglob("*") if p.is_file()}
        r = audit(self.root, DAY, 2)
        self.assertTrue(r["exact_portal_id_membership"])
        self.assertTrue(r["exact_membership_and_scope"])
        self.assertTrue(r["core_fields_nonblank"])
        self.assertEqual(r["shared_portal_ids"], 2)
        self.assertEqual(r["archive_row_count"], 2)
        self.assertFalse(r["activation_allowed"])
        self.assertFalse(r["report4_value_parity_verified"])
        self.assertEqual(r["deletion_events"], 0)
        self.assertEqual(r["historical_alerts"], 0)
        self.assertEqual(previous, {p: p.read_bytes() for p in previous})

    def test_same_count_different_ids_and_scope_mismatch(self):
        self.rows[0]["area_portal_id"] = "900003"
        self.rows[1]["afo_portal_value"] = "99"
        self.write_catalog()
        r = audit(self.root, DAY, 2)
        self.assertEqual(r["archive_row_count"], r["catalogue_current_season_unique_ids"])
        self.assertFalse(r["exact_membership_and_scope"])
        self.assertEqual(r["missing_from_archive_unconfirmed"], ["900003"])
        self.assertEqual(r["unexpected_archive_ids_unconfirmed"], ["900001"])
        self.assertEqual(r["scope_or_display_mismatches"][0]["fields"], ["afo_portal_value"])
        self.assertFalse(r["exact_portal_id_membership"])
        self.assertEqual(r["geographic_scope_mismatch_count"], 1)
        self.assertEqual(r["display_only_mismatch_count"], 0)
        self.assertEqual(r["deletion_events"], 0)

    def test_display_only_mismatch_not_geographic_mismatch(self):
        self.rows[0]["area_display_id"] = "01-00-01"
        self.write_catalog()
        r = audit(self.root, DAY, 2)
        self.assertTrue(r["exact_portal_id_membership"])
        self.assertFalse(r["exact_membership_and_scope"])
        self.assertEqual(r["display_only_mismatch_count"], 1)
        self.assertEqual(r["geographic_scope_mismatch_count"], 0)
        self.assertEqual(r["scope_or_display_mismatch_field_counts"], {"area_display_id": 1})
        self.assertFalse(r["activation_allowed"])

    def test_duplicate_global_ids_are_detected(self):
        self.rewrite_snapshot(2, lambda x: x["raw_area_rows"][0][0].update(
            Text="drillDownToAjoReport(4,'900001')"))
        self.rows.append(dict(self.rows[0]))
        self.write_catalog()
        r = audit(self.root, DAY, 2)
        self.assertFalse(r["exact_membership_and_scope"])
        self.assertEqual(r["duplicate_catalogue_ids"], ["900001"])
        self.assertEqual(r["duplicate_archive_ids"], ["900001"])

    def test_other_season_excluded_and_blank_not_zero(self):
        self.rows.append(dict(self.rows[0], area_portal_id="900004",
                              from_year="2024/2025", to_year="2024/2025"))
        self.write_catalog()
        def blank(x):
            for field in x["raw_area_rows"][0]:
                if field["Name"] == "ShotTotal":
                    field["Text"] = ""
        self.rewrite_snapshot(2, blank)
        r = audit(self.root, DAY, 2)
        self.assertTrue(r["exact_membership_and_scope"])
        self.assertFalse(r["core_fields_nonblank"])
        self.assertEqual(r["fields"]["ShotTotal"], {"present": 2, "nonblank": 1})
        self.assertEqual(sum(r["catalogue_excluded_other_seasons"].values()), 1)

    def test_missing_snapshot_and_bad_dashboard_date_fail(self):
        self.snapshot_path(2).unlink()
        with self.assertRaisesRegex(ValueError, "Archive date membership"):
            audit(self.root, DAY, 2)
        with self.assertRaisesRegex(ValueError, "Dashboard"):
            audit(self.root, "2026-12-29", 2)

    def test_metadata_count_mismatch_fails(self):
        p = self.catalog.with_suffix(".json")
        j = json.loads(p.read_text())
        j["area_observations"] += 1
        p.write_text(json.dumps(j))
        with self.assertRaisesRegex(ValueError, "observation count"):
            audit(self.root, DAY, 2)


if __name__ == "__main__":
    unittest.main()

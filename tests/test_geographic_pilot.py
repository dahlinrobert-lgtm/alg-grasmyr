import csv
import json
from unittest.mock import patch
import tempfile
import unittest
from pathlib import Path

from scripts.run_geographic_pilot import select_candidates, select_registered_cohort, main
from scripts.area_identity import candidate_area_key


class GeographicPilotTests(unittest.TestCase):
    def test_selects_one_recent_current_area_per_county(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "catalog.csv"
            fields = ["county", "boundary_mode", "area_portal_id", "from_year", "to_year",
                      "afo_name", "area_name", "area_label_raw"]
            rows = [
                ["Norrbottens län", "current", "100", "2018/2019", "2025/2026", "AFO N", "Zeta", "Zeta"],
                ["Norrbottens län", "current", "101", "2018/2019", "2026/2027", "AFO N", "Beta", "Beta"],
                ["Norrbottens län", "historical", "102", "2018/2019", "2026/2027", "AFO N", "Old", "Old"],
                ["Västerbottens län", "current", "724577", "2018/2019", "2026/2027", "AFO V", "Hörneån", "Hörneån"],
                ["Västerbottens län", "current", "718148", "2018/2019", "2026/2027", "AFO V", "Gräsmyr", "Gräsmyr"],
                ["Västerbottens län", "current", "200", "2018/2019", "2025/2026", "AFO V", "Delta", "Delta"],
            ]
            with path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle, delimiter=";")
                writer.writerow(fields)
                writer.writerows(rows)
            selected, missing, collisions = select_candidates(path, ["Norrbottens län", "Västerbottens län", "Skåne län"], areas_per_county=1)
            self.assertEqual([r["area_portal_id"] for r in selected], ["101", "200"])
            self.assertEqual(missing, ["Skåne län"])
            self.assertEqual(collisions, [])

    def test_excludes_stale_catalog_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "catalog.csv"
            fields = ["county", "boundary_mode", "area_portal_id", "from_year", "to_year", "afo_name"]
            with path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=fields, delimiter=";")
                writer.writeheader()
                writer.writerow({"county":"Skåne län","boundary_mode":"current","area_portal_id":"300",
                                 "from_year":"2010/2011","to_year":"2022/2023","afo_name":"AFO"})
            selected, missing, collisions = select_candidates(path, ["Skåne län"], min_end_year=2024)
            self.assertEqual(selected, [])
            self.assertEqual(missing, ["Skåne län"])

    def test_selects_latest_available_even_when_catalog_is_historical(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "catalog.csv"
            fields = ["county", "boundary_mode", "area_portal_id", "from_year", "to_year", "afo_name", "area_name"]
            rows = [
                ["Norrbottens län", "current", "300", "1998/1999", "2007/2008", "AFO N", "Old"],
                ["Norrbottens län", "current", "301", "2008/2009", "2017/2018", "AFO N", "Newer"],
                ["Norrbottens län", "historical", "302", "2018/2019", "2025/2026", "AFO N", "Historical"],
            ]
            with path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle, delimiter=";")
                writer.writerow(fields)
                writer.writerows(rows)
            selected, missing, collisions = select_candidates(path, ["Norrbottens län"], areas_per_county=1)
            self.assertEqual([r["area_portal_id"] for r in selected], ["301"])
            self.assertEqual(missing, [])

    def test_duplicate_portal_id_is_not_assigned_to_two_counties(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "catalog.csv"
            fields = ["county", "boundary_mode", "area_portal_id", "from_year", "to_year", "afo_name", "area_name"]
            rows = [
                ["Jämtlands län", "current", "722495", "2026/2027", "2026/2027", "AFO J", "Area J"],
                ["Gävleborgs län", "current", "722495", "2026/2027", "2026/2027", "AFO G", "Area G"],
                ["Gävleborgs län", "current", "722496", "2026/2027", "2026/2027", "AFO G", "Area G2"],
            ]
            with path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle, delimiter=";")
                writer.writerow(fields)
                writer.writerows(rows)
            selected, missing, collisions = select_candidates(path, ["Jämtlands län", "Gävleborgs län"])
            self.assertEqual([r["area_portal_id"] for r in selected], ["722495", "722496"])
            self.assertEqual(missing, [])
            self.assertEqual(len(collisions), 1)
            self.assertEqual(collisions[0]["already_assigned_county"], "Jämtlands län")

    def test_selects_up_to_five_areas_spread_across_afos(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "catalog.csv"
            fields = ["county", "boundary_mode", "area_portal_id", "from_year", "to_year",
                      "afo_name", "area_name", "area_label_raw"]
            rows = [
                ["Norrbottens län", "current", "101", "2026/2027", "2026/2027", "AFO A", "Area A1", "A1"],
                ["Norrbottens län", "current", "102", "2026/2027", "2026/2027", "AFO A", "Area A2", "A2"],
                ["Norrbottens län", "current", "103", "2026/2027", "2026/2027", "AFO A", "Area A3", "A3"],
                ["Norrbottens län", "current", "104", "2026/2027", "2026/2027", "AFO B", "Area B1", "B1"],
                ["Norrbottens län", "current", "105", "2026/2027", "2026/2027", "AFO C", "Area C1", "C1"],
                ["Norrbottens län", "current", "106", "2026/2027", "2026/2027", "AFO D", "Area D1", "D1"],
                ["Norrbottens län", "current", "107", "2025/2026", "2025/2026", "AFO E", "Old season", "Old"],
                ["Norrbottens län", "historical", "108", "2026/2027", "2026/2027", "AFO F", "Historical", "Hist"],
            ]
            with path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle, delimiter=";")
                writer.writerow(fields)
                writer.writerows(rows)
            selected, missing, collisions = select_candidates(
                path, ["Norrbottens län"], min_end_year=2026, areas_per_county=5
            )
            self.assertEqual(len(selected), 5)
            self.assertEqual({r["afo_name"] for r in selected}, {"AFO A", "AFO B", "AFO C", "AFO D"})
            self.assertEqual([r["area_portal_id"] for r in selected], ["101", "104", "105", "106", "102"])
            self.assertEqual(missing, [])
            self.assertEqual(collisions, [])

    def test_multi_area_sample_never_reuses_portal_id_across_counties(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "catalog.csv"
            fields = ["county", "boundary_mode", "area_portal_id", "from_year", "to_year", "afo_name", "area_name"]
            rows = [
                ["Jämtlands län", "current", "722495", "2026/2027", "2026/2027", "AFO J", "Area J"],
                ["Jämtlands län", "current", "722496", "2026/2027", "2026/2027", "AFO J", "Area J2"],
                ["Gävleborgs län", "current", "722495", "2026/2027", "2026/2027", "AFO G", "Area G"],
                ["Gävleborgs län", "current", "722497", "2026/2027", "2026/2027", "AFO G", "Area G2"],
            ]
            with path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle, delimiter=";")
                writer.writerow(fields)
                writer.writerows(rows)
            selected, missing, collisions = select_candidates(
                path, ["Jämtlands län", "Gävleborgs län"], min_end_year=2026, areas_per_county=5
            )
            self.assertEqual([r["area_portal_id"] for r in selected], ["722495", "722496", "722497"])
            self.assertEqual(missing, [])
            self.assertEqual(len(collisions), 1)
            self.assertEqual(collisions[0]["already_assigned_county"], "Jämtlands län")


class RegisteredCohortTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.catalog = self.root / "catalog.csv"
        self.registry = self.root / "registry.json"
        self.season = "2026/2027"
        self.counties = ["Test län", "Annat län"]
        self.rows = [
            {"county": county, "afo_name": f"ÄFO {index}", "boundary_mode": "current",
             "from_year": self.season, "to_year": self.season, "area_portal_id": str(index),
             "area_display_id": f"01-02-03-{index:03d}-A", "area_name": f"Area {index}"}
            for index, county in enumerate(self.counties, 1)
        ]
        self.registry.write_text(json.dumps({"schema_version": 2, "areas": [
            {"area_id": i, "area_uid": f"ALG-AREA-{i:06d}", "area_key": candidate_area_key(row),
             "county": row["county"], "afo_name": row["afo_name"],
             "source_identifiers": {"portal_area_id": row["area_portal_id"],
                                    "official_display_id": row["area_display_id"]}}
            for i, row in enumerate(self.rows, 1)
        ]}), encoding="utf-8")

    def write_catalog(self, rows):
        with self.catalog.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(self.rows[0]), delimiter=";")
            writer.writeheader()
            writer.writerows(rows)

    def select(self):
        return select_registered_cohort(self.catalog, self.counties, self.season, 1, self.registry)

    def test_registered_cohort_preserves_ids_despite_future_and_unregistered_candidates(self):
        future = {**self.rows[0], "from_year": "2027/2028", "to_year": "2027/2028"}
        other = {**self.rows[0], "area_portal_id": "3", "area_name": "AAA replacement"}
        self.write_catalog([other, future, *reversed(self.rows)])
        selected = self.select()
        self.assertEqual([x["area_portal_id"] for x in selected], ["1", "2"])
        self.assertEqual([x["area_uid"] for x in selected], ["ALG-AREA-000001", "ALG-AREA-000002"])

    def test_missing_registered_id_is_not_replaced(self):
        self.write_catalog([{**self.rows[0], "area_portal_id": "3"}, self.rows[1]])
        with self.assertRaisesRegex(ValueError, "missing=.*1"):
            self.select()

    def test_future_or_historical_only_is_not_current_coverage(self):
        for row in (
            {**self.rows[0], "from_year": "2027/2028", "to_year": "2027/2028"},
            {**self.rows[0], "from_year": "2025/2026"},
            {**self.rows[0], "boundary_mode": "historical"},
        ):
            with self.subTest(row=row):
                self.write_catalog([row, self.rows[1]])
                with self.assertRaisesRegex(ValueError, "missing=.*1"):
                    self.select()

    def test_duplicate_and_wrong_county_or_afo_fail_closed(self):
        for rows, reason in (
            ([*self.rows, self.rows[0]], "duplicate=.*1"),
            ([{**self.rows[0], "county": "Annat län"}, self.rows[1]], "county/AFO mismatch"),
            ([{**self.rows[0], "afo_name": "Another AFO"}, self.rows[1]], "county/AFO mismatch"),
            ([{**self.rows[0], "area_display_id": "01-02-03-999-A"}, self.rows[1]], "official display ID changed"),
        ):
            with self.subTest(reason=reason):
                self.write_catalog(rows)
                with self.assertRaisesRegex(ValueError, reason):
                    self.select()

    def test_scope_must_equal_registry_not_a_smaller_success(self):
        self.write_catalog(self.rows)
        with self.assertRaisesRegex(ValueError, "exact county scope"):
            select_registered_cohort(self.catalog, self.counties, self.season, 2, self.registry)

    def test_cli_hold_is_before_any_downloader_and_writes_diagnostic(self):
        self.write_catalog([self.rows[1]])
        output = self.root / "out"
        before = self.registry.read_bytes()
        with patch("sys.argv", ["pilot", "--registered-cohort", "--catalog", str(self.catalog),
                                "--out", str(output), "--counties", *self.counties,
                                "--min-end-year", "2026", "--areas-per-county", "1"]), \
                patch("scripts.area_identity.DEFAULT_REGISTRY", self.registry), \
                patch("scripts.run_geographic_pilot.subprocess.run") as download:
            self.assertEqual(main(), 1)
            download.assert_not_called()
        report = json.loads((output / "selection_failure.json").read_text())
        self.assertEqual(report["status"], "HOLD")
        self.assertEqual(report["statistics_downloads"], 0)
        self.assertFalse((output / "pilot_summary.json").exists())
        self.assertEqual(self.registry.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()

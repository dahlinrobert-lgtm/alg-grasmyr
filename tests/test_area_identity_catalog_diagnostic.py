import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scripts.diagnose_area_identity_catalog import diagnose


class AreaIdentityCatalogDiagnosticTests(unittest.TestCase):
    def test_reports_unique_fingerprint_as_review_only_without_allocating_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            catalog = root / "catalog.csv"
            registry = root / "registry.json"
            with catalog.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=[
                    "county", "afo_name", "boundary_mode", "from_year", "to_year",
                    "area_portal_id", "area_display_id", "area_name"
                ], delimiter=";")
                writer.writeheader()
                writer.writerow({
                    "county": "Norrbottens län", "afo_name": "ÄFO 1",
                    "boundary_mode": "current", "from_year": "2026/2027",
                    "to_year": "2026/2027", "area_portal_id": "719375",
                    "area_display_id": "25-01-02-003-A", "area_name": "Exempelområde"
                })
            registry.write_text(json.dumps({
                "schema_version": 2, "next_area_id": 2,
                "areas": [{
                    "area_id": 1, "area_uid": "ALG-AREA-000001",
                    "area_key": "norrbottens-lan-25-01-02-003-a",
                    "source_identifiers": {
                        "portal_area_id": "719376",
                        "official_display_id": "25-01-02-003-A"
                    },
                    "identity_attributes": {"area_type": None, "area_name": "Exempelområde"},
                    "county": "Norrbottens län", "area_name": "Exempelområde"
                }]
            }), encoding="utf-8")
            report = diagnose(catalog, registry, ["719375"])
            self.assertEqual(report["target_observation_count"], 1)
            self.assertEqual(report["target_observations"][0]["review_status"],
                             "unique_fingerprint_candidate_review_required")
            self.assertEqual(report["target_observations"][0]["fingerprint_matches"][0]["area_id"], 1)
            self.assertEqual(report["identity_allocations"], 0)
            self.assertEqual(report["registry_writes"], 0)
            self.assertEqual(report["snapshot_writes"], 0)

    def test_does_not_match_on_missing_identity_components(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            catalog = root / "catalog.csv"
            registry = root / "registry.json"
            with catalog.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=[
                    "county", "afo_name", "boundary_mode", "area_portal_id",
                    "area_display_id", "area_name"
                ], delimiter=";")
                writer.writeheader()
                writer.writerow({
                    "county": "Norrbottens län", "afo_name": "ÄFO 1",
                    "boundary_mode": "current", "area_portal_id": "719375",
                    "area_display_id": "", "area_name": ""
                })
            registry.write_text(json.dumps({"schema_version": 2, "areas": []}), encoding="utf-8")
            report = diagnose(catalog, registry, ["719375"])
            self.assertEqual(report["target_observations"][0]["identity_components"], None)
            self.assertEqual(report["target_observations"][0]["review_status"],
                             "no_registry_match_review_required")
            self.assertEqual(report["identity_allocations"], 0)


    def test_cli_runs_directly_and_reports_absent_portal_id_without_failing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            catalog = root / "catalog.csv"
            registry = root / "registry.json"
            output = root / "report.json"
            with catalog.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=[
                    "county", "afo_name", "boundary_mode", "from_year", "to_year",
                    "area_portal_id", "area_display_id", "area_name"
                ], delimiter=";")
                writer.writeheader()
            registry.write_text(json.dumps({
                "schema_version": 2, "next_area_id": 1, "areas": []
            }), encoding="utf-8")
            script = Path(__file__).resolve().parents[1] / "scripts" / "diagnose_area_identity_catalog.py"
            result = subprocess.run(
                [sys.executable, str(script), "--catalog", str(catalog),
                 "--registry", str(registry), "--portal-id", "719375",
                 "--out", str(output)],
                cwd=Path(__file__).resolve().parents[1],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(report["missing_requested_portal_ids"], ["719375"])
            self.assertEqual(report["identity_allocations"], 0)
            self.assertEqual(report["registry_writes"], 0)
            self.assertEqual(report["snapshot_writes"], 0)



    def test_pilot_sample_reports_unregistered_candidates_without_allocating_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            catalog = root / "catalog.csv"
            registry = root / "registry.json"
            with catalog.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=[
                    "county", "afo_name", "boundary_mode", "from_year", "to_year",
                    "area_portal_id", "area_display_id", "area_name"
                ], delimiter=";")
                writer.writeheader()
                writer.writerow({
                    "county": "Norrbottens län", "afo_name": "ÄFO 1",
                    "boundary_mode": "current", "from_year": "2026/2027",
                    "to_year": "2026/2027", "area_portal_id": "719375",
                    "area_display_id": "25-01-02-003-A", "area_name": "Exempelområde"
                })
            registry.write_text(json.dumps({
                "schema_version": 2, "next_area_id": 2,
                "areas": [{
                    "area_id": 1, "area_uid": "ALG-AREA-000001",
                    "area_key": "norrbottens-lan-25-01-02-003-a",
                    "source_identifiers": {
                        "portal_area_id": "719376",
                        "official_display_id": "25-01-02-003-A"
                    },
                    "identity_attributes": {"area_type": None, "area_name": "Exempelområde"},
                    "county": "Norrbottens län", "area_name": "Exempelområde"
                }]
            }), encoding="utf-8")
            report = diagnose(
                catalog, registry, [], include_pilot_sample=True,
                counties=["Norrbottens län"], min_end_year=2026,
                areas_per_county=1,
            )
            sample = report["pilot_sample_review"]
            self.assertEqual(sample["selected_candidate_count"], 1)
            self.assertEqual(sample["exact_registry_match_count"], 0)
            self.assertEqual(sample["identity_review_required_count"], 1)
            self.assertEqual(
                sample["identity_review_required"][0]["review_status"],
                "unique_fingerprint_candidate_review_required",
            )
            self.assertEqual(
                sample["identity_review_required"][0]["fingerprint_matches"][0]["area_id"], 1
            )
            self.assertEqual(report["identity_allocations"], 0)
            self.assertEqual(report["registry_writes"], 0)
            self.assertEqual(report["snapshot_writes"], 0)

if __name__ == "__main__":
    unittest.main()

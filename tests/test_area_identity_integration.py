import json
import tempfile
import unittest
from pathlib import Path

from scripts.area_identity import enrich_candidates, resolve_candidate_identity


class AreaIdentityIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.registry_path = Path(self.temp.name) / "registry.json"
        self.area = {
            "area_uid": "ALG-AREA-000001",
            "area_key": "test-l-n-12-34-56-a",
            "source_identifiers": {
                "portal_area_id": "123456",
                "official_display_id": "12-34-56-A",
            },
            "county": "Test län",
            "afo_name": "Test ÄFO",
            "identity_status": "provisional",
            "boundary_mode": "current",
            "area_name_status": "observed_name",
        }
        self.registry_path.write_text(
            json.dumps({"schema_version": 1, "areas": [self.area]}),
            encoding="utf-8",
        )
        self.candidate = {
            "county": "Test län",
            "afo_name": "Test ÄFO",
            "area_portal_id": "123456",
            "area_display_id": "12-34-56-A",
            "area_name": "Testområde",
        }

    def tearDown(self):
        self.temp.cleanup()

    def test_enriches_candidate_with_repository_owned_uid(self):
        enriched = enrich_candidates([self.candidate], self.registry_path)
        self.assertEqual(enriched[0]["area_uid"], "ALG-AREA-000001")

    def test_rejects_unknown_portal_id_instead_of_generating_uid(self):
        candidate = {**self.candidate, "area_portal_id": "999999"}
        with self.assertRaisesRegex(ValueError, "Unknown portal area ID"):
            resolve_candidate_identity(candidate, self.registry_path)

    def test_rejects_changed_official_display_id_for_manual_review(self):
        candidate = {**self.candidate, "area_display_id": "12-34-56-B"}
        with self.assertRaisesRegex(ValueError, "official display ID changed"):
            resolve_candidate_identity(candidate, self.registry_path)

    def test_rejects_conflicting_candidate_uid(self):
        candidate = {**self.candidate, "area_uid": "ALG-AREA-000002"}
        with self.assertRaisesRegex(ValueError, "conflicts with registry"):
            resolve_candidate_identity(candidate, self.registry_path)

    def test_rejects_county_mismatch(self):
        candidate = {**self.candidate, "county": "Annat län"}
        with self.assertRaisesRegex(ValueError, "county differs"):
            resolve_candidate_identity(candidate, self.registry_path)


if __name__ == "__main__":
    unittest.main()

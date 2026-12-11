import json
import tempfile
import unittest
from pathlib import Path

from scripts.area_identity import (
    MISSING_ATTRIBUTE_CODE,
    approve_portal_alias,
    build_identity_record,
    enrich_candidates,
    find_identity_candidates,
    identity_fingerprint,
    next_area_id,
    resolve_candidate_identity,
)


class AreaIdentityIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.registry_path = Path(self.temp.name) / "registry.json"
        self.area = {
            "area_id": 1,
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
        self.registry_payload = {"schema_version": 2, "next_area_id": 2, "areas": [self.area]}
        self.registry_path.write_text(json.dumps(self.registry_payload), encoding="utf-8")
        self.candidate = {
            "county": "Test län",
            "afo_name": "Test ÄFO",
            "area_portal_id": "123456",
            "area_display_id": "12-34-56-A",
            "area_name": "Testområde",
        }

    def tearDown(self):
        self.temp.cleanup()

    def test_enriches_candidate_with_repository_owned_uid_and_numeric_id(self):
        enriched = enrich_candidates([self.candidate], self.registry_path)
        self.assertEqual(enriched[0]["area_uid"], "ALG-AREA-000001")
        self.assertEqual(enriched[0]["area_id"], 1)

    def test_rejects_unknown_portal_id_until_reviewed(self):
        candidate = {**self.candidate, "area_portal_id": "999999"}
        with self.assertRaisesRegex(ValueError, "must be matched or reviewed"):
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

    def test_fingerprint_uses_display_id_without_requiring_portal_id(self):
        a = {"county": "Norrbottens län", "area_display_id": "24-01-02-342-Ä"}
        b = {"county": " NORRBOTTENS   LÄN ", "area_display_id": "24-01-02-342-ä"}
        self.assertEqual(identity_fingerprint(a), identity_fingerprint(b))

    def test_fingerprint_fallback_requires_area_type_and_name(self):
        incomplete = {"county": "Norrbottens län", "area_name": "Exempel"}
        complete = {"county": "Norrbottens län", "area_type": "ÄSO", "area_name": "Exempel"}
        self.assertIsNone(identity_fingerprint(incomplete))
        self.assertIsNotNone(identity_fingerprint(complete))

    def test_duplicate_fingerprint_returns_multiple_candidates_for_review(self):
        candidate = {"county": "Norrbottens län", "area_type": "ÄSO", "area_name": "Exempel"}
        first = {"area_uid": "ALG-AREA-000001", "county": "Norrbottens län",
                 "identity_attributes": {"area_type": "ÄSO", "area_name": "Exempel"}}
        second = {"area_uid": "ALG-AREA-000002", "county": "Norrbottens län",
                  "identity_attributes": {"area_type": "ÄSO", "area_name": "Exempel"}}
        matches = find_identity_candidates(candidate, {"areas": [first, second]})
        self.assertEqual(len(matches), 2)

    def test_missing_optional_attributes_get_numeric_zero_sentinel(self):
        record = build_identity_record(
            {"county": "Norrbottens län", "area_name": "Exempel", "area_portal_id": None},
            {"areas": [], "next_area_id": 31},
            approved=True,
        )
        self.assertEqual(record["area_id"], 31)
        self.assertEqual(record["area_uid"], "ALG-AREA-000031")
        self.assertEqual(record["missing_attribute_codes"]["afo_name"], MISSING_ATTRIBUTE_CODE)
        self.assertEqual(record["missing_attribute_codes"]["area_type"], MISSING_ATTRIBUTE_CODE)
        self.assertEqual(record["missing_attribute_codes"]["official_display_id"], MISSING_ATTRIBUTE_CODE)
        self.assertIsNone(record["source_identifiers"]["portal_area_id"])

    def test_new_identity_requires_explicit_approval(self):
        with self.assertRaisesRegex(ValueError, "explicit review/approval"):
            build_identity_record({"county": "Norrbottens län"}, self.registry_payload)

    def test_new_identity_rejects_existing_fingerprint(self):
        candidate = {"county": "Test län", "area_display_id": "12-34-56-A"}
        with self.assertRaisesRegex(ValueError, "already matches"):
            build_identity_record(candidate, self.registry_payload, approved=True)

    def test_new_identity_rejects_existing_portal_id(self):
        candidate = {"county": "Nytt län", "area_portal_id": "123456"}
        with self.assertRaisesRegex(ValueError, "already registered"):
            build_identity_record(candidate, self.registry_payload, approved=True)

    def test_next_id_never_reuses_existing_ids(self):
        self.assertEqual(next_area_id({"areas": [{"area_id": 1}, {"area_id": 30}], "next_area_id": 2}), 31)


    def test_missing_optional_display_id_does_not_break_exact_portal_match(self):
        candidate = {**self.candidate, "area_display_id": None}
        identity = resolve_candidate_identity(candidate, self.registry_path)
        self.assertEqual(identity["area_uid"], "ALG-AREA-000001")

    def test_approved_unique_fingerprint_alias_resolves_to_existing_identity(self):
        candidate = {**self.candidate, "area_portal_id": "999999"}
        updated = approve_portal_alias(
            candidate, self.registry_payload, approved=True,
            evidence="Official source comparison confirms the same county and display ID.",
            approval_ref="https://github.com/example/review/1",
        )
        self.assertEqual(self.registry_payload["areas"][0].get("aliases", []), [])
        self.registry_path.write_text(json.dumps(updated), encoding="utf-8")
        identity = resolve_candidate_identity(candidate, self.registry_path)
        self.assertEqual(identity["area_uid"], "ALG-AREA-000001")
        self.assertEqual(updated["areas"][0]["aliases"][0]["status"], "approved")

    def test_alias_requires_explicit_approval_and_evidence(self):
        with self.assertRaisesRegex(ValueError, "explicit review/approval"):
            approve_portal_alias(self.candidate | {"area_portal_id": "999999"}, self.registry_payload)
        with self.assertRaisesRegex(ValueError, "evidence and approval_ref"):
            approve_portal_alias(
                self.candidate | {"area_portal_id": "999999"}, self.registry_payload,
                approved=True,
            )

    def test_alias_rejects_ambiguous_fingerprint(self):
        second = {**self.area, "area_id": 2, "area_uid": "ALG-AREA-000002",
                  "area_key": "test-l-n-12-34-56-b",
                  "source_identifiers": {"portal_area_id": "654321", "official_display_id": "12-34-56-A"}}
        payload = {"schema_version": 2, "next_area_id": 3, "areas": [self.area, second]}
        candidate = {**self.candidate, "area_portal_id": "999999"}
        with self.assertRaisesRegex(ValueError, "exactly one fingerprint match"):
            approve_portal_alias(
                candidate, payload, approved=True, evidence="reviewed",
                approval_ref="review-2",
            )

    def test_approved_alias_rejects_county_or_display_drift(self):
        candidate = {**self.candidate, "area_portal_id": "999999"}
        updated = approve_portal_alias(
            candidate, self.registry_payload, approved=True,
            evidence="reviewed", approval_ref="review-3",
        )
        self.registry_path.write_text(json.dumps(updated), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "county differs"):
            resolve_candidate_identity({**candidate, "county": "Annat län"}, self.registry_path)


if __name__ == "__main__":
    unittest.main()

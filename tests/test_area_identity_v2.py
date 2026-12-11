import unittest

from scripts.area_identity_v2 import (
    encode_attributes,
    identity_fingerprint,
    migrate_v1_registry,
    next_area_id,
    propose_identity,
)


class AreaIdentityV2Tests(unittest.TestCase):
    def setUp(self):
        self.v1 = {
            "schema_version": 1,
            "registry_id": "test",
            "areas": [{
                "area_uid": "ALG-AREA-000007",
                "area_key": "test-001",
                "source_identifiers": {
                    "portal_area_id": "123",
                    "official_display_id": "01-02-03-004-A",
                },
                "county": "Test län",
                "afo_name": "Test ÄFO",
                "area_name": "Testområdet",
                "area_name_status": "observed_name",
                "boundary_mode": "current",
                "identity_status": "provisional",
            }],
        }
        self.registry = migrate_v1_registry(self.v1)

    def test_migration_preserves_existing_uid_and_numeric_id(self):
        self.assertEqual(self.registry["areas"][0]["area_uid"], "ALG-AREA-000007")
        self.assertEqual(self.registry["areas"][0]["area_id"], 7)

    def test_missing_attributes_use_zero_and_explicit_status(self):
        codes, statuses = encode_attributes(
            {"county": "Test län", "afo_name": None, "area_type": "", "area_name": "Testområdet"},
            {"county": {"test län": 1}, "afo_name": {}, "area_type": {}, "official_display_id": {}, "area_name": {"testområdet": 1}},
        )
        self.assertEqual(codes["afo_name"], 0)
        self.assertEqual(codes["area_type"], 0)
        self.assertEqual(statuses["afo_name"], "not_reported")
        self.assertEqual(statuses["area_type"], "not_reported")

    def test_unresolved_value_uses_zero_even_if_placeholder_text_exists(self):
        codes, statuses = encode_attributes(
            {"area_name": "unknown"},
            {"area_name": {"unknown": 5}},
            statuses={"area_name": "unresolved"},
        )
        self.assertEqual(codes["area_name"], 0)
        self.assertEqual(statuses["area_name"], "unresolved")

    def test_new_observed_attribute_gets_append_only_numeric_code(self):
        books = {"county": {"existing län": 4}}
        codes, _ = encode_attributes({"county": "New län"}, books, allocate=True)
        self.assertEqual(codes["county"], 5)
        self.assertEqual(books["county"]["new län"], 5)

    def test_next_area_id_never_reuses_existing_numeric_id(self):
        self.assertEqual(next_area_id(self.registry), 8)
        self.registry["areas"][0]["identity_status"] = "retired"
        self.assertEqual(next_area_id(self.registry), 8)

    def test_proposal_with_missing_attributes_does_not_claim_identity(self):
        proposal = propose_identity(
            {"county": "Test län", "afo_name": None, "area_name": None, "area_display_id": None},
            self.registry,
        )
        self.assertEqual(proposal["proposal_status"], "new_identity_review_required")
        self.assertTrue(proposal["requires_explicit_approval"])
        self.assertFalse(proposal["identity_fingerprint_is_identity_proof"])
        self.assertEqual(proposal["attribute_codes"]["afo_name"], 0)

    def test_complete_composite_can_suggest_existing_candidate_for_review(self):
        proposal = propose_identity(
            {"county": "Test län", "afo_name": "Test ÄFO", "area_name": "Testområdet"},
            self.registry,
        )
        self.assertEqual(proposal["proposal_status"], "candidate_match_review")
        self.assertEqual(proposal["candidate_area_uids"], ["ALG-AREA-000007"])

    def test_fingerprint_changes_when_missingness_changes(self):
        books = {"county": {"test län": 1}, "afo_name": {"test äfo": 1}}
        a = {"county": "Test län", "afo_name": None}
        b = {"county": "Test län", "afo_name": "Test ÄFO"}
        ca, sa = encode_attributes(a, books)
        cb, sb = encode_attributes(b, books)
        self.assertNotEqual(identity_fingerprint(a, ca, sa), identity_fingerprint(b, cb, sb))


if __name__ == "__main__":
    unittest.main()

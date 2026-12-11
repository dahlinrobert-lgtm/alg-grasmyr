import unittest

from scripts.validate_area_identity_registry import validate_registry


class AreaIdentityRegistryTests(unittest.TestCase):
    def valid_area(self, uid="ALG-AREA-000001", key="county-001", portal="123"):
        return {
            "area_uid": uid,
            "area_key": key,
            "source_identifiers": {"portal_area_id": portal, "official_display_id": "01-01-01-001-A"},
            "identity_status": "provisional",
            "boundary_mode": "current",
            "area_name_status": "observed_name",
        }

    def test_accepts_distinct_repository_owned_uids(self):
        payload = {"schema_version": 1, "areas": [
            self.valid_area(),
            self.valid_area("ALG-AREA-000002", "county-002", "124"),
        ]}
        self.assertEqual(validate_registry(payload), [])

    def test_rejects_duplicate_uid(self):
        first = self.valid_area()
        second = self.valid_area(key="county-002", portal="124")
        errors = validate_registry({"schema_version": 1, "areas": [first, second]})
        self.assertTrue(any("duplicate area_uid" in error for error in errors))

    def test_rejects_duplicate_portal_id(self):
        first = self.valid_area()
        second = self.valid_area("ALG-AREA-000002", "county-002", "123")
        errors = validate_registry({"schema_version": 1, "areas": [first, second]})
        self.assertTrue(any("duplicate current portal_area_id" in error for error in errors))

    def test_rejects_invalid_uid_format(self):
        area = self.valid_area(uid="123")
        errors = validate_registry({"schema_version": 1, "areas": [area]})
        self.assertTrue(any("invalid area_uid" in error for error in errors))

    def test_rejects_unresolved_status_vocabulary_drift(self):
        area = self.valid_area()
        area["identity_status"] = "active"
        errors = validate_registry({"schema_version": 1, "areas": [area]})
        self.assertTrue(any("invalid identity_status" in error for error in errors))

    def test_v2_requires_unique_numeric_ids_and_monotonic_next_id(self):
        first = self.valid_area()
        second = self.valid_area("ALG-AREA-000002", "county-002", "124")
        first["area_id"] = 1
        second["area_id"] = 2
        payload = {"schema_version": 2, "next_area_id": 3,
                   "identity_policy": {"missing_attribute_code": 0},
                   "areas": [first, second]}
        self.assertEqual(validate_registry(payload), [])

    def test_v2_rejects_duplicate_numeric_ids(self):
        first = self.valid_area()
        second = self.valid_area("ALG-AREA-000002", "county-002", "124")
        first["area_id"] = 1
        second["area_id"] = 1
        payload = {"schema_version": 2, "next_area_id": 2,
                   "identity_policy": {"missing_attribute_code": 0},
                   "areas": [first, second]}
        self.assertTrue(any("duplicate area_id" in error for error in validate_registry(payload)))

    def test_v2_rejects_reused_missing_attribute_codes(self):
        area = self.valid_area()
        area["area_id"] = 1
        area["missing_attribute_codes"] = {"area_type": 7}
        payload = {"schema_version": 2, "next_area_id": 2,
                   "identity_policy": {"missing_attribute_code": 0},
                   "areas": [area]}
        self.assertTrue(any("sentinel code must be 0" in error for error in validate_registry(payload)))


    def test_v2_rejects_alias_collision_with_primary_portal_id_even_when_primary_is_later(self):
        first = self.valid_area()
        first["area_id"] = 1
        first["aliases"] = [{
            "portal_area_id": "124", "status": "approved",
            "evidence": "reviewed", "approval_ref": "review-1"
        }]
        second = self.valid_area("ALG-AREA-000002", "county-002", "124")
        second["area_id"] = 2
        payload = {"schema_version": 2, "next_area_id": 3,
                   "identity_policy": {"missing_attribute_code": 0},
                   "areas": [first, second]}
        errors = validate_registry(payload)
        self.assertTrue(any("duplicate current portal_area_id 124" in error for error in errors))


if __name__ == "__main__":
    unittest.main()

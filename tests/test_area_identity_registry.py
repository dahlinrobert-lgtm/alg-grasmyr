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


if ( __name__ == "__main__" ):
    unittest.main()

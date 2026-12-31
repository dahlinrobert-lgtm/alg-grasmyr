import copy
import json
import unittest

from scripts import afo_real_report3_review as r
from scripts.afo_season_metadata import CAT, META, ROSTER


class TestRealReport3Review(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inputs = (CAT.read_bytes(), META.read_bytes(), ROSTER.read_bytes(), r.EVIDENCE.read_bytes())

    def test_exact_scope(self):
        plan = r.review_scope(*self.inputs)
        self.assertEqual((plan["afo"], plan["ajo"], plan["counties"]), (129, 3237, 20))
        self.assertEqual(plan["season_choices"], {k: {"label": "2026/2027", "value": "2026/2027"} for k in ("from", "to")})
        self.assertEqual(plan["status"], "REVIEW_SCOPE_ONLY")
        for key in ("transport_qualified", "national_collection_authorized", "executable", "membership_fresh_source"):
            self.assertIs(plan[key], False)
        self.assertNotIn("collection_id", plan)
        self.assertNotIn("deadline_utc", plan)

    def test_scope_membership(self):
        p = r.review_scope(*self.inputs)
        ids = [x["afo_id"] for x in p["candidates"]]
        ajo = [y for x in p["candidates"] for y in x["expected_ajo_ids"]]
        self.assertEqual(ids, sorted(set(ids)))
        self.assertEqual(len(set(ajo)), 3237)
        self.assertEqual(len(ids), 129)
        self.assertTrue(all(x["hunting_season"] == "2026/2027" for x in p["candidates"]))
        self.assertEqual(p["candidate_sha256"], r.digest(r.canonical(p["candidates"])))

    def test_repeatable_historical_review(self):
        a = r.review_scope(*self.inputs)
        b = r.review_scope(*self.inputs)
        self.assertEqual(a, b)
        self.assertEqual(a["roster_witness_expires_utc"], "2026-12-31T21:56:07.053115+00:00")
        r.validate_review_scope(a, *self.inputs)

    def test_modified_input_bytes(self):
        for i in range(4):
            with self.subTest(i=i):
                args = list(self.inputs)
                args[i] += b" "
                with self.assertRaises((ValueError, KeyError)):
                    r.review_scope(*args)

    def test_no_promoted_observation(self):
        for key, value in (("transport_qualified", True), ("national_collection_authorized", True),
                           ("run_id", "1"), ("head_sha", "0"*40), ("season", "2025/2026")):
            with self.subTest(key=key):
                receipt = json.loads(self.inputs[3])
                receipt["selector_observation"][key] = value
                with self.assertRaises(ValueError):
                    r.review_scope(*self.inputs[:3], json.dumps(receipt).encode())

    def test_forged_review(self):
        original = r.review_scope(*self.inputs)
        for key in ("executable", "transport_qualified", "national_collection_authorized", "membership_fresh_source"):
            with self.subTest(key=key):
                plan = copy.deepcopy(original)
                plan[key] = True
                with self.assertRaises(ValueError):
                    r.validate_review_scope(plan, *self.inputs)
        plan = copy.deepcopy(original)
        plan["candidates"][0]["expected_ajo_ids"][0] = "123"
        plan["candidate_sha256"] = r.digest(r.canonical(plan["candidates"]))
        with self.assertRaises(ValueError):
            r.validate_review_scope(plan, *self.inputs)

    def test_wrong_season_and_scope(self):
        plan = r.review_scope(*self.inputs)
        plan["season_choices"]["from"]["value"] = "2026"
        with self.assertRaises(ValueError):
            r.validate_review_scope(plan, *self.inputs)
        plan = r.review_scope(*self.inputs)
        plan["candidates"].pop()
        with self.assertRaises(ValueError):
            r.validate_review_scope(plan, *self.inputs)

    def test_blocks_not_allowlist(self):
        plan = r.review_scope(*self.inputs)
        self.assertEqual(sum(plan["blocked_request_classes"].values()), 3)
        self.assertTrue(all("POST:xhr:HOME_FAMILY:NO_QUERY" in k for k in plan["blocked_request_classes"]))
        self.assertNotIn("allowed_endpoints", plan)

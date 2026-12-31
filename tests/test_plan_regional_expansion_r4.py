import csv
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import zipfile
from collections import defaultdict

from scripts import plan_regional_expansion_r4 as r4


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.cat = self.root / "selector.csv"

    def row(self, i, county="A"):
        return dict(zip(r4.FIELDS, (county, "01", "ÄFO", "1", "current",
                    r4.SEASON, r4.SEASON, str(i), f"ID{i}", f"name{i}", f"ID{i} - name{i}")))

    def write(self, rows):
        with self.cat.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=r4.FIELDS, delimiter=";")
            w.writeheader()
            w.writerows(rows)

    def test_nested_partition(self):
        self.write([self.row(i, "A") for i in range(1, 9)] +
                   [self.row(i, "B") for i in range(11, 19)])
        groups = r4.partition(self.cat, ["A","B"], 2)
        self.assertEqual([len(x) for x in groups], [4]*4)
        self.assertEqual(len({r["area_portal_id"] for group in groups for r in group}), 16)

    def test_short_county_hold(self):
        self.write([self.row(i) for i in range(1, 8)])
        with self.assertRaisesRegex(ValueError, "selector incomplete"):
            r4.partition(self.cat, ["A"], 2)

    def test_cross_county_collision_hold(self):
        self.write([self.row(i, c) for c in ["A","B"] for i in range(1,9)])
        with self.assertRaisesRegex(ValueError, "collision"):
            r4.partition(self.cat, ["A","B"], 2)

    def test_identity_no_allocation(self):
        row = self.row(1)
        idx = {"1":[row]}
        fp = {r4.identity_fingerprint(row):{"1"}}
        keys = {r4.candidate_area_key(row):{"1"}}
        d = {"review_status":"no_registry_match_review_required","fingerprint_matches":[]}
        ev = {"bad":set(),"observations":{"1":dict(row)}}
        a = r4.compare_candidate(row, idx, idx, ev, fp, keys, set(), d, 2)
        self.assertEqual(a["review_status"], "CORROBORATED_NOT_APPROVED")
        self.assertFalse(a["identity_approved"])
        ev["observations"]["1"]["area_display_id"] += "-A"
        a = r4.compare_candidate(row, idx, idx, ev, fp, keys, set(), d, 2)
        self.assertIn("report3_display_difference_preserved", a["issues"])
        self.assertFalse(a["identity_approved"])

    def test_ambiguous_and_missing_report_hold(self):
        row = self.row(1)
        idx = {"1":[row,row]}
        fp = {r4.identity_fingerprint(row):{"1","2"}}
        keys = {r4.candidate_area_key(row):{"1","2"}}
        d = {"review_status":"unique_fingerprint_candidate_review_required","fingerprint_matches":[]}
        a = r4.compare_candidate(row, idx, idx, {"bad":set()}, fp, keys,
                                 set(keys), d, 2)
        self.assertIn("duplicate_or_missing_selector_identity", a["issues"])
        self.assertIn("ambiguous_recent_identity_or_key", a["issues"])
        self.assertIn("report3_membership_or_scope_mismatch", a["issues"])
        self.assertIn("existing_identity_or_alias_requires_review", a["issues"])

    def test_exact_zip_select_only(self):
        zpath = self.root / "a.zip"
        dest = self.root / "out"
        dest.mkdir()
        with zipfile.ZipFile(zpath,"w") as z:
            z.writestr(r4.CAT, "selector")
            z.writestr(r4.CAT.removesuffix(".csv")+".json", "{}")
            z.writestr("other/large.json","ignored")
        data = zpath.read_bytes()
        path = r4.extract_selector(zpath, dest, expected_bytes=len(data),
                                   expected_sha=hashlib.sha256(data).hexdigest())
        self.assertEqual(path.read_text(),"selector")
        self.assertEqual(len(list(dest.iterdir())), 2)
        with self.assertRaisesRegex(ValueError,"digest mismatch"):
            r4.extract_selector(zpath,dest,expected_bytes=len(data),expected_sha="0"*64)

    def test_duplicate_zip_member_hold(self):
        zpath = self.root / "a.zip"
        dest = self.root / "out"
        dest.mkdir()
        with zipfile.ZipFile(zpath,"w") as z:
            z.writestr(r4.CAT,"a")
            with __import__("warnings").catch_warnings():
                __import__("warnings").simplefilter("ignore")
                z.writestr(r4.CAT,"b")
            z.writestr(r4.CAT.removesuffix(".csv")+".json","{}")
        data=zpath.read_bytes()
        with self.assertRaisesRegex(ValueError,"duplicate artifact member"):
            r4.extract_selector(zpath,dest,expected_bytes=len(data),
                                expected_sha=hashlib.sha256(data).hexdigest())


if __name__ == "__main__":
    unittest.main()

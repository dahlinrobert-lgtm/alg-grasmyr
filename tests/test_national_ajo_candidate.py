import json
import tempfile
import unittest
from pathlib import Path

from scripts.audit_national_ajo_report_parity import MAPPING
from scripts.build_national_ajo_candidate import build
from tests import test_national_ajo_coverage as coverage

DAY = coverage.DAY


class CandidateTests(unittest.TestCase):
    def setUp(self):
        # Reuse the existing isolated two-area coverage fixture.
        f = coverage.CoverageTests()
        f.setUp()
        self.addCleanup(f.temp.cleanup)
        self.fixture = f
        self.root = f.root
        self.out = self.root / "review"
        for i in (1, 2):
            def extend(s):
                s.update(afo_name=f"ÄFO {i}", fallda_totalt=2, avskjutningsmal_totalt=4)
                row = s["raw_area_rows"][0]
                existing = {c["Name"] for c in row}
                for key, col in MAPPING.items():
                    if key not in existing:
                        row.append({"Name": key, "Text": "-" if col.endswith("_pct") else "0"})
            f.rewrite_snapshot(i, extend)
            f.dashboard["areas"][i-1].update(afo_name=f"ÄFO {i}", fallda_totalt=2, avskjutningsmal_totalt=4)
        (f.data / "national_afo_dashboard.json").write_text(json.dumps(f.dashboard))

    def run_build(self):
        return build(self.root, self.out, DAY, 2, 2)

    def test_partial_then_targeted_repair_retains_success_and_completes(self):
        target = self.fixture.snapshot_path(1)
        original = target.read_bytes()
        target.unlink()
        r = self.run_build()
        self.assertFalse(r["complete_internal_candidate"])
        self.assertEqual(set(r["failed_afo"]), {"01-001"})
        self.assertEqual(r["validated_afo_count"], 1)
        self.assertEqual(r["unconfirmed_missing_ajo_count"], 1)
        self.assertFalse((self.out / "national-ajo-candidate.json").exists())
        shard = self.out / "shards/01-002.json"
        retained = shard.read_bytes()
        target.write_bytes(original)
        all_sources = {p: p.read_bytes() for p in self.fixture.data.rglob("*") if p.is_file()}
        r2 = self.run_build()
        self.assertTrue(r2["complete_internal_candidate"])
        self.assertEqual(r2["reused_shard_count"], 1)
        self.assertEqual(shard.read_bytes(), retained)
        self.assertEqual(all_sources, {p: p.read_bytes() for p in all_sources})
        c = json.loads((self.out / "national-ajo-candidate.json").read_text())
        self.assertEqual(len(c["rows"]), 2)
        self.assertEqual(c["rows"][0]["values"]["registrerad_areal_ha"], {"status":"value","value":"0"})
        self.assertEqual(c["rows"][0]["values"]["tjur_andel_pct"], {"status":"unavailable","value":None})
        self.assertFalse(c["activation_allowed"])
        self.assertEqual(c["historical_alerts"], 0)
        self.assertEqual(len(list((self.out / "attempts").glob("*.json"))), 2)
        self.assertEqual(self.run_build()["candidate_sha256"], r2["candidate_sha256"])

    def test_wrong_scope_and_unknown_value_are_isolated(self):
        self.fixture.rewrite_snapshot(1, lambda s: s.update(county_portal_value="99"))
        def corrupt(s):
            for c in s["raw_area_rows"][0]:
                if c["Name"] == "ShotBullPercentageByAdult":
                    c["Text"] = "unknown"
        self.fixture.rewrite_snapshot(2, corrupt)
        r = self.run_build()
        self.assertEqual(set(r["failed_afo"]), {"01-001", "01-002"})
        self.assertFalse(r["complete_internal_candidate"])
        self.assertEqual(r["deletion_events"], 0)

    def test_changed_successful_shard_rejected_and_previous_retained(self):
        self.assertTrue(self.run_build()["complete_internal_candidate"])
        p = self.out / "shards/01-001.json"
        saved = p.read_bytes()
        self.fixture.rewrite_snapshot(1, lambda s: s.update(extra_metadata="changed"))
        r = self.run_build()
        self.assertFalse(r["complete_internal_candidate"])
        self.assertEqual(set(r["failed_afo"]), {"01-001"})
        self.assertEqual(p.read_bytes(), saved)
        self.assertNotIn("candidate_sha256", r)

    def test_basis_change_and_source_output_rejected(self):
        self.run_build()
        self.fixture.rows[0]["area_display_id"] = "01-00-01"
        self.fixture.write_catalog()
        with self.assertRaisesRegex(ValueError, "Existing review material differs"):
            self.run_build()
        with self.assertRaisesRegex(ValueError, "outside source archives"):
            build(self.root, self.fixture.data / "bad", DAY, 2, 2)


if __name__ == "__main__":
    unittest.main()

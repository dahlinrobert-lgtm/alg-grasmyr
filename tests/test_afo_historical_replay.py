import copy
import json
import tempfile
import unittest
from pathlib import Path

from scripts.afo_historical_replay import admit, review_day
from scripts.afo_recovery_adapter import report_title
from tests.test_afo_durable_recovery import fixture, valid


class HistoricalReplayTests(unittest.TestCase):
    def test_partial_does_not_replace_baseline_or_generate_events(self):
        _, basis = fixture()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            def write(day, changed=False):
                for key, item in basis["candidates"].items():
                    record = valid(item)
                    record["snapshot_date"] = day
                    record["report_name_from_api"] = report_title(item)
                    if changed and key == "01-002":
                        record["raw_area_rows"][0][2]["Text"] = "1"
                        record["fallda_totalt"] = 1
                    (root / key).mkdir(exist_ok=True)
                    (root / key / f"{day}.json").write_text(json.dumps(record))
            write("2026-12-29")
            write("2026-12-30", True)
            old = review_day(root, dict(basis, snapshot_date="2026-12-29"))
            new = review_day(root, basis)
            partial = review_day(root, basis, omitted_ids=["01-002"])
            self.assertTrue(old["complete"])
            self.assertTrue(new["complete"])
            self.assertFalse(partial["complete"])
            state, r = admit(None, partial)
            self.assertIsNone(state)
            self.assertEqual(r["status"], "quarantined_partial")
            state, r = admit(None, old)
            self.assertEqual(r["status"], "first_baseline")
            prior = copy.deepcopy(state)
            state, r = admit(state, partial)
            self.assertEqual(state, prior)
            self.assertIsNone(r["diagnostic_diff"])
            state, r = admit(state, new)
            self.assertEqual(r["diagnostic_diff"], {"added": 0, "missing_unconfirmed": 0, "changed": 1, "unchanged": 2})
            self.assertEqual(r["historical_alerts"], 0)
            self.assertEqual(r["deletion_events"], 0)
            after = copy.deepcopy(state)
            for other, expected in ((new, "exact_replay"), (old, "hold_late_or_conflicting"),
                                    (dict(new, hashes={}), "hold_late_or_conflicting"),
                                    (dict(new, scope_sha256="b"*64), "hold_scope_changed")):
                state, r = admit(state, other)
                self.assertEqual(r["status"], expected)
                self.assertEqual(state, after)
                self.assertIsNone(r["diagnostic_diff"])


if __name__ == "__main__":
    unittest.main()

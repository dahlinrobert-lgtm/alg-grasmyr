import csv
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from scripts import publish_national_afo as pub
from scripts.snapshot_national_afo import archive_complete_batch, load_active_afo_catalog, SEASON

DAY = "2026-12-31"
OLD = "2026-12-30"
NEW = "2027-01-01"
COLS = ["boundary_mode", "from_year", "to_year", "county_portal_value",
        "afo_portal_value", "county", "afo_name"]


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args],
                                   stderr=subprocess.PIPE).decode().strip()


def batch(root, day, value=1):
    items = load_active_afo_catalog(root / pub.CATALOG, SEASON)
    records = [dict(x, snapshot_date=day, report_id="3", boundary_mode="current",
                    fallda_totalt=value, fallda_totalt_raw=str(value),
                    avskjutningsmal_totalt=5, avskjutningsmal_totalt_raw="5",
                    data_status="area_rows_available", source_row_count=1,
                    finished_reporting_area_count=0, areas_with_kills_count=1,
                    areas_with_targets_count=1) for x in items]
    archive_complete_batch(records, root / pub.ROOT, SEASON,
                           {x["afo_id"] for x in items}, day)


class PublishTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.remote = self.root / "remote.git"
        self.other = self.root / "other"
        self.work = self.root / "work"
        git(self.root, "init", "--bare", "--initial-branch=main", str(self.remote))
        git(self.root, "clone", self.remote.as_uri(), str(self.other))
        self.config(self.other)
        (self.other / pub.CATALOG).parent.mkdir(parents=True)
        with (self.other / pub.CATALOG).open("w") as f:
            w = csv.writer(f, delimiter=";")
            w.writerow(COLS)
            for i in (1, 2):
                w.writerow(["current", SEASON, SEASON, 1, i, "County", f"Area {i}"])
        (self.other / pub.COLLECTOR).parent.mkdir(parents=True)
        (self.other / pub.COLLECTOR).write_text("# pinned collector\n")
        batch(self.other, OLD)
        self.commit_other("base")
        git(self.root, "clone", "--depth=1", self.remote.as_uri(), str(self.work))
        self.config(self.work)
        self.base = git(self.work, "rev-parse", "HEAD")
        batch(self.work, DAY)
        self.g = pub.Git(self.work)

    def config(self, path):
        git(path, "config", "user.name", "test")
        git(path, "config", "user.email", "test@example.invalid")

    def commit_other(self, message):
        git(self.other, "add", ".")
        git(self.other, "commit", "-m", message)
        git(self.other, "push", "origin", "main")
        return git(self.other, "rev-parse", "HEAD")

    def remote_head(self):
        return git(self.remote, "rev-parse", "main")

    def assert_untouched(self):
        self.assertEqual(git(self.work, "rev-parse", "HEAD"), self.base)
        self.assertIn(DAY, (self.work / pub.DASH).read_text())

    def test_unrelated_move_preserved(self):
        (self.other / "unrelated.txt").write_text("parallel edit")
        other = self.commit_other("parallel")
        r = pub.publish(self.g, self.base)
        self.assertEqual(r["status"], "PUBLISHED")
        self.assertEqual(r["parent"], other)
        self.assertEqual(git(self.remote, "show", "main:unrelated.txt"), "parallel edit")
        self.assertEqual(len(git(self.remote, "diff", "--name-only", other, "main").splitlines()), 3)
        self.assert_untouched()

    def test_race_retries_once(self):
        push = self.g.push
        attempts = []
        def race(commit):
            attempts.append(commit)
            if len(attempts) == 1:
                (self.other / "later").write_text("race")
                self.commit_other("racing writer")
            return push(commit)
        self.g.push = race
        r = pub.publish(self.g, self.base)
        self.assertEqual(r["attempt"], 2)
        self.assertEqual(len(attempts), 2)
        self.assertEqual(git(self.remote, "show", "main:later"), "race")
        self.assert_untouched()

    def test_identical_batch_no_commit(self):
        batch(self.other, DAY)
        other = self.commit_other("identical")
        self.assertEqual(pub.publish(self.g, self.base)["status"], "ALREADY_PRESENT")
        self.assertEqual(self.remote_head(), other)

    def test_differing_same_day_hold(self):
        batch(self.other, DAY, 9)
        other = self.commit_other("collision")
        with self.assertRaisesRegex(pub.Hold, "same-day|immutable"):
            pub.publish(self.g, self.base)
        self.assertEqual(self.remote_head(), other)
        self.assert_untouched()

    def test_newer_dashboard_preserved(self):
        batch(self.other, NEW)
        other = self.commit_other("newer")
        dash = git(self.remote, "show", f"main:{pub.DASH}")
        r = pub.publish(self.g, self.base)
        self.assertEqual(r["files"], 2)
        self.assertEqual(git(self.remote, "show", f"main:{pub.DASH}"), dash)
        self.assertEqual(git(self.remote, "rev-parse", "main^"), other)

    def test_identical_partial_remote_only_missing_files(self):
        rel = Path(pub.ROOT) / "01-001" / (DAY + ".json")
        (self.other / rel).write_bytes((self.work / rel).read_bytes())
        other = self.commit_other("partial exact")
        r = pub.publish(self.g, self.base)
        self.assertEqual(r["files"], 2)
        self.assertNotIn(str(rel), git(self.remote, "diff", "--name-only", other, "main"))
        self.assert_untouched()

    def test_same_day_dashboard_difference_hold(self):
        batch(self.other, DAY)
        p = self.other / pub.DASH
        p.write_bytes(p.read_bytes() + b" ")
        other = self.commit_other("different dashboard bytes")
        with self.assertRaisesRegex(pub.Hold, "same-day dashboard"):
            pub.publish(self.g, self.base)
        self.assertEqual(self.remote_head(), other)

    def test_changed_catalog_hold(self):
        with (self.other / pub.CATALOG).open("a") as f:
            f.write("\n")
        other = self.commit_other("catalogue change")
        with self.assertRaisesRegex(pub.Hold, "catalogue or collector changed"):
            pub.publish(self.g, self.base)
        self.assertEqual(self.remote_head(), other)

    def test_missing_partition_hold(self):
        (self.work / pub.ROOT / "01-001" / (DAY + ".json")).unlink()
        with self.assertRaises(pub.Hold):
            pub.publish(self.g, self.base)
        self.assertEqual(self.remote_head(), self.base)

    def test_historical_edit_hold(self):
        (self.work / pub.ROOT / "01-001" / (OLD + ".json")).write_text("{}")
        with self.assertRaisesRegex(pub.Hold, "unexpected archive change"):
            pub.publish(self.g, self.base)
        self.assertEqual(self.remote_head(), self.base)

    def test_dashboard_mismatch_hold(self):
        p = self.work / pub.DASH
        d = json.loads(p.read_bytes())
        d["afo_count"] = 99
        p.write_text(json.dumps(d))
        with self.assertRaisesRegex(pub.Hold, "parity mismatch"):
            pub.publish(self.g, self.base)

    def test_push_refusal_no_advance(self):
        self.g.push = lambda commit: subprocess.CompletedProcess([], 1)
        with self.assertRaisesRegex(pub.Hold, "without verified main advance"):
            pub.publish(self.g, self.base)
        self.assertEqual(self.remote_head(), self.base)

    def test_multiple_races_bounded(self):
        push = self.g.push
        attempts = []
        def race(commit):
            attempts.append(commit)
            (self.other / "race").write_text(str(len(attempts)))
            self.commit_other(f"race {len(attempts)}")
            return push(commit)
        self.g.push = race
        with self.assertRaisesRegex(pub.Hold, "exhausted"):
            pub.publish(self.g, self.base)
        self.assertEqual(len(attempts), 2)
        self.assert_untouched()

    def test_unexpected_remote_same_day_member(self):
        p = self.other / pub.ROOT / "99-999" / (DAY + ".json")
        p.parent.mkdir(parents=True)
        p.write_text("{}")
        self.commit_other("foreign member")
        with self.assertRaisesRegex(pub.Hold, "unexpected same-day remote membership"):
            pub.publish(self.g, self.base)


if __name__ == "__main__":
    unittest.main()

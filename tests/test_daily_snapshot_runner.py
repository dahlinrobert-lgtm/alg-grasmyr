import json, tempfile, unittest
from pathlib import Path
from unittest.mock import Mock
from scripts.run_daily_snapshots import DEFAULT_CONFIG, execute_area_snapshots, load_area_config
ACTIVE = {"area_key":"hornean","status":"active","source_name":"Hörneåns älgskötselområde","official_display_id":"24-01-02-342-Ä","portal_area_id":"724577","county":"Västerbottens län","afo_name":"Sydöstra älgförvaltningsområdet","boundary_mode":"current","from_year":"2020/2021","to_year":"2026/2027"}
HISTORICAL = {"area_key":"grasmyr_vvo_historic","status":"historical_only","source_name":"Gräsmyrs viltvårdsområde","official_display_id":"24-01-02-017-A","portal_area_id":"718148","county":"Västerbottens län","afo_name":"Sydöstra älgförvaltningsområdet","boundary_mode":"current","from_year":None,"to_year":None,"verification":{"note":"historical identity only"}}
class DailySnapshotRunnerTests(unittest.TestCase):
    def write_config(self, root, areas):
        path=Path(root)/"config.json"; path.write_text(json.dumps({"schema_version":1,"areas":areas}),encoding="utf-8"); return path
    def test_committed_registry_has_only_verified_hornean_active(self):
        areas = load_area_config(DEFAULT_CONFIG)
        active = [area for area in areas if area["status"] == "active"]
        self.assertEqual([area["area_key"] for area in active], ["hornean"])
        historical = next(area for area in areas if area["area_key"] == "grasmyr_vvo_historic")
        self.assertEqual(historical["status"], "historical_only")

    def test_command_carries_county_and_official_area_identity(self):
        run = Mock(return_value=Mock(returncode=0))
        execute_area_snapshots([ACTIVE], run)
        command = run.call_args.args[0]
        self.assertEqual(command[command.index("--county") + 1], ACTIVE["county"])
        self.assertEqual(command[command.index("--official-display-id") + 1], ACTIVE["official_display_id"])
        self.assertIn("--diagnostics-dir", command)
    def test_only_active_area_is_run_historical_identity_is_skipped(self):
        with tempfile.TemporaryDirectory() as tmp: areas=load_area_config(self.write_config(tmp,[ACTIVE,HISTORICAL]))
        run=Mock(return_value=Mock(returncode=0)); results,code=execute_area_snapshots(areas,run)
        self.assertEqual(code,0); self.assertEqual(run.call_count,1); self.assertIn("724577",run.call_args.args[0]); self.assertEqual([x["status"] for x in results],["success","skipped"])
    def test_each_active_area_is_attempted_even_if_another_fails(self):
        second=dict(ACTIVE,area_key="second",portal_area_id="123456",official_display_id="24-01-02-999-A")
        run=Mock(side_effect=[Mock(returncode=1),Mock(returncode=0)]); results,code=execute_area_snapshots([ACTIVE,second],run)
        self.assertEqual(run.call_count,2); self.assertEqual(code,1); self.assertEqual([x["status"] for x in results],["failed","success"])
    def test_config_rejects_duplicate_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError,"Duplicate area_key"): load_area_config(self.write_config(tmp,[ACTIVE,ACTIVE]))
    def test_config_rejects_active_area_missing_portal_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError,"missing portal_area_id"): load_area_config(self.write_config(tmp,[dict(ACTIVE,portal_area_id="")]))
    def test_config_requires_at_least_one_active_area(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError,"no active areas"): load_area_config(self.write_config(tmp,[HISTORICAL]))
if __name__ == "__main__": unittest.main()

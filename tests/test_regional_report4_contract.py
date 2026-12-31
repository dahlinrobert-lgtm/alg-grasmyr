import csv
import io
import json
import unittest

from scripts.download_statistics import CSV_FIELDS, URL
from scripts.regional_report4_contract import assess, current_collector_click_envelope

C = {"area_portal_id":"123","area_label_raw":"20-21-03-030-A - Test","county":"Test län",
     "afo_name":"Test ÄFO","boundary_mode":"current","from_year":"2026/2027","to_year":"2026/2027"}
DAY = "2026-12-30"

def fixture():
    values = ["20-21-03-030-A","Test","Nej"] + ["0"] * (len(CSV_FIELDS)-3)
    output=io.StringIO(newline="")
    writer=csv.writer(output,delimiter=";")
    writer.writerow(CSV_FIELDS)
    writer.writerow(values)
    raw=output.getvalue().encode("utf-8-sig")
    r={"selected_area":{"area_id":"123","display_label":C["area_label_raw"]},
       "county":C["county"],"afo":C["afo_name"],"boundary_mode":"current",
       "hunting_year_from":"2026/2027","hunting_year_to_requested":"2026/2027",
       "hunting_year_to_selected":"2026/2027","report_config":{"Id":"4","Name":"ÄJO"},
       "source_url":URL,"inspected_at_utc":DAY+"T10:00:00+00:00","errors":[],
       "navigation_error":None,"data_csv_rows":1,"data_status":"data_rows","data_csv":"report.csv",
       "data_csv_size_bytes":len(raw),"report_attempts":[{"attempt":1,"response_status":200,
       "rendered_rows":True}],"after_stats":{"tables":[{"rows":[["Registreringsnummer"],["header"],values]}]}}
    return r,raw

class ContractTests(unittest.TestCase):
    def run_case(self,r,raw,exit_code=0,budget=3):
        result=assess(C,DAY,json.dumps(r).encode(),raw,exit_code=exit_code,reserved_clicks=budget)
        self.assertFalse(result["retry_allowed"])
        self.assertFalse(result["publish_allowed"])
        self.assertFalse(result["activation_allowed"])
        return result

    def test_exact_row_including_real_zero_values(self):
        r,b=fixture()
        self.assertEqual(self.run_case(r,b)["status"],"DATA_ROWS")

    def test_empty_variants_never_zero(self):
        for status in ("no_rendered_rows","no_rendered_table","unrecognized_table_structure"):
            with self.subTest(status=status):
                r,b=fixture()
                r.update(data_csv_rows=0,data_status=status,data_csv=None,data_csv_size_bytes=None)
                r["report_attempts"][0]["rendered_rows"]=False
                self.assertEqual(self.run_case(r,None)["reason"],"empty_unconfirmed")

    def test_http_and_throttle_override_stale_rows(self):
        for status,reason in [(401,"authorization_or_throttle"),(403,"authorization_or_throttle"),
                              (429,"authorization_or_throttle"),(500,"transport_or_http_uncertain"),
                              (None,"transport_or_http_uncertain"),(302,"transport_or_http_uncertain")]:
            with self.subTest(status=status):
                r,b=fixture()
                r["report_attempts"][0]["response_status"]=status
                self.assertEqual(self.run_case(r,b)["reason"],reason)

    def test_scope_and_identity(self):
        for key,value in [("county","Other"),("hunting_year_to_selected","2025/2026"),("boundary_mode","historical"),
                          ("inspected_at_utc","2026-12-31T10:00:00+00:00"),("report_config",{"Id":3,"Name":"ÄFO"}),
                          ("selected_area",{"area_id":"124","display_label":C["area_label_raw"]})]:
            with self.subTest(key=key):
                r,b=fixture();r[key]=value
                self.assertEqual(self.run_case(r,b)["reason"],"scope_or_identity_mismatch")

    def test_rendered_csv_parity(self):
        r,b=fixture()
        r["after_stats"]["tables"][0]["rows"][2][3]="8"
        self.assertEqual(self.run_case(r,b)["reason"],"rendered_csv_parity_mismatch")

    def test_nonzero_process_exit_and_errors(self):
        r,b=fixture()
        self.assertEqual(self.run_case(r,b,exit_code=1)["reason"],"process_or_render_failure")
        r["errors"]=["warning"]
        self.assertEqual(self.run_case(r,b)["reason"],"process_or_render_failure")

    def test_three_internal_attempts_and_budget(self):
        r,b=fixture()
        r["report_attempts"]=[{"attempt":i,"response_status":200,"rendered_rows":i==3} for i in range(1,4)]
        self.assertEqual(self.run_case(r,b,budget=1)["reason"],"click_budget_exceeded")
        self.assertEqual(self.run_case(r,b,budget=3)["observed_click_attempts"],3)
        self.assertFalse(current_collector_click_envelope(1)["budget_compatible"])
        self.assertTrue(current_collector_click_envelope(3)["budget_compatible"])
        self.assertFalse(current_collector_click_envelope(3)["source_execution_allowed"])

    def test_render_wait_error_and_extra_attempt(self):
        r,b=fixture()
        r["report_attempts"][0]["render_wait_error"]="timeout"
        self.assertEqual(self.run_case(r,b)["reason"],"transport_or_render_uncertain")
        r,b=fixture()
        r["report_attempts"].append({"attempt":2,"response_status":200,"rendered_rows":True})
        self.assertEqual(self.run_case(r,b)["reason"],"unexpected_extra_attempt")

    def test_missing_and_duplicate_report(self):
        for raw in (b"",b"{}",b'{"report_attempts":[],"report_attempts":[]}'):
            self.assertEqual(assess(C,DAY,raw,None,exit_code=1,reserved_clicks=3)["status"],"HOLD")

    def test_bad_csv_and_filename(self):
        r,b=fixture()
        r["data_csv"]="../report.csv"
        self.assertEqual(self.run_case(r,b)["reason"],"invalid_data_payload")
        r,b=fixture()
        bad=b.replace(b"Nej",b"Foo")
        self.assertEqual(self.run_case(r,bad)["reason"],"csv_schema_or_identity_mismatch")

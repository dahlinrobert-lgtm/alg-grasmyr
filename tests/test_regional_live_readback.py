import unittest

from scripts import regional_checkpoint_r5 as r5
from scripts.regional_live_readback_r5b3 import (
    REPORT_PATH,URL,assess_retained,make_nomination,real_readback,
)
from tests.test_regional_one_click_r5b import fixture_payload
from tests.test_regional_checkpoint_r5 import DAY


def candidate(i=1):
    return {"area_portal_id":str(1000+i),"area_uid":f"ALG-AREA-{i:06d}",
            "area_display_id":f"01-{i:03d}","area_name":f"Test {i}",
            "area_label_raw":f"01-{i:03d} - Test {i}","county":"Test län",
            "afo_name":"Test ÄFO","county_portal_value":"c","afo_portal_value":"a",
            "boundary_mode":"current","from_year":r5.SEASON,"to_year":r5.SEASON}


def payload(c):
    raw,data=fixture_payload(c)
    raw.pop("offline_fixture_only")
    for x in (raw["before_stats"],raw["after_stats"]):
        x["url"]=URL
        x["buttons"]=[{"tag":"input","value":"Visa statistik","visible":True,"disabled":False}]
    endpoint=URL.rstrip("/")+"/LoadData/GetData"
    raw["request_metadata"]=[{"url":URL,"method":"GET","resource_type":"document"},
                             {"url":endpoint,"method":"POST","resource_type":"xhr"}]
    raw["response_metadata"]=[{"url":URL,"status":200,"resource_type":"document"},
                              {"url":endpoint,"status":200,"resource_type":"xhr"}]
    return raw,data


class ReadbackTests(unittest.TestCase):
    def setUp(self):
        self.c=candidate()
        self.raw,self.data=payload(self.c)

    def assess(self):
        x=assess_retained(self.c,DAY,r5.canonical(self.raw),self.data)
        self.assertFalse(x["activation_allowed"])
        self.assertFalse(x["source_execution_allowed"])
        return x

    def test_exact_historical_shape(self):
        x=self.assess()
        self.assertTrue(x["eligible_for_nomination"])
        self.assertEqual(x["request_count"],2)
        self.assertEqual(x["report_requests"],1)

    def test_real_values_and_scope(self):
        self.raw["before_stats"]["form_controls"][1]["value"]="wrong"
        self.assertIn("before_readback_mismatch",self.assess()["reasons"])
        self.assertFalse(real_readback(self.raw["before_stats"],self.c))

    def test_stale_and_duplicate_button(self):
        self.raw["before_stats"]["tables"]=self.raw["after_stats"]["tables"]
        self.raw["before_stats"]["buttons"]*=2
        x=self.assess()
        self.assertIn("preexisting_rows",x["reasons"])
        self.assertIn("button_not_unique_visible_enabled",x["reasons"])

    def test_duplicate_request(self):
        self.raw["request_metadata"].append(self.raw["request_metadata"][-1])
        self.assertIn("report_request_response_mismatch",self.assess()["reasons"])

    def test_wrong_origin_and_method(self):
        for url,method in [("https://wrong.invalid"+REPORT_PATH,"POST"),(URL.rstrip("/")+"/LoadData/GetData","GET")]:
            with self.subTest(url=url,method=method):
                self.raw,self.data=payload(self.c)
                self.raw["request_metadata"][-1].update(url=url,method=method)
                self.assertIn("report_request_response_mismatch",self.assess()["reasons"])

    def test_http_and_missing_metadata(self):
        self.raw["response_metadata"][-1]["status"]=429
        self.assertIn("report_request_response_mismatch",self.assess()["reasons"])
        self.raw["request_metadata"]=[]
        self.assertIn("metadata_missing_or_oversized",self.assess()["reasons"])

    def test_query_values_not_returned(self):
        self.raw["request_metadata"][-1]["url"]+="?safe=private-fixture"
        self.raw["response_metadata"][-1]["url"]+="?safe=private-fixture"
        x=self.assess()
        self.assertTrue(x["eligible_for_nomination"])
        self.assertNotIn("private-fixture",str(x))

    def test_nomination_one_reviewed_area_only(self):
        records=[]
        for i in range(1,31):
            c=candidate(i);raw,data=payload(c)
            if i!=3:raw["request_metadata"].insert(0,{"url":URL,"method":"GET","resource_type":"script"})
            records.append((c,assess_retained(c,DAY,r5.canonical(raw),data)))
        n=make_nomination(records,selector_sha="a"*64,registry_sha="b"*64,source_revision="c"*40,artifact_sha="d"*64)
        self.assertEqual(n["proposal"]["area_id"],"1003")
        self.assertEqual(n["proposal"]["proposed_max_report_clicks"],1)
        self.assertIsNone(n["proposal"]["live_total_request_ceiling"])
        self.assertFalse(n["proposal"]["source_execution_allowed"])
        self.assertEqual(n["proposal_sha256"],r5.digest(r5.canonical(n["proposal"])))
        with self.assertRaises(r5.Hold):
            make_nomination(records[:29],selector_sha="a"*64,registry_sha="b"*64,source_revision="c"*40,artifact_sha="d"*64)

    def test_nomination_none_when_all_hold(self):
        records=[]
        for i in range(1,31):
            c=candidate(i);raw,data=payload(c);raw["request_metadata"]=[]
            records.append((c,assess_retained(c,DAY,r5.canonical(raw),data)))
        self.assertIsNone(make_nomination(records,selector_sha="a"*64,registry_sha="b"*64,source_revision="c"*40,artifact_sha="d"*64))

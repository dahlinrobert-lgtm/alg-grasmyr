import copy
import json
import unittest
from scripts import afo_normal_ui_pilot_scope as p
from scripts.afo_real_report3_review import EVIDENCE
from scripts.afo_season_metadata import CAT, META, ROSTER

AT="2026-12-31T13:00:00+00:00"


class PilotScopeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inputs = tuple(x.read_bytes() for x in (CAT,META,ROSTER,EVIDENCE,p.HISTORICAL))
        cls.plan = p.nominate(*cls.inputs,AT)
        cls.historical = json.loads(cls.inputs[-1])

    def test_exact_area_and_historical_zero(self):
        plan=self.plan
        self.assertEqual(plan["candidate"]["afo_id"],"21-007")
        self.assertEqual(plan["candidate"]["expected_ajo_ids"],["717556","724629"])
        self.assertEqual(plan["historical_parity"],{"rows":2,"shot":60,"assigned":60})
        self.assertEqual(self.historical["raw_area_rows"][0][11]["Text"],"0")
        for key in ("membership_fresh_source","transport_qualified","executable","national_collection_authorized"):
            self.assertIs(plan[key],False)
        p.validate_nomination(plan,*self.inputs,at=AT)

    def test_stale_and_future_witness(self):
        for at in ("2026-12-30T21:55:00+00:00","2026-12-31T08:00:00+00:00","2026-12-31T21:55:00+00:00","2027-01-01T00:00:00+00:00"):
            with self.subTest(at=at),self.assertRaises(ValueError):
                p.nominate(*self.inputs,at)

    def test_changed_historical_bytes_and_forged_scope(self):
        with self.assertRaises(ValueError):
            p.nominate(*self.inputs[:-1],self.inputs[-1]+b" ",AT)
        for key in ("executable","transport_qualified","national_collection_authorized"):
            plan=copy.deepcopy(self.plan)
            plan[key]=True
            with self.assertRaises(ValueError):
                p.validate_nomination(plan,*self.inputs,at=AT)

    def test_bad_report_parity(self):
        for mutation in ("missing","duplicate","zero_missing","wrong_title","wrong_sum","truncated","header","wrong_season"):
            data=copy.deepcopy(self.historical)
            if mutation=="missing": data["raw_area_rows"].pop()
            if mutation=="duplicate": data["raw_area_rows"][1]=data["raw_area_rows"][0]
            if mutation=="zero_missing": data["raw_area_rows"][0][11]["Text"]="-"
            if mutation=="wrong_title": data["report_name_from_api"]+=" wrong"
            if mutation=="wrong_sum": data["raw_html_summa_row"][20]="60 (59)"
            if mutation=="truncated": data["raw_html_summa_row"]=None
            if mutation=="header": data["raw_header_one"][0]["Name"]="Other"
            if mutation=="wrong_season": data["raw_area_rows"][0][2]["Text"]="2025/2026"
            with self.subTest(mutation=mutation),self.assertRaises(p.ReviewAreaError):
                p.report_parity(self.plan["candidate"],data,"2026-12-30",self.historical)

    def test_leading_display_is_not_total(self):
        data=copy.deepcopy(self.historical)
        data["raw_html_summa_row"][10]="1 (60)"
        data["raw_html_summa_row"][20]="2 (60)"
        self.assertEqual(p.report_parity(self.plan["candidate"],data,"2026-12-30",self.historical),
                         {"rows":2,"shot":60,"assigned":60})

    def test_visible_integer(self):
        self.assertEqual(p.strict_integer("1 234 (2 345)"),2345)
        self.assertEqual(p.strict_integer("0 (0)"),0)
        for value in ("-", "", "1,000", "1.5", "-1", "1 00", "60", "60 (-)", None):
            with self.subTest(value=value),self.assertRaises(p.ReviewAreaError):
                p.strict_integer(value)

    def test_normal_ui_admission(self):
        a=p.ProposedAdmission()
        self.assertTrue(a.admit("GET",p.ROOT,"document","NAVIGATION"))
        self.assertTrue(a.admit("POST",p.LOOKUP,"xhr","SELECT_FROM",92))
        self.assertTrue(a.admit("POST",p.REPORT,"xhr","REPORT_CLICK",300,True))
        self.assertFalse(a.admit("POST",p.REPORT,"xhr","REPORT_CLICK",300,True))
        self.assertTrue(a.denied)

    def test_unexpected_or_early_request_denied_sticky(self):
        for method,url,resource,stage,size,readback in [
            ("POST",p.LOOKUP+"?x=1","xhr","SELECT_FROM",92,False),
            ("POST",p.ROOT+"Home/Other","xhr","SELECT_FROM",92,False),
            ("POST","https://other.invalid/","xhr","SELECT_FROM",92,False),
            ("POST",p.REPORT,"xhr","REPORT_CLICK",100,False),
            ("POST",p.REPORT,"xhr","SELECT_FROM",100,True),
            ("POST",p.LOOKUP,"xhr","SELECT_FROM",1025,False),
            ("POST",p.LOOKUP,"document","SELECT_FROM",92,False),
        ]:
            a=p.ProposedAdmission()
            self.assertTrue(a.admit("GET",p.ROOT,"document","NAVIGATION"))
            self.assertFalse(a.admit(method,url,resource,stage,size,readback))
            self.assertFalse(a.admit("POST",p.LOOKUP,"xhr","SELECT_FROM",92))

    def test_selector_budget(self):
        a=p.ProposedAdmission()
        self.assertTrue(a.admit("GET",p.ROOT,"document","NAVIGATION"))
        for _ in range(p.LIMITS["selector_post_attempts"]):
            self.assertTrue(a.admit("POST",p.LOOKUP,"xhr","SELECT_FROM",92))
        self.assertFalse(a.admit("POST",p.LOOKUP,"xhr","SELECT_FROM",92))

if __name__=="__main__":
    unittest.main()

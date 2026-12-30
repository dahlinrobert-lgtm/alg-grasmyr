import copy
import json
import unittest
from datetime import timedelta
from unittest.mock import patch
from scripts import afo_season_metadata as s

class TestSeason(unittest.TestCase):
    def setUp(self):
        self.raw=s.CAT.read_bytes()
        self.meta=s.META.read_bytes()
        self.receipt=json.loads(s.ROSTER.read_bytes())
        self.at=s.utc(self.receipt["observed_utc"])+timedelta(minutes=1)
    def test_exact_receipt(self):
        self.assertEqual(s.qualify_witness(self.raw,self.meta,self.receipt,self.at),self.receipt["roster_sha256"])
    def test_stale_future(self):
        for offset in (-1, 86401):
            with self.assertRaises(ValueError):
                s.qualify_witness(self.raw,self.meta,self.receipt,s.utc(self.receipt["observed_utc"])+timedelta(seconds=offset))
    def test_mutated_witness(self):
        for key,val in {"equal":1,"afo":128,"ajo":3238,"source_requests":2,"fresh_source":False,
                        "boundary_roster_sha256":"0"*64,"catalogue_sha256":"0"*64,
                        "national_collection_authorized":True,"season_selector_verified":True,
                        "response_bytes":True,"boundary_response_sha256":"0"*64,"observed_utc":"2026-12-30T21:57:07+00:00","extra":"x"}.items():
            with self.subTest(key=key):
                r={**self.receipt,key:val}
                with self.assertRaises(ValueError): s.qualify_witness(self.raw,self.meta,r,self.at)
    def test_url_gate(self):
        for url,kind,method in [(s.ROOT,"document","GET"),(s.ROOT+"Scripts/test.js","script","GET"),
                                (s.ROOT+"css/main.css","stylesheet","GET")]:
            self.assertTrue(s.allowed(method,url,kind))
        for url,kind,method in [(s.ROOT,"document","POST"),(s.ROOT+"LoadData/GetData","xhr","GET"),
                (s.ROOT+"LoadData/GetData.js","script","GET"),(s.ROOT+"../escape.js","script","GET"),
                (s.ROOT+"x.js?v=1","script","GET"),(s.ROOT+"x%2f.js","script","GET"),
                (s.ROOT+"x.js","xhr","GET"),("https://elsewhere.test/x.js","script","GET"),
                (s.ROOT+"x.css","script","GET"),(s.ROOT+"x.js","document","GET")]:
            self.assertFalse(s.allowed(method,url,kind))
    def test_budget(self):
        t=[0]; b=s.Budget(lambda:t[0])
        b.reserve("GET",s.ROOT,"document")
        with self.assertRaises(ValueError): b.reserve("GET",s.ROOT,"document")
        for i in range(s.MAX_GETS-1): b.reserve("GET",s.ROOT+f"x{i}.js","script")
        with self.assertRaises(ValueError): b.reserve("GET",s.ROOT+"extra.js","script")
        b=s.Budget(lambda:t[0]); t[0]=s.MAX_SECONDS
        with self.assertRaises(ValueError): b.reserve("GET",s.ROOT,"document")
        t[0]=0; b=s.Budget(lambda:t[0]); b.bytes=s.MAX_BYTES-1
        self.assertEqual(b.reserve("GET",s.ROOT,"document"),1)
    def test_exact_season(self):
        good={"label":s.SEASON,"value":"2026","disabled":False}
        self.assertEqual(s.exact_season([good]),{"label":s.SEASON,"value":"2026"})
        for options in [[],[good,good],[{**good,"disabled":True}],[{**good,"value":""}],
                        [good,{**good,"label":"2025/2026"}],[{**good,"value":"unexpected value"}]]:
            with self.assertRaises(ValueError): s.exact_season(options)
    def test_report_config(self):
        good={"value":json.dumps({"Id":3,"Name":"ÄFO","HuntingArea":"0"}),"disabled":False}
        self.assertEqual(s.report_option([good]),good["value"])
        for options in [[],[good,good],[{**good,"disabled":True}],
                        [{**good,"value":json.dumps({"Id":3,"Name":"ÄJO","HuntingArea":"0"})}]]:
            with self.assertRaises(ValueError): s.report_option(options)
    def test_owner(self):
        e={"GITHUB_REPOSITORY":"dahlinrobert-lgtm/alg-grasmyr","GITHUB_REF":"refs/heads/main",
           "GITHUB_EVENT_NAME":"workflow_dispatch","GITHUB_ACTOR":"dahlinrobert-lgtm",
           "GITHUB_TRIGGERING_ACTOR":"dahlinrobert-lgtm","GITHUB_RUN_ATTEMPT":"1",
           "N4C_SEASON_CONFIRMATION":s.CONFIRM,"GITHUB_SHA":"a"*40,"N4C_SEASON_APPROVED_SHA":"a"*40}
        s.owner(e)
        for k in e:
            with self.assertRaises(ValueError): s.owner({**e,k:"wrong"})
    def test_denial_precedes_network(self):
        with patch.object(s,"build_opener",side_effect=AssertionError("network")):
            with self.assertRaises(ValueError): s.Budget().fetch("POST",s.ROOT+"LoadData/GetData","xhr")

if __name__=="__main__": unittest.main()

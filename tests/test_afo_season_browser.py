"""Actual Chromium, synthetic HTML served by the guarded route; no source socket."""
import html
from test_afo_season_metadata import FakeResponse
import json
import os
import unittest
from unittest.mock import patch
from scripts import afo_season_metadata as s

class FixtureBudget(s.Budget):
    def __init__(self, attack=False, scenario="success"):
        super().__init__()
        self.attack=attack
        self.scenario=scenario
    def fetch(self,method,url,resource):
        self.reserve(method,url,resource)
        if url!=s.ROOT:
            if self.scenario=="asset_failure" and url==s.ROOT+"fixture.js":
                raise s.ProbeHold(s.Reason.MEDIA)
            raise AssertionError("Unexpected permitted request")
        value=html.escape(json.dumps({"Id":3,"Name":"ÄFO","HuntingArea":"0"}),quote=True)
        season='<select><option value="2026">2026/2027</option></select>'
        script='<script>fetch("LoadData/GetData",{method:"POST"}).catch(()=>{})</script>' if self.attack else ""
        first='<select></select>' if self.scenario=="from_missing" else season
        second='<select><option value="2026" disabled>2026/2027</option></select>' if self.scenario=="to_disabled" else season
        if self.scenario=="lookup_denied":
            script='<script>fetch("Home/Fixture?private=1").catch(()=>{})</script>'
        if self.scenario=="asset_failure":
            script='<script src="fixture.js"></script>'
        if self.scenario=="report_missing":
            value="not-a-report"
        doc=f'<html><select><option value="{value}">ÄFO</option></select><select></select><select></select>{first}{second}<select></select>{script}</html>' 
        raw=doc.encode()
        self.bytes+=len(raw)
        return raw,"text/html; charset=utf-8"

@unittest.skipUnless(os.environ.get("N4C_BROWSER_FIXTURE")=="1","Dedicated Chromium fixture job required")
class BrowserTests(unittest.TestCase):
    def run_fixture(self, attack):
        b=FixtureBudget(attack)
        with patch.object(s,"build_opener",side_effect=AssertionError("network not allowed")):
            if attack:
                with self.assertRaises(s.ProbeHold) as cm:
                    s.observe(b,executable_path=os.environ.get("TEST_CHROMIUM_EXECUTABLE") or None)
                self.assertEqual(cm.exception.reason,s.Reason.TRANSPORT_HOLD)
                self.assertEqual(b.denied,1)
                self.assertEqual(b.route_failure_counts,{"REQUEST_SCOPE":1})
            else:
                result=s.observe(b,executable_path=os.environ.get("TEST_CHROMIUM_EXECUTABLE") or None)
                self.assertEqual(result,{"from":{"label":s.SEASON,"value":"2026"},"to":{"label":s.SEASON,"value":"2026"}})
                self.assertEqual(b.denied,0)
            self.assertEqual(b.gets,1)
    def test_browser_success(self): self.run_fixture(False)
    def test_browser_blocks_report_post(self): self.run_fixture(True)

    def test_browser_missing_from_season(self):
        self.assert_hold("from_missing",s.Reason.SEASON_MISSING,"FROM_OPTIONS")
    def test_browser_disabled_to_season(self):
        self.assert_hold("to_disabled",s.Reason.SEASON_DISABLED,"TO_OPTIONS")
    def test_browser_missing_report(self):
        self.assert_hold("report_missing",s.Reason.REPORT_MISSING,"REPORT_OPTIONS")
    def test_browser_resource_failure_not_scope_denial(self):
        out=self.assert_hold("asset_failure",s.Reason.TRANSPORT_HOLD,"TRANSPORT_CHECK")
        self.assertEqual(out["blocked_requests"],0)
        self.assertEqual(out["source_gets"],2)
        self.assertEqual(out["route_failure_counts"],{"MEDIA":1})
        self.assertEqual(out["route_failure_resource_counts"],{"script:MEDIA":1})
        self.assertTrue(out["selector_readback_complete"])
    def test_browser_large_static_body_with_real_bounded_fetch(self):
        b=s.Budget()
        asset=s.ROOT+"large.js"
        value=html.escape(json.dumps({"Id":3,"Name":"ÄFO","HuntingArea":"0"}),quote=True)
        season='<select><option value="2026">2026/2027</option></select>'
        doc=(f'<html><select><option value="{value}">ÄFO</option></select>'
             f'<select></select><select></select>{season}{season}<select></select>'
             '<script src="large.js"></script></html>').encode()
        # A harmless synthetically enlarged static JavaScript comment.
        js=b"/*"+b"x"*(2*1024*1024)+b"*/"
        expected={s.ROOT:(doc,"text/html; charset=utf-8"),asset:(js,"application/javascript")}
        sent=[]
        def fake_open(req,timeout):
            url=req.full_url
            self.assertIn(url,expected)
            sent.append(url)
            data,media=expected[url]
            return FakeResponse(url,data,media,[str(len(data))])
        with patch.object(s,"build_opener") as opener:
            opener.return_value.open.side_effect=fake_open
            result=s.observe(b,executable_path=os.environ.get("TEST_CHROMIUM_EXECUTABLE") or None)
        self.assertEqual(sent,[s.ROOT,asset])
        self.assertEqual(result["from"]["value"],"2026")
        self.assertTrue(b.selector_readback_complete)
        self.assertEqual(b.bytes,len(doc)+len(js))
        self.assertEqual(b.gets,2)
        self.assertEqual(b.route_failure_counts,{})
    def test_browser_lookup_denied_observation(self):
        b=FixtureBudget(scenario="lookup_denied")
        with patch.object(s,"build_opener",side_effect=AssertionError("network not allowed")):
            with self.assertRaises(s.ProbeHold) as cm:
                s.observe(b,executable_path=os.environ.get("TEST_CHROMIUM_EXECUTABLE") or None)
        self.assertEqual(cm.exception.reason,s.Reason.TRANSPORT_HOLD)
        self.assertEqual(b.gets,1)
        self.assertEqual(b.denied,1)
        self.assertEqual(sum(b.blocked_request_classes.values()),1)
        self.assertTrue(any(":GET:fetch:HOME_FAMILY:QUERY" in key for key in b.blocked_request_classes))
        out=s.partial_observation(b,cm.exception,"b"*64,"c"*64,
                                  s.utc(s.WITNESS_OBSERVED_UTC),{"GITHUB_SHA":"a"*40,"GITHUB_RUN_ID":"123"})
        self.assertEqual(out["status"],"OBSERVED_SELECTOR_ONLY")
        self.assertFalse(out["transport_qualified"])
        self.assertFalse(out["national_collection_authorized"])
        self.assertEqual(out["choices"]["from"]["value"],"2026")
    def assert_hold(self,scenario,reason,stage):
        b=FixtureBudget(scenario=scenario)
        with patch.object(s,"build_opener",side_effect=AssertionError("network not allowed")):
            with self.assertRaises(s.ProbeHold) as cm:
                s.observe(b,executable_path=os.environ.get("TEST_CHROMIUM_EXECUTABLE") or None)
        out=s.hold_receipt(b,cm.exception)
        self.assertEqual(out["reason"],reason.value)
        self.assertEqual(out["stage"],stage)
        self.assertFalse(out["national_collection_authorized"])
        return out

if __name__=="__main__": unittest.main()

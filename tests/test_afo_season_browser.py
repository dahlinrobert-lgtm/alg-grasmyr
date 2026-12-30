"""Actual Chromium, synthetic HTML served by the guarded route; no source socket."""
import html
import json
import os
import unittest
from unittest.mock import patch
from scripts import afo_season_metadata as s

class FixtureBudget(s.Budget):
    def __init__(self, attack):
        super().__init__()
        self.attack=attack
    def fetch(self,method,url,resource):
        self.reserve(method,url,resource)
        if url!=s.ROOT:
            raise AssertionError("Unexpected permitted request")
        value=html.escape(json.dumps({"Id":3,"Name":"ÄFO","HuntingArea":"0"}),quote=True)
        season='<select><option value="2026">2026/2027</option></select>'
        script='<script>fetch("LoadData/GetData",{method:"POST"}).catch(()=>{})</script>' if self.attack else ""
        doc=f'<html><select><option value="{value}">ÄFO</option></select><select></select><select></select>{season}{season}<select></select>{script}</html>'
        raw=doc.encode()
        self.bytes+=len(raw)
        return raw,"text/html; charset=utf-8"

@unittest.skipUnless(os.environ.get("N4C_BROWSER_FIXTURE")=="1","Dedicated Chromium fixture job required")
class BrowserTests(unittest.TestCase):
    def run_fixture(self, attack):
        b=FixtureBudget(attack)
        with patch.object(s,"build_opener",side_effect=AssertionError("network not allowed")):
            if attack:
                with self.assertRaises((ValueError,RuntimeError)):
                    s.observe(b,executable_path=os.environ.get("TEST_CHROMIUM_EXECUTABLE") or None)
                self.assertEqual(b.denied,1)
            else:
                result=s.observe(b,executable_path=os.environ.get("TEST_CHROMIUM_EXECUTABLE") or None)
                self.assertEqual(result,{"from":{"label":s.SEASON,"value":"2026"},"to":{"label":s.SEASON,"value":"2026"}})
                self.assertEqual(b.denied,0)
            self.assertEqual(b.gets,1)
    def test_browser_success(self): self.run_fixture(False)
    def test_browser_blocks_report_post(self): self.run_fixture(True)

if __name__=="__main__": unittest.main()

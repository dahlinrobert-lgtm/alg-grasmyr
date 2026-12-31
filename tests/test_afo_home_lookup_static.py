import copy
import html
import json
import os
import unittest
from unittest.mock import patch
from scripts import afo_home_lookup_static as x
from scripts import afo_home_request_shape as q
from scripts import afo_season_metadata as s
from test_afo_home_request_shape import CHOICES, PREVIOUS, ENV, FakeReq
from test_afo_season_metadata import FakeResponse

# Artificial field, never an assertion about provider's fourth field.
NAME="BoundaryVariant"
BODY=b'{"AfoId":12345,"HuntingSeasonStart":"2026/2027","HuntingSeasonEnd":"2026/2027","BoundaryVariant":"SYNTHETIC_VALUE"}'
STATIC=b'const local={AfoId:a,HuntingSeasonStart:b,HuntingSeasonEnd:c,BoundaryVariant:d};'
AT=s.utc(s.WITNESS_OBSERVED_UTC)

class Req(FakeReq):
    post_data_buffer=BODY
    def header_value(self,key):
        if key!="content-type":
            raise AssertionError("only Content-Type")
        return q.JSON

def ready(body=BODY,static=STATIC):
    b=x.StaticBudget()
    o=x.StaticObserver()
    b.reserve("GET",s.ROOT,"document")
    b.remember_body(static,"script")
    for stage in q.d.STAGES:
        b.stage=stage
        try:
            b.reserve("POST",q.EXACT_URL,"xhr")
        except s.ProbeHold as e:
            b.record_route_failure(e.reason,"xhr")
            r=Req()
            r.post_data_buffer=body
            o.capture(r,stage)
    b.selector_readback_complete=True
    b.selector_choices=copy.deepcopy(CHOICES)
    b.stage="TRANSPORT_CHECK"
    return b,o

def final(b,o):
    return x.result(b,o,s.ProbeHold(s.Reason.TRANSPORT_HOLD),"a"*64,"b"*64,AT,ENV,PREVIOUS)

class TestStatic(unittest.TestCase):
    def test_exact_static_and_denied_match(self):
        b,o=ready()
        out=final(b,o)
        self.assertEqual(out["fourth_field_status"],"FOURTH_FIELD_STATIC_CORROBORATED_ONLY")
        self.assertEqual(out["fourth_field_observation"],{"name":NAME,"value_kind":"OTHER_TEXT",
            "static_witness":{"resource":"script","body_sha256":s.digest(STATIC)},"observation_count":3,"transmitted":False})
        for k in ("transport_qualified","national_collection_authorized","endpoint_purpose_verified",
                  "parameter_semantics_verified","response_schema_verified","request_values_retained"):
            self.assertIs(out[k],False)
        self.assertEqual(out["post_submissions_via_guard"],0)
        self.assertNotIn("SYNTHETIC_VALUE",json.dumps(out))
        self.assertNotIn("12345",json.dumps(out))
        self.assertEqual(out["request_shape_observations"],[])

    def test_static_required_and_exact_case(self):
        for static in (b"", STATIC.replace(b"BoundaryVariant",b"boundaryVariant"),
                       b"{AfoId:1,BoundaryVariant:2}", STATIC.replace(b"HuntingSeasonStart",b"Other")):
            b,o=ready(static=static)
            out=final(b,o)
            self.assertEqual(out["fourth_field_reason"],"NO_STATIC_CORROBORATION")
            self.assertNotIn(NAME,json.dumps(out))

    def test_sensitive_structured_invalid_and_changed_fields(self):
        for name,value,reason in (("AuthToken","SECRET","SENSITIVE_NAME_REDACTED"),
                                  ("Bad9","SECRET","NAME_GRAMMAR_REJECTED"),
                                  ("BoundaryVariant",{"secret":"SECRET"},"STRUCTURED_FIELD_REDACTED")):
            raw=json.loads(BODY)
            raw.pop(NAME)
            raw[name]=value
            b,o=ready(json.dumps(raw).encode(), STATIC.replace(NAME.encode(),name.encode()))
            out=final(b,o)
            self.assertEqual(out["fourth_field_reason"],reason)
            self.assertNotIn(name,json.dumps(out))
            self.assertNotIn("SECRET",json.dumps(out))
        for raw in (BODY.replace(b"12345",b'"12345"'), BODY.replace(b"BoundaryVariant",b"countyId"),
                    BODY[:-1]+b',"Other":1}',BODY[:-1]+b',"AfoId":7}'):
            b,o=ready(raw)
            self.assertEqual(final(b,o)["fourth_field_status"],"HOLD")

    def test_mismatch_or_missing_stage_and_transport_changes(self):
        b,o=ready()
        o.pending[1]=(q.d.STAGES[1],"CONVENTIONAL_FLAT_NAME","Different","OTHER_TEXT")
        self.assertEqual(final(b,o)["fourth_field_reason"],"INCONSISTENT_FOURTH_FIELD")
        b,o=ready()
        o.pending.pop()
        self.assertIsNone(final(b,o)["fourth_field_observation"])
        b,o=ready()
        b.route_failure_counts["MEDIA"]=1
        self.assertIsNone(final(b,o)["fourth_field_observation"])

    def test_limits_and_no_post(self):
        b,o=ready()
        b.remember_body(b" AfoId "*40,"script")
        self.assertTrue(b.static_overflow)
        self.assertEqual(final(b,o)["fourth_field_reason"],"STATIC_LIMIT")
        b,o=ready()
        with patch.object(s,"build_opener",side_effect=AssertionError("not allowed")) as opener:
            with self.assertRaises(s.ProbeHold):
                b.fetch("POST",q.EXACT_URL,"xhr")
            opener.assert_not_called()
        self.assertIsNone(final(b,o)["fourth_field_observation"])

    def test_quoted_properties_stylesheet_ignored(self):
        b=x.StaticBudget()
        raw=b'{"AfoId":a,"HuntingSeasonStart":b,"HuntingSeasonEnd":c,"BoundaryVariant":d}'
        b.remember_body(raw,"stylesheet")
        self.assertEqual(b.candidates,{})
        b.remember_body(raw,"document")
        self.assertIn(NAME,b.candidates)

    def test_wrong_route_does_not_read(self):
        class Wrong(Req):
            url=q.EXACT_URL+"?x=1"
            @property
            def post_data_buffer(self): raise AssertionError("must not inspect")
            def header_value(self,key): raise AssertionError("must not inspect")
        o=x.StaticObserver()
        o.capture(Wrong(),q.d.STAGES[0])
        self.assertEqual(o.pending,[])

    def test_owner_fresh_and_pinned(self):
        env=dict(GITHUB_REPOSITORY="dahlinrobert-lgtm/alg-grasmyr",GITHUB_REF="refs/heads/main",
                 GITHUB_EVENT_NAME="workflow_dispatch",GITHUB_ACTOR="dahlinrobert-lgtm",
                 GITHUB_TRIGGERING_ACTOR="dahlinrobert-lgtm",GITHUB_RUN_ATTEMPT="1",
                 N4C_SEASON_CONFIRMATION=x.CONFIRM,GITHUB_SHA="a"*40,N4C_SEASON_APPROVED_SHA="a"*40)
        x.precheck(env,AT)
        with self.assertRaises(ValueError):
            x.precheck(dict(env,N4C_SEASON_CONFIRMATION=q.CONFIRM),AT)
        from datetime import timedelta
        with self.assertRaises(ValueError):
            x.precheck(env,AT+timedelta(days=2))

@unittest.skipUnless(os.environ.get("N4C_BROWSER_FIXTURE")=="1","Dedicated Chromium fixture required")
class BrowserStatic(unittest.TestCase):
    def test_three_denied_json_static(self):
        b=x.StaticBudget()
        o=x.StaticObserver()
        value=html.escape(json.dumps({"Id":3,"Name":"ÄFO","HuntingArea":"0"}),quote=True)
        season='<select><option value="2025/2026">2025/2026</option><option value="2026/2027">2026/2027</option></select>'
        doc=(f'<html><select><option value="{value}">ÄFO</option></select><select></select><select></select>{season}{season}'
             '''<script>
function post(){let x=new XMLHttpRequest();x.open("POST","Home/GetAjoInCountyAfo");x.setRequestHeader("Content-Type","application/json");x.send(JSON.stringify({AfoId:12345,HuntingSeasonStart:"2026/2027",HuntingSeasonEnd:"2026/2027",BoundaryVariant:"SYNTHETIC_VALUE"}));}
setTimeout(()=>{post();setTimeout(()=>document.body.appendChild(document.createElement("select")),150);},350);
document.querySelectorAll("select")[3].addEventListener("change",post);
document.querySelectorAll("select")[4].addEventListener("change",post);
</script></html>''').encode()
        with patch.object(s,"build_opener") as opener:
            opener.return_value.open.return_value=FakeResponse(s.ROOT,doc,"text/html",[str(len(doc))])
            with self.assertRaises(s.ProbeHold) as cm:
                s.observe(b,executable_path=os.environ.get("TEST_CHROMIUM_EXECUTABLE") or None,on_denied_request=o.capture)
            self.assertEqual(cm.exception.reason,s.Reason.TRANSPORT_HOLD)
            self.assertEqual(opener.return_value.open.call_count,1)
        out=final(b,o)
        self.assertEqual(out["fourth_field_status"],"FOURTH_FIELD_STATIC_CORROBORATED_ONLY")
        self.assertNotIn("SYNTHETIC_VALUE",json.dumps(out))

import copy
import html
import json
import os
import unittest
from unittest.mock import patch

from scripts import afo_home_request_shape as q
from scripts import afo_home_action_metadata as m
from scripts import afo_home_endpoint_diagnostic as d
from scripts import afo_season_metadata as s
from test_afo_season_metadata import FakeResponse

CHOICES={k:{"label":s.SEASON,"value":s.SEASON} for k in ("from","to")}
PREVIOUS={"season_choices":CHOICES,"blocked_request_classes":d.EXPECTED_CLASSES}
ENV={"GITHUB_SHA":"a"*40,"GITHUB_RUN_ID":"123"}
AT=s.utc(s.WITNESS_OBSERVED_UTC)
BODY=b"countyId=987654&afoId=765432&fromYear=2026%2F2027&toYear=2026%2F2027"


class FakeReq:
    method="POST"
    resource_type="xhr"
    url=q.EXACT_URL
    post_data_buffer=BODY

    def header_value(self,key):
        if key!="content-type":
            raise AssertionError("Only content type may be inspected")
        return q.FORM


def ready():
    b=m.ActionBudget()
    observer=q.ShapeObserver()
    b.reserve("GET",s.ROOT,"document")
    for stage in d.STAGES:
        b.stage=stage
        try:
            b.reserve("POST",q.EXACT_URL,"xhr")
        except s.ProbeHold as exc:
            b.record_route_failure(exc.reason,"xhr")
            observer.capture(FakeReq(),stage)
    b.selector_readback_complete=True
    b.selector_choices=copy.deepcopy(CHOICES)
    b.stage="TRANSPORT_CHECK"
    return b,observer


def result(b,o):
    return q.result(b,o,s.ProbeHold(s.Reason.TRANSPORT_HOLD),"b"*64,"c"*64,AT,ENV,PREVIOUS)


class TestShape(unittest.TestCase):
    def test_exact_form_names_no_values(self):
        out=q.shape(q.FORM+"; charset=UTF-8",BODY)
        self.assertEqual(out["shape_status"],"FLAT_FIELD_SHAPE_OBSERVED")
        self.assertEqual(out["fields"],[
            {"name":"afoId","value_kind":"INTEGER_STRING"},
            {"name":"countyId","value_kind":"INTEGER_STRING"},
            {"name":"fromYear","value_kind":"EXACT_OBSERVED_SEASON"},
            {"name":"toYear","value_kind":"EXACT_OBSERVED_SEASON"}])
        for val in ("987654","765432","2026/2027","2026%2F2027"):
            self.assertNotIn(val,json.dumps(out))

    def test_flat_json_types(self):
        out=q.shape(q.JSON,b'{"countyId":12345,"afoId":null,"fromYear":"2025/2026","typeAFO":true,"reportId":3.2}')
        self.assertEqual(out["shape_status"],"FLAT_FIELD_SHAPE_OBSERVED")
        self.assertEqual({x["name"]:x["value_kind"] for x in out["fields"]},
                         {"countyId":"INTEGER","afoId":"NULL","fromYear":"OTHER_SEASON_SHAPE",
                          "typeAFO":"BOOLEAN","reportId":"NUMBER"})
        self.assertNotIn("12345",json.dumps(out))

    def test_redact_unknown_and_sensitive_names(self):
        out=q.shape(q.FORM,b"countyId=3&token=VERYSECRET&sessionId=PRIVATE&opaqueName=xyz")
        self.assertEqual(out["shape_status"],"HOLD")
        self.assertEqual(out["unknown_field_count"],3)
        self.assertEqual(len(out["fields"]),1)
        for val in ("token","VERYSECRET","sessionId","PRIVATE","opaqueName","xyz"):
            self.assertNotIn(val,json.dumps(out))

    def test_structured_not_traversed(self):
        out=q.shape(q.JSON,b'{"county":{"private":"HIDDEN"},"yearFrom":"2026/2027"}')
        self.assertEqual(out["shape_status"],"HOLD")
        self.assertEqual(out["structured_field_count"],1)
        self.assertNotIn("private",json.dumps(out))
        self.assertNotIn("HIDDEN",json.dumps(out))

    def test_invalid_duplicate_limits(self):
        for media,body in ((q.FORM,b"countyId=1&CountyId=2"),(q.FORM,b"year=%xx"),
                           (q.FORM,b"countyId"),(q.FORM,b"year=%FF"),(q.JSON,b'{"id":1,"id":2}'),
                           (q.JSON,b'{"id":1e309}'),(q.JSON,b'{"id":NaN}'),(q.JSON,b'[1]'),
                           (q.FORM,b"a=" + b"x"*q.MAX_BODY),(q.FORM,b""),
                           (q.FORM,b"&".join(b"id=x" for _ in range(17))),
                           ("text/plain",BODY),(q.FORM+"; charset=latin-1",BODY)):
            with self.subTest(media=media,body=body[:20]):
                out=q.shape(media,body)
                self.assertEqual(out["shape_status"],"HOLD")
                self.assertEqual(out["fields"],[])

    def test_exact_route_only(self):
        o=q.ShapeObserver()
        class BadReq(FakeReq):
            url=q.EXACT_URL+"?foo=bar"
            @property
            def post_data_buffer(self): raise AssertionError("must not access wrong route")
            def header_value(self,key): raise AssertionError("must not access wrong route")
        o.capture(BadReq(),d.STAGES[0])
        self.assertEqual(o.rows[0]["reason"],"UNEXPECTED_ROUTE")
        self.assertNotIn("foo",json.dumps(o.rows))

    def test_three_shapes_only(self):
        b,o=ready()
        out=result(b,o)
        self.assertEqual(out["status"],"HOLD")
        self.assertEqual(out["request_shape_status"],"LOOKUP_REQUEST_SHAPE_OBSERVED_ONLY")
        self.assertFalse(out["transport_qualified"])
        self.assertFalse(out["national_collection_authorized"])
        self.assertFalse(out["endpoint_purpose_verified"])
        self.assertFalse(out["request_values_retained"])
        self.assertEqual(out["post_submissions_via_guard"],0)
        self.assertEqual(len(out["request_shape_observations"]),3)

    def test_changed_route_or_pattern_rejects(self):
        b,o=ready()
        b.action_rows[0]=(d.STAGES[0],"DENIED_ACTION_OBSERVED","GetOtherAction")
        changed=result(b,o)
        self.assertEqual(changed["request_shape_observations"],[])
        self.assertNotIn("GetOtherAction",json.dumps(changed))
        b,o=ready()
        o.overflow=True
        self.assertEqual(result(b,o)["request_shape_observations"],[])
        b,o=ready()
        b.route_failure_counts["MEDIA"]=1
        self.assertEqual(result(b,o)["request_shape_observations"],[])

    def test_partial_shape_preserved(self):
        b,o=ready()
        o.rows[1]=dict(q.shape(q.FORM,b"countyId=3&secret=neverprint"),stage=d.STAGES[1],transmitted=False)
        out=result(b,o)
        self.assertEqual(out["request_shape_status"],"HOLD")
        self.assertEqual(len(out["request_shape_observations"]),3)
        self.assertNotIn("neverprint",json.dumps(out))

    def test_no_post_to_opener(self):
        b,o=ready()
        with patch.object(s,"build_opener",side_effect=AssertionError("POST cannot reach opener")) as opener:
            with self.assertRaises(s.ProbeHold):
                b.fetch("POST",q.EXACT_URL,"xhr")
            opener.assert_not_called()
        self.assertEqual(result(b,o)["request_shape_observations"],[])

    def test_owner_and_pinned_prior(self):
        env=dict(GITHUB_REPOSITORY="dahlinrobert-lgtm/alg-grasmyr",GITHUB_REF="refs/heads/main",
                 GITHUB_EVENT_NAME="workflow_dispatch",GITHUB_ACTOR="dahlinrobert-lgtm",
                 GITHUB_TRIGGERING_ACTOR="dahlinrobert-lgtm",GITHUB_RUN_ATTEMPT="1",
                 N4C_SEASON_CONFIRMATION=q.CONFIRM,GITHUB_SHA="a"*40,N4C_SEASON_APPROVED_SHA="a"*40)
        prev,_,_=q.precheck(env,AT)
        self.assertEqual(q.validate_prior(q.EVIDENCE.read_bytes(),prev)["action_diagnostic_status"],
                         "ENDPOINT_ACTIONS_OBSERVED_ONLY")
        for key,value in (("N4C_SEASON_CONFIRMATION",m.CONFIRM),("GITHUB_RUN_ATTEMPT","2"),
                          ("N4C_SEASON_APPROVED_SHA","b"*40),("GITHUB_ACTOR","other")):
            with self.assertRaises(ValueError):
                q.precheck(dict(env,**{key:value}),AT)
        with self.assertRaises(ValueError):
            q.validate_prior(q.EVIDENCE.read_bytes()+b" ",prev)
        from datetime import timedelta
        with self.assertRaises(ValueError):
            q.precheck(env,AT+timedelta(days=2))


@unittest.skipUnless(os.environ.get("N4C_BROWSER_FIXTURE")=="1","Dedicated Chromium fixture required")
class BrowserShape(unittest.TestCase):
    def test_three_shapes_after_abort(self):
        b=m.ActionBudget()
        o=q.ShapeObserver()
        value=html.escape(json.dumps({"Id":3,"Name":"ÄFO","HuntingArea":"0"}),quote=True)
        season='<select><option value="2025/2026">2025/2026</option><option value="2026/2027">2026/2027</option></select>'
        doc=(f'<html><select><option value="{value}">ÄFO</option></select><select></select><select></select>{season}{season}'
             '''<script>
function post(){let x=new XMLHttpRequest();x.open("POST","Home/GetAjoInCountyAfo");x.setRequestHeader("Content-Type","application/x-www-form-urlencoded");x.send("countyId=987654&afoId=765432&fromYear=2026%2F2027&toYear=2026%2F2027");}
setTimeout(()=>{post();setTimeout(()=>document.body.appendChild(document.createElement("select")),150);},350);
document.querySelectorAll("select")[3].addEventListener("change",post);
document.querySelectorAll("select")[4].addEventListener("change",post);
</script></html>''').encode()
        with patch.object(s,"build_opener") as opener:
            opener.return_value.open.return_value=FakeResponse(s.ROOT,doc,"text/html",[str(len(doc))])
            with self.assertRaises(s.ProbeHold) as cm:
                s.observe(b,executable_path=os.environ.get("TEST_CHROMIUM_EXECUTABLE") or None,
                          on_denied_request=o.capture)
            self.assertEqual(cm.exception.reason,s.Reason.TRANSPORT_HOLD)
            self.assertEqual(opener.return_value.open.call_count,1)
        out=result(b,o)
        self.assertEqual(out["request_shape_status"],"LOOKUP_REQUEST_SHAPE_OBSERVED_ONLY")
        self.assertEqual(len(out["request_shape_observations"]),3)
        self.assertNotIn("987654",json.dumps(out))
        self.assertNotIn("765432",json.dumps(out))

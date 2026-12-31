import copy
import html
import json
import os
import unittest
from unittest.mock import patch

from scripts import afo_home_action_metadata as m
from scripts import afo_home_endpoint_diagnostic as d
from scripts import afo_season_metadata as s
from test_afo_season_metadata import FakeResponse

ACTIONS = ("LoadForm", "SetSession", "get_years")
CHOICES = {k: {"label": s.SEASON, "value": s.SEASON} for k in ("from", "to")}
PREVIOUS = {"season_choices": CHOICES, "blocked_request_classes": d.EXPECTED_CLASSES}
ENV = {"GITHUB_SHA":"a"*40, "GITHUB_RUN_ID":"123"}
AT = s.utc(s.WITNESS_OBSERVED_UTC)


def ready(actions=ACTIONS, literals=()):
    b=m.ActionBudget()
    b.reserve("GET",s.ROOT,"document")
    b.remember_body(" ".join(json.dumps("Home/"+x) for x in literals).encode(),"document")
    for stage, action in zip(d.STAGES,actions):
        b.stage=stage
        try:
            b.reserve("POST",s.ROOT+"Home/"+action,"xhr")
        except s.ProbeHold as exc:
            b.record_route_failure(exc.reason,"xhr")
    b.selector_readback_complete=True
    b.selector_choices=copy.deepcopy(CHOICES)
    b.stage="TRANSPORT_CHECK"
    return b


def result(b, previous=PREVIOUS):
    return m.result(b,s.ProbeHold(s.Reason.TRANSPORT_HOLD),"b"*64,"c"*64,AT,ENV,previous)


class TestActionMetadata(unittest.TestCase):
    def test_direct_names_without_static_literals(self):
        out=result(ready())
        self.assertEqual(out["status"],"HOLD")
        self.assertEqual(out["action_diagnostic_status"],"ENDPOINT_ACTIONS_OBSERVED_ONLY")
        self.assertEqual([x["action"] for x in out["action_observations"]],list(ACTIONS))
        self.assertTrue(all(x["evidence"]=="DENIED_ROUTE_METADATA_ONLY" for x in out["action_observations"]))
        self.assertEqual([x["prior_static_status"] for x in out["action_observations"]],
                         ["NO_EXACT_LITERAL","PRIOR_NAME_REJECTED","PRIOR_NAME_REJECTED"])
        self.assertFalse(out["transport_qualified"])
        self.assertFalse(out["national_collection_authorized"])
        self.assertFalse(out["endpoint_purpose_verified"])
        self.assertEqual(out["post_submissions_via_guard"],0)

    def test_exact_scope(self):
        for action in ACTIONS:
            self.assertEqual(m.classify("POST",s.ROOT+"Home/"+action,"xhr",d.STAGES[0]),
                             ("DENIED_ACTION_OBSERVED",action))
        for suffix in ("Home/GetData?x=1","Home/GetData#fragment","Home/GetData/other",
                       "Home/%47etData","Home/Get123","Home/GetToken","Home/GetPrivateKey",
                       "Home/LoadFormBearer","Home/SomeOpaqueName","Home/../GetData",
                       "home/GetData","LoadData/GetData"):
            with self.subTest(suffix=suffix):
                self.assertIsNone(m.classify("POST",s.ROOT+suffix,"xhr",d.STAGES[0])[1])
        self.assertIsNone(m.classify("POST","https://other.invalid/Home/GetData","xhr",d.STAGES[0])[1])
        for method,kind,stage in (("GET","xhr",d.STAGES[0]),("POST","fetch",d.STAGES[0]),("POST","xhr","NAVIGATION")):
            self.assertIsNone(m.classify(method,s.ROOT+"Home/GetData",kind,stage)[1])

    def test_partial_and_reason_not_raw_path(self):
        out=result(ready(("LoadForm","GetToken","QzOpaqueName")))
        self.assertEqual(out["action_diagnostic_status"],"HOLD")
        self.assertEqual([x["action_status"] for x in out["action_observations"]],
                         ["DENIED_ACTION_OBSERVED","SENSITIVE_NAME_REDACTED","ACTION_SHAPE_REJECTED"])
        self.assertNotIn("GetToken",json.dumps(out))
        self.assertNotIn("QzOpaqueName",json.dumps(out))

    def test_optional_static_evidence(self):
        out=result(ready(("LoadForm","CustomAction","GetYears"),("LoadForm","CustomAction")))
        self.assertEqual(out["action_diagnostic_status"],"ENDPOINT_ACTIONS_OBSERVED_ONLY")
        self.assertEqual(out["action_observations"][0]["prior_static_status"],"CORROBORATED")
        self.assertEqual(out["action_observations"][1]["evidence"],"STATIC_LITERAL_CORROBORATED")
        self.assertEqual(out["action_observations"][2]["prior_static_status"],"NO_EXACT_LITERAL")

    def test_sensitive_fallback_suppressed(self):
        out=result(ready(("LoadForm","GetPrivateKey","GetBearer"),("GetPrivateKey","GetBearer")))
        self.assertNotIn("GetPrivateKey",json.dumps(out))
        self.assertNotIn("GetBearer",json.dumps(out))
        self.assertEqual(out["action_diagnostic_status"],"HOLD")

    def test_no_post_to_opener(self):
        b=ready()
        with patch.object(s,"build_opener",side_effect=AssertionError("network not allowed")) as opener:
            for a in ACTIONS:
                with self.assertRaises(s.ProbeHold):
                    b.fetch("POST",s.ROOT+"Home/"+a,"xhr")
            opener.assert_not_called()
        self.assertEqual(b.gets,1)
        self.assertEqual(b.denied,6)
        self.assertEqual(result(b)["action_observations"],[])

    def test_unexpected_and_changed_evidence(self):
        for mutate in (lambda b:b.route_failure_counts.update(MEDIA=1),
                       lambda b:setattr(b,"selector_readback_complete",False),
                       lambda b:b.selector_choices["from"].update(value="2026"),
                       lambda b:b.blocked_request_classes.update({"OTHER":1}),
                       lambda b:setattr(b,"name_overflow",True)):
            b=ready()
            mutate(b)
            self.assertEqual(result(b)["action_observations"],[])
        self.assertEqual(result(ready(),dict(PREVIOUS,blocked_request_classes={}))["action_observations"],[])

    def test_static_overflow_is_not_direct_name_failure(self):
        b=ready()
        b.literal_overflow=True
        b.literals.clear()
        out=result(b)
        self.assertEqual(out["action_diagnostic_status"],"ENDPOINT_ACTIONS_OBSERVED_ONLY")
        self.assertTrue(all(x["prior_static_status"]=="STATIC_LITERAL_LIMIT" for x in out["action_observations"]))

    def test_evidence_and_new_owner_gate(self):
        env=dict(GITHUB_REPOSITORY="dahlinrobert-lgtm/alg-grasmyr",GITHUB_REF="refs/heads/main",
                 GITHUB_EVENT_NAME="workflow_dispatch",GITHUB_ACTOR="dahlinrobert-lgtm",
                 GITHUB_TRIGGERING_ACTOR="dahlinrobert-lgtm",GITHUB_RUN_ATTEMPT="1",
                 N4C_SEASON_CONFIRMATION=m.CONFIRM,GITHUB_SHA="a"*40,N4C_SEASON_APPROVED_SHA="a"*40)
        prev,_,_=m.precheck(env,AT)
        self.assertEqual(prev["season_choices"],CHOICES)
        for key,val in (("N4C_SEASON_CONFIRMATION",d.CONFIRM),("GITHUB_RUN_ATTEMPT","2"),
                        ("N4C_SEASON_APPROVED_SHA","b"*40),("GITHUB_ACTOR","other")):
            with self.assertRaises(ValueError):
                m.precheck(dict(env,**{key:val}),AT)
        with self.assertRaises(ValueError):
            m.validate_prior(m.EVIDENCE.read_bytes()+b" ",prev)
        from datetime import timedelta
        with self.assertRaises(ValueError):
            m.precheck(env,AT+timedelta(days=2))

    def test_synthetic_body_no_raw_url_or_content(self):
        b=m.ActionBudget()
        body=b'"Home/LoadForm"'
        with patch.object(s,"build_opener") as opener:
            opener.return_value.open.return_value=FakeResponse(s.ROOT,body,"text/html",[str(len(body))])
            b.fetch("GET",s.ROOT,"document")
            b.stage=d.STAGES[0]
            with self.assertRaises(s.ProbeHold):
                b.fetch("POST",s.ROOT+"Home/LoadForm","xhr")
            self.assertEqual(opener.return_value.open.call_count,1)
            self.assertEqual(b.bytes,len(body))


@unittest.skipUnless(os.environ.get("N4C_BROWSER_FIXTURE")=="1","Dedicated Chromium fixture required")
class BrowserActionMetadata(unittest.TestCase):
    def test_computed_three_actions_without_static_literals(self):
        b=m.ActionBudget()
        value=html.escape(json.dumps({"Id":3,"Name":"ÄFO","HuntingArea":"0"}),quote=True)
        season='<select><option value="2025/2026">2025/2026</option><option value="2026/2027">2026/2027</option></select>'
        doc=(f'<html><select><option value="{value}">ÄFO</option></select><select></select><select></select>{season}{season}'
             '''<script>
function post(a){let x=new XMLHttpRequest();x.open("POST","Home/"+a);x.send("synthetic-body-not-logged");}
setTimeout(()=>{post("Load"+"Form");setTimeout(()=>document.body.appendChild(document.createElement("select")),150);},350);
document.querySelectorAll("select")[3].addEventListener("change",()=>post("Set"+"Session"));
document.querySelectorAll("select")[4].addEventListener("change",()=>post("get_"+"years"));
</script></html>''').encode()
        with patch.object(s,"build_opener") as opener:
            opener.return_value.open.return_value=FakeResponse(s.ROOT,doc,"text/html",[str(len(doc))])
            with self.assertRaises(s.ProbeHold) as cm:
                s.observe(b,executable_path=os.environ.get("TEST_CHROMIUM_EXECUTABLE") or None)
            self.assertEqual(cm.exception.reason,s.Reason.TRANSPORT_HOLD)
            self.assertEqual(opener.return_value.open.call_count,1)
        self.assertEqual(b.literals,{})
        out=result(b)
        self.assertEqual(out["action_diagnostic_status"],"ENDPOINT_ACTIONS_OBSERVED_ONLY")
        self.assertEqual([x["action"] for x in out["action_observations"]],list(ACTIONS))
        self.assertNotIn("synthetic-body-not-logged",json.dumps(out))

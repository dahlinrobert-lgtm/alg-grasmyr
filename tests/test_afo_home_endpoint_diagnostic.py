import copy
import html
import json
import os
import unittest
from unittest.mock import patch

from scripts import afo_home_endpoint_diagnostic as d
from scripts import afo_season_metadata as s
from scripts import afo_real_report3_review as r
from test_afo_season_metadata import FakeResponse

NAMES = ("Home/LoadForm", "Home/SelectFrom", "Home/SelectTo")
ENV = {"GITHUB_SHA": "a"*40, "GITHUB_RUN_ID": "123"}
AT = s.utc(s.WITNESS_OBSERVED_UTC)
CHOICES = {k: {"label": s.SEASON, "value": s.SEASON} for k in ("from", "to")}
PREVIOUS = {"season_choices": CHOICES, "blocked_request_classes": d.EXPECTED_CLASSES}


def ready(names=NAMES, literals=NAMES):
    b = d.NamesBudget()
    b.reserve("GET", s.ROOT, "document")
    b.remember_body((" ".join(json.dumps(x) for x in literals)).encode(), "document")
    for stage, name in zip(d.STAGES, names):
        b.stage = stage
        try:
            b.reserve("POST", s.ROOT+name, "xhr")
        except s.ProbeHold as exc:
            b.record_route_failure(exc.reason, "xhr")
    b.selector_readback_complete = True
    b.selector_choices = copy.deepcopy(CHOICES)
    b.stage = "TRANSPORT_CHECK"
    return b


def result(b, previous=PREVIOUS):
    return d.diagnostic_result(b, s.ProbeHold(s.Reason.TRANSPORT_HOLD), "b"*64, "c"*64, AT, ENV, previous)


class TestNames(unittest.TestCase):
    def test_exact_public_path(self):
        for name in NAMES:
            for stage in d.STAGES:
                self.assertEqual(d.exact_denied_path("POST", s.ROOT+name, "xhr", stage), name)
        for suffix in ("Home/GetData?x=1", "Home/GetData#fragment", "Home/GetData/other",
                       "Home/%47etData", "Home/Get123", "Home/GetToken", "Home/GetSession",
                       "home/GetData", "Home/"+"A"*41, "Home/../GetData", "LoadData/GetData"):
            with self.subTest(suffix=suffix):
                self.assertIsNone(d.exact_denied_path("POST", s.ROOT+suffix, "xhr", d.STAGES[0]))
        for method, kind, stage in (("GET", "xhr", d.STAGES[0]), ("POST", "fetch", d.STAGES[0]),
                                    ("POST", "xhr", "NAVIGATION")):
            self.assertIsNone(d.exact_denied_path(method, s.ROOT+NAMES[0], kind, stage))
        self.assertIsNone(d.exact_denied_path("POST", "https://other.invalid/"+NAMES[0], "xhr", d.STAGES[0]))

    def test_literal_forms(self):
        body = " ".join(json.dumps(p+NAMES[0]) for p in d.PREFIXES)
        self.assertEqual(list(d.static_literals(body.encode())), [NAMES[0]]*4)
        for value in ("xHome/LoadForm", "Home/LoadForm?x=1", "Home/LoadForm#x",
                      "Home/GetSecret", "https://other.invalid/Home/LoadForm"):
            self.assertEqual(list(d.static_literals(json.dumps(value).encode())), [])
        self.assertEqual(list(d.static_literals(b"Home/LoadForm")), [])

    def test_complete_names_not_transport_pass(self):
        b = ready()
        out = result(b)
        self.assertEqual(out["status"], "HOLD")
        self.assertEqual(out["endpoint_diagnostic_status"], "ENDPOINT_NAMES_OBSERVED_ONLY")
        self.assertEqual([x["relative_path"] for x in out["endpoint_observations"]], list(NAMES))
        self.assertTrue(all(x["transmitted"] is False for x in out["endpoint_observations"]))
        self.assertEqual(out["post_submissions_via_guard"], 0)
        self.assertFalse(out["transport_qualified"])
        self.assertFalse(out["national_collection_authorized"])
        self.assertFalse(out["endpoint_purpose_verified"])

    def test_partial_and_unknown_suppressed(self):
        out = result(ready(literals=NAMES[:1]))
        self.assertEqual(out["endpoint_diagnostic_status"], "HOLD")
        self.assertEqual(len(out["endpoint_observations"]), 1)
        self.assertNotIn(NAMES[1], json.dumps(out))
        out = result(ready(names=(NAMES[0], NAMES[1], "Home/SecretToken")))
        self.assertNotIn("SecretToken", json.dumps(out))
        self.assertEqual(len(out["endpoint_observations"]), 2)

    def test_no_scope_admission(self):
        b = ready()
        with patch.object(s, "build_opener", side_effect=AssertionError("POST cannot reach opener")) as opener:
            for name in NAMES:
                with self.assertRaises(s.ProbeHold):
                    b.fetch("POST", s.ROOT+name, "xhr")
            opener.assert_not_called()
        self.assertEqual(b.gets, 1)
        self.assertEqual(b.denied, 6)
        self.assertEqual(result(b)["endpoint_observations"], [])

    def test_other_failures_and_changed_choices(self):
        for mutate in (lambda b: b.route_failure_counts.update(MEDIA=1),
                       lambda b: setattr(b, "selector_readback_complete", False),
                       lambda b: b.selector_choices["from"].update(value="2026"),
                       lambda b: b.blocked_request_classes.update({"OTHER":1}),
                       lambda b: setattr(b, "literal_overflow", True)):
            b = ready()
            mutate(b)
            self.assertEqual(result(b)["endpoint_observations"], [])
        self.assertEqual(result(ready(), dict(PREVIOUS, blocked_request_classes={}))["endpoint_observations"], [])

    def test_literal_bound(self):
        b = d.NamesBudget()
        # 65 distinct alphabetic names.
        raw = " ".join(json.dumps("Home/Get"+chr(65+i//26)+chr(65+i%26)) for i in range(65))
        b.remember_body(raw.encode(), "script")
        self.assertTrue(b.literal_overflow)
        self.assertEqual(b.literals, {})
        b.remember_body(b'"Home/LoadForm"', "document")
        self.assertEqual(b.literals, {})

    def test_owner_and_retained_precheck(self):
        env = dict(GITHUB_REPOSITORY="dahlinrobert-lgtm/alg-grasmyr", GITHUB_REF="refs/heads/main",
                   GITHUB_EVENT_NAME="workflow_dispatch", GITHUB_ACTOR="dahlinrobert-lgtm",
                   GITHUB_TRIGGERING_ACTOR="dahlinrobert-lgtm", GITHUB_RUN_ATTEMPT="1",
                   N4C_SEASON_CONFIRMATION=d.CONFIRM, GITHUB_SHA="a"*40, N4C_SEASON_APPROVED_SHA="a"*40)
        prev, roster, receipt = d.precheck(env, AT)
        self.assertEqual(prev["blocked_request_classes"], d.EXPECTED_CLASSES)
        self.assertEqual(prev["season_choices"], CHOICES)
        for key, value in (("N4C_SEASON_CONFIRMATION", s.CONFIRM), ("GITHUB_RUN_ATTEMPT", "2"),
                           ("N4C_SEASON_APPROVED_SHA", "b"*40), ("GITHUB_ACTOR", "other")):
            with self.assertRaises(ValueError):
                d.precheck(dict(env, **{key:value}), AT)
        from datetime import timedelta
        with self.assertRaises(ValueError):
            d.precheck(env, AT+timedelta(days=2))

    def test_passive_body_not_examined(self):
        b=d.NamesBudget()
        b.remember_body(b'"Home/LoadForm"', "stylesheet")
        self.assertEqual(b.literals, {})

    def test_real_bounded_get_scans_only_admitted_response(self):
        b=d.NamesBudget()
        body=b'"Home/LoadForm"'
        with patch.object(s,"build_opener") as opener:
            opener.return_value.open.return_value=FakeResponse(s.ROOT, body, "text/html", [str(len(body))])
            b.fetch("GET",s.ROOT,"document")
            self.assertEqual(b.literals[NAMES[0]]["body_sha256"],s.digest(body))
            self.assertEqual(b.bytes,len(body))
            with self.assertRaises(s.ProbeHold):
                b.fetch("POST",s.ROOT+NAMES[0],"xhr")
            self.assertEqual(opener.return_value.open.call_count,1)

@unittest.skipUnless(os.environ.get("N4C_BROWSER_FIXTURE")=="1", "Dedicated Chromium fixture required")
class BrowserNames(unittest.TestCase):
    def test_three_denied_xhr_names(self):
        b=d.NamesBudget()
        value=html.escape(json.dumps({"Id":3,"Name":"ÄFO","HuntingArea":"0"}),quote=True)
        season='<select><option value="2025/2026">2025/2026</option><option value="2026/2027">2026/2027</option></select>'
        doc=(f'<html><select><option value="{value}">ÄFO</option></select><select></select><select></select>{season}{season}'
             '''<script>
function post(path){let x=new XMLHttpRequest();x.open("POST",path);x.send("synthetic-body-not-logged");}
setTimeout(()=>{post("Home/LoadForm");setTimeout(()=>document.body.appendChild(document.createElement("select")),150);},350);
document.querySelectorAll("select")[3].addEventListener("change",()=>post("Home/SelectFrom"));
document.querySelectorAll("select")[4].addEventListener("change",()=>post("Home/SelectTo"));
</script></html>''').encode()
        with patch.object(s,"build_opener") as opener:
            opener.return_value.open.return_value=FakeResponse(s.ROOT,doc,"text/html",[str(len(doc))])
            with self.assertRaises(s.ProbeHold) as cm:
                s.observe(b,executable_path=os.environ.get("TEST_CHROMIUM_EXECUTABLE") or None)
            self.assertEqual(cm.exception.reason,s.Reason.TRANSPORT_HOLD)
            self.assertEqual(opener.return_value.open.call_count,1)
        out=result(b)
        self.assertEqual(out["endpoint_diagnostic_status"],"ENDPOINT_NAMES_OBSERVED_ONLY")
        self.assertEqual([x["relative_path"] for x in out["endpoint_observations"]],list(NAMES))
        self.assertNotIn("synthetic-body-not-logged",json.dumps(out))

import io
from email.message import Message
import json
import unittest
from datetime import timedelta
from unittest.mock import patch
from scripts import afo_season_metadata as s

class FakeResponse:
    status=200

    def __init__(self,url,body,media,lengths=()):
        self.url=url
        self.stream=io.BytesIO(body)
        self.headers=Message()
        self.headers["Content-Type"]=media
        for length in lengths:
            self.headers["Content-Length"]=length
        self.read_calls=0

    def geturl(self): return self.url
    def read(self,n):
        self.read_calls+=1
        return self.stream.read(n)
    def __enter__(self): return self
    def __exit__(self,*args): return False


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
    def test_failure_codes(self):
        good={"label":s.SEASON,"value":"2026","disabled":False}
        cases=[([],s.Reason.SEASON_MISSING),([good,good],s.Reason.SEASON_DUPLICATE),
               ([{**good,"disabled":True}],s.Reason.SEASON_DISABLED),
               ([{**good,"value":"bad value"}],s.Reason.SEASON_VALUE_FORMAT),
               ([good,{**good,"label":"other"}],s.Reason.SEASON_VALUE_DUPLICATE)]
        for opts,reason in cases:
            with self.subTest(reason=reason), self.assertRaises(s.ProbeHold) as cm:
                s.exact_season(opts)
            self.assertEqual(cm.exception.reason,reason)

    def test_report_failure_codes(self):
        config={"Id":3,"Name":"ÄFO","HuntingArea":"0"}
        make=lambda c,d=False: {"value":json.dumps(c),"disabled":d}
        good=make(config)
        cases=[([],s.Reason.REPORT_MISSING),([good,good],s.Reason.REPORT_DUPLICATE),
               ([make(config,True)],s.Reason.REPORT_DISABLED),
               ([make({**config,"Name":"wrong"})],s.Reason.REPORT_NAME),
               ([make({**config,"HuntingArea":0})],s.Reason.REPORT_HUNTING_AREA)]
        for opts,reason in cases:
            with self.subTest(reason=reason), self.assertRaises(s.ProbeHold) as cm:
                s.report_option(opts)
            self.assertEqual(cm.exception.reason,reason)

    def test_hold_redaction_and_transport_distinction(self):
        b=s.Budget()
        b.stage="FROM_OPTIONS"
        b.option_counts["FROM_OPTIONS"]=0
        b.gets=11
        b.bytes=386102
        b.record_route_failure(s.Reason.MEDIA)
        raw=json.dumps(s.hold_receipt(b,ValueError("private URL / raw DOM / token")))
        for value in ("private URL","raw DOM","token"):
            self.assertNotIn(value,raw)
        receipt=json.loads(raw)
        self.assertEqual(receipt["reason"],"UNEXPECTED_ERROR")
        self.assertEqual(receipt["route_failure_counts"],{"MEDIA":1})
        self.assertEqual(receipt["blocked_requests"],0)
        self.assertEqual(receipt["option_counts"],{"FROM_OPTIONS":0})
        self.assertFalse(receipt["national_collection_authorized"])
        self.assertEqual(s.hold_receipt(b,s.ProbeHold(s.Reason.SEASON_MISSING))["reason"],"SEASON_MISSING")

    def test_route_error_codes(self):
        from urllib.error import HTTPError, URLError
        for error,reason in [(HTTPError("private",403,"private",None,None),s.Reason.HTTP_ERROR),
                             (URLError("private"),s.Reason.NETWORK_ERROR),
                             (TimeoutError("private"),s.Reason.TIMEOUT),
                             (ValueError("private"),s.Reason.ROUTE_OTHER),
                             (s.ProbeHold(s.Reason.REQUEST_SCOPE),s.Reason.REQUEST_SCOPE)]:
            self.assertEqual(s.route_reason(error),reason)

    def fetch_fixture(self,b,url,resource,response):
        with patch.object(s,"build_opener") as opener:
            opener.return_value.open.return_value=response
            return b.fetch("GET",url,resource)

    def test_static_uses_only_remaining_total(self):
        b=s.Budget()
        self.assertEqual(b.reserve("GET",s.ROOT,"document"),s.MAX_DOCUMENT)
        b.bytes=386102
        self.assertEqual(b.reserve("GET",s.ROOT+"asset.js","script"),s.MAX_BYTES-386102)
        self.assertEqual(b.reserve("GET",s.ROOT+"asset.css","stylesheet"),s.MAX_BYTES-386102)
        self.assertEqual(s.MAX_GETS,24)
        self.assertEqual(s.MAX_BYTES,4*1024*1024)
        self.assertEqual(s.MAX_SECONDS,60)

    def test_large_static_body_accepted_without_more_total(self):
        url=s.ROOT+"asset.js"
        data=b"x"*(2*1024*1024)
        b=s.Budget()
        b.bytes=386102
        response=FakeResponse(url,data,"application/javascript",[str(len(data))])
        got,_=self.fetch_fixture(b,url,"script",response)
        self.assertEqual(got,data)
        self.assertEqual(b.bytes,386102+len(data))
        self.assertEqual(b.gets,1)

    def test_document_unchanged_cap_and_static_remaining_cap(self):
        for url,kind,media,already,limit in [
            (s.ROOT,"document","text/html",0,s.MAX_DOCUMENT),
            (s.ROOT+"asset.js","script","text/javascript",386102,s.MAX_BYTES-386102),
            (s.ROOT+"asset.css","stylesheet","text/css",386102,s.MAX_BYTES-386102)]:
            b=s.Budget()
            b.bytes=already
            response=FakeResponse(url,b"",media,[str(limit+1)])
            with self.assertRaises(s.ProbeHold) as cm:
                self.fetch_fixture(b,url,kind,response)
            self.assertEqual(cm.exception.reason,s.Reason.DECLARED_BODY_CAP)
            self.assertEqual(response.read_calls,0)
            self.assertEqual(b.bytes,already)

    def test_invalid_length_headers_fail_before_body(self):
        url=s.ROOT+"asset.js"
        for lengths in [["abc"],["-1"],["1","1"],["1, 1"],["１"],["9"*21]]:
            b=s.Budget()
            response=FakeResponse(url,b"x","text/javascript",lengths)
            with self.subTest(lengths=lengths),self.assertRaises(s.ProbeHold) as cm:
                self.fetch_fixture(b,url,"script",response)
            self.assertEqual(cm.exception.reason,s.Reason.INVALID_CONTENT_LENGTH)
            self.assertEqual(response.read_calls,0)

    def test_stream_overflow_limited_to_one_detection_byte(self):
        b=s.Budget()
        b.bytes=s.MAX_BYTES-9
        url=s.ROOT+"asset.js"
        response=FakeResponse(url,b"x"*100,"application/javascript")
        with self.assertRaises(s.ProbeHold) as cm:
            self.fetch_fixture(b,url,"script",response)
        self.assertEqual(cm.exception.reason,s.Reason.STREAM_BODY_CAP)
        self.assertEqual(b.bytes,s.MAX_BYTES+1)
        self.assertEqual(response.stream.tell(),10)
        with patch.object(s,"build_opener",side_effect=AssertionError("network")):
            with self.assertRaises(s.ProbeHold):
                b.fetch("GET",s.ROOT+"later.css","stylesheet")

    def test_body_length_mismatch(self):
        b=s.Budget()
        url=s.ROOT+"asset.js"
        response=FakeResponse(url,b"x","text/javascript",["2"])
        with self.assertRaises(s.ProbeHold) as cm:
            self.fetch_fixture(b,url,"script",response)
        self.assertEqual(cm.exception.reason,s.Reason.INCOMPLETE_BODY)

    def test_blocked_class_no_raw_metadata(self):
        for method,url,resource,want in [
            ("GET",s.ROOT+"Home/PrivatePath?secret=x","xhr","NAVIGATION:GET:xhr:HOME_FAMILY:QUERY"),
            ("POST",s.ROOT+"LoadData/GetData","fetch","NAVIGATION:POST:fetch:REPORT_ENDPOINT:NO_QUERY"),
            ("GET","https://private.example/a?secret=x","fetch","NAVIGATION:GET:fetch:OTHER_ORIGIN:QUERY"),
            ("GET",s.ROOT+"secret.js?v=token","script","NAVIGATION:GET:script:STATIC_FAMILY:QUERY")]:
            code=s.blocked_class(method,url,resource,"NAVIGATION")
            self.assertEqual(code,want)
            for raw in ("PrivatePath","secret","private.example","token"):
                self.assertNotIn(raw,code)

    def test_partial_selector_observation_keeps_transport_hold(self):
        b=s.Budget()
        b.reserve("GET",s.ROOT,"document")
        b.stage="SELECT_REPORT"
        with patch.object(s,"build_opener",side_effect=AssertionError("network")):
            with self.assertRaises(s.ProbeHold) as cm:
                b.fetch("GET",s.ROOT+"Home/fixture","xhr")
        b.record_route_failure(cm.exception.reason,"xhr")
        b.stage="TRANSPORT_CHECK"
        b.selector_readback_complete=True
        b.selector_choices={"from":{"label":s.SEASON,"value":"2026"},"to":{"label":s.SEASON,"value":"2026"}}
        hold=s.ProbeHold(s.Reason.TRANSPORT_HOLD)
        env={"GITHUB_SHA":"a"*40,"GITHUB_RUN_ID":"123"}
        out=s.partial_observation(b,hold,"b"*64,"c"*64,self.at,env)
        self.assertEqual(out["status"],"OBSERVED_SELECTOR_ONLY")
        self.assertEqual(out["choices"],b.selector_choices)
        self.assertFalse(out["transport_qualified"])
        self.assertFalse(out["national_collection_authorized"])
        self.assertEqual(s.hold_receipt(b,hold)["status"],"HOLD")
        self.assertNotIn("choices",s.hold_receipt(b,hold))
        for value in ("private-token","2026 abc",""):
            b.selector_choices["from"]["value"]=value
            self.assertIsNone(s.partial_observation(b,hold,"b"*64,"c"*64,self.at,env))
        b.selector_choices["from"]["value"]="2026"
        self.assertIsNone(s.partial_observation(b,hold,"b"*64,"c"*64,self.at+timedelta(days=2),env))
        self.assertIsNone(s.partial_observation(b,hold,"b"*64,"c"*64,self.at,{}))
        b.record_route_failure(s.Reason.DECLARED_BODY_CAP,"script")
        self.assertIsNone(s.partial_observation(b,hold,"b"*64,"c"*64,self.at,env))

    def test_blocked_report_never_emits_partial(self):
        b=s.Budget()
        b.reserve("GET",s.ROOT,"document")
        b.stage="SELECT_REPORT"
        with self.assertRaises(s.ProbeHold):
            b.reserve("POST",s.ROOT+"LoadData/GetData","fetch")
        b.record_route_failure(s.Reason.REQUEST_SCOPE,"fetch")
        b.stage="TRANSPORT_CHECK"
        b.selector_readback_complete=True
        b.selector_choices={"from":{"label":s.SEASON,"value":"2026"},"to":{"label":s.SEASON,"value":"2026"}}
        self.assertIsNone(s.partial_observation(b,s.ProbeHold(s.Reason.TRANSPORT_HOLD),"b"*64,"c"*64,self.at,{"GITHUB_SHA":"a"*40,"GITHUB_RUN_ID":"123"}))

    def test_owner(self):
        e={"GITHUB_REPOSITORY":"dahlinrobert-lgtm/alg-grasmyr","GITHUB_REF":"refs/heads/main",
           "GITHUB_EVENT_NAME":"workflow_dispatch","GITHUB_ACTOR":"dahlinrobert-lgtm",
           "GITHUB_TRIGGERING_ACTOR":"dahlinrobert-lgtm","GITHUB_RUN_ATTEMPT":"1",
           "N4C_SEASON_CONFIRMATION":s.CONFIRM,"GITHUB_SHA":"a"*40,"N4C_SEASON_APPROVED_SHA":"a"*40}
        s.owner(e)
        with self.assertRaises(ValueError):
            s.owner({**e,"N4C_SEASON_CONFIRMATION":"N4C-REPORT3-SEASON-STATIC-BUDGET-ONCE"})
        for k in e:
            with self.assertRaises(ValueError): s.owner({**e,k:"wrong"})
    def test_denial_precedes_network(self):
        with patch.object(s,"build_opener",side_effect=AssertionError("network")):
            with self.assertRaises(ValueError): s.Budget().fetch("POST",s.ROOT+"LoadData/GetData","xhr")

if __name__=="__main__": unittest.main()

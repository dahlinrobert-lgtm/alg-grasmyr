import json
import unittest
from datetime import datetime, timezone, timedelta
from unittest.mock import patch, MagicMock

from scripts import afo_national_roster_preflight as p

AT=p.utc(json.loads(p.META.read_bytes())["catalogued_at_utc"])+timedelta(hours=1)

def fixture():
    raw=p.CAT.read_bytes()
    meta=p.META.read_bytes()
    ids, receipt=p.qualify_catalogue(raw,meta,AT)
    return raw,meta,ids,receipt

def payload(ids, **kw):
    return json.dumps({"features":[{"attributes":{"afo_id":x}} for x in ids],**kw}).encode()

class PreflightTests(unittest.TestCase):
    def test_retained_national_catalogue(self):
        _,_,ids,r=fixture()
        self.assertEqual((r["afo"],r["ajo"],r["counties"]),(129,3237,20))
        self.assertEqual(len(set(ids)),129)
        self.assertFalse(r["fresh_source"])
        print("RETAINED",json.dumps(r,sort_keys=True))

    def test_retained_metadata_reject(self):
        raw,meta,_,_=fixture()
        with self.assertRaises(ValueError):
            p.qualify_catalogue(raw,meta,AT+timedelta(days=15))
        x=json.loads(meta);x["errors"]=["error"]
        with self.assertRaises(ValueError):
            p.qualify_catalogue(raw,json.dumps(x).encode(),AT)
        lines=raw.splitlines(keepends=True)
        changed=b"".join([lines[0],lines[1],lines[1],*lines[3:]])
        with self.assertRaises(ValueError):
            p.qualify_catalogue(changed,meta,AT)

    def test_boundary_order_independent_exact(self):
        _,_,ids,r=fixture()
        ok=p.compare_boundary(payload(list(reversed(ids))),ids)
        self.assertTrue(ok["equal"])
        self.assertEqual(ok["boundary_roster_sha256"],r["roster_sha256"])

    def test_boundary_fail_closed(self):
        _,_,ids,_=fixture()
        malformed=[
            payload(ids[:-1]),payload(ids[:-1]+[ids[0]]),
            payload(ids[:-1]+["99-999"]),payload(ids,exceededTransferLimit=True),
            payload(ids,error={}),b'{"features":null}',b"x"*(p.CAP+1),
            payload(ids[:-1]+["1-1"]),
        ]
        x=json.loads(payload(ids));x["features"][0]["geometry"]={"x":1}
        malformed.append(json.dumps(x).encode())
        x=json.loads(payload(ids));x["features"][0]["attributes"]["extra"]="unexpected"
        malformed.append(json.dumps(x).encode())
        for data in malformed:
            with self.subTest(data=data[:50]),self.assertRaises(ValueError):
                p.compare_boundary(data,ids)

    def test_exact_owner_gate(self):
        env={"GITHUB_REPOSITORY":p.REPO,"GITHUB_REF":"refs/heads/main",
             "GITHUB_EVENT_NAME":"workflow_dispatch","GITHUB_ACTOR":p.OWNER,
             "GITHUB_TRIGGERING_ACTOR":p.OWNER,"GITHUB_RUN_ATTEMPT":"1",
             "N4C_ROSTER_CONFIRMATION":p.CONFIRMATION,"GITHUB_SHA":"a"*40,
             "N4C_ROSTER_APPROVED_SHA":"a"*40}
        p.require_owner(env)
        for k in env:
            with self.subTest(k=k),self.assertRaises(ValueError):
                p.require_owner(dict(env,**{k:"wrong"}))

    def test_invalid_owner_before_source(self):
        with patch.dict(p.os.environ,{},clear=True),patch.object(p,"bounded_get") as get:
            with self.assertRaises(ValueError):
                p.main("probe")
            get.assert_not_called()

    def response(self,body,**kw):
        r=MagicMock()
        r.status=200;r.geturl.return_value=p.URL
        r.headers.get_content_type.return_value="application/json"
        headers={"Content-Encoding":"identity","Content-Length":str(len(body)),**kw}
        r.headers.get.side_effect=lambda k,d=None:headers.get(k,d)
        r.read.side_effect=[body,b""]
        r.__enter__.return_value=r
        return r

    def test_one_fixed_get_no_network(self):
        body=b'{"features":[]}'
        r=self.response(body)
        with patch.object(p,"build_opener") as build:
            op=build.return_value;op.open.return_value=r
            self.assertEqual(p.bounded_get(clock=lambda:0),body)
            op.open.assert_called_once()
            req=op.open.call_args.args[0]
            self.assertEqual(req.full_url,p.URL)
            self.assertEqual(req.get_method(),"GET")
            self.assertEqual(op.open.call_args.kwargs,{"timeout":15})
            self.assertIsInstance(build.call_args.args[1],p.NoRedirect)
            with self.assertRaises(ValueError):
                build.call_args.args[1].redirect_request(None,None,None,None,None)

    def test_elapsed_and_streamed_body_limit(self):
        r=self.response(b"x")
        r.headers.get.side_effect=lambda k,d=None:{"Content-Encoding":"identity"}.get(k,d)
        r.read.side_effect=[b"x"*8192]*65
        with patch.object(p,"build_opener") as build:
            build.return_value.open.return_value=r
            with self.assertRaises(ValueError):
                p.bounded_get(clock=lambda:0)
        ticks=iter([0,0,16])
        with patch.object(p,"build_opener") as build:
            build.return_value.open.return_value=self.response(b"x")
            with self.assertRaises(TimeoutError):
                p.bounded_get(clock=lambda:next(ticks))

    def test_response_gates(self):
        for r in (self.response(b"x",**{"Content-Length":str(p.CAP+1)}),
                  self.response(b"x",**{"Content-Encoding":"gzip"}),
                  self.response(b"x",**{"Content-Length":"2"})):
            with patch.object(p,"build_opener") as build:
                build.return_value.open.return_value=r
                with self.assertRaises(ValueError):
                    p.bounded_get(clock=lambda:0)
        r=self.response(b"x");r.geturl.return_value="https://other.invalid"
        with patch.object(p,"build_opener") as build:
            build.return_value.open.return_value=r
            with self.assertRaises(ValueError):
                p.bounded_get(clock=lambda:0)

if __name__=="__main__":
    unittest.main()

"""Private-shaped scope and transport tests, with no network or credentials."""
import unittest
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace


from scripts.afo_packed_azure_smoke import (
    ACCOUNT, AZURE_ENDPOINT, CONTAINER, NAMESPACE, CONFIRMATION, REPO, OWNER,
    HEAD_LIMIT, PACK_CAP, UPLOAD_CAP, REQUESTED_DOWNLOAD_CAP, RUN_SECONDS,
    LIMIT, WireGate, PrivatePackedObjects, require_owner_context, validate_phase,
    gated_transport, run_fixture,
)
from scripts.afo_compact_candidate import sha
from scripts.afo_packed_cloud_candidate import pack, unpack
from tests.test_afo_packed_sdk_objects import FixtureContainer, FixtureBlob, CONDITION
from tests.test_afo_packed_sdk_wire import HttpTransport, Captured

COLLECTION = "compact-fixture-n4c-123-1"
UTC = datetime(2026, 12, 30, 12, tzinfo=timezone.utc)
from scripts.afo_recovery_checkpoint import encoded
HEAD = encoded({"x":1})
KEY = "packs/" + sha(pack({"data":"fixture"})) + ".bin"


class PrivateFixtureBlob(FixtureBlob):
    def download_blob(self, *, offset, length, max_concurrency, timeout):
        assert offset == 0 and max_concurrency == 1 and timeout == 10
        assert length == (HEAD_LIMIT if self.name.endswith("/head.json") else PACK_CAP)+1
        self.c.calls.append(("download",self.name,length))
        data=self.c.data[self.name][:length]
        return SimpleNamespace(properties=SimpleNamespace(etag=self.c.etags[self.name]),
                               chunks=lambda:iter((data[:17],data[17:])))


class PrivateFixture(FixtureContainer):
    url = AZURE_ENDPOINT + "/" + CONTAINER
    account_name = ACCOUNT

    def get_blob_client(self,name):
        assert name.startswith(NAMESPACE+COLLECTION+"/")
        return PrivateFixtureBlob(self,name)


class GateTests(unittest.TestCase):
    def test_owner_exact_context_and_attempt(self):
        env={"GITHUB_REPOSITORY":REPO,"GITHUB_EVENT_NAME":"workflow_dispatch",
             "GITHUB_REF":"refs/heads/main","GITHUB_RUN_ATTEMPT":"1",
             "GITHUB_ACTOR":OWNER,"GITHUB_TRIGGERING_ACTOR":OWNER,
             "N4C_CONFIRMATION":CONFIRMATION,"GITHUB_SHA":"a"*40,
             "N4C_APPROVED_SHA":"a"*40,"GITHUB_RUN_ID":"123"}
        self.assertEqual(require_owner_context(env),COLLECTION)
        for k in env:
            with self.subTest(k=k), self.assertRaises(ValueError):
                require_owner_context(dict(env,**{k:"wrong"}))

    def test_phase_and_utc_window(self):
        self.assertEqual(validate_phase("first","","",UTC),UTC)
        self.assertEqual(validate_phase("second",UTC.isoformat(),"a"*64,UTC+timedelta(minutes=30)),UTC)
        for args in [
            ("first","","a",UTC),("first","","",UTC.replace(hour=23)),
            ("second",UTC.isoformat(),"a"*64,UTC+timedelta(minutes=90)),
            ("second",UTC.isoformat(),"",UTC),("second",UTC.isoformat(),"a"*64,UTC-timedelta(seconds=1)),
            ("second",UTC.isoformat().replace("+00:00","Z"),"a"*64,UTC),
        ]:
            with self.assertRaises(ValueError):
                validate_phase(*args)

    def test_exact_private_scope(self):
        PrivatePackedObjects(PrivateFixture(),COLLECTION,if_not_modified=CONDITION)
        for container,col in [(FixtureContainer(),COLLECTION),(PrivateFixture(),"live"),
                              (PrivateFixture(),COLLECTION+"/other")]:
            with self.assertRaises(ValueError):
                PrivatePackedObjects(container,col,if_not_modified=CONDITION)

    def request(self,method="PUT",key="head.json",query="timeout=10",headers=None,host=AZURE_ENDPOINT):
        return SimpleNamespace(method=method,url=host+"/"+CONTAINER+"/"+NAMESPACE+COLLECTION+"/"+key+"?"+query,
                               headers=headers if headers is not None else {
                                   "Content-Length":"7","x-ms-blob-type":"BlockBlob","If-None-Match":"*"})

    def test_allowed_operations_and_rejected_scope(self):
        gate=WireGate(COLLECTION)
        gate.authorize(self.request())
        gate.authorize(self.request(key=KEY))
        gate.authorize(self.request(headers={"Content-Length":"7","x-ms-blob-type":"BlockBlob",
                                              "If-Match":'"etag"',"x-ms-lease-id":"fixture"}))
        gate.authorize(self.request(query="comp=lease&timeout=10",headers={
            "x-ms-lease-action":"acquire","x-ms-lease-duration":"-1","Content-Length":"0"}))
        self.assertEqual(gate.authorize(self.request(method="GET",key=KEY,headers={
            "Range":f"bytes=0-{PACK_CAP}"})),PACK_CAP+1)
        for bad in [
            self.request(method="DELETE"),self.request(key="../head.json"),
            self.request(host="https://other.invalid"),self.request(query="timeout=10&comp=list"),
            self.request(query="timeout=10&timeout=10"),
            self.request(query="timeout=10&comp=lease",headers={"x-ms-lease-action":"break"}),
            self.request(key=KEY,headers={"Content-Length":"7","x-ms-blob-type":"BlockBlob",
                                          "If-Match":'"etag"',"x-ms-lease-id":"fixture"}),
            self.request(headers={"Content-Length":"7","x-ms-blob-type":"BlockBlob"}),
            self.request(method="GET",headers={"Range":"bytes=0-999999"}),
            self.request(key=KEY,headers={"Content-Length":str(PACK_CAP+1),"x-ms-blob-type":"BlockBlob",
                                         "If-None-Match":"*"}),
        ]:
            with self.assertRaises(ValueError):
                gate.authorize(bad)
        self.assertEqual(gate.sends,5)

    def test_attempted_budget_stops_before_delegate(self):
        tick=[0]
        gate=WireGate(COLLECTION,clock=lambda:tick[0])
        gate.upload_reserved=UPLOAD_CAP-6
        with self.assertRaises(RuntimeError):
            gate.authorize(self.request())
        gate.upload_reserved=0
        gate.download_reserved=REQUESTED_DOWNLOAD_CAP-PACK_CAP
        with self.assertRaises(RuntimeError):
            gate.authorize(self.request(method="GET",key=KEY,headers={"Range":f"bytes=0-{PACK_CAP}"}))
        gate.sends=LIMIT
        with self.assertRaises(RuntimeError):
            gate.authorize(self.request())
        gate.sends=0
        tick[0]=RUN_SECONDS
        with self.assertRaises(RuntimeError):
            gate.authorize(self.request())


class NationalCompositionTests(unittest.IsolatedAsyncioTestCase):
    async def test_private_shaped_national_handoff(self):
        c=PrivateFixture()
        def objects():
            return PrivatePackedObjects(c,COLLECTION,if_not_modified=CONDITION)
        async def sleep(_):
            pass
        a,first=await run_fixture("first",COLLECTION,UTC,"",objects(),now=lambda:UTC,sleep=sleep)
        old={k:v for k,v in c.data.items() if "/packs/" in k}
        cut=len(c.calls)
        b,second=await run_fixture("second",COLLECTION,UTC,a["head"],objects(),now=lambda:UTC,sleep=sleep)
        packs=[v for k,v in c.data.items() if "/packs/" in k]
        self.assertEqual((first,second),(64,65))
        self.assertEqual(len(packs),261)
        self.assertEqual(sum(len(unpack(v)["new_rows"]) for v in packs),3237)
        self.assertTrue(old.items() <= c.data.items())
        self.assertFalse(c.lock)
        for calls in (c.calls[:cut],c.calls[cut:]):
            self.assertLessEqual(len(calls),LIMIT)
            requested=sum(x[2] for x in calls if x[0]=="download")
            self.assertLessEqual(requested,REQUESTED_DOWNLOAD_CAP)
            print("PRIVATE_FIXTURE",len(calls),requested)
        print("PRIVATE_FIXTURE_PACKS",len(packs),sum(map(len,packs)),max(map(len,packs)))


@unittest.skipIf(HttpTransport is None,"Azure SDK not installed locally; required hosted step")
class ActualPrivateWireTests(unittest.TestCase):
    def test_actual_sdk_with_abort_transport(self):
        from azure.core import MatchConditions
        from azure.storage.blob import ContainerClient, BlobLeaseClient
        from tests.test_afo_packed_sdk_wire import CaptureTransport
        capture=CaptureTransport()
        g=WireGate(COLLECTION)
        with ContainerClient(account_url=AZURE_ENDPOINT,container_name=CONTAINER,credential=None,
                             transport=gated_transport(g,capture),retry_total=0,retry_connect=0,
                             retry_read=0,retry_status=0,retry_to_secondary=False,
                             max_single_put_size=PACK_CAP,max_single_get_size=PACK_CAP+1,
                             max_chunk_get_size=PACK_CAP+1) as c:
            o=PrivatePackedObjects(c,COLLECTION,if_not_modified=MatchConditions.IfNotModified)
            p=pack({"data":"fixture"})
            for op in (lambda:o.create("head.json",HEAD),lambda:o.create(KEY,p),
                       lambda:o.read("head.json"),lambda:o.read(KEY),o.acquire):
                with self.assertRaises(Captured):
                    op()
            lease=BlobLeaseClient(c.get_blob_client(o.physical_prefix+"head.json"),
                                  lease_id="00000000-0000-4000-8000-000000000001")
            o._lease=lease
            for op in (lambda:o.cas(HEAD,'"etag-1"',lease),lambda:o.renew(lease),lambda:o.release(lease)):
                with self.assertRaises(Captured):
                    op()
        self.assertEqual(g.sends,8)
        self.assertEqual(len(capture.requests),8)


if __name__=="__main__":
    unittest.main()

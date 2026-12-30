"""Owner-gated private national packed synthetic smoke; NEVER report-3 live.

The only real endpoint is the existing private Azure storage container.
The report collector uses the already tested non-networking fictional portal.
No automated dispatch, production publication, Azure resource or IAM changes.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import time
from datetime import datetime, timezone, timedelta
from urllib.parse import urlsplit, parse_qs

from .afo_packed_sdk_objects import (
    SdkPackedObjects, CONTAINER, NAMESPACE, PACK_KEY, ETAG, HEAD_LIMIT,
)
from .afo_packed_cloud_candidate import PREFIX, LIMIT
from .afo_report3_strict import freeze_strict, ROSTER_SCHEMA, run_strict_packed
from .snapshot_national_afo import SEASON

ACCOUNT = "stskogkolldata"
AZURE_ENDPOINT = "https://stskogkolldata.blob.core.windows.net"
CONFIRMATION = "N4C-PACKED-NATIONAL-SYNTHETIC-ONCE"
OWNER = "dahlinrobert-lgtm"
REPO = OWNER + "/alg-grasmyr"
PACK_CAP = 1024 * 1024
UPLOAD_CAP = 8 * 1024 * 1024
REQUESTED_DOWNLOAD_CAP = 512 * 1024 * 1024
RUN_SECONDS = 15 * 60
AREA_COUNT = 129
ROW_COUNT = 3237
ATTEMPT_CAP = 387
PAUSE_ID = "01-065"


def require_owner_context(env):
    required = {"GITHUB_REPOSITORY": REPO, "GITHUB_EVENT_NAME": "workflow_dispatch",
                "GITHUB_REF": "refs/heads/main", "GITHUB_RUN_ATTEMPT": "1",
                "GITHUB_ACTOR": OWNER, "GITHUB_TRIGGERING_ACTOR": OWNER,
                "N4C_CONFIRMATION": CONFIRMATION}
    if any(env.get(k) != v for k,v in required.items()):
        raise ValueError("Exact owner/main first manual attempt required")
    sha = env.get("GITHUB_SHA","")
    if not re.fullmatch(r"[a-f0-9]{40}",sha) or env.get("N4C_APPROVED_SHA") != sha:
        raise ValueError("Exact owner-nominated checkout revision required")
    run = env.get("GITHUB_RUN_ID","")
    if not re.fullmatch(r"[1-9][0-9]{0,19}",run):
        raise ValueError("Invalid run ID")
    return "compact-fixture-n4c-" + run + "-1"


def validate_phase(phase, opened, witness, now):
    if phase == "first":
        if opened or witness:
            raise ValueError("First phase must not inherit state")
        origin = now.replace(microsecond=0)
    elif phase == "second":
        if not re.fullmatch(r"[a-f0-9]{64}",witness):
            raise ValueError("Exact independent head witness required")
        origin = datetime.fromisoformat(opened)
        if origin.tzinfo != timezone.utc or origin.isoformat() != opened or origin.microsecond:
            raise ValueError("Noncanonical origin")
    else:
        raise ValueError("Unknown phase")
    if not origin <= now < origin + timedelta(minutes=90):
        raise ValueError("Frozen collection window expired")
    if (origin + timedelta(minutes=90)).date() != origin.date():
        raise ValueError("Do not start within 90 minutes of UTC midnight")
    return origin


class WireGate:
    """Fail closed at SDK send boundary; no hard provider/network or SEK cap.

    Caps charge attempted PUT body length/GET requested range, not actual
    billed traffic. OIDC/CLI credential acquisition is outside this gate.
    """
    def __init__(self, collection, *, clock=time.monotonic):
        if not re.fullmatch(r"compact-fixture-n4c-[1-9][0-9]{0,19}-1",collection):
            raise ValueError("Invalid private packed fixture collection")
        self.base_path = "/" + CONTAINER + "/" + NAMESPACE + collection + "/"
        self.clock = clock
        self.deadline = clock() + RUN_SECONDS
        self.sends = self.upload_reserved = self.download_reserved = 0

    def authorize(self, request):
        if self.clock() >= self.deadline or self.sends >= LIMIT:
            raise RuntimeError("SDK send time/operation ceiling reached")
        url = urlsplit(request.url)
        if (url.scheme != "https" or url.netloc != ACCOUNT+".blob.core.windows.net"
                or url.fragment or not url.path.startswith(self.base_path)):
            raise ValueError("Forbidden storage destination")
        key = url.path[len(self.base_path):]
        maximum = PrivatePackedObjects._maximum(key)
        query = parse_qs(url.query, strict_parsing=True, keep_blank_values=True)
        headers = {str(k).lower():str(v) for k,v in request.headers.items()}
        if query.get("timeout") != ["10"]:
            raise ValueError("Exact server timeout required")
        up = down = 0
        if request.method == "GET":
            if set(query) != {"timeout"} or (headers.get("x-ms-range") or headers.get("range")) != f"bytes=0-{maximum}":
                raise ValueError("Forbidden download range")
            down = maximum+1
        elif request.method == "PUT":
            if set(query) == {"timeout","comp"} and query["comp"] == ["lease"]:
                if key != "head.json" or headers.get("x-ms-lease-action") not in {"acquire","renew","release"}:
                    raise ValueError("Forbidden lease operation")
                if headers.get("x-ms-lease-action") == "acquire" and headers.get("x-ms-lease-duration") != "-1":
                    raise ValueError("Expected infinite lease")
                if headers.get("content-length","0") != "0":
                    raise ValueError("Unexpected lease payload")
            elif set(query) == {"timeout"}:
                size = headers.get("content-length","")
                if (not re.fullmatch(r"[1-9][0-9]{0,7}",size) or int(size)>maximum
                        or headers.get("x-ms-blob-type") != "BlockBlob"):
                    raise ValueError("Forbidden upload length/type")
                create = headers.get("if-none-match") == "*" and "if-match" not in headers
                cas = (key == "head.json" and "if-none-match" not in headers
                       and ETAG.fullmatch(headers.get("if-match",""))
                       and bool(headers.get("x-ms-lease-id")))
                if not (create or cas):
                    raise ValueError("Unfenced or non-create-only upload")
                up = int(size)
            else:
                raise ValueError("Forbidden PUT query")
        else:
            raise ValueError("Forbidden HTTP method")
        if self.upload_reserved+up > UPLOAD_CAP or self.download_reserved+down > REQUESTED_DOWNLOAD_CAP:
            raise RuntimeError("SDK requested byte ceiling reached")
        self.sends += 1
        self.upload_reserved += up
        self.download_reserved += down
        return down

    def summary(self):
        return {"sdk_sends":self.sends,"upload_reserved_bytes":self.upload_reserved,
                "requested_download_reserved_bytes":self.download_reserved}


class PrivatePackedObjects(SdkPackedObjects):
    """Fixed private scope; offline SDK object's defaults remain unchanged."""
    def __init__(self, container, collection, *, if_not_modified):
        if (getattr(container,"url",None) != AZURE_ENDPOINT+"/"+CONTAINER
                or getattr(container,"account_name",None) != ACCOUNT
                or getattr(container,"container_name",None) != CONTAINER
                or not re.fullmatch(r"compact-fixture-n4c-[1-9][0-9]{0,19}-1",collection)
                or if_not_modified is None):
            raise ValueError("Exact private packed synthetic scope required")
        self.container = container
        self.prefix = PREFIX+collection+"/"
        self.physical_prefix = NAMESPACE+collection+"/"
        self.condition = if_not_modified
        self.limit,self.operations = LIMIT,0
        self._lease = None

    @staticmethod
    def _maximum(key):
        if key == "head.json":
            return HEAD_LIMIT
        if isinstance(key,str) and PACK_KEY.fullmatch(key):
            return PACK_CAP
        raise ValueError("Forbidden object key")


def gated_transport(gate, delegate):
    from azure.core.pipeline.transport import HttpTransport
    class GuardedTransport(HttpTransport):
        def open(self):
            delegate.open()
        def close(self):
            delegate.close()
        def __enter__(self):
            self.open()
            return self
        def __exit__(self,*exc):
            self.close()
        def send(self,request,**kwargs):
            down = gate.authorize(request)
            response = delegate.send(request,**kwargs)
            if down and response.status_code in {200,206}:
                length = response.headers.get("Content-Length")
                if length is None or not str(length).isdigit() or int(length)>down:
                    raise RuntimeError("Unexpected SDK response length")
            return response
    return GuardedTransport()


async def run_fixture(phase, collection, origin, witness, objects, *, now, sleep):
    """Use only the exact existing fictional national roster and fake pages."""
    from tests.test_afo_compact_candidate import basis
    from tests.test_afo_report3_strict import Browser
    _, source = basis(n=AREA_COUNT)
    items = list(source["candidates"].values())
    ids = sorted(source["candidates"])
    if len(ids)!=AREA_COUNT or sum(len(i["expected_ajo_ids"]) for i in items)!=ROW_COUNT:
        raise ValueError("Fictional fixture changed")
    roster = {"schema":ROSTER_SCHEMA,"observed_utc":origin.isoformat(),"afo_ids":ids}
    choices = {"from":{"label":SEASON,"value":"fixture-from"},
               "to":{"label":SEASON,"value":"fixture-to"}}
    b = freeze_strict(collection,items,roster,choices,origin,source_attempt_limit=ATTEMPT_CAP)
    browser = Browser(items,pause=PAUSE_ID if phase=="first" else None,large=True)
    result = await run_strict_packed(objects,b,browser,now,sleep,prepare=browser.prepare,
                                     initialize=phase=="first",expected_head=witness or None,
                                     controlled_handoff=phase=="first")
    if phase=="first":
        if not result["handoff"] or browser.clicks!=ids[:64]:
            raise RuntimeError("Unexpected first fixture outcome")
    else:
        receipt=result.get("receipt",{})
        if (result["handoff"] or receipt.get("complete") is not True
                or receipt.get("success_ids")!=ids or receipt.get("source_attempts_reserved")!=130
                or receipt.get("deletion_events")!=0 or receipt.get("historical_alerts")!=0
                or browser.clicks!=ids[64:]):
            raise RuntimeError("Unexpected restored fixture outcome")
    return result,len(browser.clicks)


async def main(phase, opened, witness):
    collection=require_owner_context(os.environ)
    now=lambda:datetime.now(timezone.utc)
    origin=validate_phase(phase,opened,witness,now())
    from azure.identity import AzureCliCredential
    from azure.storage.blob import ContainerClient
    from azure.core import MatchConditions
    from azure.core.pipeline.transport import RequestsTransport
    gate=WireGate(collection)
    with AzureCliCredential() as credential:
        with ContainerClient(account_url=AZURE_ENDPOINT,container_name=CONTAINER,
                             credential=credential,transport=gated_transport(gate,RequestsTransport(use_env_settings=False)),
                             retry_total=0,retry_connect=0,retry_read=0,retry_status=0,
                             retry_to_secondary=False,connection_timeout=10,read_timeout=10,
                             max_single_put_size=PACK_CAP,max_single_get_size=PACK_CAP+1,
                             max_chunk_get_size=PACK_CAP+1) as container:
            objects=PrivatePackedObjects(container,collection,if_not_modified=MatchConditions.IfNotModified)
            result,calls=await run_fixture(phase,collection,origin,witness,objects,now=now,sleep=asyncio.sleep)
    print(json.dumps({"phase":phase,"head":result["head"],"fictional_clicks":calls,
                      "logical_storage_operations":result["operations"],
                      "reserved_ops":result["reserved_ops"],"portal_requests":0,
                      "production_write":False,**gate.summary()}))
    if phase=="first":
        with open(os.environ["GITHUB_OUTPUT"],"a",encoding="utf-8") as f:
            f.write("head="+result["head"]+"\nopened="+origin.isoformat()+"\n")


if __name__=="__main__":
    if len(sys.argv)!=4:
        raise SystemExit("Expected phase, opened UTC, independent witness")
    asyncio.run(main(*sys.argv[1:]))

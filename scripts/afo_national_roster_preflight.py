"""N4c.2b1: retained catalogue qualification and separately approved metadata-only probe.

No report clicks, browser, Azure, snapshots, raw response publication or scheduling.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import sys
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener, ProxyHandler

REPO = "dahlinrobert-lgtm/alg-grasmyr"
OWNER = "dahlinrobert-lgtm"
CONFIRMATION = "N4C-REAL-ROSTER-METADATA-ONCE"
SEASON = "2026/2027"
BOUNDARY = ("https://ext-geodata-applikationer.lansstyrelsen.se/arcgis/rest/services/"
            "Jaktadm/lst_jaktadm_visning/MapServer/1/query")
URL = BOUNDARY + "?" + urlencode({"where":"1=1","outFields":"afo_id",
                                   "returnGeometry":"false","f":"json"})
CAP = 512 * 1024
TIMEOUT = 15
EXPECTED_AFO = 129
EXPECTED_AJO = 3237
EXPECTED_COUNTIES = 20
CAT = Path("data/national_area_catalog/national_area_catalog.csv")
META = CAT.with_suffix(".json")
HEX = re.compile(r"[a-f0-9]{64}")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def roster_digest(ids):
    return digest(json.dumps(sorted(ids),separators=(",",":"),ensure_ascii=True).encode())


def now_utc():
    return datetime.now(timezone.utc)


def utc(value):
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None or dt.utcoffset() != timedelta(0):
        raise ValueError("UTC timestamp required")
    return dt


def require_owner(env):
    exact = {"GITHUB_REPOSITORY":REPO,"GITHUB_REF":"refs/heads/main",
             "GITHUB_EVENT_NAME":"workflow_dispatch","GITHUB_ACTOR":OWNER,
             "GITHUB_TRIGGERING_ACTOR":OWNER,"GITHUB_RUN_ATTEMPT":"1",
             "N4C_ROSTER_CONFIRMATION":CONFIRMATION}
    if any(env.get(k)!=v for k,v in exact.items()):
        raise ValueError("Owner first manual main attempt required")
    sha=env.get("GITHUB_SHA","")
    if not re.fullmatch(r"[a-f0-9]{40}",sha) or env.get("N4C_ROSTER_APPROVED_SHA")!=sha:
        raise ValueError("Exact approved revision required")


def qualify_catalogue(raw, meta_raw, at):
    """No claims about a fresh source: validate independent retained inputs only."""
    meta=json.loads(meta_raw)
    observed=utc(meta["catalogued_at_utc"])
    if not observed <= at <= observed+timedelta(days=14):
        raise ValueError("Catalogue stale/future")
    records=list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig")),delimiter=";"))
    audit=meta["county_audit"]
    if str(meta.get("report_id"))!="4" or meta.get("errors")!=[] or audit.get("complete") is not True:
        raise ValueError("Unqualified catalogue")
    if type(meta.get("area_observations")) is not int or meta["area_observations"]!=len(records):
        raise ValueError("Catalogue row total mismatch")
    seen=audit["seen_counties"]
    if not isinstance(seen,list) or len(seen)!=EXPECTED_COUNTIES or len(set(seen))!=EXPECTED_COUNTIES:
        raise ValueError("County audit mismatch")
    groups={}
    ajo=set()
    counties=set()
    for r in records:
        if (r["boundary_mode"],r["from_year"],r["to_year"])!=("current",SEASON,SEASON):
            continue
        county,area=r["county_portal_value"],r["afo_portal_value"]
        if not re.fullmatch(r"[0-9]{1,2}",county) or not re.fullmatch(r"[0-9]{1,3}",area):
            raise ValueError("Malformed retained ÄFO key")
        key=f"{int(county):02d}-{int(area):03d}"
        item=(r["county"],r["afo_name"],county,area)
        if not all(item) or (key in groups and groups[key]!=item):
            raise ValueError("Conflicting area identity")
        groups[key]=item
        counties.add(r["county"])
        aid=r["area_portal_id"]
        if not re.fullmatch(r"[0-9]+",aid) or aid in ajo:
            raise ValueError("Duplicate or invalid ÄJO identity")
        ajo.add(aid)
    if len(groups)!=EXPECTED_AFO or len(ajo)!=EXPECTED_AJO or counties!=set(seen):
        raise ValueError("Retained national scope changed")
    ids=sorted(groups)
    return ids,{"catalogue_sha256":digest(raw),"metadata_sha256":digest(meta_raw),
                "catalogued_at_utc":observed.isoformat(),"season":SEASON,
                "afo":len(ids),"ajo":len(ajo),"counties":len(counties),
                "roster_sha256":roster_digest(ids),"fresh_source":False}


def compare_boundary(raw, expected):
    """Reject partial/truncated/duplicate/malformed responses; never infer deletions."""
    if len(raw)>CAP:
        raise ValueError("Boundary response exceeds cap")
    obj=json.loads(raw)
    if not isinstance(obj,dict) or "error" in obj or obj.get("exceededTransferLimit",False) is not False:
        raise ValueError("Boundary error or transfer limit")
    features=obj.get("features")
    if not isinstance(features,list) or len(features)!=EXPECTED_AFO:
        raise ValueError("Unexpected boundary feature count")
    ids=[]
    for f in features:
        if not isinstance(f,dict) or f.get("geometry") is not None:
            raise ValueError("Unexpected geometry")
        attrs=f.get("attributes")
        if not isinstance(attrs,dict) or set(attrs)!={"afo_id"}:
            raise ValueError("Unexpected boundary fields")
        key=attrs["afo_id"]
        if not isinstance(key,str) or not re.fullmatch(r"[0-9]{2}-[0-9]{3}",key):
            raise ValueError("Malformed boundary ID")
        ids.append(key)
    if len(set(ids))!=len(ids) or set(ids)!=set(expected):
        raise ValueError("Boundary roster mismatch")
    return {"boundary_response_sha256":digest(raw),"boundary_roster_sha256":roster_digest(ids),
            "boundary_count":len(ids),"equal":True}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        raise ValueError("Redirect prohibited")


def bounded_get(*, clock=time.monotonic):
    """One exact GET, no redirects/proxy config/retry; app body + wall checks."""
    deadline=clock()+TIMEOUT
    opener=build_opener(ProxyHandler({}),NoRedirect())
    req=Request(URL,method="GET",headers={"Accept":"application/json","Accept-Encoding":"identity"})
    with opener.open(req,timeout=TIMEOUT) as response:
        if response.status!=200 or response.geturl()!=URL:
            raise ValueError("Unexpected source response")
        if response.headers.get("Content-Encoding","identity").lower()!="identity":
            raise ValueError("Compressed response not accepted")
        mime=response.headers.get_content_type()
        if mime not in {"application/json","text/plain"}:
            raise ValueError("Unexpected source media type")
        length=response.headers.get("Content-Length")
        if length is not None and (not length.isdecimal() or int(length)>CAP):
            raise ValueError("Unexpected declared body length")
        parts=[]
        total=0
        while True:
            if clock()>=deadline:
                raise TimeoutError("Source time reservation expired")
            part=response.read(min(8192,CAP+1-total))
            if clock()>=deadline:
                raise TimeoutError("Source time reservation expired")
            if not part:
                break
            total+=len(part)
            if total>CAP:
                raise ValueError("Source body cap exceeded")
            parts.append(part)
        if length is not None and total!=int(length):
            raise ValueError("Incomplete body")
        return b"".join(parts)


def main(mode):
    if mode not in {"offline","probe"}:
        raise ValueError("Only offline or separately approved one-shot probe")
    if mode=="probe":
        require_owner(os.environ)
    started=now_utc()
    ids,receipt=qualify_catalogue(CAT.read_bytes(),META.read_bytes(),started)
    if mode=="offline":
        print(json.dumps({"mode":mode,**receipt,"source_requests":0,"status":"HOLD_FRESH_METADATA"}))
        return
    raw=bounded_get()
    observed=now_utc()
    result=compare_boundary(raw,ids)
    print(json.dumps({"mode":mode,**receipt,**result,"fresh_source":True,
                      "observed_utc":observed.isoformat(),"source_requests":1,
                      "response_bytes":len(raw),"status":"PASS_ROSTER_ONLY",
                      "season_selector_verified":False,"national_collection_authorized":False}))


if __name__=="__main__":
    try:
        if len(sys.argv)!=2:
            raise ValueError("Expected one mode")
        main(sys.argv[1])
    except Exception as exc:
        # Never publish response contents, redirect locations or stack trace.
        print(json.dumps({"status":"HOLD","error_type":type(exc).__name__}))
        raise SystemExit(1)

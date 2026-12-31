"""Pinned Dec 31 recovery from GitHub ZIP, no portal/storage access.

Produces a review-only candidate outside the checkout; publication is separate.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import stat
import tempfile
import zipfile
from datetime import date
from pathlib import Path

from .afo_real_report3_review import review_scope, EVIDENCE, canonical
from .afo_season_metadata import CAT, META, ROSTER
from .afo_recovery_checkpoint import validate_record
from .afo_recovery_adapter import report_title_matches
from .afo_normal_ui_pilot_scope import strict_integer
from .snapshot_national_afo import archive_complete_batch, parse_afo_api_data, SOURCE, PORTAL_URL

DAY = "2026-12-31"
REFERENCE_DAY = "2026-12-30"
RUN = 52966065462
ARTIFACT = 18330915980
WORKFLOW = 420563816
SOURCE_HEAD = "daad8d366b05ccce4b0d7f005e4a29fcc8433618"
ZIP_SIZE = 18_985_609
ZIP_SHA = "a4ed63802f0518e5ad12053c36bccf3aea2aea9b7378ad71bacc4824eb02ac1b"
REPO = "dahlinrobert-lgtm/alg-grasmyr"
OWNER = "dahlinrobert-lgtm"
CONFIRM = "RECOVER-AFO-2026-12-31-REVIEW-ONLY"
DASH = "national_afo_dashboard.json"
SNAP = "national_afo_snapshots"
MAX_ENTRIES = 5000
MAX_UNCOMPRESSED = 650_000_000
MAX_MEMBER = 2_000_000
MAX_SELECTED = 24_000_000


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def strict_json(raw):
    def pairs(items):
        result = {}
        for k, v in items:
            require(k not in result, "Duplicate JSON key")
            result[k] = v
        return result
    def bad(_):
        raise ValueError("Nonfinite JSON value")
    return json.loads(raw, object_pairs_hook=pairs, parse_constant=bad)


def check_run_meta(run, artifact):
    require(all(run.get(k) == v for k,v in {
        "id":RUN,"workflow_id":WORKFLOW,"head_sha":SOURCE_HEAD,
        "head_branch":"main","event":"schedule","run_attempt":1,
        "status":"completed","conclusion":"failure"}.items()), "Source run mismatch")
    require(all(artifact.get(k) == v for k,v in {
        "id":ARTIFACT,"name":"national-afo-snapshot-batch",
        "size_in_bytes":ZIP_SIZE,"digest":"sha256:"+ZIP_SHA,"expired":False}.items()),
        "Source artifact mismatch")
    witness = artifact.get("workflow_run", {})
    require(witness.get("id")==RUN and witness.get("head_sha")==SOURCE_HEAD
            and witness.get("head_branch")=="main"
            and witness.get("repository_id")==1423468723, "Artifact provenance mismatch")


def read_zip(path, ids, day=DAY, *, expected_size=ZIP_SIZE, expected_sha=ZIP_SHA):
    require(path.is_file() and path.stat().st_size==expected_size, "ZIP size mismatch")
    require(sha(path.read_bytes())==expected_sha, "ZIP digest mismatch")
    selected = {}
    prefix = None
    seen = set()
    total = 0
    with zipfile.ZipFile(path) as archive:
        entries=archive.infolist()
        require(0<len(entries)<=MAX_ENTRIES, "ZIP entry limit")
        for info in entries:
            raw=info.orig_filename
            require(raw and "\\" not in raw and not raw.startswith("/") and "\x00" not in raw,
                    "Unsafe ZIP path")
            clean=raw.rstrip("/")
            parts=clean.split("/")
            require(all(p not in ("",".","..") for p in parts), "Unsafe ZIP path")
            require(clean not in seen, "Duplicate ZIP path")
            seen.add(clean)
            mode=(info.external_attr >> 16)&0o170000
            require(mode in (0,stat.S_IFREG,stat.S_IFDIR) and not info.flag_bits&1,
                    "Unsafe ZIP entry")
            if info.is_dir() and clean=="data":
                continue
            current="data/" if clean.startswith("data/") else ""
            require(prefix is None or prefix==current,"Mixed ZIP root")
            prefix=current
            name=clean[len(current):]
            if info.is_dir():
                require(name==SNAP or name.startswith(SNAP+"/") and name.split("/")[1] in ids
                        and len(name.split("/"))==2,"Unexpected ZIP directory")
                continue
            require(mode != stat.S_IFDIR and info.file_size<=MAX_MEMBER, "ZIP member limit")
            total+=info.file_size
            require(total<=MAX_UNCOMPRESSED,"ZIP expanded size limit")
            if name==DASH:
                take=True
            else:
                m=re.fullmatch(rf"{SNAP}/([0-9]{{2}}-[0-9]{{3}})/(\d{{4}}-\d{{2}}-\d{{2}})\.json",name)
                require(m is not None and m[1] in ids,"Unexpected ZIP file")
                require(date.fromisoformat(m[2]).isoformat()==m[2] and m[2]<=day,"Unexpected ZIP date")
                take=m[2]==day
            if take:
                require(name not in selected,"Duplicate selected file")
                with archive.open(info) as handle:
                    data=handle.read(MAX_MEMBER+1)
                require(len(data)==info.file_size,"Member size mismatch")
                selected[name]=data
        expected={f"{SNAP}/{key}/{day}.json" for key in ids}|{DASH}
        require(set(selected)==expected,"Incomplete exact target date")
        require(sum(map(len,selected.values()))<=MAX_SELECTED,"Selected byte limit")
    return selected


def regular_path(root, rel):
    path=root
    for part in Path(rel).parts:
        path=path/part
        require(not path.is_symlink(),"Symlink in checkout/candidate")
    return path


def validate_report(item, record, reference, day):
    validate_record(item,record,{"snapshot_date":day,"hunting_season":item["hunting_season"]})
    require(report_title_matches(item,record.get("report_name_from_api")),"Report title mismatch")
    require(record.get("source")==SOURCE and record.get("source_url")==PORTAL_URL
            and record.get("report_name")=="ÄFO", "Source metadata mismatch")
    for field in ("raw_header_one","raw_header_two"):
        require(record.get(field)==reference[field],"Report header layout changed")
    columns=[x["Name"] for x in reference["raw_area_rows"][0]]
    require(all([x["Name"] for x in row]==columns for row in record["raw_area_rows"]),
            "Report row layout changed")
    row=record.get("raw_html_summa_row")
    require(isinstance(row,list) and len(row)==25 and row[0]=="Summa:","Visible summary missing/layout changed")
    require(strict_integer(row[10])==record["fallda_totalt"]
            and strict_integer(row[20])==record["avskjutningsmal_totalt"],"Visible total mismatch")
    calculated=parse_afo_api_data({"HeaderOne":record["raw_header_one"],
        "HeaderTwo":record["raw_header_two"],"TableDataFormatted":record["raw_area_rows"]},
        [{"rows":[["Registreringsnummer"],row]}])
    require(all(canonical(record.get(k))==canonical(v) for k,v in calculated.items()),
            "Raw totals or counters disagree")
    return record


def make_plan(root, selected, candidates, day=DAY, reference_day=REFERENCE_DAY):
    ids=set(candidates)
    expected={f"{SNAP}/{key}/{day}.json" for key in ids}|{DASH}
    require(set(selected)==expected,"Incomplete target scope")
    records=[]
    for key in sorted(ids):
        name=f"{SNAP}/{key}/{day}.json"
        reference=regular_path(root,f"data/{SNAP}/{key}/{reference_day}.json")
        records.append(validate_report(candidates[key],strict_json(selected[name]),
                                      strict_json(reference.read_bytes()),day))
    dashboard=strict_json(selected[DASH])
    with tempfile.TemporaryDirectory() as temp:
        _, rebuilt=archive_complete_batch(records,Path(temp)/SNAP,
                                         records[0]["hunting_season"],ids,day)
    require(canonical(dashboard)==canonical(rebuilt),"Dashboard does not match reconstructed batch")
    current=regular_path(root,"data/"+DASH)
    current_raw=current.read_bytes()
    current_day=strict_json(current_raw)["snapshot_date"]
    require(date.fromisoformat(current_day).isoformat()==current_day,"Invalid current dashboard date")
    target=regular_path(root,"data/"+SNAP)
    already={p.parent.name for p in target.glob(f"*/{day}.json")}
    require(already<=ids,"Unexpected target-date file already in checkout")
    missing={}
    for name in sorted(expected-{DASH}):
        path=regular_path(root,"data/"+name)
        if path.exists():
            require(path.is_file() and path.read_bytes()==selected[name],"Immutable target conflict")
        else:
            missing["data/"+name]=selected[name]
    if current_day==day:
        require(current_raw==selected[DASH],"Same-date dashboard conflict")
    elif current_day<day:
        missing["data/"+DASH]=selected[DASH]
    receipt={"status":"REVIEW_CANDIDATE_ONLY","day":day,"afo":len(records),
             "ajo":sum(r["source_row_count"] for r in records),
             "existing_dashboard_date":current_day,"dashboard_action":
                 "advance" if current_day<day else "preserve",
             "missing_snapshots":sum(k!="data/"+DASH for k in missing),
             "candidate_files":{k:sha(v) for k,v in sorted(missing.items())},
             "portal_requests":0,"production_write":False,"deletion_events":0,
             "historical_alerts":0}
    return receipt,missing


def prepare(root, zip_path, out, approved_head):
    require(re.fullmatch(r"[a-f0-9]{40}",approved_head) is not None,"Invalid approved head")
    require(not out.exists() and not out.resolve().is_relative_to(root.resolve()),
            "Output must be new and outside checkout")
    scope=review_scope(
        *((root/p).read_bytes() for p in (CAT,META,ROSTER,EVIDENCE)))
    candidates={x["afo_id"]:x for x in scope["candidates"]}
    require(len(candidates)==129 and sum(len(x["expected_ajo_ids"]) for x in candidates.values())==3237,
            "Retained roster not exact")
    selected=read_zip(zip_path,set(candidates))
    receipt,missing=make_plan(root,selected,candidates)
    receipt.update(approved_head=approved_head,source_head=SOURCE_HEAD,run_id=RUN,
                   artifact_id=ARTIFACT,archive_sha256=ZIP_SHA,
                   catalogue_sha256=scope["catalogue_sha256"])
    out.mkdir()
    for rel,raw in missing.items():
        dest=out/rel
        dest.parent.mkdir(parents=True,exist_ok=True)
        dest.write_bytes(raw)
    (out/"receipt.json").write_text(json.dumps(receipt,sort_keys=True,indent=2)+"\n")
    return receipt



def apply_candidate(root, candidate, approved_head, receipt_sha):
    """Apply only a receipt-bound review candidate to an exact fresh checkout.

    No Git operations here. The caller must enforce approved HEAD and create a
    separate review branch, never publish directly to main.
    """
    receipt_raw=regular_path(candidate,"receipt.json").read_bytes()
    require(sha(receipt_raw)==receipt_sha,"Candidate receipt digest mismatch")
    receipt=strict_json(receipt_raw)
    for k,v in {"status":"REVIEW_CANDIDATE_ONLY","day":DAY,"afo":129,"ajo":3237,
                "approved_head":approved_head,"source_head":SOURCE_HEAD,
                "run_id":RUN,"artifact_id":ARTIFACT,"archive_sha256":ZIP_SHA,
                "portal_requests":0,"production_write":False}.items():
        require(receipt.get(k)==v,"Candidate provenance mismatch")
    files=receipt["candidate_files"]
    require(isinstance(files,dict) and len(files)<=130,"Unexpected candidate count")
    scope=review_scope(*((root/p).read_bytes() for p in (CAT,META,ROSTER,EVIDENCE)))
    ids={x["afo_id"] for x in scope["candidates"]}
    allowed={f"data/{SNAP}/{x}/{DAY}.json" for x in ids}|{"data/"+DASH}
    require(set(files)<=allowed and receipt["missing_snapshots"]==len(set(files)-{"data/"+DASH}),
            "Candidate path scope mismatch")
    actual=set()
    for path in candidate.rglob("*"):
        require(not path.is_symlink(),"Candidate symlink")
        if path.is_file():
            actual.add(path.relative_to(candidate).as_posix())
    require(actual==set(files)|{"receipt.json"},"Unexpected candidate files")
    current=regular_path(root,"data/"+DASH)
    current_day=strict_json(current.read_bytes())["snapshot_date"]
    require(current_day==receipt["existing_dashboard_date"],"Checkout dashboard changed")
    payload={}
    for rel,expected in files.items():
        raw=regular_path(candidate,rel).read_bytes()
        require(len(raw)<=MAX_MEMBER and sha(raw)==expected,"Candidate bytes mismatch")
        dest=regular_path(root,rel)
        if rel=="data/"+DASH:
            require(current_day<DAY and strict_json(raw)["snapshot_date"]==DAY,"Dashboard regression")
        else:
            require(not dest.exists(),"Target file now exists")
        payload[rel]=raw
    require(sum(map(len,payload.values()))<=MAX_SELECTED,"Candidate byte cap")
    # All checks before writing. Isolated checkout only.
    for rel,raw in payload.items():
        dest=regular_path(root,rel)
        dest.parent.mkdir(parents=True,exist_ok=True)
        if rel=="data/"+DASH:
            dest.write_bytes(raw)
        else:
            with dest.open("xb") as f: f.write(raw)
    return sorted(payload)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--root",type=Path,required=True)
    parser.add_argument("--zip",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--approved-head",required=True)
    args=parser.parse_args()
    print(json.dumps(prepare(args.root,args.zip,args.out,args.approved_head),sort_keys=True))


if __name__=="__main__":
    main()

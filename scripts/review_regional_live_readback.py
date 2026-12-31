"""Inspect pinned actual stored 30-area report metadata; no portal requests."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import tempfile
import zipfile

from scripts.area_identity import enrich_candidates
from scripts.plan_regional_expansion_r4 import (
    ARTIFACT,RUN,SOURCE_HEAD,ZIP_BYTES,ZIP_SHA,SELECTOR_DAY,REG,
    extract_selector,verify_selector,partition,
)
from scripts.review_regional_report4_retained import member
from scripts.regional_report4_contract import strict_json
from scripts.regional_live_readback_r5b3 import assess_retained,make_nomination


def review(root,path):
    if path.stat().st_size!=ZIP_BYTES or hashlib.sha256(path.read_bytes()).hexdigest()!=ZIP_SHA:
        raise ValueError("retained ZIP digest differs")
    with tempfile.TemporaryDirectory() as tmp:
        selector=extract_selector(path,Path(tmp))
        verify_selector(selector)
        registry=root/REG
        candidates=enrich_candidates(partition(selector)[0],registry)
        if len(candidates)!=30:raise ValueError("scope differs")
        prefix="out/geographic-pilot/"
        records=[]
        with zipfile.ZipFile(path) as z:
            selected=strict_json(member(z,prefix+"selected_candidates.json",1_000_000))
            summary=strict_json(member(z,prefix+"pilot_summary.json",1_000_000))
            results={r["area_id"]:r for r in summary["results"]}
            if (selected["candidates"]!=candidates or len(summary["results"])!=30
                    or set(results)!={c["area_portal_id"] for c in candidates}
                    or summary["candidate_count"]!=30 or summary["failure_count"]!=0
                    or summary["portal_selection_success_count"]!=30):
                raise ValueError("retained summary differs")
            for c in candidates:
                pid=c["area_portal_id"]
                files=[x.filename for x in z.infolist() if x.filename.startswith(prefix)
                       and x.filename.endswith(f"-{pid}/download-report.json")]
                if len(files)!=1 or results[pid]["portal_selection_success"] is not True:
                    raise ValueError("missing successful retained area")
                raw=member(z,files[0],2_000_000)
                r=strict_json(raw);name=r.get("data_csv")
                if not isinstance(name,str) or Path(name).name!=name or "\\" in name:
                    raise ValueError("unsafe CSV member")
                data=member(z,files[0].rsplit("/",1)[0]+"/"+name,100_000)
                records.append((c,assess_retained(c,SELECTOR_DAY,raw,data)))
        eligible=sum(x["eligible_for_nomination"] for _,x in records)
        reasons=Counter(reason for _,x in records for reason in x["reasons"])
        kinds=Counter()
        for _,x in records:kinds.update(x["request_kinds"])
        counts=[x["request_count"] for _,x in records if x["request_count"] is not None]
        nomination=make_nomination(records,selector_sha=hashlib.sha256(selector.read_bytes()).hexdigest(),
                                   registry_sha=hashlib.sha256(registry.read_bytes()).hexdigest(),
                                   source_revision=SOURCE_HEAD,artifact_sha=ZIP_SHA)
        return {"status":"RETAINED_READBACK_PASS" if eligible==30 else "RETAINED_READBACK_HOLD",
                "source_run":RUN,"source_artifact":ARTIFACT,"retained_count":30,
                "eligible":eligible,"hold_count":30-eligible,"hold_reasons":dict(reasons),
                "request_count_histogram":dict(Counter(str(x) for x in counts)),
                "request_count_total":sum(counts),"request_kind_counts":dict(kinds),
                "report_request_histogram":dict(Counter(str(x["report_requests"]) for _,x in records)),
                "report_response_histogram":dict(Counter(str(x["report_responses"]) for _,x in records)),
                "nomination":nomination,"live_source_requests":0,"production_writes":0,
                "causality_qualified":False,"empty_qualified":False,"activation_allowed":False}


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,default=Path("."))
    p.add_argument("--artifact",type=Path,required=True)
    a=p.parse_args()
    print(json.dumps(review(a.root,a.artifact),sort_keys=True))
    # A faithfully reported HOLD is review evidence, not an execution failure.

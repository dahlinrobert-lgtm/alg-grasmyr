"""Read-only review of the pinned prior 30-area report artifact."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import tempfile
import zipfile

from scripts.area_identity import enrich_candidates
from scripts.plan_regional_expansion_r4 import (
    ARTIFACT, RUN, ZIP_BYTES, ZIP_SHA, SELECTOR_DAY, REG,
    extract_selector, verify_selector, partition,
)
from scripts.regional_report4_contract import assess, strict_json, current_collector_click_envelope


def member(z, name, cap):
    matches=[x for x in z.infolist() if x.filename==name]
    if len(matches)!=1 or matches[0].is_dir() or matches[0].file_size>cap:
        raise ValueError("invalid retained member")
    raw=z.read(matches[0])
    if len(raw)!=matches[0].file_size:
        raise ValueError("member size differs")
    return raw


def review(root, path):
    if path.stat().st_size != ZIP_BYTES or hashlib.sha256(path.read_bytes()).hexdigest()!=ZIP_SHA:
        raise ValueError("retained ZIP digest differs")
    with tempfile.TemporaryDirectory() as tmp:
        selector=extract_selector(path,Path(tmp))
        verify_selector(selector)
        candidates=enrich_candidates(partition(selector)[0],root/REG)
        if len(candidates)!=30:
            raise ValueError("scope differs")
        prefix="out/geographic-pilot/"
        outcomes=[]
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
                r=strict_json(raw)
                name=r.get("data_csv")
                if not isinstance(name,str) or Path(name).name!=name or "\\" in name:
                    raise ValueError("unsafe CSV member")
                data=member(z,files[0].rsplit("/",1)[0]+"/"+name,100_000)
                # Existing pilot sets success only on process exit 0 and exact selected ID.
                outcomes.append(assess(c,SELECTOR_DAY,raw,data,exit_code=0,reserved_clicks=3))
        statuses=Counter(x["status"] for x in outcomes)
        return {"status":"RETAINED_DATA_PARITY_PASS" if statuses=={"DATA_ROWS":30} else "RETAINED_REVIEW_HOLD",
                "source_run":RUN,"source_artifact":ARTIFACT,"retained_count":len(outcomes),
                "outcomes":dict(statuses),"reasons":dict(Counter(x["reason"] for x in outcomes)),
                "attempt_histogram":dict(Counter(str(x["observed_click_attempts"]) for x in outcomes)),
                "source_requests":0,"production_writes":0,"one_click_launch":current_collector_click_envelope(1),
                "explicit_empty_qualified":False,"activation_allowed":False}

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,default=Path("."))
    p.add_argument("--artifact",type=Path,required=True)
    a=p.parse_args()
    receipt=review(a.root,a.artifact)
    print(json.dumps(receipt,sort_keys=True))
    raise SystemExit(0 if receipt["status"]=="RETAINED_DATA_PARITY_PASS" else 1)

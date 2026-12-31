"""Read-only pinned historical plan loader; no source or output data."""
from pathlib import Path
import zipfile

from scripts import regional_checkpoint_r5 as r5
from scripts.regional_portal_probe_r5b import candidate_bound,exact_limits,AREA
from scripts.regional_metered_ui_r5b3 import PROPOSAL_SHA
from scripts.review_regional_live_readback import review
from scripts.review_regional_report4_retained import member
from scripts.regional_report4_contract import strict_json


def retained_plan(root,artifact):
    prior=review(root,artifact)
    r5.require(prior["status"]=="RETAINED_READBACK_PASS"
               and prior["nomination"]["proposal_sha256"]==PROPOSAL_SHA,"nomination changed")
    with zipfile.ZipFile(artifact) as z:
        selected=strict_json(member(z,"out/geographic-pilot/selected_candidates.json",1_000_000))
        matches=[c for c in selected["candidates"] if c.get("area_portal_id")==AREA]
        r5.require(len(matches)==1 and candidate_bound(matches[0]),"candidate drift")
        names=[x.filename for x in z.infolist() if x.filename.startswith("out/geographic-pilot/")
               and x.filename.endswith("-716238/download-report.json")]
        r5.require(len(names)==1,"missing exact report")
        record=strict_json(member(z,names[0],2_000_000))
    exact_limits(record["request_metadata"])
    return matches[0],record["request_metadata"]


if __name__=="__main__":
    import argparse
    import json
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,default=Path("."))
    p.add_argument("--artifact",type=Path,required=True)
    a=p.parse_args()
    c,req=retained_plan(a.root,a.artifact)
    print(json.dumps({"status":"EXACT_PORTAL_PLAN_PASS","area":AREA,"candidate_bound":True,
                      "requests":len(req),"one_click":True,"retries":0,"source_execution_allowed":False,
                      "activation_allowed":False},sort_keys=True))

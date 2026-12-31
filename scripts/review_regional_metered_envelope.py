"""Read-only review of exact nomination and retained path shapes, never source."""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile

from scripts.regional_metered_ui_r5b3 import (retained_envelope,signature,
    CANDIDATE_SHA,PROPOSAL_SHA)
from scripts.review_regional_live_readback import review
from scripts.review_regional_report4_retained import member
from scripts.regional_report4_contract import strict_json
from scripts import regional_checkpoint_r5 as r5


def envelope(root,artifact):
    prior=review(root,artifact)
    r5.require(prior["status"]=="RETAINED_READBACK_PASS","prior_review_hold")
    nominate=prior["nomination"]
    p=nominate["proposal"]
    r5.require(nominate["proposal_sha256"]==PROPOSAL_SHA
               and p["candidate_sha256"]==CANDIDATE_SHA and p["area_id"]=="716238"
               and p["area_uid"]=="ALG-AREA-000023","nomination_changed")
    with zipfile.ZipFile(artifact) as z:
        names=[x.filename for x in z.infolist() if x.filename.startswith("out/geographic-pilot/")
               and x.filename.endswith("-716238/download-report.json")]
        r5.require(len(names)==1,"missing_exact_report")
        record=strict_json(member(z,names[0],2_000_000))
    try:
        shapes=retained_envelope(record["request_metadata"])
    except (ValueError,TypeError,KeyError):
        return {"status":"SHAPE_HOLD","activation_allowed":False,"source_execution_allowed":False}
    hashes={signature(s):n for s,n in shapes.items()}
    return {"status":"RETAINED_SHAPES_PASS","proposal_sha256":PROPOSAL_SHA,
            "unique_shapes":len(shapes),"total_requests":sum(shapes.values()),
            "shape_counts":hashes,"shape_digest":r5.digest(r5.canonical(hashes)),
            "query_values_retained":False,"source_execution_allowed":False,
            "activation_allowed":False,"redirect_transport_qualified":False}


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,default=Path("."))
    p.add_argument("--artifact",type=Path,required=True)
    a=p.parse_args()
    print(json.dumps(envelope(a.root,a.artifact),sort_keys=True))

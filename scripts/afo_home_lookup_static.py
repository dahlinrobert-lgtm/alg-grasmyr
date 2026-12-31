"""N4c.2b3c2b: static lexical corroboration of the fourth denied field.

No new transport: inspect only already admitted static bytes and the three
already aborted JSON requests. Lexical proximity is not proof of executable
code, parameter semantics, endpoint purpose or transport authority.
"""
from __future__ import annotations

import json
import os
import re

from . import afo_home_lookup_review as review
from . import afo_home_request_shape as q
from . import afo_home_action_metadata as m
from . import afo_real_report3_review as scope
from . import afo_season_metadata as s

CONFIRM = "N4C-REPORT3-DENIED-LOOKUP-STATIC-ONCE"
KNOWN = {"AfoId": "INTEGER", "HuntingSeasonStart": "EXACT_OBSERVED_SEASON",
         "HuntingSeasonEnd": "EXACT_OBSERVED_SEASON"}
# Deliberately separate from original semantic vocabulary. An opaque, invalid
# or sensitive-like identifier may never be emitted even with static evidence.
SENSITIVE = re.compile(q.SENSITIVE.pattern + r"|csrf|xsrf|nonce|signature|ticket|jwt|login|account|private|security|access|refresh|salt|hash|pin|mail|bearer", re.I)
PROP = re.compile(rb"""(?:^|[,{])\s*(?:([A-Za-z][A-Za-z_]{0,47})|(['"])([A-Za-z][A-Za-z_]{0,47})\2)\s*:""")
ANCHOR = re.compile(rb"(?<![A-Za-z0-9_])AfoId(?![A-Za-z0-9_])")
WINDOW = 1024
MAX_WINDOWS = 32
MAX_CANDIDATES = 64
MAX_PROPERTY_MATCHES = 64
FLAT_KINDS = {"NULL","BOOLEAN","INTEGER","NUMBER","INTEGER_STRING","BOOLEAN_STRING",
              "EMPTY_STRING","EXACT_OBSERVED_SEASON","OTHER_SEASON_SHAPE","OTHER_TEXT"}


def safe_name(name):
    return isinstance(name,str) and q.FIELD.fullmatch(name) is not None and not SENSITIVE.search(name)


class StaticBudget(m.ActionBudget):
    """Reuse exact fetch guard; inspect a bounded subset of admitted bytes."""
    def __init__(self, clock=s.time.monotonic):
        super().__init__(clock)
        self.candidates = {}
        self.windows = 0
        self.static_overflow = False

    def remember_body(self, body, resource):
        super().remember_body(body,resource)
        if resource not in {"document","script"} or self.static_overflow:
            return
        sha = None
        for anchor in ANCHOR.finditer(body):
            self.windows += 1
            if self.windows > MAX_WINDOWS:
                self.stop_static()
                return
            start=max(0,anchor.start()-WINDOW)
            window=body[start:anchor.end()+WINDOW]
            matches=list(PROP.finditer(window))
            if len(matches)>MAX_PROPERTY_MATCHES:
                self.stop_static()
                return
            names={(m.group(1) or m.group(3)).decode("ascii") for m in matches}
            if not set(KNOWN)<=names:
                continue
            for name in sorted(names-set(KNOWN)):
                if not safe_name(name):
                    continue
                if name not in self.candidates and len(self.candidates)>=MAX_CANDIDATES:
                    self.stop_static()
                    return
                if sha is None:
                    sha=s.digest(body)
                self.candidates.setdefault(name,{"resource":resource,"body_sha256":sha})

    def stop_static(self):
        self.candidates.clear()
        self.static_overflow=True


def inspect_unknown(header, body):
    """First enforce the existing decoder and the exact prior partial pattern."""
    prior=q.shape(header,body)
    known={x["name"]:x["value_kind"] for x in prior["fields"]}
    if (prior.get("media_type")!=q.JSON or prior.get("field_count")!=4
            or prior.get("unknown_field_count")!=1 or prior.get("structured_field_count")!=0
            or prior.get("reason")!="REDACTED_OR_STRUCTURED_FIELDS" or known!=KNOWN):
        return prior,("PRIOR_SHAPE_CHANGED",None,None)
    # q.shape already rejected malformed/duplicate/nonfinite/oversize JSON.
    data=json.loads(body)
    names=set(data)-set(KNOWN)
    if len(names)!=1:
        return prior,("PRIOR_SHAPE_CHANGED",None,None)
    name=names.pop()
    if not q.FIELD.fullmatch(name):
        return prior,("NAME_GRAMMAR_REJECTED",None,None)
    if SENSITIVE.search(name):
        return prior,("SENSITIVE_NAME_REDACTED",None,None)
    kind=q.kind(data[name])
    if kind not in FLAT_KINDS:
        return prior,("STRUCTURED_FIELD_REDACTED",None,None)
    return prior,("CONVENTIONAL_FLAT_NAME",name,kind)


class StaticObserver(q.ShapeObserver):
    def __init__(self):
        super().__init__()
        self.pending=[]

    def capture(self,req,stage):
        if len(self.rows)>=len(q.d.STAGES):
            self.overflow=True
            return
        if stage not in q.d.STAGES or req.method!="POST" or req.resource_type!="xhr" or req.url!=q.EXACT_URL:
            self.rows.append({"stage":stage,"shape_status":"HOLD","reason":"UNEXPECTED_ROUTE"})
            return
        try:
            row,extra=inspect_unknown(req.header_value("content-type"),req.post_data_buffer)
        except Exception:
            row={"shape_status":"HOLD","reason":"SCHEMA_CAPTURE_ERROR"}
            extra=("CAPTURE_ERROR",None,None)
        self.rows.append(dict(row,stage=stage,transmitted=False))
        self.pending.append((stage,*extra))


def precheck(env,at):
    if env.get("N4C_SEASON_CONFIRMATION")!=CONFIRM:
        raise ValueError("Separate static corroboration owner confirmation required")
    prev,roster,digest=q.precheck(dict(env,N4C_SEASON_CONFIRMATION=q.CONFIRM),at)
    pinned=review.review(*(p.read_bytes() for p in (s.CAT,s.META,s.ROSTER,scope.EVIDENCE,q.EVIDENCE,review.EVIDENCE)))
    if pinned["roster_sha256"]!=roster or pinned["candidate_sha256"]!=prev["candidate_sha256"]:
        raise ValueError("Historical shape scope changed")
    return prev,roster,digest


def result(budget,observer,exc,roster,receipt,at,env,previous):
    out=q.result(budget,observer,exc,roster,receipt,at,env,previous)
    out.update({"fourth_field_status":"HOLD","fourth_field_observation":None,
                "fourth_field_reason":"PRIOR_PATTERN_REQUIRED",
                "prior_shape_run_id":review.RUN,"prior_shape_sha256":review.EVIDENCE_SHA256,
                "parameter_semantics_verified":False,"response_schema_verified":False})
    # Never publish a newly recognized fourth field via the old result path.
    out["request_shape_observations"]=[]
    out["request_shape_status"]="HOLD"
    if (out["action_diagnostic_status"]!="ENDPOINT_ACTIONS_OBSERVED_ONLY"
            or observer.overflow or len(observer.pending)!=3 or len(observer.rows)!=3
            or sorted(x[0] for x in observer.pending)!=sorted(q.d.STAGES)
            or any(row.get("field_count")!=4 or row.get("unknown_field_count")!=1
                   or {x["name"]:x["value_kind"] for x in row.get("fields",[])}!=KNOWN
                   for row in observer.rows)):
        return out
    statuses={x[1] for x in observer.pending}
    if statuses!={"CONVENTIONAL_FLAT_NAME"}:
        out["fourth_field_reason"]=next(iter(statuses)) if len(statuses)==1 else "INCONSISTENT_REJECTION"
        return out
    pairs={(x[2],x[3]) for x in observer.pending}
    if len(pairs)!=1:
        out["fourth_field_reason"]="INCONSISTENT_FOURTH_FIELD"
        return out
    name,kind=pairs.pop()
    if not safe_name(name) or kind not in FLAT_KINDS:
        return out
    if budget.static_overflow:
        out["fourth_field_reason"]="STATIC_LIMIT"
        return out
    witness=budget.candidates.get(name)
    if witness is None:
        out["fourth_field_reason"]="NO_STATIC_CORROBORATION"
        return out
    out.update({"fourth_field_status":"FOURTH_FIELD_STATIC_CORROBORATED_ONLY",
                "fourth_field_reason":"NONE",
                "fourth_field_observation":{"name":name,"value_kind":kind,
                 "static_witness":witness,"observation_count":3,"transmitted":False}})
    return out


def main():
    previous,roster,receipt=precheck(os.environ,s.now_utc())
    budget=StaticBudget()
    observer=StaticObserver()
    try:
        s.observe(budget,on_denied_request=observer.capture)
    except Exception as exc:
        out=result(budget,observer,exc,roster,receipt,s.now_utc(),os.environ,previous)
    else:
        out={"status":"HOLD","fourth_field_status":"HOLD","fourth_field_reason":"EXPECTED_DENIALS_NOT_OBSERVED",
             "national_collection_authorized":False,"transport_qualified":False}
    print(json.dumps(out))
    if out["fourth_field_status"]!="FOURTH_FIELD_STATIC_CORROBORATED_ONLY":
        raise SystemExit(1)


if __name__=="__main__":
    try:
        main()
    except Exception:
        print(json.dumps({"status":"HOLD","fourth_field_status":"HOLD","fourth_field_reason":"PRECHECK_FAILED",
                          "national_collection_authorized":False,"transport_qualified":False}))
        raise SystemExit(1)

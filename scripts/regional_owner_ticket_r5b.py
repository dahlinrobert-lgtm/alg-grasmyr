"""R5b.3f inert one-shot contract; no source transport or authorization.

The caller supplies simulated owner/runtime context and independent digest pins.
No signature, GitHub identity or cross-host authority is established here.
Only a fixture review can be consumed; live tickets are deliberately rejected.
"""
from __future__ import annotations

import os
import re
import stat

from scripts import regional_checkpoint_r5 as r5
from scripts import regional_portal_probe_r5b as portal
from scripts import regional_metered_ui_r5b3 as meter

OWNER = "dahlinrobert-lgtm"
REPO = OWNER + "/alg-grasmyr"
WORKFLOW = ".github/workflows/regional-report4-owner-once.yml"  # proposed, not installed
CONFIRMATION = "R5B-REPORT4-ONE-AREA-FIXTURE-ONLY"
MODE = "FIXTURE_REHEARSAL_ONLY"
MAX_WINDOW_MS = 300_000
MAX_ATTEMPT_MS = 60_000
MAX_PACKET = 8192
PRIOR_HEAD = "0b7a714a2089148ba2e7e2e71ae40de7b87dbbe3"
PRIOR_RUN = 53050993934
ARTIFACT_SHA = "5e7b5358f378116df42e3ea47aacb21a30e018d9e79e318f5b4128bb62bb55b0"
DIGEST_FIELDS = ("workflow_sha256","runner_sha256","containment_sha256","custody_sha256","policy_sha256")
FLAGS = {"source_execution_allowed":False,"activation_allowed":False,"publication_allowed":False}


def require(ok, message):
    r5.require(ok,message)


def hexstr(v,n):
    return isinstance(v,str) and re.fullmatch(r"[a-f0-9]{%d}"%n,v) is not None


def millis(v):
    return type(v) is int and 0<=v<=2**53-1


def same(a,b):
    # JSON equality without Python bool/int equivalence.
    return r5.canonical(a)==r5.canonical(b)


def scope():
    return {"repository":REPO,"workflow_path":WORKFLOW,"mode":MODE,
            "report":"4","season":r5.SEASON,"boundary":"current",
            "area_id":portal.AREA,"area_uid":portal.UID,
            "candidate_sha256":meter.CANDIDATE_SHA,"proposal_sha256":meter.PROPOSAL_SHA,
            "shape_sha256":portal.SHAPE_DIGEST,"retained_artifact_sha256":ARTIFACT_SHA,
            "prior_fixture_head":PRIOR_HEAD,"prior_fixture_run":PRIOR_RUN,
            "areas":1,"clicks":1,"retries":0,"max_requests":30,
            "max_attempt_ms":MAX_ATTEMPT_MS,"raw_upload":False,**FLAGS}


def packet(raw):
    require(isinstance(raw,bytes) and 0<len(raw)<=MAX_PACKET,"bounded packet")
    obj=r5.read_json(raw)
    require(isinstance(obj,dict) and r5.canonical(obj)==raw,"canonical object required")
    return obj


def review(ticket_raw,ctx,now_ms):
    """Review only. Caller assertions are NOT authenticated owner evidence."""
    t=packet(ticket_raw)
    require(set(t)=={"schema","scope","ticket_id","revision","not_before_ms","not_after_ms",*DIGEST_FIELDS}
            and type(t["schema"]) is int and t["schema"]==1 and same(t["scope"],scope()),"ticket scope")
    require(hexstr(t["ticket_id"],32) and hexstr(t["revision"],40)
            and all(hexstr(t[f],64) for f in DIGEST_FIELDS),"ticket pins")
    require(all(millis(v) for v in (now_ms,t["not_before_ms"],t["not_after_ms"]))
            and 0<t["not_after_ms"]-t["not_before_ms"]<=MAX_WINDOW_MS
            and t["not_before_ms"]<=now_ms<t["not_after_ms"],"ticket window")
    expected={"repository":REPO,"event":"workflow_dispatch","ref":"refs/heads/main",
              "actor":OWNER,"triggering_actor":OWNER,"attempt":"1",
              "workflow_ref":REPO+"/"+WORKFLOW+"@refs/heads/main",
              "confirmation":CONFIRMATION,"context_mode":MODE,
              "checkout_sha":t["revision"],"approved_sha":t["revision"],"current_main_sha":t["revision"],
              "approved_ticket_sha256":r5.digest(ticket_raw),
              **{f:t[f] for f in DIGEST_FIELDS}}
    require(isinstance(ctx,dict) and set(ctx)=={*expected,"run_id"},"context fields")
    require(all(same(ctx[k],v) for k,v in expected.items()),"context mismatch")
    require(isinstance(ctx["run_id"],str) and re.fullmatch(r"[1-9][0-9]{0,19}",ctx["run_id"]),"run id")
    return {"status":"FIXTURE_REVIEW_ONLY","ticket_sha256":r5.digest(ticket_raw),
            "ticket_id":t["ticket_id"],"revision":t["revision"],"run_id":ctx["run_id"],
            "started_ms":now_ms,"deadline_ms":min(t["not_after_ms"],now_ms+MAX_ATTEMPT_MS),
            **FLAGS}


class PrivateAttempt:
    """One local trusted 0700 directory, creation-only claim and digest receipt.

    Directory and ancestors must be provisioned by trusted caller, not shared.
    Do not delete/recreate or use separate directories to infer global fencing.
    New object cannot resume a consumed attempt, even if claim is incomplete.
    """
    def __init__(self,path):
        self.fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        st=os.fstat(self.fd)
        if st.st_uid!=os.geteuid() or stat.S_IMODE(st.st_mode)!=0o700:
            os.close(self.fd);raise r5.Hold("private custody directory required")
        self.claimed=None
        self.finished=False

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd=None

    def __enter__(self):return self
    def __exit__(self,*args):self.close()

    def _create(self,name,obj):
        raw=r5.canonical(obj)
        require(len(raw)<=MAX_PACKET,"bounded custody")
        # No overwrite, no symlink following; claim remains consumed on any
        # partial write, disk error or crash. No automatic cleanup or retry.
        fd=os.open(name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=self.fd)
        with os.fdopen(fd,"wb") as file:
            file.write(raw);file.flush();os.fsync(file.fileno())
        os.fsync(self.fd)

    def _read(self,name):
        fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=self.fd)
        with os.fdopen(fd,"rb") as file:
            st=os.fstat(file.fileno())
            require(stat.S_ISREG(st.st_mode) and st.st_uid==os.geteuid()
                    and stat.S_IMODE(st.st_mode)==0o600 and st.st_nlink==1,"private custody file")
            return packet(file.read(MAX_PACKET+1))

    def claim(self,ticket_raw,ctx,now_ms):
        require(self.claimed is None and not self.finished,"one claim")
        claim=review(ticket_raw,ctx,now_ms)
        # Directory may be empty only; unexpected state is never repaired.
        require(not os.listdir(self.fd),"custody already used or uncertain")
        self._create("attempt.json",claim)
        require(same(self._read("attempt.json"),claim),"claim readback")
        self.claimed=claim
        return dict(claim)

    def finish(self,receipt,now_ms):
        require(self.claimed is not None and not self.finished,"no active claim")
        c=self.claimed
        # Any finish attempt (including malformed/expired) is terminal.
        self.finished=True
        require(millis(now_ms) and c["started_ms"]<=now_ms<c["deadline_ms"],"attempt deadline")
        require(same(self._read("attempt.json"),c),"claim changed")
        require(isinstance(receipt,dict) and set(receipt)=={"status","charges","report_charges",
                "reason","evidence_sha256",*FLAGS} and all(receipt[k] is False for k in FLAGS),"receipt schema")
        charges,reports=receipt["charges"],receipt["report_charges"]
        require(type(charges) is int and type(reports) is int and 0<=reports<=1
                and reports<=charges<=30,"receipt budget")
        passed=receipt["status"]=="COMBINED_FIXTURE_PASS"
        if passed:
            require(charges==2 and reports==1 and receipt["reason"] is None
                    and hexstr(receipt["evidence_sha256"],64),"fixture parity receipt")
        else:
            require(receipt["status"]=="HOLD" and receipt["evidence_sha256"] is None
                    and (receipt["reason"] is None or receipt["reason"] in {
                        "browser_stop","throttle","redirect","authorization","http_error",
                        "tls_verification","admission_hold","request_or_transport_uncertain",
                        "invalid_frame","reply_uncertain"}),"fixture HOLD receipt")
        result={"status":"FIXTURE_CUSTODY_PASS" if passed else "FIXTURE_CUSTODY_HOLD",
                "ticket_sha256":c["ticket_sha256"],"run_id":c["run_id"],"finished_ms":now_ms,
                "charges":charges,"report_charges":reports,
                "evidence_sha256":receipt["evidence_sha256"],**FLAGS}
        # An I/O failure is not retryable.
        self._create("receipt.json",result)
        require(same(self._read("receipt.json"),result),"receipt readback")
        return result

"""R5c.1 bounded source-wide budget/checkpoint fixture over packed lease + CAS.

Only the existing offline PackedObjects double, no SDK/credentials/source.
One fixed fixture collection (not an actual global deployment). Immutable
events, fenced head and independent handoff witness; no automatic recovery
from uncertain writes, unclean runner stop or lost lease.
"""
from __future__ import annotations

from collections import Counter
import copy
import re

from scripts import algdata_source_budget as budget
from scripts.afo_packed_cloud_candidate import PackedObjects, PREFIX, pack, unpack
from scripts.afo_recovery_checkpoint import encoded
from scripts.afo_compact_candidate import canonical, sha
from scripts.afo_durable_recovery import ZERO

COLLECTION="compact-fixture-regional-budget-r5c1"
MAX_EVENTS=256
MAX_SESSIONS=3
GRANT=2000
AREAS={"fixture-ajo-01":"report4","fixture-ajo-02":"report4",
       "fixture-afo-01":"report3","fixture-other-01":"other",
       "fixture-discovery-01":"discovery","fixture-connect-01":"connectivity"}
FLAGS={"source_execution_allowed":False,"activation_allowed":False,"publication_allowed":False}


def require(ok, message):
    if not ok:raise ValueError(message)


def hexstr(v,n=64):
    return isinstance(v,str) and re.fullmatch(r"[a-f0-9]{%d}"%n,v) is not None


def identifier(v):
    return isinstance(v,str) and re.fullmatch(r"[A-Za-z0-9_-]{1,128}",v) is not None


def same(a,b):
    return encoded(a)==encoded(b)


class State:
    """Deterministic replay; every charged request survives failures/handoffs."""
    def __init__(self,policy):
        require(isinstance(policy,budget.Policy),"explicit policy")
        self.policy=policy
        self.last=None
        self.charges=[]
        self.ids=set()
        self.tickets=set()
        self.ticket_digests=set()
        self.active=None
        self.areas={}
        self.hold=None

    def time(self,now):
        require(budget.integer(now) and (self.last is None or now>=self.last),"clock regression")
        self.last=now

    def counts(self,now):
        return {name:sum(now-width<t<=now for t,*_ in self.charges)
                for name,width in budget.WINDOWS}

    def room(self,now):
        counts=self.counts(now)
        waits=[now]
        for name,width in budget.WINDOWS:
            if counts[name]>=getattr(self.policy,name):
                active=[t for t,*_ in self.charges if now-width<t<=now]
                waits.append(active[counts[name]-getattr(self.policy,name)]+width)
        return counts,max(waits)

    def apply(self,e):
        require(isinstance(e,dict) and set(e)=={"op","at","data"} and isinstance(e["data"],dict),"event schema")
        op,now,d=e["op"],e["at"],e["data"]
        self.time(now)
        if op=="tick":
            require(d=={},"tick schema")
            return
        if op=="hold":
            require(set(d)=={"reason"} and d["reason"] in budget.HOLD_REASONS and self.hold is None,"hold schema")
            self.hold=d["reason"]
            if self.active:
                self.areas[self.active["area"]]["status"]="uncertain"
                self.active=None
            return
        require(self.hold is None,"global HOLD")
        if op=="claim":
            require(set(d)=={"area","lane","ticket_id","ticket_sha256","run_id","start_ms","end_ms","cap","retry_of","review_sha256"}
                    and d["area"] in AREAS and d["lane"]==AREAS[d["area"]] and self.active is None
                    and hexstr(d["ticket_id"],32) and d["ticket_id"] not in self.tickets
                    and hexstr(d["ticket_sha256"]) and d["ticket_sha256"] not in self.ticket_digests
                    and identifier(d["run_id"]) and type(d["cap"]) is int and 1<=d["cap"]<=30,"claim scope")
            w=budget.Window(d["start_ms"],d["end_ms"])
            require(w.start_ms<=now<w.end_ms,"claim window")
            prior=self.areas.get(d["area"])
            if prior is None:
                require(d["retry_of"] is None and d["review_sha256"] is None,"unneeded retry")
                attempt=1
            else:
                require(prior["status"]=="failed_reviewed" and prior["attempt"]==1
                        and hexstr(d["retry_of"]) and d["retry_of"]==prior["evidence_sha256"]
                        and hexstr(d["review_sha256"]) and d["review_sha256"]!=d["retry_of"],
                        "completed, uncertain or unreviewed area")
                attempt=2
            self.tickets.add(d["ticket_id"]);self.ticket_digests.add(d["ticket_sha256"])
            self.areas[d["area"]]={"status":"inflight","attempt":attempt,"evidence_sha256":None}
            self.active={**d,"count":0,"reports":0}
            return
        a=self.active
        require(a is not None,"no active attempt")
        if op=="charge":
            require(set(d)=={"ticket_id","request_id","lane","kind"} and d["ticket_id"]==a["ticket_id"]
                    and identifier(d["request_id"]) and (a["ticket_id"],d["request_id"]) not in self.ids
                    and d["lane"]==a["lane"] and d["kind"] in {"report","auxiliary"}
                    and a["start_ms"]<=now<a["end_ms"] and a["count"]<a["cap"],"request scope")
            require(d["kind"]!="report" or (a["lane"] in {"report3","report4"} and a["reports"]==0),"report cap")
            _,when=self.room(now)
            require(when==now,"rolling capacity")
            self.charges.append((now,d["lane"],d["kind"]))
            self.ids.add((a["ticket_id"],d["request_id"]))
            a["count"]+=1;a["reports"]+=int(d["kind"]=="report")
            return
        require(op=="finish" and set(d)=={"ticket_id","status","evidence_sha256"}
                and d["ticket_id"]==a["ticket_id"] and d["status"] in {"complete","failed_reviewed"}
                and hexstr(d["evidence_sha256"]) and a["start_ms"]<=now<a["end_ms"]
                and a["count"]>0,"finish scope")
        if d["status"]=="complete":
            require(a["reports"]==int(a["lane"] in {"report3","report4"}),"report evidence")
        self.areas[a["area"]].update(status=d["status"],evidence_sha256=d["evidence_sha256"])
        self.active=None


class SharedFixture:
    """Existing packed object seam: create/read/lease/ETag CAS, exact witness."""
    def __init__(self,objects,policy,*,initialize=False,expected_head=None):
        require(type(objects) is PackedObjects and objects.prefix==PREFIX+COLLECTION+"/"
                and objects.limit==GRANT,"exact offline object fixture/grant")
        self.objects=objects
        self.state=State(policy)
        self.basis=sha(encoded({"schema":"regional_shared_budget_fixture_v1","collection":COLLECTION,
                                "policy":policy.canonical(),"areas":AREAS,**FLAGS}))
        self.closed=False
        self.broken=False
        if initialize:
            require(expected_head is None,"new head only")
            objects.create("head.json",encoded(self._head(0,ZERO,0)))
        else:
            require(hexstr(expected_head),"independent handoff witness required")
        self.lease=objects.acquire()
        # Any constructor failure after acquisition retains the infinite lease.
        self.head,self.etag=self._read()
        if initialize:require(same(self.head,self._head(0,ZERO,0)),"nonempty head")
        else:require(self.witness==expected_head and self.head["sessions"]>0,"handoff mismatch")
        require(self.head["sessions"]<MAX_SESSIONS,"session grant exhausted")
        self._restore()
        require(self.state.active is None,"uncertain active attempt; no resume")
        self._cas(self._head(self.head["generation"],self.head["hash"],self.head["sessions"]+1))

    def _head(self,n,h,sessions):
        return {"schema":"regional_shared_budget_fixture_v1","basis":self.basis,
                "generation":n,"hash":h,"sessions":sessions,"reserved_ops":sessions*GRANT,**FLAGS}

    @property
    def witness(self):return sha(encoded(self.head))

    def _read(self):
        raw,tag=self.objects.read("head.json")
        h=canonical(raw)
        n,token,sessions=h["generation"],h["hash"],h["sessions"]
        require(type(n) is int and 0<=n<=MAX_EVENTS and hexstr(token) and (n==0)==(token==ZERO)
                and type(sessions) is int and 0<=sessions<=MAX_SESSIONS
                and same(h,self._head(n,token,sessions)),"head schema")
        return h,tag

    def _restore(self):
        token=self.head["hash"]
        events=[]
        for n in range(self.head["generation"],0,-1):
            raw,_=self.objects.read("packs/"+token+".bin")
            require(sha(raw)==token,"pack digest")
            e=unpack(raw)
            require(set(e)=={"basis","generation","previous","event"}
                    and e["basis"]==self.basis and type(e["generation"]) is int
                    and e["generation"]==n and hexstr(e["previous"]),"pack chain")
            events.append(e["event"])
            token=e["previous"]
        require(token==ZERO,"chain origin")
        for e in reversed(events):self.state.apply(e)

    def _cas(self,h):
        self.objects.cas(encoded(h),self.etag,self.lease)
        actual,tag=self._read()
        require(same(actual,h),"head commit readback")
        self.head,self.etag=actual,tag

    def guard(self):
        require(not self.closed and not self.broken,"inactive writer")
        try:
            self.objects.renew(self.lease)
            h,tag=self._read()
            require(same(h,self.head) and tag==self.etag,"fence changed")
        except Exception:
            self.broken=True
            raise

    def _append(self,op,now,data):
        require(not self.closed and not self.broken,"inactive writer")
        # Reserve guard+append+readback+guard and ability to release.
        require(self.objects.operations+11<=self.objects.limit
                and self.head["generation"]<MAX_EVENTS,"fixture grant exhausted")
        if self.state.last is not None and budget.integer(now) and now<self.state.last:
            if self.state.hold is None:self._append("hold",self.state.last,{"reason":"clock_uncertain"})
            raise ValueError("clock regression HOLD")
        e={"op":op,"at":now,"data":data}
        future=copy.deepcopy(self.state)
        future.apply(e)
        n=self.head["generation"]+1
        raw=pack({"basis":self.basis,"generation":n,"previous":self.head["hash"],"event":e})
        h=sha(raw);key="packs/"+h+".bin"
        try:
            self.guard()
            self.objects.create(key,raw)
            require(self.objects.read(key)[0]==raw,"immutable pack readback")
            self._cas(self._head(n,h,self.head["sessions"]))
            self.guard()  # return no charge until committed and fence rechecked
        except Exception:
            self.broken=True
            raise
        self.state=future

    def claim(self,now,window,*,area,ticket_id,ticket_sha256,run_id,cap=30,retry_of=None,review_sha256=None):
        require(isinstance(window,budget.Window),"explicit window")
        self._append("claim",now,{"area":area,"lane":AREAS[area],"ticket_id":ticket_id,
                   "ticket_sha256":ticket_sha256,"run_id":run_id,"start_ms":window.start_ms,
                   "end_ms":window.end_ms,"cap":cap,"retry_of":retry_of,"review_sha256":review_sha256})
        return {"status":"FIXTURE_CLAIMED",**FLAGS}

    def admit(self,now,window,request_id,lane,kind):
        """Compatible count hook; caller still needs separate source/runner gate."""
        require(not self.closed and not self.broken,"inactive writer")
        s=self.state
        require(budget.integer(now),"invalid clock")
        if s.last is not None and now<s.last:
            if s.hold is None:self.hold(s.last,"clock_uncertain")
            raise ValueError("clock regression HOLD")
        a=s.active
        require(isinstance(window,budget.Window) and a is not None and
                (window.start_ms,window.end_ms)==(a["start_ms"],a["end_ms"]),"active exact window")
        require(identifier(request_id) and lane==a["lane"] and kind in {"report","auxiliary"},"category")
        counts,when=s.room(now)
        if (a["ticket_id"],request_id) in s.ids:status="DUPLICATE_HOLD"
        elif not window.start_ms<=now<window.end_ms:status="OUTSIDE_WINDOW"
        elif a["count"]>=a["cap"] or (kind=="report" and (a["reports"] or lane not in {"report3","report4"})):
            status="ATTEMPT_CAP_HOLD"
        elif when>=window.end_ms:status="WINDOW_EXHAUSTED"
        elif when>now:status="WAIT"
        else:status="CHARGED"
        if status=="CHARGED":
            self._append("charge",now,{"ticket_id":a["ticket_id"],"request_id":request_id,"lane":lane,"kind":kind})
            counts=self.state.counts(now)
        else:self._append("tick",now,{})
        return {"status":status,"charged_counts":counts,"not_before_ms":when,**FLAGS}

    def finish(self,now,status,evidence_sha256):
        require(self.state.active is not None,"active attempt required")
        self._append("finish",now,{"ticket_id":self.state.active["ticket_id"],"status":status,
                                   "evidence_sha256":evidence_sha256})

    def hold(self,now,reason):
        self._append("hold",now,{"reason":reason})

    def totals(self):
        return dict(Counter((lane,kind) for _,lane,kind in self.state.charges))

    def close(self):
        require(self.state.active is None,"no handoff while active")
        self.guard()
        self.closed=True
        self.objects.release(self.lease)
        return self.witness

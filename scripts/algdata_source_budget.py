"""Offline source-wide request accounting; no browser, network or dispatch.

One local durable ledger for all collectors. Charge before allowing each
physical request; no refund on failure. Cross-host custody/fencing is NOT
provided here. Policy numbers and quiet-window bounds require owner approval.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import sqlite3

WINDOWS = (("minute",60_000),("hour",3_600_000),("day",86_400_000))
LANES = {"report3","report4","other","discovery","connectivity"}
HOLD_REASONS = {"throttle","authorization","source_unavailable","uncertain","clock_uncertain"}


class BudgetHold(ValueError):
    pass


def require(ok, message):
    if not ok:
        raise BudgetHold(message)


def integer(x):
    return type(x) is int and 0 <= x <= 2**53-1


@dataclass(frozen=True)
class Policy:
    minute: int
    hour: int
    day: int

    def __post_init__(self):
        require(all(integer(x) and x>0 for x in (self.minute,self.hour,self.day)),
                "positive integer limits required")
        require(self.minute<=self.hour<=self.day,"inconsistent limits")

    def canonical(self):
        return json.dumps({"schema":1,"source":"algdata","minute":self.minute,
                           "hour":self.hour,"day":self.day},sort_keys=True,separators=(",",":"))


@dataclass(frozen=True)
class Window:
    """Explicit UTC millisecond interval [start,end), not implied quiet period."""
    start_ms: int
    end_ms: int

    def __post_init__(self):
        require(integer(self.start_ms) and integer(self.end_ms)
                and 0 < self.end_ms-self.start_ms <= 86_400_000,"invalid UTC window")


class Ledger:
    """One local shared SQLite file, charges serialized with BEGIN IMMEDIATE.

    Create explicitly once; open missing/corrupt/different policy fails closed.
    Local-only: cannot prove global cap across independently hosted runners.
    No source execution authorization is conferred by an admission receipt.
    """
    def __init__(self,path,policy,*,create=False):
        self.path=Path(path)
        self.policy=policy
        require(isinstance(policy,Policy),"policy required")
        if create:
            fd=os.open(self.path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
            os.close(fd)
        require(self.path.is_file() and not self.path.is_symlink(),"existing ledger required")
        self.db=sqlite3.connect(self.path.resolve().as_uri()+"?mode=rw",uri=True,isolation_level=None,timeout=5)
        try:
            self.db.execute("PRAGMA journal_mode=DELETE")
            self.db.execute("PRAGMA synchronous=FULL")
            with self.tx():
                if create:
                    self.db.execute("CREATE TABLE state (id INTEGER PRIMARY KEY CHECK(id=1), policy TEXT NOT NULL, last_ms INTEGER, hold TEXT)")
                    self.db.execute("CREATE TABLE charges (request_id TEXT PRIMARY KEY, at_ms INTEGER NOT NULL, lane TEXT NOT NULL, kind TEXT NOT NULL)")
                    self.db.execute("CREATE INDEX charges_time ON charges(at_ms)")
                    self.db.execute("INSERT INTO state VALUES(1,?,NULL,NULL)",(policy.canonical(),))
                require(self.db.execute("PRAGMA integrity_check").fetchall()==[("ok",)],"ledger integrity")
                state=self.db.execute("SELECT policy,last_ms,hold FROM state WHERE id=1").fetchone()
                require(state is not None and state[0]==policy.canonical(),"ledger policy mismatch")
        except Exception:
            self.db.close()
            raise

    def close(self):
        self.db.close()

    @contextmanager
    def tx(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.db.rollback()
            raise
        else:
            self.db.commit()

    def _time(self,now):
        require(integer(now),"invalid UTC clock")
        last,hold=self.db.execute("SELECT last_ms,hold FROM state WHERE id=1").fetchone()
        require(last is None or now>=last,"clock regression HOLD")
        self.db.execute("UPDATE state SET last_ms=? WHERE id=1",(now,))
        return hold

    def _counts(self,now):
        return {name:self.db.execute("SELECT count(*) FROM charges WHERE at_ms>? AND at_ms<=?",
                                     (now-width,now)).fetchone()[0] for name,width in WINDOWS}

    def _room(self,now,amount):
        counts=self._counts(now)
        waits=[]
        for name,width in WINDOWS:
            cap=getattr(self.policy,name)
            if amount>cap:
                return counts,None,False
            excess=counts[name]+amount-cap
            if excess>0:
                row=self.db.execute("SELECT at_ms FROM charges WHERE at_ms>? AND at_ms<=? "
                                    "ORDER BY at_ms,request_id LIMIT 1 OFFSET ?",
                                    (now-width,now,excess-1)).fetchone()
                require(row is not None,"inconsistent ledger")
                waits.append(row[0]+width)
        return counts,max(waits,default=now),True

    @staticmethod
    def _receipt(status,counts=None,not_before=None):
        return {"status":status,"charged_counts":counts,"not_before_ms":not_before,
                "source_execution_allowed":False,"activation_allowed":False}

    def consider_area(self,now,window,expected_requests):
        """Check room for a full area before navigation; advisory, not a reservation."""
        require(isinstance(window,Window) and integer(expected_requests) and expected_requests>0,"invalid area budget")
        with self.tx():
            hold=self._time(now)
            if hold:return self._receipt("HOLD")
            if not window.start_ms<=now<window.end_ms:return self._receipt("OUTSIDE_WINDOW")
            counts,when,possible=self._room(now,expected_requests)
            if not possible:return self._receipt("AREA_EXCEEDS_BUDGET",counts)
            if when>=window.end_ms:return self._receipt("WINDOW_EXHAUSTED",counts)
            return self._receipt("ROOM" if when==now else "WAIT",counts,when)

    def admit(self,now,window,request_id,lane,kind):
        """Atomically charge one request BEFORE its transport; a replay is denied."""
        require(isinstance(window,Window),"explicit window required")
        require(isinstance(request_id,str) and re.fullmatch(r"[A-Za-z0-9_-]{1,128}",request_id),"invalid request id")
        require(isinstance(lane,str) and lane in LANES and kind in {"report","auxiliary"},"invalid category")
        with self.tx():
            hold=self._time(now)
            if hold:return self._receipt("HOLD")
            if self.db.execute("SELECT 1 FROM charges WHERE request_id=?",(request_id,)).fetchone():
                return self._receipt("DUPLICATE_HOLD")
            if not window.start_ms<=now<window.end_ms:return self._receipt("OUTSIDE_WINDOW")
            counts,when,possible=self._room(now,1)
            require(possible,"invalid policy")
            if when>=window.end_ms:return self._receipt("WINDOW_EXHAUSTED",counts)
            if when>now:return self._receipt("WAIT",counts,when)
            self.db.execute("INSERT INTO charges VALUES(?,?,?,?)",(request_id,now,lane,kind))
            return self._receipt("CHARGED",{k:v+1 for k,v in counts.items()},now)

    def hold(self,now,reason):
        """Durable systemic stop, no automatic expiry/resume."""
        require(reason in HOLD_REASONS,"unknown hold reason")
        with self.tx():
            old=self._time(now)
            if old is None:self.db.execute("UPDATE state SET hold=? WHERE id=1",(reason,))

    def totals(self):
        """Historical aggregate per lane/category; includes failed charged attempts."""
        return {(lane,kind):n for lane,kind,n in self.db.execute(
            "SELECT lane,kind,count(*) FROM charges GROUP BY lane,kind")}


def capacity_review(*,areas,requests_per_area,window_minutes,policy,other_requests=0,retry_requests=0):
    """Illustrative steady-state arithmetic, not a traffic permit or schedule proof."""
    require(isinstance(policy,Policy) and all(integer(x) for x in
            (areas,requests_per_area,window_minutes,other_requests,retry_requests)),"invalid planning inputs")
    require(areas>0 and requests_per_area>0 and 1<=window_minutes<=1440,"invalid planning scope")
    total=areas*requests_per_area+other_requests+retry_requests
    # Whole-interval conservative arithmetic ignores arbitrary boundary bursts.
    capacity=min(policy.minute*window_minutes,policy.hour*(window_minutes//60),policy.day)
    def ceildiv(a,b):return (a+b-1)//b
    return {"areas":areas,"estimated_area_requests":areas*requests_per_area,
            "other_request_reserve":other_requests,"retry_request_reserve":retry_requests,
            "total_planned_requests":total,"window_minutes":window_minutes,
            "mean_requests_per_minute_ceiling":ceildiv(total,window_minutes),
            "mean_requests_per_hour_ceiling":ceildiv(total*60,window_minutes),
            "conservative_window_capacity":capacity,"arithmetic_fits":total<=capacity,
            "area_fits_minute_headroom":requests_per_area<=policy.minute,
            "source_update_window_verified":False,"source_execution_allowed":False,"activation_allowed":False}

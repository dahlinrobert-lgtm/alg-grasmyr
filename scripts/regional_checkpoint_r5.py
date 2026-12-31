#!/usr/bin/env python3
"""Offline regional checkpoint journal. No collector, network or production writes."""
from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
import csv
from datetime import datetime, date, timezone
import hashlib
import io
import json
from pathlib import Path
import re
import sqlite3
import tempfile
import uuid

from scripts.area_identity import resolve_candidate_identity
from scripts.validate_geographic_pilot import validate_pilot

SEASON = "2026/2027"
REPORT = "4"
MAX_REPORT_BYTES = 2_000_000
MAX_CSV_BYTES = 100_000
MAX_CHECKPOINT_BYTES = 320_000_000


class Hold(ValueError):
    pass


def require(ok, message):
    if not ok:
        raise Hold(message)


def canonical(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def read_json(raw):
    def pairs(items):
        result = {}
        for k, v in items:
            require(k not in result, "duplicate JSON key")
            result[k] = v
        return result
    def bad(_):
        raise Hold("nonfinite JSON value")
    return json.loads(raw, object_pairs_hook=pairs, parse_constant=bad)


def utc(value):
    dt = datetime.fromisoformat(value)
    require(dt.tzinfo is not None and dt.utcoffset() is not None, "UTC timestamp required")
    require(dt.utcoffset().total_seconds() == 0, "timestamp must be UTC")
    return dt


def make_plan(groups, registry_path, selector_sha, day, *, extra_attempts, source_revision):
    """Only already-reviewed identities; no UID assignment or activation."""
    require(date.fromisoformat(day).isoformat() == day, "invalid day")
    require(re.fullmatch(r"[0-9a-f]{64}", selector_sha) is not None, "selector hash")
    require(re.fullmatch(r"[0-9a-f]{40}", source_revision) is not None, "source revision")
    require(1 <= len(groups) <= 4 and all(1 <= len(g) <= 30 for g in groups), "group bounds")
    members = []
    for i, group in enumerate(groups, 1):
        for candidate in group:
            item = dict(candidate)
            pid = item["area_portal_id"]
            require(isinstance(pid, str) and pid.isascii() and pid.isdigit(), "invalid portal ID")
            require(item["boundary_mode"] == "current" and item["from_year"] == item["to_year"] == SEASON,
                    "candidate scope")
            ident = resolve_candidate_identity(item, registry_path)
            require(item.get("area_uid") == ident["area_uid"], "candidate UID must be already resolved")
            require(item.get("area_display_id") and item.get("area_label_raw"), "missing selector label")
            members.append({"group":i,"candidate":item,"area_uid":ident["area_uid"],
                            "area_key":ident["area_key"]})
    require(len({x["candidate"]["area_portal_id"] for x in members}) == len(members)
            and len({x["area_uid"] for x in members}) == len(members)
            and len({x["area_key"] for x in members}) == len(members), "duplicate identity")
    require(type(extra_attempts) is int and 0 <= extra_attempts <= len(members), "extra attempt budget")
    return {"schema":1,"day":day,"season":SEASON,"boundary":"current","report":REPORT,
            "source_revision":source_revision,"selector_sha256":selector_sha,
            "registry_sha256":digest(registry_path.read_bytes()),"max_attempts":len(members)+extra_attempts,
            "max_per_area":2,"members":members,"activation_allowed":False}


def validate_payload(member, day, report_bytes, csv_bytes):
    require(0 < len(report_bytes) <= MAX_REPORT_BYTES and 0 < len(csv_bytes) <= MAX_CSV_BYTES, "payload size")
    r = read_json(report_bytes)
    c = member["candidate"]
    pid = c["area_portal_id"]
    selected = r["selected_area"]
    require(str(selected["area_id"]) == pid, "wrong selected ID")
    require(r["county"] == c["county"] and r["afo"] == c["afo_name"], "wrong geographic scope")
    require(r["boundary_mode"] == "current" and str(r["report_config"]["Id"]) == REPORT
            and r["report_config"]["Name"] == "ÄJO", "wrong report or boundary")
    require(r["hunting_year_from"] == r["hunting_year_to_requested"] ==
            r["hunting_year_to_selected"] == SEASON, "wrong season")
    require(utc(r["inspected_at_utc"]).date().isoformat() == day, "wrong observation day")
    require(r["errors"] == [] and not r.get("navigation_error"), "source errors")
    attempts = r.get("report_attempts")
    require(isinstance(attempts, list) and attempts and all(
        type(x.get("response_status")) is int and 200 <= x["response_status"] < 300
        and not x.get("error") for x in attempts), "HTTP or transport outcome uncertain")
    require(attempts[-1].get("rendered_rows") is True, "no verified rendered rows")
    require(r["data_status"] == "data_rows" and r["data_csv_rows"] == 1
            and r["data_csv_size_bytes"] == len(csv_bytes), "not one attested data row")
    name = r["data_csv"]
    require(isinstance(name,str) and re.fullmatch(r"[A-Za-z0-9_-]+\.csv",name), "unsafe CSV member")
    reader = csv.DictReader(io.StringIO(csv_bytes.decode("utf-8-sig"), newline=""), delimiter=";")
    headers = reader.fieldnames or []
    require(len(headers) == len(set(headers)) and {"registreringsnummer","slutrapporterat"} <= set(headers),
            "invalid CSV headers")
    rows = list(reader)
    require(len(rows) == 1 and None not in rows[0] and all(v is not None for v in rows[0].values()), "invalid CSV row")
    label = selected["display_label"]
    require(label == c["area_label_raw"], "selector label drift")
    require(rows[0]["registreringsnummer"] == label.split(" - ")[0] and rows[0]["slutrapporterat"] in {"Ja","Nej"},
            "CSV ID or status mismatch")
    return r


def closed_checkpoint_sha(path):
    """Hash a closed, quiescent SQLite file. Hot rollback journals are HOLD."""
    require(path.is_file() and not path.is_symlink() and
            0 < path.stat().st_size <= MAX_CHECKPOINT_BYTES, "checkpoint size or path")
    require(not any(Path(str(path)+suffix).exists() for suffix in ("-journal","-wal","-shm")),
            "checkpoint has active/recovery sidecar")
    h=hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""):h.update(chunk)
    return h.hexdigest()


def restore_closed_checkpoint(source,destination,expected_sha):
    """Create-only copy; caller must stop original writer before handoff.

    This proves portable byte custody, not cross-run ownership or fencing.
    """
    require(closed_checkpoint_sha(source)==expected_sha,"checkpoint digest mismatch")
    with destination.open("xb") as out:
        with source.open("rb") as f:
            for chunk in iter(lambda:f.read(1024*1024),b""):out.write(chunk)
        out.flush()
        import os
        os.fsync(out.fileno())
    require(closed_checkpoint_sha(destination)==expected_sha,"restored checkpoint digest mismatch")
    return expected_sha


class Journal:
    def __init__(self, path, plan):
        self.plan = read_json(canonical(plan))
        plan = self.plan
        require(plan.get("schema")==1 and plan.get("activation_allowed") is False and plan.get("max_per_area")==2, "invalid review-only plan")
        self.members = {m["candidate"]["area_portal_id"]:m for m in plan["members"]}
        require(0 < len(self.members)==len(plan["members"]) <= 120 and len(self.members) <= plan["max_attempts"] <= 2*len(self.members), "invalid plan bounds")
        self.conn = sqlite3.connect(path, isolation_level=None, timeout=5)
        try:
            self.conn.execute("PRAGMA journal_mode=DELETE")
            self.conn.execute("PRAGMA synchronous=FULL")
            require(self.conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "journal integrity")
            with self.tx():
                self.conn.execute("CREATE TABLE IF NOT EXISTS meta (id INTEGER PRIMARY KEY CHECK(id=1), plan BLOB)")
                self.conn.execute("CREATE TABLE IF NOT EXISTS area (pid TEXT PRIMARY KEY, ord INTEGER NOT NULL UNIQUE, state TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, token TEXT, next_after TEXT, reason TEXT, report BLOB, csv BLOB, report_hash TEXT, csv_hash TEXT)")
                self.conn.execute("CREATE TABLE IF NOT EXISTS event (seq INTEGER PRIMARY KEY, pid TEXT NOT NULL, kind TEXT NOT NULL, attempt INTEGER NOT NULL, at TEXT NOT NULL, detail TEXT)")
                old = self.conn.execute("SELECT plan FROM meta WHERE id=1").fetchone()
                raw = canonical(plan)
                if old is None:
                    require(self.conn.execute("SELECT count(*) FROM area").fetchone()[0] == 0
                            and self.conn.execute("SELECT count(*) FROM event").fetchone()[0] == 0, "orphan journal state")
                    self.conn.execute("INSERT INTO meta VALUES (1,?)",(raw,))
                    self.conn.executemany("INSERT INTO area(pid,ord,state) VALUES (?,?,'pending')",
                                          [(pid,i) for i,pid in enumerate(self.members)])
                else:
                    require(old[0] == raw, "plan identity changed")
                require([x[0] for x in self.conn.execute("SELECT pid FROM area ORDER BY ord")] == list(self.members),
                        "journal membership changed")
                for pid,r,c,rh,ch in self.conn.execute("SELECT pid,report,csv,report_hash,csv_hash FROM area WHERE state='complete'"):
                    require(r is not None and c is not None and digest(r)==rh and digest(c)==ch, "payload hash mismatch")
                    validate_payload(self.members[pid],plan["day"],r,c)
        except Exception:
            self.conn.close()
            raise

    def close(self):
        self.conn.close()

    @contextmanager
    def tx(self):
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.conn.rollback()
            raise
        else:
            self.conn.commit()

    def log(self,pid,kind,attempt,at,detail=None):
        self.conn.execute("INSERT INTO event(pid,kind,attempt,at,detail) VALUES (?,?,?,?,?)",
                          (pid,kind,attempt,at,detail))

    def status(self):
        rows = list(self.conn.execute("SELECT pid,state,attempts FROM area ORDER BY ord"))
        states = dict(Counter(x[1] for x in rows))
        return {"states":states,"attempts":sum(x[2] for x in rows),
                "groups":[{"group":g,"complete":all(state=="complete" for pid,state,_ in rows
                        if self.members[pid]["group"]==g)} for g in sorted({m["group"] for m in self.members.values()})],
                "publishable":False,"all_complete":states.get("complete",0)==len(self.members)}

    def reserve(self, at, *, retry_ids=()):
        """No automatic retries. Initial pending areas first, then explicit failed IDs."""
        now = utc(at)
        require(now.date().isoformat()==self.plan["day"], "wrong observation day")
        with self.tx():
            require(not self.conn.execute("SELECT 1 FROM area WHERE state IN ('inflight','hold')").fetchone(),
                    "uncertain in-flight or systemic hold")
            require(self.status()["attempts"] < self.plan["max_attempts"], "attempt budget exhausted")
            row = self.conn.execute("SELECT pid,attempts FROM area WHERE state='pending' ORDER BY ord LIMIT 1").fetchone()
            if retry_ids:
                require(row is None, "finish first-pass pending areas before explicit retry")
                require(len(set(retry_ids))==len(retry_ids), "duplicate retry IDs")
                for pid in retry_ids:
                    item=self.conn.execute("SELECT state FROM area WHERE pid=?",(pid,)).fetchone()
                    require(item is not None and item[0]=="failed", "retry ID not a failed area")
                for pid in retry_ids:
                    item=self.conn.execute("SELECT state,attempts,next_after FROM area WHERE pid=?",(pid,)).fetchone()
                    require(item is not None and item[0]=="failed", "retry ID not a failed area")
                    if item[1] < self.plan["max_per_area"] and now >= utc(item[2]):
                        row=(pid,item[1])
                        break
            if row is None:
                return None
            pid,n = row
            token=uuid.uuid4().hex
            self.conn.execute("UPDATE area SET state='inflight',attempts=?,token=? WHERE pid=?",(n+1,token,pid))
            self.log(pid,"reserved",n+1,at)
            return pid,token

    def _active(self,pid,token):
        row=self.conn.execute("SELECT state,attempts,token FROM area WHERE pid=?",(pid,)).fetchone()
        require(row is not None and row[0]=="inflight" and row[2]==token,"stale or invalid reservation")
        return row[1]

    def complete(self,pid,token,report_bytes,csv_bytes,at):
        require(utc(at).date().isoformat()==self.plan["day"],"wrong completion day")
        with self.tx():
            n=self._active(pid,token)
            record=validate_payload(self.members[pid],self.plan["day"],report_bytes,csv_bytes)
            reserved_at=self.conn.execute("SELECT at FROM event WHERE pid=? AND kind='reserved' AND attempt=?",(pid,n)).fetchone()[0]
            require(utc(reserved_at)<=utc(record["inspected_at_utc"])<=utc(at), "observation outside reservation window")
            self.conn.execute("UPDATE area SET state='complete',token=NULL,reason=NULL,next_after=NULL,report=?,csv=?,report_hash=?,csv_hash=? WHERE pid=?",
                              (report_bytes,csv_bytes,digest(report_bytes),digest(csv_bytes),pid))
            self.log(pid,"complete",n,at)

    def fail(self,pid,token,at,*,reason,retry_after=None):
        """Only explicit area-local retryable failure permits a later retry.

        Unknown, throttled, authorization, schema and provider-wide failures HOLD.
        No retry classification from ambiguous report text is made here.
        """
        now=utc(at)
        require(now.date().isoformat()==self.plan["day"],"wrong failure day")
        require(reason in {"area_retryable","provider_hold","uncertain"},"unknown failure classification")
        if reason=="area_retryable":
            require(retry_after is not None and utc(retry_after)>now,"backoff required")
        else:
            require(retry_after is None,"systemic/uncertain hold cannot retry")
        with self.tx():
            n=self._active(pid,token)
            reserved_at=self.conn.execute("SELECT at FROM event WHERE pid=? AND kind='reserved' AND attempt=?",(pid,n)).fetchone()[0]
            require(utc(reserved_at)<=now,"failure before reservation")
            state="failed" if reason=="area_retryable" else "hold"
            self.conn.execute("UPDATE area SET state=?,token=NULL,reason=?,next_after=? WHERE pid=?",(state,reason,retry_after,pid))
            self.log(pid,state,n,at,reason)

    def materialize(self,out):
        """All-complete compatibility candidate, NOT archive/publication."""
        require(not out.exists(),"output already exists")
        with self.tx():
            require(self.status()["all_complete"],"incomplete checkpoint")
            with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
                stage=Path(tmp)/"candidate"
                stage.mkdir()
                candidates=[];results=[]
                for pid,report,csv_bytes,rh,ch in self.conn.execute("SELECT pid,report,csv,report_hash,csv_hash FROM area ORDER BY ord"):
                    require(digest(report)==rh and digest(csv_bytes)==ch,"payload hash mismatch")
                    member=self.members[pid]; c=member["candidate"]
                    r=validate_payload(member,self.plan["day"],report,csv_bytes)
                    folder=stage/f"area-{pid}";folder.mkdir()
                    (folder/"download-report.json").write_bytes(report)
                    (folder/r["data_csv"]).write_bytes(csv_bytes)
                    candidates.append(c)
                    results.append({"county":c["county"],"afo_name":c["afo_name"],"area_id":pid,
                        "area_uid":c["area_uid"],"area_label_catalogue":c["area_label_raw"],
                        "boundary_mode":"current","requested_from_year":SEASON,"requested_to_year":SEASON,
                        "selected_area":r["selected_area"],"selected_to_year":SEASON,"data_csv_rows":1,
                        "data_status":"data_rows","portal_selection_success":True,"data_available":True,"errors":[]})
                n=len(candidates)
                (stage/"selected_candidates.json").write_bytes(canonical({"candidates":candidates,"min_end_year":2026}))
                (stage/"pilot_summary.json").write_bytes(canonical({"report_id":REPORT,"min_end_year":2026,
                    "candidate_count":n,"portal_selection_success_count":n,"data_available_count":n,
                    "data_row_count":n,"no_data_count":0,"failure_count":0,"identity_collisions":[],
                    "results":results}))
                require(not validate_pilot(stage,2026),"legacy validator rejected candidate")
                require(not out.exists(),"output already exists")
                stage.rename(out)

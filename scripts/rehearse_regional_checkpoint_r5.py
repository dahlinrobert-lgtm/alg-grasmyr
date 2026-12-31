#!/usr/bin/env python3
"""Replay stored 30-area report bytes; simulate a single failure and restart."""
from __future__ import annotations

import argparse
from datetime import timedelta
import json
from pathlib import Path
import tempfile
import zipfile

from scripts import regional_checkpoint_r5 as r5
from scripts.archive_geographic_pilot import archive_pilot
from scripts.area_identity import enrich_candidates
from scripts.plan_regional_expansion_r4 import (
    ARTIFACT, RUN, SOURCE_HEAD, ZIP_BYTES, ZIP_SHA, SELECTOR_DAY, REG,
    extract_selector, verify_selector, partition,
)


def member(z, name, cap):
    matches=[x for x in z.infolist() if x.filename==name]
    r5.require(len(matches)==1 and not matches[0].is_dir() and matches[0].file_size<=cap,
               "missing/duplicate/oversized retained member")
    raw=z.read(matches[0])
    r5.require(len(raw)==matches[0].file_size,"member length mismatch")
    return raw


def replay(root, zip_path):
    r5.require(zip_path.stat().st_size==ZIP_BYTES and r5.digest(zip_path.read_bytes())==ZIP_SHA,
               "retained original artifact digest")
    with tempfile.TemporaryDirectory() as tmp:
        tmp=Path(tmp)
        retained=extract_selector(zip_path,tmp)
        verify_selector(retained)
        registry=root/REG
        candidates=enrich_candidates(partition(retained)[0], registry)
        r5.require(len(candidates)==30,"expected original 30 only")
        plan=r5.make_plan([candidates],registry,r5.digest(retained.read_bytes()),SELECTOR_DAY,
                          extra_attempts=1,source_revision=SOURCE_HEAD)
        payloads={}
        prefix="out/geographic-pilot/"
        with zipfile.ZipFile(zip_path) as z:
            selected=r5.read_json(member(z,prefix+"selected_candidates.json",1_000_000))
            summary=r5.read_json(member(z,prefix+"pilot_summary.json",1_000_000))
            r5.require(selected["candidates"]==candidates and summary["candidate_count"]==30
                       and summary["portal_selection_success_count"]==30 and summary["failure_count"]==0,
                       "stored selection/summary differs")
            r5.require({str(r["area_id"]) for r in summary["results"]}==
                       {c["area_portal_id"] for c in candidates},"summary IDs differ")
            for c in candidates:
                pid=c["area_portal_id"]
                reports=[x.filename for x in z.infolist() if x.filename.startswith(prefix)
                         and x.filename.endswith(f"-{pid}/download-report.json")]
                r5.require(len(reports)==1,"stored report membership differs")
                report=member(z,reports[0],r5.MAX_REPORT_BYTES)
                raw=r5.read_json(report)
                name=raw["data_csv"]
                r5.require(isinstance(name,str) and Path(name).name==name and "\\" not in name,"unsafe CSV")
                data=member(z,reports[0].rsplit("/",1)[0]+"/"+name,r5.MAX_CSV_BYTES)
                r5.validate_payload(next(m for m in plan["members"] if m["candidate"]["area_portal_id"]==pid),
                                    SELECTOR_DAY,report,data)
                payloads[pid]=(report,data,r5.utc(raw["inspected_at_utc"]))
        j=r5.Journal(tmp/"checkpoint.db",plan)
        try:
            for i,c in enumerate(candidates):
                pid=c["area_portal_id"]
                report,data,observed=payloads[pid]
                start=(observed-timedelta(seconds=3)).isoformat()
                r5.require((reservation:=j.reserve(start))[0]==pid,"plan order changed")
                if i==29:
                    j.fail(*reservation,start,reason="area_retryable",
                           retry_after=(observed-timedelta(seconds=1)).isoformat())
                    failed=pid
                else:j.complete(*reservation,report,data,observed.isoformat())
            partial=j.status()
            r5.require(partial["states"]=={"complete":29,"failed":1},"partial result differs")
            try:
                j.materialize(tmp/"must-not-exist")
            except r5.Hold:
                pass
            else:
                raise r5.Hold("partial candidate permitted")
        finally:j.close()
        checkpoint_sha=r5.closed_checkpoint_sha(tmp/"checkpoint.db")
        r5.restore_closed_checkpoint(tmp/"checkpoint.db",tmp/"handoff.db",checkpoint_sha)
        j=r5.Journal(tmp/"handoff.db",plan)
        try:
            report,data,observed=payloads[failed]
            reservation=j.reserve((observed-timedelta(seconds=1)).isoformat(),retry_ids=[failed])
            r5.require(reservation[0]==failed,"retry not exact failed ID")
            j.complete(*reservation,report,data,observed.isoformat())
            final=j.status()
            r5.require(final["all_complete"] and final["attempts"]==31,"completion mismatch")
            candidate=tmp/"candidate"
            j.materialize(candidate)
            # Archive compatibility in disposable storage ONLY; no production
            # archive/history copied, first observations must have no alerts.
            archive=tmp/"archive"
            archive_pilot(candidate,archive,captured_at=max(x[2] for x in payloads.values()),
                          intraday_root=tmp/"intraday",status_root=tmp/"status",identity_registry_path=registry)
            metas=list(archive.glob("*/*.json"))
            r5.require(len(metas)==30 and all(not json.loads(x.read_bytes())["changes_since_previous_snapshot"] for x in metas),
                       "first baseline compatibility mismatch")
            return {"status":"OFFLINE_REPLAY_PASS","source_run":RUN,"source_artifact":ARTIFACT,
                    "plan_sha256":r5.digest(r5.canonical(plan)),"partial":partial,"final":final,
                    "handoff_checkpoint_sha256":checkpoint_sha,"retained_report_count":len(payloads),"simulated_initial_failures":1,
                    "simulated_targeted_retries":1,"retained_successes_reused":29,
                    "disposable_archive_baselines":len(metas),"baseline_alerts":0,
                    "source_requests":0,"production_archive_writes":0,"activation_allowed":False}
        finally:j.close()


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,default=Path("."))
    p.add_argument("--artifact",type=Path,required=True)
    a=p.parse_args()
    print(json.dumps(replay(a.root,a.artifact),sort_keys=True))

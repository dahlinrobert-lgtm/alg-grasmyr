import copy
import json
from pathlib import Path
import tempfile
import unittest

from scripts import regional_checkpoint_r5 as r5
from scripts.area_identity import candidate_area_key

DAY="2026-12-30"
T=DAY+"T10:00:00+00:00"
L=DAY+"T10:05:00+00:00"
E=DAY+"T10:10:00+00:00"


def fixture(root,n=4):
    candidates=[]; registry=[]
    for i in range(1,n+1):
        uid=f"ALG-AREA-{i:06d}"
        c={"area_uid":uid,"area_portal_id":str(1000+i),"area_display_id":f"01-{i:03d}",
           "area_name":f"Test {i}","area_label_raw":f"01-{i:03d} - Test {i}",
           "county":"Test län","afo_name":"Test ÄFO","boundary_mode":"current",
           "from_year":r5.SEASON,"to_year":r5.SEASON}
        candidates.append(c)
        registry.append({"area_uid":uid,"area_id":i,"area_key":candidate_area_key(c),
            "county":c["county"],"area_name":c["area_name"],
            "source_identifiers":{"portal_area_id":c["area_portal_id"],"official_display_id":c["area_display_id"]}})
    path=root/"registry.json"
    path.write_text(json.dumps({"schema_version":2,"next_area_id":n+1,"areas":registry}))
    size=30 if n==120 else 2
    groups=[candidates[i:i+size] for i in range(0,n,size)]
    return groups,path,r5.make_plan(groups,path,"a"*64,DAY,extra_attempts=1,source_revision="b"*40)


def payload(m, at=L, **changes):
    c=m["candidate"]
    data=f'registreringsnummer;slutrapporterat\n{c["area_display_id"]};Nej\n'.encode()
    report={"inspected_at_utc":at,"county":c["county"],"afo":c["afo_name"],
        "selected_area":{"area_id":c["area_portal_id"],"display_label":c["area_label_raw"]},
        "report_config":{"Id":"4","Name":"ÄJO"},"boundary_mode":"current",
        "hunting_year_from":r5.SEASON,"hunting_year_to_requested":r5.SEASON,"hunting_year_to_selected":r5.SEASON,
        "navigation_error":None,"errors":[],"data_csv":"report.csv","data_csv_rows":1,
        "data_csv_size_bytes":len(data),"data_status":"data_rows",
        "report_attempts":[{"response_status":200,"rendered_rows":True}],**changes}
    return r5.canonical(report),data


class R5Tests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.groups,self.registry,self.plan=fixture(self.root)
        self.db=self.root/"journal.db"
        self.j=r5.Journal(self.db,self.plan)
        self.addCleanup(lambda:self.j.close())

    def finish(self,pid,token,observed=L,at=L,**changes):
        self.j.complete(pid,token,*payload(self.j.members[pid],observed,**changes),at)

    def test_failure_only_after_restart(self):
        first=self.j.reserve(T);self.finish(*first)
        failed=self.j.reserve(T)
        self.j.fail(*failed,T,reason="area_retryable",retry_after=L)
        self.j.close();self.j=r5.Journal(self.db,self.plan)
        later=[]
        for _ in range(2):
            x=self.j.reserve(T);later.append(x[0]);self.finish(*x)
        self.assertEqual(len(set(later)),2)
        self.assertIsNone(self.j.reserve(L))
        with self.assertRaisesRegex(r5.Hold,"incomplete"):
            self.j.materialize(self.root/"partial")
        retry=self.j.reserve(L,retry_ids=[failed[0]])
        self.assertEqual(retry[0],failed[0])
        self.finish(*retry,observed=E,at=E)
        self.assertEqual(self.j.status()["attempts"],5)
        self.assertTrue(self.j.status()["all_complete"])
        self.j.materialize(self.root/"candidate")
        self.assertFalse(self.j.status()["publishable"])
        self.assertEqual(len(list((self.root/"candidate").glob("area-*"))),4)

    def test_portable_closed_checkpoint(self):
        self.finish(*self.j.reserve(T))
        self.j.close()
        chk=r5.closed_checkpoint_sha(self.db)
        other=self.root/"restored.db"
        r5.restore_closed_checkpoint(self.db,other,chk)
        self.j=r5.Journal(other,self.plan)
        self.assertEqual(self.j.status()["states"],{"complete":1,"pending":3})
        self.assertNotEqual(self.j.reserve(T)[0],next(iter(self.j.members)))
        with self.assertRaises(FileExistsError):
            r5.restore_closed_checkpoint(self.db,other,chk)
        with self.assertRaisesRegex(r5.Hold,"digest"):
            r5.restore_closed_checkpoint(self.db,self.root/"bad.db","0"*64)

    def test_hot_checkpoint_hold(self):
        side=Path(str(self.db)+"-journal")
        side.write_bytes(b"synthetic")
        try:
            with self.assertRaisesRegex(r5.Hold,"sidecar"):
                r5.closed_checkpoint_sha(self.db)
        finally:side.unlink()

    def test_inflight_restart_blocks(self):
        self.j.reserve(T)
        self.j.close();self.j=r5.Journal(self.db,self.plan)
        with self.assertRaisesRegex(r5.Hold,"in-flight"):
            self.j.reserve(L)

    def test_systemic_hold(self):
        self.j.fail(*self.j.reserve(T),T,reason="provider_hold")
        with self.assertRaisesRegex(r5.Hold,"systemic"):
            self.j.reserve(L)

    def test_stale_token(self):
        pid,_=self.j.reserve(T)
        with self.assertRaisesRegex(r5.Hold,"stale"):
            self.finish(pid,"bad")

    def test_wrong_report_day_scope_and_label(self):
        pid,token=self.j.reserve(T)
        for kwargs in ({"county":"wrong"},{"hunting_year_to_selected":"2025/2026"},
                       {"selected_area":{"area_id":pid,"display_label":"wrong"}},
                       {"report_config":{"Id":"3","Name":"ÄFO"}}):
            with self.assertRaises(r5.Hold):
                self.finish(pid,token,**kwargs)
        with self.assertRaises(r5.Hold):
            self.finish(pid,token,observed="2026-12-29T10:00:00+00:00")
        self.assertEqual(self.j.status()["states"]["inflight"],1)

    def test_throttle_no_data_and_invalid_csv(self):
        pid,token=self.j.reserve(T)
        for kwargs in ({"report_attempts":[{"response_status":429,"rendered_rows":True}]},
                       {"data_status":"no_rendered_rows"},{"data_csv":"../escape.csv"},
                       {"data_csv_size_bytes":0}):
            with self.assertRaises(r5.Hold):
                self.finish(pid,token,**kwargs)
        self.assertFalse(self.j.status()["all_complete"])

    def test_plan_mismatch_reopen(self):
        new=copy.deepcopy(self.plan);new["selector_sha256"]="c"*64
        with self.assertRaisesRegex(r5.Hold,"plan identity"):
            r5.Journal(self.db,new)

    def test_corrupt_completed_bytes_hold(self):
        self.finish(*self.j.reserve(T))
        self.j.conn.execute("UPDATE area SET csv=? WHERE state='complete'",(b"corrupt",))
        with self.assertRaisesRegex(r5.Hold,"hash"):
            r5.Journal(self.db,self.plan)

    def test_no_retry_until_backoff_and_explicit(self):
        failed=self.j.reserve(T)
        self.j.fail(*failed,T,reason="area_retryable",retry_after=E)
        with self.assertRaisesRegex(r5.Hold,"first-pass"):
            self.j.reserve(L,retry_ids=[failed[0]])
        for _ in range(3):self.finish(*self.j.reserve(T))
        self.assertIsNone(self.j.reserve(L,retry_ids=[failed[0]]))
        self.assertIsNone(self.j.reserve(E))
        with self.assertRaisesRegex(r5.Hold,"not a failed"):
            self.j.reserve(E,retry_ids=["999999"])
        self.assertEqual(self.j.reserve(E,retry_ids=[failed[0]])[0],failed[0])

    def test_retry_budget(self):
        x=self.j.reserve(T);self.j.fail(*x,T,reason="area_retryable",retry_after=L)
        for _ in range(3): self.finish(*self.j.reserve(T))
        x=self.j.reserve(L,retry_ids=[x[0]])
        self.j.fail(*x,L,reason="area_retryable",retry_after=E)
        with self.assertRaisesRegex(r5.Hold,"budget"):
            self.j.reserve(E,retry_ids=[x[0]])

    def test_concurrent_reservations_fail_closed(self):
        other=r5.Journal(self.db,self.plan)
        try:
            self.j.reserve(T)
            with self.assertRaisesRegex(r5.Hold,"in-flight"):
                other.reserve(T)
        finally:other.close()

    def test_identity_required(self):
        bad=copy.deepcopy(self.groups);bad[0][0]["area_uid"]="ALG-AREA-999999"
        with self.assertRaises(ValueError):
            r5.make_plan(bad,self.registry,"a"*64,DAY,extra_attempts=0,source_revision="b"*40)

    def test_120_partial_groups_and_retry_1(self):
        _,_,p=fixture(self.root,120)
        j=r5.Journal(self.root/"large.db",p)
        try:
            failed=None
            for i in range(120):
                pid,token=j.reserve(T)
                if i==3:
                    failed=pid
                    j.fail(pid,token,T,reason="area_retryable",retry_after=L)
                else:j.complete(pid,token,*payload(j.members[pid]),L)
            self.assertEqual(j.status()["states"],{"complete":119,"failed":1})
            self.assertEqual([x["complete"] for x in j.status()["groups"]],[False,True,True,True])
            j.close();j=r5.Journal(self.root/"large.db",p)
            pid,token=j.reserve(L,retry_ids=[failed])
            j.complete(pid,token,*payload(j.members[pid],E),E)
            self.assertEqual(j.status()["attempts"],121)
            self.assertTrue(j.status()["all_complete"])
            j.materialize(self.root/"large-output")
            self.assertFalse(j.status()["publishable"])
        finally:j.close()


if __name__=="__main__":unittest.main()

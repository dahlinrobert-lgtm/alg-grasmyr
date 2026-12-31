"""Shared budget/checkpoint replay with independent fixture clients/processes."""
import multiprocessing
from pathlib import Path
import tempfile
import unittest

from scripts import algdata_source_budget as budget
from scripts import regional_shared_budget_r5c as m
from scripts.afo_packed_cloud_candidate import PackedObjects,PREFIX
from tests.regional_shared_budget_store import DiskContainer
from tests.test_afo_packed_cloud_candidate import OfflineContainer

T=1_800_000_000_000
W=budget.Window(T,T+86400000)
POLICY=budget.Policy(4,8,12)

def obj(container):return PackedObjects(container,m.COLLECTION,limit=m.GRANT)
def claim(j,area,i,now=T,window=W,**kw):
    return j.claim(now,window,area=area,ticket_id=f"{i:032x}",ticket_sha256=f"{i:064x}",
                   run_id="fixture-run-"+str(i),**kw)

def next_process(path,witness,q):
    try:
        j=m.SharedFixture(obj(DiskContainer(path)),POLICY,expected_head=witness)
        claim(j,"fixture-afo-01",2,T+1)
        decision=j.admit(T+1,W,"portal-1","report3","report")
        j.finish(T+1,"complete","b"*64)
        q.put(("ok",decision,j.totals(),j.close()))
    except BaseException as e:q.put(("error",type(e).__name__))

class SharedTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"store.db"
        self.c=DiskContainer(self.path,initialize=True)
    def first(self,policy=POLICY):
        return m.SharedFixture(obj(self.c),policy,initialize=True)
    def reopen(self,witness,policy=POLICY):
        return m.SharedFixture(obj(DiskContainer(self.path)),policy,expected_head=witness)
    def test_two_processes_budget_and_checkpoint(self):
        j=self.first()
        claim(j,"fixture-ajo-01",1)
        self.assertEqual(j.admit(T,W,"portal-1","report4","auxiliary")["status"],"CHARGED")
        self.assertEqual(j.admit(T,W,"portal-2","report4","report")["status"],"CHARGED")
        j.finish(T,"complete","a"*64)
        w=j.close()
        ctx=multiprocessing.get_context("spawn")
        q=ctx.Queue();self.addCleanup(q.close)
        proc=ctx.Process(target=next_process,args=(self.path,w,q));proc.start()
        proc.join(20)
        if proc.is_alive():proc.kill();proc.join();self.fail("child timeout")
        self.assertEqual(proc.exitcode,0)
        out=q.get(timeout=5);self.assertEqual(out[0],"ok",out)
        self.assertEqual(out[1]["charged_counts"],{"minute":3,"hour":3,"day":3})
        self.assertEqual(out[2],{("report4","auxiliary"):1,("report4","report"):1,("report3","report"):1})
        k=self.reopen(out[3]);self.assertEqual(k.state.areas["fixture-ajo-01"]["status"],"complete")
        with self.assertRaises(ValueError):claim(k,"fixture-ajo-01",3,T+2)
        with self.assertRaises(ValueError):claim(k,"fixture-ajo-02",1,T+2)
        claim(k,"fixture-ajo-02",3,T+2)
        self.assertEqual(k.admit(T+2,W,"portal-1","report4","report")["charged_counts"]["minute"],4)
        self.assertEqual(k.admit(T+2,W,"portal-2","report4","auxiliary")["status"],"WAIT")
        k.finish(T+2,"complete","c"*64);k.close()
    def test_rolling_boundary_and_midnight(self):
        j=self.first(budget.Policy(1,2,3))
        # T is near a calendar boundary only by construction below; exact windows
        # are independent of calendar midnight.
        midnight=(T//86400000+1)*86400000
        w=budget.Window(midnight-1000,midnight+86400000-1000)
        claim(j,"fixture-other-01",1,midnight-1,w,cap=4)
        self.assertEqual(j.admit(midnight-1,w,"a","other","auxiliary")["status"],"CHARGED")
        self.assertEqual(j.admit(midnight,w,"b","other","auxiliary")["status"],"WAIT")
        self.assertEqual(j.admit(midnight+59999,w,"b","other","auxiliary")["status"],"CHARGED")
        self.assertEqual(j.admit(midnight+119999,w,"c","other","auxiliary")["status"],"WAIT")
        self.assertEqual(j.admit(midnight+3599999,w,"c","other","auxiliary")["status"],"CHARGED")
        j.finish(midnight+3599999,"complete","a"*64)
        h=j.close()
        k=self.reopen(h,budget.Policy(1,2,3))
        w2=budget.Window(midnight+3600000,midnight+90000000)
        claim(k,"fixture-connect-01",2,midnight+7200000,w2)
        self.assertEqual(k.admit(midnight+7200000,w2,"a","connectivity","auxiliary")["status"],"WAIT")
        self.assertEqual(k.admit(midnight+86399999,w2,"a","connectivity","auxiliary")["status"],"CHARGED")
        k.finish(midnight+86399999,"complete","b"*64);k.close()
    def test_retry_only_failed_reviewed(self):
        j=self.first();claim(j,"fixture-ajo-01",1)
        j.admit(T,W,"x","report4","auxiliary");j.finish(T,"failed_reviewed","d"*64)
        h=j.close();k=self.reopen(h)
        with self.assertRaises(ValueError):claim(k,"fixture-ajo-01",2,T+1)
        with self.assertRaises(ValueError):claim(k,"fixture-ajo-01",2,T+1,retry_of="d"*64)
        claim(k,"fixture-ajo-01",2,T+1,retry_of="d"*64,review_sha256="e"*64)
        r=k.admit(T+1,W,"x","report4","report")
        self.assertEqual(r["charged_counts"]["day"],2)
        k.finish(T+1,"complete","f"*64)
        with self.assertRaises(ValueError):claim(k,"fixture-ajo-01",3,T+1,retry_of="f"*64,review_sha256="e"*64)
        k.close()
    def test_duplicate_and_cap(self):
        j=self.first();claim(j,"fixture-ajo-01",1,cap=2)
        j.admit(T,W,"a","report4","auxiliary")
        self.assertEqual(j.admit(T,W,"a","report4","auxiliary")["status"],"DUPLICATE_HOLD")
        j.admit(T,W,"b","report4","report")
        self.assertEqual(j.admit(T,W,"c","report4","report")["status"],"ATTEMPT_CAP_HOLD")
        self.assertEqual(sum(j.totals().values()),2)
        j.finish(T,"complete","a"*64);j.close()
    def test_global_hold_survives(self):
        j=self.first();claim(j,"fixture-ajo-01",1)
        j.admit(T,W,"a","report4","auxiliary");j.hold(T,"throttle")
        k=self.reopen(j.close())
        self.assertEqual(k.state.hold,"throttle")
        self.assertEqual(k.state.areas["fixture-ajo-01"]["status"],"uncertain")
        with self.assertRaises(ValueError):claim(k,"fixture-ajo-02",2,T+1)
        self.assertEqual(sum(k.totals().values()),1);k.close()
    def test_clock_regression_persists_hold(self):
        j=self.first();claim(j,"fixture-ajo-01",1)
        j.admit(T+1,W,"a","report4","auxiliary")
        with self.assertRaises(ValueError):j.admit(T,W,"b","report4","report")
        k=self.reopen(j.close());self.assertEqual(k.state.hold,"clock_uncertain")
        self.assertEqual(sum(k.totals().values()),1);k.close()
    def test_crash_and_competing_writer(self):
        j=self.first();claim(j,"fixture-ajo-01",1)
        j.admit(T,W,"a","report4","auxiliary")
        with self.assertRaises(ValueError):j.close()
        with self.assertRaises(RuntimeError):self.reopen(j.witness)
        # No auto-release/reset even after independent client creation.
        with self.assertRaises(RuntimeError):self.reopen(j.witness)
    def test_independent_paid_arrival_witness(self):
        j=self.first();claim(j,"fixture-ajo-01",1)
        receipt=j.admit(T,W,"a","report4","auxiliary")
        self.assertEqual(receipt["status"],"CHARGED")
        observer=obj(DiskContainer(self.path))
        raw,_=observer.read("head.json");head=m.canonical(raw)
        raw,_=observer.read("packs/"+head["hash"]+".bin")
        self.assertEqual(m.sha(raw),head["hash"])
        event=m.unpack(raw)["event"]
        self.assertEqual(event["op"],"charge")
        self.assertEqual(event["data"],{"ticket_id":f"{1:032x}","request_id":"a","lane":"report4","kind":"auxiliary"})
        self.assertTrue(all(receipt[k] is False for k in m.FLAGS))
        j.hold(T,"uncertain");j.close()
    def test_wrong_witness_and_policy(self):
        j=self.first();h=j.close()
        with self.assertRaises(ValueError):self.reopen("f"*64)
    def test_policy_change(self):
        j=self.first();h=j.close()
        with self.assertRaises(ValueError):self.reopen(h,budget.Policy(5,8,12))
    def test_session_grant(self):
        j=self.first();h=j.close()
        k=self.reopen(h);h=k.close()
        l=self.reopen(h);h=l.close()
        self.assertEqual(l.head["reserved_ops"],6000)
        with self.assertRaises(ValueError):self.reopen(h)
    def test_no_scope_widening(self):
        j=self.first();claim(j,"fixture-ajo-01",1)
        with self.assertRaises(ValueError):j.admit(T,W,"x","report3","report")
        with self.assertRaises(ValueError):j.admit(T,budget.Window(T,T+1000),"x","report4","report")
        with self.assertRaises(ValueError):claim(j,"fixture-ajo-02",2)
        self.assertEqual(j.totals(),{})
    def test_match_existing_rolling_ledger(self):
        j=self.first();claim(j,"fixture-other-01",1)
        with tempfile.TemporaryDirectory() as tmp:
            local=budget.Ledger(Path(tmp)/"budget.db",POLICY,create=True)
            try:
                for i,offset in enumerate([0,0,1,1,2,60000,60000,60001,3600000,3600000]):
                    a=j.admit(T+offset,W,str(i),"other","auxiliary")
                    b=local.admit(T+offset,W,str(i),"other","auxiliary")
                    self.assertEqual(a["status"],b["status"])
                    self.assertEqual(a["charged_counts"],b["charged_counts"])
            finally:local.close()

class FaultTests(unittest.TestCase):
    def setUp(self):
        self.c=OfflineContainer()
        self.j=m.SharedFixture(obj(self.c),POLICY,initialize=True)
        claim(self.j,"fixture-ajo-01",1)
    def test_failed_cas_never_grants(self):
        self.c.fail_cas=True
        with self.assertRaises(RuntimeError):self.j.admit(T,W,"a","report4","auxiliary")
        self.assertEqual(self.j.totals(),{})
        self.assertIsNotNone(self.c.lock)
        with self.assertRaises(ValueError):self.j.admit(T,W,"b","report4","report")
    def test_ambiguous_cas_never_grants(self):
        self.c.lose_ack=True
        with self.assertRaises(RuntimeError):self.j.admit(T,W,"a","report4","auxiliary")
        self.assertTrue(self.j.broken);self.assertIsNotNone(self.c.lock)
        with self.assertRaises(RuntimeError):m.SharedFixture(obj(self.c),POLICY,expected_head=self.j.witness)
    def test_corrupt_pack_stops_restore(self):
        self.j.admit(T,W,"a","report4","report")
        self.j.finish(T,"complete","a"*64)
        h=self.j.close()
        key=next(k for k in self.c.data if "/packs/" in k)
        self.c.data[key]+=b"x"
        with self.assertRaises(ValueError):m.SharedFixture(obj(self.c),POLICY,expected_head=h)
    def test_manual_break_is_not_resume(self):
        self.j.admit(T,W,"a","report4","auxiliary")
        # Simulate external administrator intervention only in the double.
        self.c.lock=None
        with self.assertRaisesRegex(ValueError,"active attempt"):m.SharedFixture(obj(self.c),POLICY,expected_head=self.j.witness)
        self.assertIsNotNone(self.c.lock)
    def test_stale_fence(self):
        self.c.lock=None
        with self.assertRaises(RuntimeError):self.j.admit(T,W,"a","report4","auxiliary")
        self.assertEqual(self.j.totals(),{})

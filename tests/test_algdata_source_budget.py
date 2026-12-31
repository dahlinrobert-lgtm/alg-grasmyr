import concurrent.futures
from pathlib import Path
import tempfile
import unittest

from scripts.algdata_source_budget import BudgetHold,Ledger,Policy,Window,capacity_review

T=1_800_000_000_000

class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"budget.db"
        self.policy=Policy(2,3,4)
        self.window=Window(T,T+86_400_000)
        self.j=Ledger(self.path,self.policy,create=True)
        self.addCleanup(lambda:self.j.close())

    def charge(self,i,at=T,lane="report4",kind="auxiliary"):
        return self.j.admit(at,self.window,str(i),lane,kind)

    def test_shared_minutes_lanes(self):
        self.assertEqual(self.charge(1,lane="report3")["status"],"CHARGED")
        self.assertEqual(self.charge(2,lane="discovery")["status"],"CHARGED")
        r=self.charge(3,lane="report4")
        self.assertEqual((r["status"],r["not_before_ms"]),("WAIT",T+60_000))
        self.assertEqual(self.charge(3,T+59_999)["status"],"WAIT")
        self.assertEqual(self.charge(3,T+60_000,kind="report")["status"],"CHARGED")
        self.assertEqual(self.j.totals(),{("report3","auxiliary"):1,("discovery","auxiliary"):1,("report4","report"):1})
        self.assertEqual(self.charge(4,T+60_000)["not_before_ms"],T+3_600_000)

    def test_rolling_day_not_calendar_reset(self):
        self.charge(1);self.charge(2);self.charge(3,T+60_000)
        self.charge(4,T+3_600_000)
        self.assertEqual(self.charge(5,T+3_600_001)["status"],"WINDOW_EXHAUSTED")
        following=Window(T+86_400_000,T+172_800_000)
        self.assertEqual(self.j.admit(T+86_400_000,following,"5","report3","report")["status"],"CHARGED")
        self.assertEqual(self.j.admit(T+86_400_000,following,"6","report4","report")["status"],"CHARGED")
        self.assertEqual(self.j.admit(T+86_400_000,following,"7","report4","report")["status"],"WAIT")

    def test_reopen_and_no_refund(self):
        self.charge(1);self.charge(2)
        self.j.close();self.j=Ledger(self.path,self.policy)
        self.assertEqual(self.charge(3)["status"],"WAIT")
        self.assertEqual(self.charge(1)["status"],"DUPLICATE_HOLD")

    def test_policy_change_never_resets(self):
        with self.assertRaises(BudgetHold):Ledger(self.path,Policy(3,4,5))
        with self.assertRaises(FileExistsError):Ledger(self.path,self.policy,create=True)

    def test_missing_ledger_no_reset(self):
        with self.assertRaises(BudgetHold):Ledger(Path(self.tmp.name)/"missing.db",self.policy)

    def test_clock_regression_and_explicit_day_window(self):
        self.charge(1,T+1)
        with self.assertRaises(BudgetHold):self.charge(2,T)
        self.assertEqual(self.charge(2,T+86_400_000)["status"],"OUTSIDE_WINDOW")

    def test_durable_hold(self):
        self.charge(1);self.j.hold(T,"throttle")
        self.j.close();self.j=Ledger(self.path,self.policy)
        self.assertEqual(self.charge(2,T+60_000)["status"],"HOLD")
        self.assertEqual(self.j.consider_area(T+60_000,self.window,1)["status"],"HOLD")

    def test_area_advisory_no_charge(self):
        self.assertEqual(self.j.consider_area(T,self.window,2)["status"],"ROOM")
        self.assertEqual(self.j.totals(),{})
        self.charge(1)
        self.assertEqual(self.j.consider_area(T,self.window,2)["status"],"WAIT")
        self.assertEqual(self.j.consider_area(T,self.window,3)["status"],"AREA_EXCEEDS_BUDGET")

    def test_concurrent_local_writers(self):
        def work(i):
            j=Ledger(self.path,self.policy)
            try:return j.admit(T,self.window,str(i),"report3","auxiliary")["status"]
            finally:j.close()
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            outcomes=list(pool.map(work,range(8)))
        self.assertEqual(outcomes.count("CHARGED"),2)
        self.assertEqual(outcomes.count("WAIT"),6)

    def test_denial_not_authority(self):
        for i in range(3):
            r=self.charge(i)
            self.assertFalse(r["source_execution_allowed"])
            self.assertFalse(r["activation_allowed"])

    def test_invalid_inputs(self):
        with self.assertRaises(BudgetHold):Policy(True,2,3)
        with self.assertRaises(BudgetHold):Window(T,T)
        with self.assertRaises(BudgetHold):self.charge(1,lane="unknown")


class PlanningTests(unittest.TestCase):
    def test_120_eight_hours_with_reserves(self):
        r=capacity_review(areas=120,requests_per_area=30,window_minutes=480,
                          policy=Policy(30,600,4800),other_requests=600,retry_requests=360)
        self.assertEqual(r["estimated_area_requests"],3600)
        self.assertEqual(r["total_planned_requests"],4560)
        self.assertEqual(r["mean_requests_per_hour_ceiling"],570)
        self.assertTrue(r["arithmetic_fits"])
        self.assertFalse(r["source_update_window_verified"])
        self.assertFalse(r["activation_allowed"])

    def test_120_area_paced_shared_window(self):
        # 120 area envelopes + 20 other + 12 retry reserve envelopes.
        # Invented timing: 30 charges/area, one per second, start every 3 min 2 sec.
        # No claim about real duration or source capacity.
        with tempfile.TemporaryDirectory() as tmp:
            j=Ledger(Path(tmp)/"paced.db",Policy(30,600,4800),create=True)
            window=Window(T,T+8*3_600_000)
            try:
                max_counts={"minute":0,"hour":0,"day":0}
                for batch in range(152):
                    start=T+batch*182_000
                    self.assertEqual(j.consider_area(start,window,30)["status"],"ROOM")
                    lane="report4" if batch<120 or batch>=140 else "report3"
                    for n in range(30):
                        r=j.admit(start+n*1000,window,f"{batch}-{n}",lane,
                                  "report" if n==29 else "auxiliary")
                        self.assertEqual(r["status"],"CHARGED")
                        for k,v in r["charged_counts"].items():max_counts[k]=max(max_counts[k],v)
                self.assertEqual(max_counts,{"minute":30,"hour":600,"day":4560})
                self.assertEqual(sum(j.totals().values()),4560)
            finally:j.close()

    def test_larger_scope_requires_review(self):
        r=capacity_review(areas=3237,requests_per_area=30,window_minutes=1440,
                          policy=Policy(30,600,4800))
        self.assertEqual(r["total_planned_requests"],97110)
        self.assertFalse(r["arithmetic_fits"])
        self.assertEqual(r["mean_requests_per_hour_ceiling"],4047)

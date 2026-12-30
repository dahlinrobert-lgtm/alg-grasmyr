import asyncio
import copy
import json
import unittest
from datetime import timedelta
from types import SimpleNamespace

from scripts import snapshot_national_afo as producer
from scripts.afo_cloud_journal import SyntheticHandoff
from scripts.afo_report3_strict import (
    ROSTER_SCHEMA, freeze_strict, validate_basis, run_strict_packed, validate_success,
)
from scripts.afo_recovery_adapter import report_title, make_record
from scripts.afo_recovery_checkpoint import ReviewAreaError
from scripts.afo_packed_cloud_candidate import unpack
from scripts.afo_packed_sdk_objects import SdkPackedObjects
from tests.test_afo_packed_sdk_objects import FixtureContainer, CONDITION
from tests.test_afo_compact_candidate import basis, record


class Select:
    def __init__(self, options, value=None, wrong=False):
        self.options, self.value, self.wrong = options, value, wrong

    def locator(self, name):
        assert name == "option"
        return self

    async def evaluate_all(self, script):
        return copy.deepcopy(self.options)

    async def select_option(self, *, value):
        self.value = "wrong" if self.wrong else value

    async def input_value(self):
        return self.value


def option(label, value):
    return {"label":label,"value":value,"disabled":False}


class Page:
    offline_fixture = True

    def __init__(self, browser):
        self.b = browser
        items = browser.items
        self.selects = [
            Select([], json.dumps({"Id":"3","Name":"ÄFO","HuntingArea":"0"})),
            Select([option("Synthetic","01")]),
            Select([option(i["afo_name"],i["afo_portal_value"]) for i in items]),
            Select([option(producer.SEASON,"fixture-from")], wrong=browser.wrong_readback),
            Select([option(producer.SEASON,"fixture-to")]),
        ]
        if browser.wrong_label:
            self.selects[3].options = [option("2025/2026","fixture-from")]
        if browser.duplicate_label:
            self.selects[3].options.append(option(producer.SEASON,"other"))
        self.closed = False

    def locator(self, name):
        if name == "select":
            return self
        if "optTypeAFO" in name:
            return self
        if "Visa statistik" in name:
            return self
        raise AssertionError(name)

    def nth(self, n):
        return self.selects[n]

    async def count(self):
        return 1

    async def check(self):
        pass

    async def is_checked(self):
        return True

    async def wait_for_timeout(self, ms):
        pass

    async def evaluate(self, script):
        return []

    async def close(self):
        self.closed = True

    def item(self):
        return next(i for i in self.b.items if i["afo_portal_value"] == self.selects[2].value)

    async def click(self):
        i = self.item()
        if self.b.pause == i["afo_id"]:
            raise SyntheticHandoff()
        self.b.clicks.append(i["afo_id"])

    def expect_response(self, predicate, timeout):
        page = self
        item = self.item()
        browser = self.b
        class Response:
            url = producer.PORTAL_URL + "LoadData/GetData"
            request = SimpleNamespace(method="POST")
            status = browser.status
            ok = status == 200
            async def json(self):
                raw = record(item, 30, large=browser.large)["raw_area_rows"]
                if item["afo_id"] in browser.bad:
                    raw[0][1]["Text"] = "2025/2026"
                return {"Data":{"ReportName":report_title(item),"TableDataFormatted":raw}}
        response = Response()
        assert predicate(response)
        assert not predicate(SimpleNamespace(url="https://fixture.invalid/LoadData/GetData",
                                            request=response.request))
        class Info:
            @property
            def value(self):
                async def value():
                    return response
                return value()
        class Wait:
            async def __aenter__(self):
                return Info()
            async def __aexit__(self, *exc):
                return False
        return Wait()


class Browser:
    offline_fixture = True

    def __init__(self, items, *, pause=None, bad=(), wrong_label=False,
                 wrong_readback=False, duplicate_label=False, status=200, large=False):
        self.items, self.pause, self.bad = items, pause, set(bad)
        self.wrong_label, self.wrong_readback = wrong_label, wrong_readback
        self.duplicate_label, self.status, self.large = duplicate_label, status, large
        self.pages, self.clicks = [], []

    async def prepare(self, browser):
        assert browser is self
        p = Page(self)
        self.pages.append(p)
        return p


class StrictTests(unittest.IsolatedAsyncioTestCase):
    def setup_fixture(self,n=3,limit=None):
        self.clock, old = basis(n=n)
        self.items = list(old["candidates"].values())
        self.roster = {"schema":ROSTER_SCHEMA,"observed_utc":self.clock.isoformat(),
                       "afo_ids":[i["afo_id"] for i in self.items]}
        self.choices = {"from":{"label":producer.SEASON,"value":"fixture-from"},
                        "to":{"label":producer.SEASON,"value":"fixture-to"}}
        self.b = freeze_strict(old["collection_id"],self.items,self.roster,self.choices,
                               self.clock,source_attempt_limit=limit)
        self.c = FixtureContainer()

    def setUp(self):
        self.setup_fixture()

    def now(self):
        return self.clock

    async def sleep(self, seconds):
        self.clock += timedelta(seconds=seconds)

    def objects(self):
        return SdkPackedObjects(self.c,self.b["collection_id"],if_not_modified=CONDITION)

    async def execute(self, browser, **kw):
        return await run_strict_packed(self.objects(),self.b,browser,self.now,self.sleep,
                                      prepare=browser.prepare,**kw)

    def test_exact_independent_roster_and_frozen_scope(self):
        validate_basis(self.b)
        for roster in (dict(self.roster,afo_ids=self.roster["afo_ids"][:-1]),
                       dict(self.roster,afo_ids=["01-999"]+self.roster["afo_ids"][1:]),
                       dict(self.roster,observed_utc=(self.clock-timedelta(days=2)).isoformat()),
                       dict(self.roster,observed_utc=(self.clock+timedelta(seconds=1)).isoformat())):
            with self.assertRaises(ValueError):
                freeze_strict(self.b["collection_id"],self.items,roster,self.choices,self.clock)
        for key,val in (("roster_sha256","0"*64),("catalogue_sha256","0"*64),
                        ("source_attempt_limit",True),("extra","bad")):
            with self.assertRaises(ValueError):
                validate_basis(dict(self.b,**{key:val}))

    async def test_invalid_frozen_basis_and_nonfixture_stop_before_io(self):
        self.b["roster_sha256"] = "0"*64
        browser = Browser(self.items)
        with self.assertRaises(ValueError):
            await self.execute(browser,initialize=True)
        self.assertEqual(self.c.calls,[])
        self.assertEqual(browser.pages,[])
        self.setup_fixture()
        browser.offline_fixture = False
        with self.assertRaises(ValueError):
            await self.execute(browser,initialize=True)
        self.assertEqual(self.c.calls,[])

    async def test_wrong_season_and_ambiguous_choice_no_click(self):
        for kwargs in ({"wrong_label":True},{"duplicate_label":True},{"wrong_readback":True}):
            self.setup_fixture()
            browser = Browser(self.items,**kwargs)
            r = await self.execute(browser,initialize=True)
            self.assertFalse(r["receipt"]["complete"])
            self.assertFalse(r["receipt"]["global_hold"])
            self.assertEqual(browser.clicks,[])
            self.assertEqual(r["receipt"]["source_attempts_reserved"],3)
            self.assertTrue(all(x["status"]=="review" for x in r["receipt"]["pending"].values()))

    async def test_targeted_repair_retains_capture_and_successes(self):
        first = Browser(self.items,bad={"01-002"})
        a = await self.execute(first,initialize=True)
        self.assertEqual(a["receipt"]["success_ids"],["01-001","01-003"])
        old = {k:v for k,v in self.c.data.items() if "/packs/" in k}
        rejected = [unpack(v) for v in old.values()]
        self.assertTrue(any("rejected_capture" in json.dumps(e["manifest"]) for e in rejected))
        second = Browser(self.items)
        b = await self.execute(second,expected_head=a["head"],repaired_ids=["01-002"])
        self.assertTrue(b["receipt"]["complete"])
        self.assertEqual(second.clicks,["01-002"])
        self.assertEqual(b["receipt"]["source_attempts_reserved"],4)
        self.assertTrue(old.items() <= self.c.data.items())
        self.assertTrue(all(p.closed for p in first.pages+second.pages))

    async def test_attempt_budget_persisted_across_handoff(self):
        self.setup_fixture(limit=2)
        first = Browser(self.items,pause="01-002")
        a = await self.execute(first,initialize=True,controlled_handoff=True)
        self.assertTrue(a["handoff"])
        second = Browser(self.items)
        b = await self.execute(second,expected_head=a["head"])
        self.assertEqual(first.clicks,["01-001"])
        self.assertEqual(second.clicks,[])
        self.assertFalse(b["receipt"]["complete"])
        self.assertTrue(b["receipt"]["source_budget_exhausted"])
        self.assertEqual(b["receipt"]["source_attempts_reserved"],2)

    async def test_global_budget_stops_even_after_normal_successes(self):
        self.setup_fixture(limit=2)
        first=Browser(self.items)
        a=await self.execute(first,initialize=True)
        self.assertEqual(first.clicks,["01-001","01-002"])
        self.assertEqual(a["receipt"]["source_attempts_reserved"],2)
        self.assertTrue(a["receipt"]["source_budget_exhausted"])
        second=Browser(self.items)
        b=await self.execute(second,expected_head=a["head"])
        self.assertEqual(second.clicks,[])
        self.assertEqual(b["receipt"]["pending"]["01-003"]["attempts"],0)

    async def test_resume_replays_capture_even_if_record_digest_recomputed(self):
        import tempfile
        from pathlib import Path
        from scripts.afo_recovery_checkpoint import area_state, create, digest
        browser=Browser(self.items)
        page=await browser.prepare(browser)
        item=self.items[0]
        capture=await producer.collect_one(page,item,producer.SEASON,recovery_capture=True,
                                           clock=self.now,strict_season=self.choices)
        result=make_record(item,self.b,capture)
        start={"basis_sha256":digest(self.b),"afo_id":item["afo_id"],"attempt":1,
               "started_utc":self.clock.isoformat()}
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            area=root/"areas"/item["afo_id"]
            create(area/"01.start.json",start)
            result["source_capture"]["strict_season_readback"]["from"]["value"]="wrong"
            create(area/"01.result.json",{"start_sha256":digest(start),"status":"success",
                   "finished_utc":self.clock.isoformat(),"record":result,"record_sha256":digest(result)})
            with self.assertRaises(ReviewAreaError):
                area_state(root,self.b,item["afo_id"])

    async def test_global_hold_durable_no_next_area(self):
        first=Browser(self.items,status=429)
        a=await self.execute(first,initialize=True)
        self.assertTrue(a["receipt"]["global_hold"])
        self.assertEqual(first.clicks,["01-001"])
        second=Browser(self.items)
        b=await self.execute(second,expected_head=a["head"])
        self.assertTrue(b["receipt"]["global_hold"])
        self.assertEqual(second.clicks,[])

    async def test_deadline_before_first_attempt(self):
        self.clock += timedelta(minutes=90)
        browser=Browser(self.items)
        a=await self.execute(browser,initialize=True)
        self.assertFalse(a["receipt"]["complete"])
        self.assertEqual(a["receipt"]["source_attempts_reserved"],0)
        self.assertEqual(browser.clicks,[])

    async def test_replay_rejects_modified_capture_or_interval(self):
        browser=Browser(self.items)
        page=await browser.prepare(browser)
        item=self.items[0]
        capture=await producer.collect_one(page,item,producer.SEASON,recovery_capture=True,
                                           clock=self.now,strict_season=self.choices)
        result=make_record(item,self.b,capture)
        validate_success(item,self.b,result,self.clock,self.clock)
        altered=copy.deepcopy(result)
        altered["source_capture"]["strict_season_readback"]["from"]["label"]="2025/2026"
        with self.assertRaises(ReviewAreaError):
            validate_success(item,self.b,altered,self.clock,self.clock)
        with self.assertRaises(ReviewAreaError):
            validate_success(item,self.b,result,self.clock+timedelta(seconds=1),self.clock+timedelta(seconds=2))
        altered=copy.deepcopy(result)
        altered["source_capture"]["tables"]=[{"rows":[["different"]]}]
        # Capture itself is part of record; recomputed record must still agree.
        # Alter a derived field, rather than assuming independent DOM provenance.
        altered["areas_with_kills_count"]=99
        with self.assertRaises(ReviewAreaError):
            validate_success(item,self.b,altered,self.clock,self.clock)

    async def test_national_actual_adapter_and_packed_two_runner_fixture(self):
        self.setup_fixture(n=129)
        first=Browser(self.items,pause="01-065",large=True)
        a=await self.execute(first,initialize=True,controlled_handoff=True)
        self.assertTrue(a["handoff"])
        old={k:v for k,v in self.c.data.items() if "/packs/" in k}
        second=Browser(self.items,large=True)
        b=await self.execute(second,expected_head=a["head"])
        r=b["receipt"]
        self.assertTrue(r["complete"])
        self.assertEqual(first.clicks+second.clicks,self.roster["afo_ids"])
        self.assertEqual(r["source_attempts_reserved"],130)
        self.assertEqual(r["deletion_events"],0)
        self.assertEqual(r["historical_alerts"],0)
        self.assertTrue(old.items() <= self.c.data.items())
        packs=[v for k,v in self.c.data.items() if "/packs/" in k]
        self.assertEqual(sum(len(unpack(v)["new_rows"]) for v in packs),3237)
        self.assertEqual(len(packs),261)
        print("STRICT_METRICS",{"areas":len(r["success_ids"]),"rows":3237,
              "attempts":r["source_attempts_reserved"],"packs":len(packs),
              "bytes":sum(map(len,packs)),"ops":[a["operations"],b["operations"]]})

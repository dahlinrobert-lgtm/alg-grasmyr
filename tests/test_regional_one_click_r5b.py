import asyncio
import copy
import csv
import io
import json
from pathlib import Path
import tempfile
import unittest

from scripts import regional_checkpoint_r5 as r5
from scripts.download_statistics import CSV_FIELDS, URL
from scripts.regional_one_click_r5b import exact_selection, reserve_and_rehearse
from tests.test_regional_checkpoint_r5 import fixture, T, L, E


def state(c, rows=()):
    return {"form_controls":[{"value":json.dumps({"Id":4,"Name":"ÄJO"})},
            {"value":"c","selected_text":c["county"]},{"value":"a","selected_text":c["afo_name"]},
            {"value":r5.SEASON,"selected_text":r5.SEASON},{"value":r5.SEASON,"selected_text":r5.SEASON},
            {"value":c["area_portal_id"],"selected_text":c["area_label_raw"]}],
            "radios":[{"name":"optTypeAFO","value":"G","checked":True}],
            "tables":[{"rows":list(rows)}] if rows else []}


def fixture_payload(c, at=L):
    values=[c["area_display_id"],c["area_name"],"Nej"]+["0"]*(len(CSV_FIELDS)-3)
    buf=io.StringIO(newline="")
    writer=csv.writer(buf,delimiter=";")
    writer.writerow(CSV_FIELDS)
    writer.writerow(values)
    data=buf.getvalue().encode("utf-8-sig")
    raw={"offline_fixture_only":True,"source_url":URL,"inspected_at_utc":at,
         "county":c["county"],"afo":c["afo_name"],"selected_area":{"area_id":c["area_portal_id"],
         "display_label":c["area_label_raw"]},"report_config":{"Id":"4","Name":"ÄJO"},
         "boundary_mode":"current","hunting_year_from":r5.SEASON,"hunting_year_to_requested":r5.SEASON,
         "hunting_year_to_selected":r5.SEASON,"navigation_error":None,"errors":[],"data_csv":"report.csv",
         "data_csv_rows":1,"data_csv_size_bytes":len(data),"data_status":"data_rows",
         "report_attempts":[{"attempt":1,"response_status":200,"rendered_rows":True}],
         "before_stats":state(c),"after_stats":state(c,[["Registreringsnummer"],["header"],values])}
    return raw,data


class CompositionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        _,_,self.plan=fixture(self.root)
        self.j=r5.Journal(self.root/"journal.db",self.plan)
        self.addCleanup(lambda:self.j.close())
        self.time=T
        self.calls=[]
    def clock(self):return self.time

    async def transport(self,c):
        self.calls.append(c["area_portal_id"])
        self.assertEqual(self.j.status()["states"].get("inflight"),1)
        self.time=L
        raw,data=fixture_payload(c)
        return r5.canonical(raw),data

    async def test_complete_and_skip(self):
        for _ in range(4):
            self.assertEqual((await reserve_and_rehearse(self.j,self.clock,self.transport))["state"],"complete")
        self.assertEqual(len(set(self.calls)),4)
        self.assertTrue(self.j.status()["all_complete"])
        self.j.materialize(self.root/"candidate")
        self.assertFalse(self.j.status()["publishable"])

    async def test_only_reviewed_failed_area_after_reopen(self):
        x=self.j.reserve(T)
        failed=x[0]
        self.j.fail(*x,T,reason="area_retryable",retry_after=L)
        for _ in range(3):await reserve_and_rehearse(self.j,self.clock,self.transport)
        self.assertNotIn(failed,self.calls)
        self.j.close()
        self.j=r5.Journal(self.root/"journal.db",self.plan)
        await reserve_and_rehearse(self.j,self.clock,self.transport,retry_ids=[failed])
        self.assertEqual(self.calls[-1],failed)
        self.assertEqual(len(self.calls),4)
        self.assertEqual(self.j.status()["attempts"],5)

    async def test_multiple_attempts_hold_no_retry(self):
        async def broken(c):
            raw,data=fixture_payload(c)
            raw["report_attempts"]*=2
            self.time=L
            return r5.canonical(raw),data
        self.assertEqual((await reserve_and_rehearse(self.j,self.clock,broken))["state"],"hold")
        with self.assertRaises(r5.Hold):
            await reserve_and_rehearse(self.j,self.clock,self.transport)
        self.assertEqual(self.calls,[])

    async def test_stale_before_and_wrong_after_hold(self):
        c=self.plan["members"][0]["candidate"]
        raw,data=fixture_payload(c)
        self.assertTrue(exact_selection(raw["before_stats"],c))
        for index in range(6):
            mutated=copy.deepcopy(raw["before_stats"])
            mutated["form_controls"][index]={"value":"wrong","selected_text":"wrong"}
            self.assertFalse(exact_selection(mutated,c))
        async def broken(c):
            raw,data=fixture_payload(c)
            raw["before_stats"]=raw["after_stats"]
            self.time=L
            return r5.canonical(raw),data
        self.assertEqual((await reserve_and_rehearse(self.j,self.clock,broken))["state"],"hold")

    async def test_transport_exception_holds(self):
        async def broken(c):
            raise RuntimeError("unknown transport outcome")
        self.assertEqual((await reserve_and_rehearse(self.j,self.clock,broken))["state"],"hold")
        self.assertEqual(self.j.status()["states"],{"hold":1,"pending":3})

    async def test_cancel_leaves_inflight(self):
        async def broken(c):
            raise asyncio.CancelledError
        with self.assertRaises(asyncio.CancelledError):
            await reserve_and_rehearse(self.j,self.clock,broken)
        self.assertEqual(self.j.status()["states"],{"inflight":1,"pending":3})

    async def test_real_revision_rejected_before_reserve(self):
        plan=copy.deepcopy(self.plan)
        plan["source_revision"]="c"*40
        j=r5.Journal(self.root/"unarmed.db",plan)
        try:
            with self.assertRaisesRegex(r5.Hold,"synthetic plan required"):
                await reserve_and_rehearse(j,self.clock,self.transport)
            self.assertEqual(j.status()["attempts"],0)
        finally:j.close()

    async def test_120_full_contract_targeted_recovery(self):
        other=self.root/"large"
        other.mkdir()
        _,_,plan=fixture(other,n=120)
        j=r5.Journal(other/"j.db",plan)
        calls=[]
        try:
            failed=j.reserve(T)
            j.fail(*failed,T,reason="area_retryable",retry_after=L)
            async def transport(c):
                calls.append(c["area_portal_id"])
                self.time=L
                raw,data=fixture_payload(c)
                return r5.canonical(raw),data
            for _ in range(119):
                self.assertEqual((await reserve_and_rehearse(j,self.clock,transport))["state"],"complete")
            self.assertEqual(len(set(calls)),119)
            self.assertNotIn(failed[0],calls)
            self.assertFalse(j.status()["all_complete"])
            j.close()
            j=r5.Journal(other/"j.db",plan)
            self.assertEqual((await reserve_and_rehearse(j,self.clock,transport,retry_ids=[failed[0]]))["state"],"complete")
            self.assertEqual(calls[-1],failed[0])
            self.assertEqual(j.status()["attempts"],121)
            self.assertEqual(len(set(calls)),120)
            self.assertTrue(j.status()["all_complete"])
            self.assertFalse(j.status()["publishable"])
        finally:j.close()

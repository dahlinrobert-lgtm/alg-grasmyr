import copy
import json
import tempfile
import unittest
import warnings
import zipfile
from pathlib import Path

from scripts import recover_national_afo_artifact as r
from scripts.afo_real_report3_review import review_scope,EVIDENCE
from scripts.afo_season_metadata import CAT,META,ROSTER
from scripts.snapshot_national_afo import archive_complete_batch
from scripts.afo_recovery_checkpoint import ReviewAreaError

class RecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scope=review_scope(*(p.read_bytes() for p in (CAT,META,ROSTER,EVIDENCE)))
        item=next(x for x in scope["candidates"] if x["afo_id"]=="21-007")
        cls.candidates={item["afo_id"]:item}
        cls.historical=Path("data/national_afo_snapshots/21-007/2026-12-30.json").read_bytes()
        cls.target=f"{r.SNAP}/21-007/{r.DAY}.json"

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        ref=self.root/f"data/{r.SNAP}/21-007/{r.REFERENCE_DAY}.json"
        ref.parent.mkdir(parents=True)
        ref.write_bytes(self.historical)
        old=json.loads(self.historical)
        self.dashboard=self.root/"data"/r.DASH
        self.dashboard.write_text(json.dumps({"snapshot_date":r.REFERENCE_DAY}))
        now=copy.deepcopy(old)
        now["snapshot_date"]=r.DAY
        with tempfile.TemporaryDirectory() as tmp:
            p,_=archive_complete_batch([now],Path(tmp)/r.SNAP,now["hunting_season"],set(self.candidates),r.DAY)
            self.selected={self.target:(Path(tmp)/self.target).read_bytes(),r.DASH:p.read_bytes()}

    def zip(self, entries):
        path=self.root/"source.zip"
        with warnings.catch_warnings():
            warnings.simplefilter("ignore",UserWarning)
            with zipfile.ZipFile(path,"w",compression=zipfile.ZIP_DEFLATED) as z:
                for k,v in entries: z.writestr(k,v)
        return path

    def read(self, entries):
        p=self.zip(entries)
        return r.read_zip(p,set(self.candidates),expected_size=p.stat().st_size,expected_sha=r.sha(p.read_bytes()))

    def test_exact_selected_and_older_ignored(self):
        entries=list(self.selected.items())+[(f"{r.SNAP}/21-007/{r.REFERENCE_DAY}.json",b"ignored")]
        self.assertEqual(self.read(entries),self.selected)
        self.assertEqual(self.read([("data/"+k,v) for k,v in entries]),self.selected)

    def test_zip_scope_rejected(self):
        for extra in ("../escape","data/other.json","/file",f"{r.SNAP}/99-999/{r.DAY}.json",
                      f"{r.SNAP}/21-007/2027-01-01.json","data/"+self.target,self.target):
            with self.subTest(extra=extra),self.assertRaises(ValueError):
                self.read(list(self.selected.items())+[(extra,b"x")])
        with self.assertRaises(ValueError): self.read([(r.DASH,self.selected[r.DASH])])

    def test_zip_digest(self):
        p=self.zip(list(self.selected.items()))
        with self.assertRaisesRegex(ValueError,"digest"):
            r.read_zip(p,set(self.candidates),expected_size=p.stat().st_size,expected_sha="0"*64)

    def test_candidate_exact_and_read_only(self):
        receipt,files=r.make_plan(self.root,self.selected,self.candidates)
        self.assertEqual((receipt["afo"],receipt["ajo"],receipt["missing_snapshots"]),(1,2,1))
        self.assertEqual(set(files),{"data/"+self.target,"data/"+r.DASH})
        self.assertFalse((self.root/"data"/self.target).exists())
        self.assertEqual(json.loads(self.dashboard.read_bytes())["snapshot_date"],r.REFERENCE_DAY)

    def test_existing_identical_and_newer_dashboard_preserved(self):
        p=self.root/"data"/self.target
        p.write_bytes(self.selected[self.target])
        self.dashboard.write_text(json.dumps({"snapshot_date":"2027-01-01"}))
        receipt,files=r.make_plan(self.root,self.selected,self.candidates)
        self.assertEqual(receipt["dashboard_action"],"preserve")
        self.assertEqual(files,{})
        self.dashboard.write_bytes(self.selected[r.DASH])
        self.assertEqual(r.make_plan(self.root,self.selected,self.candidates)[1],{})

    def test_existing_conflict_and_dashboard_conflict(self):
        p=self.root/"data"/self.target
        p.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError,"Immutable"):
            r.make_plan(self.root,self.selected,self.candidates)
        p.unlink()
        self.dashboard.write_text(json.dumps({"snapshot_date":r.DAY}))
        with self.assertRaisesRegex(ValueError,"Same-date"):
            r.make_plan(self.root,self.selected,self.candidates)

    def test_reject_bad_row_and_summary_and_dashboard(self):
        for mode in ("missing","wrong_sum","dashboard","wrong_title","wrong_counter"):
            selected=dict(self.selected)
            record=json.loads(selected[self.target])
            if mode=="missing": record["raw_area_rows"].pop()
            if mode=="wrong_sum": record["raw_html_summa_row"][20]="60 (59)"
            if mode=="wrong_title": record["report_name_from_api"]="wrong"
            if mode=="wrong_counter": record["areas_with_kills_count"]+=1
            if mode=="dashboard":
                obj=json.loads(selected[r.DASH]);obj["areas"][0]["fallda_totalt"]=0
                selected[r.DASH]=json.dumps(obj).encode()
            selected[self.target]=json.dumps(record).encode()
            with self.subTest(mode=mode),self.assertRaises((ValueError,ReviewAreaError)):
                r.make_plan(self.root,selected,self.candidates)

    def test_duplicate_json_rejected(self):
        with self.assertRaises(ValueError): r.strict_json(b'{"x":1,"x":2}')

    def test_exact_metadata(self):
        run={"id":r.RUN,"workflow_id":r.WORKFLOW,"head_sha":r.SOURCE_HEAD,
             "head_branch":"main","event":"schedule","run_attempt":1,
             "status":"completed","conclusion":"failure"}
        artifact={"id":r.ARTIFACT,"name":"national-afo-snapshot-batch",
                  "size_in_bytes":r.ZIP_SIZE,"digest":"sha256:"+r.ZIP_SHA,
                  "expired":False,"workflow_run":{"id":r.RUN,"head_sha":r.SOURCE_HEAD,
                         "head_branch":"main","repository_id":1423468723}}
        r.check_run_meta(run,artifact)
        for key in ("id","digest","expired","size_in_bytes"):
            bad=copy.deepcopy(artifact); bad[key]=None
            with self.subTest(key=key),self.assertRaises(ValueError):
                r.check_run_meta(run,bad)

    def test_candidate_receipt_binding_and_apply(self):
        for path in (CAT,META,ROSTER,EVIDENCE):
            dest=self.root/path
            dest.parent.mkdir(parents=True,exist_ok=True)
            dest.write_bytes(path.read_bytes())
        candidate=self.root/"candidate"
        candidate.mkdir()
        rel="data/"+self.target
        dest=candidate/rel
        dest.parent.mkdir(parents=True)
        dest.write_bytes(self.selected[self.target])
        receipt={"status":"REVIEW_CANDIDATE_ONLY","day":r.DAY,"afo":129,"ajo":3237,
                 "approved_head":"a"*40,"source_head":r.SOURCE_HEAD,
                 "run_id":r.RUN,"artifact_id":r.ARTIFACT,"archive_sha256":r.ZIP_SHA,
                 "portal_requests":0,"production_write":False,"missing_snapshots":1,
                 "existing_dashboard_date":r.REFERENCE_DAY,
                 "candidate_files":{rel:r.sha(dest.read_bytes())}}
        raw=json.dumps(receipt).encode()
        (candidate/"receipt.json").write_bytes(raw)
        with self.assertRaisesRegex(ValueError,"digest"):
            r.apply_candidate(self.root,candidate,"a"*40,"0"*64)
        dest.write_bytes(b"tamper")
        with self.assertRaisesRegex(ValueError,"bytes"):
            r.apply_candidate(self.root,candidate,"a"*40,r.sha(raw))
        self.assertFalse((self.root/rel).exists())
        dest.write_bytes(self.selected[self.target])
        self.assertEqual(r.apply_candidate(self.root,candidate,"a"*40,r.sha(raw)),[rel])
        self.assertEqual((self.root/rel).read_bytes(),self.selected[self.target])
        with self.assertRaisesRegex(ValueError,"now exists"):
            r.apply_candidate(self.root,candidate,"a"*40,r.sha(raw))

import concurrent.futures
import json
import os
from pathlib import Path
import tempfile
import unittest

from scripts import regional_owner_ticket_r5b as m
from scripts import regional_checkpoint_r5 as r5

NOW=1_800_000_000_000

def fixture_ticket():
    ticket={"schema":1,"scope":m.scope(),"ticket_id":"a"*32,"revision":"b"*40,
            "not_before_ms":NOW-1000,"not_after_ms":NOW+90000,
            **{f:"c"*64 for f in m.DIGEST_FIELDS}}
    raw=r5.canonical(ticket)
    ctx={"repository":m.REPO,"event":"workflow_dispatch","ref":"refs/heads/main",
        "actor":m.OWNER,"triggering_actor":m.OWNER,"attempt":"1",
        "workflow_ref":m.REPO+"/"+m.WORKFLOW+"@refs/heads/main","confirmation":m.CONFIRMATION,
        "context_mode":m.MODE,"checkout_sha":ticket["revision"],"approved_sha":ticket["revision"],
        "current_main_sha":ticket["revision"],"approved_ticket_sha256":r5.digest(raw),
        "run_id":"123456",**{f:ticket[f] for f in m.DIGEST_FIELDS}}
    return ticket,raw,ctx

def fixture_receipt():
    return {"status":"COMBINED_FIXTURE_PASS","charges":2,"report_charges":1,"reason":None,
            "evidence_sha256":"d"*64,**m.FLAGS}

class TicketTests(unittest.TestCase):
    def setUp(self):
        self.t,self.raw,self.ctx=fixture_ticket()
    def test_exact(self):
        r=m.review(self.raw,self.ctx,NOW)
        self.assertEqual(r["status"],"FIXTURE_REVIEW_ONLY")
        self.assertEqual(r["deadline_ms"],NOW+60000)
        self.assertTrue(all(r[k] is False for k in m.FLAGS))
    def test_context_mutations(self):
        for k in self.ctx:
            with self.subTest(k=k):
                with self.assertRaises(ValueError):m.review(self.raw,dict(self.ctx,**{k:"wrong"}),NOW)
    def test_scope_mutations_even_if_rehashed(self):
        for k in self.t["scope"]:
            with self.subTest(k=k):
                changed=dict(self.t,scope=dict(self.t["scope"],**{k:"wrong"}))
                raw=r5.canonical(changed)
                with self.assertRaises(ValueError):
                    m.review(raw,dict(self.ctx,approved_ticket_sha256=r5.digest(raw)),NOW)
    def test_digest_mutations_even_if_rehashed(self):
        for k in m.DIGEST_FIELDS:
            raw=r5.canonical(dict(self.t,**{k:"e"*64}))
            with self.assertRaises(ValueError):m.review(raw,dict(self.ctx,approved_ticket_sha256=r5.digest(raw)),NOW)
    def test_window(self):
        for now in (NOW-1001,NOW+90000,True,1.0):
            with self.assertRaises(ValueError):m.review(self.raw,self.ctx,now)
    def test_too_long(self):
        raw=r5.canonical(dict(self.t,not_after_ms=NOW+300000))
        with self.assertRaises(ValueError):m.review(raw,dict(self.ctx,approved_ticket_sha256=r5.digest(raw)),NOW)
    def test_noncanonical(self):
        for raw in (self.raw+b"\n",b'{"schema":1,"schema":1}',b"x"*(m.MAX_PACKET+1)):
            with self.assertRaises(ValueError):m.review(raw,self.ctx,NOW)
    def test_bool_int(self):
        raw=r5.canonical(dict(self.t,scope=dict(self.t["scope"],clicks=True)))
        with self.assertRaises(ValueError):m.review(raw,dict(self.ctx,approved_ticket_sha256=r5.digest(raw)),NOW)
    def test_live_mode_rejected(self):
        raw=r5.canonical(dict(self.t,scope=dict(self.t["scope"],mode="LIVE")))
        with self.assertRaises(ValueError):m.review(raw,dict(self.ctx,approved_ticket_sha256=r5.digest(raw)),NOW)

class CustodyTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.t,self.raw,self.ctx=fixture_ticket()
    def claim(self,a):return a.claim(self.raw,self.ctx,NOW)
    def test_receipt_private(self):
        with m.PrivateAttempt(self.root) as a:
            self.claim(a)
            out=a.finish(fixture_receipt(),NOW+1000)
            self.assertEqual(out["status"],"FIXTURE_CUSTODY_PASS")
            self.assertTrue(all(out[k] is False for k in m.FLAGS))
            with self.assertRaises(ValueError):a.finish(fixture_receipt(),NOW+1001)
        self.assertEqual({p.name for p in self.root.iterdir()},{"attempt.json","receipt.json"})
        for p in self.root.iterdir():self.assertEqual(p.stat().st_mode&0o777,0o600)
        self.assertEqual(json.loads((self.root/"receipt.json").read_bytes()),out)
    def test_crash_reopen_cannot_resume(self):
        with m.PrivateAttempt(self.root) as a:self.claim(a)
        with m.PrivateAttempt(self.root) as a:
            with self.assertRaises(ValueError):a.finish(fixture_receipt(),NOW+1000)
            with self.assertRaises((ValueError,FileExistsError)):self.claim(a)
    def test_race_one_claim(self):
        def worker(_):
            with m.PrivateAttempt(self.root) as a:
                try:self.claim(a);return True
                except (ValueError,FileExistsError):return False
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(sum(pool.map(worker,range(8))),1)
    def test_attempt_deadline(self):
        with m.PrivateAttempt(self.root) as a:
            self.claim(a)
            for now in (NOW-1,NOW+60000):
                with self.assertRaises(ValueError):a.finish(fixture_receipt(),now)
        self.assertFalse((self.root/"receipt.json").exists())
    def test_tamper_claim(self):
        with m.PrivateAttempt(self.root) as a:
            self.claim(a)
            (self.root/"attempt.json").write_bytes(b"{}")
            with self.assertRaises(ValueError):a.finish(fixture_receipt(),NOW+1000)
    def test_no_raw_or_authority(self):
        with m.PrivateAttempt(self.root) as a:
            self.claim(a)
            with self.assertRaises(ValueError):a.finish(dict(fixture_receipt(),raw="data"),NOW+1000)
            with self.assertRaises(ValueError):a.finish(fixture_receipt(),NOW+1001)
    def test_receipt_mutations(self):
        for i,change in enumerate(({"source_execution_allowed":True},{"charges":31},
                           {"report_charges":2},{"charges":True},{"evidence_sha256":"wrong"})):
            folder=self.root/str(i);folder.mkdir(mode=0o700)
            with m.PrivateAttempt(folder) as a:
                self.claim(a)
                with self.assertRaises(ValueError):a.finish(dict(fixture_receipt(),**change),NOW+1000)
                with self.assertRaises(ValueError):a.finish(fixture_receipt(),NOW+1001)
    def test_hold(self):
        with m.PrivateAttempt(self.root) as a:
            self.claim(a)
            result=a.finish(dict(fixture_receipt(),status="HOLD",charges=1,report_charges=0,
                                 reason="tls_verification",evidence_sha256=None),NOW+1000)
            self.assertEqual(result["status"],"FIXTURE_CUSTODY_HOLD")
    def test_existing_partial(self):
        (self.root/"attempt.json").touch()
        with m.PrivateAttempt(self.root) as a:
            with self.assertRaises(ValueError):self.claim(a)
    def test_symlink(self):
        (self.root/"attempt.json").symlink_to("/dev/null")
        with m.PrivateAttempt(self.root) as a:
            with self.assertRaises(ValueError):self.claim(a)
    def test_nonprivate_dir(self):
        self.root.chmod(0o755)
        with self.assertRaises(ValueError):m.PrivateAttempt(self.root)
    def test_symlink_dir(self):
        p=self.root/"link";p.symlink_to(self.root,target_is_directory=True)
        with self.assertRaises(OSError):m.PrivateAttempt(p)

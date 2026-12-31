"""Pure local tests; actual TLS + isolated Chromium in separate hosted harness."""
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from scripts import algdata_source_budget as budget
from scripts import regional_https_broker_r5b as b


class BrokerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ledger=budget.Ledger(Path(self.tmp.name)/"budget.db",budget.Policy(30,600,4800),create=True)
        self.addCleanup(self.ledger.close)
        self.token="a"*64
        self.origin="https://127.0.0.1:43210"
        with patch.object(b.ssl,"create_default_context"):
            self.b=b.Broker(self.ledger,budget.Window(0,100000),lambda:1000,self.origin,"ca",self.token)

    def packet(self,**changes):
        p={"op":"request","token":self.token,"url":self.origin+"/","method":"GET",
           "kind":"document","cookie":"","body":""}
        p.update(changes)
        return p

    def test_bad_origin(self):
        for origin in ("https://example.invalid","http://127.0.0.1:43210","https://127.0.0.1:43210/"):
            with self.assertRaises(ValueError):b.fixture_origin(origin)

    def test_bad_token_no_charge(self):
        self.assertEqual(self.b.process(self.packet(token="bad"))["status"],"HOLD")
        self.assertEqual(self.b.count,0)

    def test_report_before_document(self):
        self.assertEqual(self.b.process(self.packet(url=self.origin+"/report",method="POST",
                         kind="fetch",cookie=b.COOKIE,body=b.FORM_VALUE))["status"],"HOLD")
        self.assertEqual(self.b.count,0)

    def test_wrong_origin_no_charge(self):
        self.assertEqual(self.b.process(self.packet(url="https://127.0.0.1:43211/"))["status"],"HOLD")
        self.assertEqual(self.b.count,0)

    def test_early_arm_no_charge(self):
        self.assertEqual(self.b.process({"op":"arm","token":self.token})["status"],"HOLD")
        self.assertEqual(self.b.count,0)

    def test_network_failure_stays_charged(self):
        with patch.object(b.http.client,"HTTPSConnection",side_effect=OSError):
            self.assertEqual(self.b.process(self.packet())["status"],"HOLD")
        self.assertEqual(sum(self.ledger.totals().values()),1)
        self.assertEqual(self.b.process(self.packet())["status"],"HOLD")

    def test_duplicate_frame_keys(self):
        with self.assertRaises(ValueError):b.decode(b'{"op":"a","op":"b"}\n')

    def test_frame_cap(self):
        with self.assertRaises(ValueError):b.decode(b"x"*(b.MAX_FRAME+1))
        with self.assertRaises(ValueError):b.encode({"x":"x"*b.MAX_FRAME})

    def test_no_live_authority(self):
        self.assertFalse(self.b.receipt()["source_execution_allowed"])
        self.assertFalse(self.b.receipt()["activation_allowed"])

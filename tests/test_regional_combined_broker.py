"""Pure checks (no sockets); hosted harness separately exercises real TLS."""
import base64
from collections import Counter
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch,MagicMock

from scripts import algdata_source_budget as budget
from scripts import regional_combined_broker_r5b as m
from scripts import regional_portal_probe_r5b as p

REPORT=p.ORIGIN+p.REPORT_PATH

class CompositionTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.ledger=budget.Ledger(Path(tmp.name)/"budget.db",budget.Policy(30,600,4800),create=True)
        self.addCleanup(self.ledger.close)
        self.token="a"*64
        self.time=0
        with patch.object(p,"candidate_bound",return_value=True),patch.object(p,"exact_limits",return_value=Counter({(p.URL,"GET","document"):1,(REPORT,"POST","xhr"):1})),patch.object(m.ssl,"create_default_context"):
            self.b=m.CombinedBroker(self.ledger,budget.Window(0,100000),lambda:1000,{},[],
                                    "https://127.0.0.1:12345","ca",self.token,monotonic=lambda:self.time)
        self.conn=MagicMock()
        self.res=self.conn.getresponse.return_value
        self.res.status=200
        self.res.getheaders.return_value=[("Content-Type","text/html")]
        self.res.read.return_value=b"fixture"
        self.patch=patch.object(m.http.client,"HTTPSConnection",return_value=self.conn)
        self.tls=self.patch.start();self.addCleanup(self.patch.stop)
    def packet(self,**changes):
        d={"token":self.token,"op":"request","url":p.URL,"method":"GET","kind":"document","headers":{},"body":"","redirected":False}
        d.update(changes);return self.b.process(d)
    def arm(self):
        with patch.object(p,"real_readback",return_value=True),patch.object(p,"one_button",return_value=True),patch.object(p,"has_rendered_report_rows",return_value=False):
            return self.b.process({"op":"arm","token":self.token,"state":{}})
    def report(self):
        return self.packet(url=REPORT,method="POST",kind="xhr",headers={"content-type":"text/plain"},
                           body=base64.b64encode(b"opaque\x00\xff").decode())
    def test_precharge_and_loopback(self):
        def witness(*args,**kwargs):
            self.assertEqual(sum(self.ledger.totals().values()),1)
        self.conn.request.side_effect=witness
        self.assertEqual(self.packet()["status"],"OK")
        self.assertEqual(self.tls.call_args.args,("127.0.0.1",12345))
        self.assertEqual(self.conn.request.call_args.args,("GET","/"))
        self.assertEqual(self.b.receipt()["status"],"HOLD")
    def test_opaque_bytes_once(self):
        self.packet();self.arm()
        self.assertEqual(self.report()["status"],"OK")
        self.assertEqual(self.conn.request.call_args.kwargs["body"],b"opaque\x00\xff")
        self.assertEqual(self.report()["status"],"HOLD")
        self.assertEqual(self.conn.request.call_count,2)
    def test_unarmed(self):
        self.packet();self.assertEqual(self.report()["status"],"HOLD")
        self.assertEqual(self.conn.request.call_count,1)
    def test_wrong_url(self):
        self.assertEqual(self.packet(url=p.URL+"?changed=1")["status"],"HOLD")
        self.tls.assert_not_called()
    def test_expired(self):
        self.time=60;self.assertEqual(self.packet()["status"],"HOLD")
        self.tls.assert_not_called()
    def test_redirect(self):
        self.res.status=307;self.assertEqual(self.packet()["reason"],"redirect")
        self.assertEqual(self.b.receipt()["charges"],1)
        self.assertEqual(self.packet()["status"],"HOLD");self.assertEqual(self.conn.request.call_count,1)
    def test_wrong_token(self):
        self.assertEqual(self.packet(token="b"*64)["status"],"HOLD");self.tls.assert_not_called()
    def test_encoding(self):
        self.res.getheaders.return_value=[("Content-Type","text/html"),("Content-Encoding","gzip")]
        self.assertEqual(self.packet()["status"],"HOLD")
        self.assertEqual(self.b.receipt()["charges"],1)
    def test_oversize(self):
        self.res.read.return_value=b"x"*(m.tls.MAX_REPLY+1)
        self.assertEqual(self.packet()["status"],"HOLD")
    def test_missing_finish(self):
        self.packet();self.arm();self.report()
        self.assertEqual(self.b.receipt()["status"],"HOLD")
        self.assertFalse(self.b.receipt()["publication_allowed"])
    def test_unpaid_finish(self):
        self.assertEqual(self.b.process({"op":"finish","token":self.token,"raw":"","csv":""})["status"],"HOLD")
        self.tls.assert_not_called()
    def test_nonloopback(self):
        with self.assertRaises(ValueError):m.tls.fixture_origin("https://example.invalid:12345")

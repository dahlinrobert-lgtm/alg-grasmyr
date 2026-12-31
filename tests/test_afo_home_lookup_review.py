import copy
import json
import unittest
from unittest.mock import patch
from scripts import afo_home_lookup_review as r
from scripts import afo_home_request_shape as q
from scripts import afo_real_report3_review as scope
from scripts import afo_season_metadata as s

class TestLookupReview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inputs = tuple(p.read_bytes() for p in (s.CAT, s.META, s.ROSTER, scope.EVIDENCE, q.EVIDENCE, r.EVIDENCE))

    def test_exact_historical_shape(self):
        with patch("socket.socket", side_effect=AssertionError("network forbidden")):
            out = r.review(*self.inputs)
            r.validate(out, *self.inputs)
        self.assertEqual((out["afo"],out["ajo"],out["counties"]), (129,3237,20))
        self.assertEqual([x["name"] for x in out["fields"]], ["AfoId","HuntingSeasonEnd","HuntingSeasonStart"])
        self.assertEqual(out["unknown_field_count"],1)
        self.assertIsNone(out["unknown_field_name"])
        self.assertIsNone(out["unknown_field_kind"])
        for k in ("executable","parameter_semantics_verified","response_schema_verified",
                  "endpoint_purpose_verified","transport_qualified","national_collection_authorized",
                  "membership_fresh_source","request_values_retained"):
            self.assertIs(out[k],False)

    def test_all_input_mutations_rejected(self):
        for i in range(len(self.inputs)):
            modified = list(self.inputs)
            modified[i] += b" "
            with self.subTest(i=i), self.assertRaises(ValueError):
                r.review(*modified)

    def test_semantic_mutations_even_with_recomputed_digest(self):
        for key,value in (("transport_qualified",True),("post_submissions_via_guard",False),
                          ("request_shape_status","PASS"),("request_values_retained",True),
                          ("source_gets",12),("unreviewed",True)):
            receipt=json.loads(self.inputs[-1])
            receipt[key]=value
            self.reject_rehashed(receipt)
        for key,value in (("unknown_field_count",0),("transmitted",True),("field_count",3),
                          ("fields",[]),("stage","OTHER"),("request_body_bytes",91)):
            receipt=json.loads(self.inputs[-1])
            receipt["request_shape_observations"][0][key]=value
            self.reject_rehashed(receipt)
        receipt=json.loads(self.inputs[-1])
        receipt["selector_observation"]["head_sha"]="a"*40
        self.reject_rehashed(receipt)

    def reject_rehashed(self,receipt):
        raw=json.dumps(receipt).encode()
        with patch.object(r,"EVIDENCE_SHA256",s.digest(raw)), self.assertRaises(ValueError):
            r.review(*self.inputs[:-1],raw)

    def test_edited_review_rejected(self):
        out=r.review(*self.inputs)
        for k,v in (("unknown_field_name","Guessed"),("unknown_field_kind","INTEGER"),
                    ("executable",True),("transport_qualified",True),("candidate_sha256","x")):
            edited=copy.deepcopy(out)
            edited[k]=v
            with self.subTest(k=k), self.assertRaises(ValueError):
                r.validate(edited,*self.inputs)

    def test_actual_pattern_stays_hold_and_redacted(self):
        out=q.shape(q.JSON,b'{"AfoId":123,"HuntingSeasonStart":"2026/2027","HuntingSeasonEnd":"2026/2027","opaqueField":"HIDDEN"}')
        self.assertEqual(out["shape_status"],"HOLD")
        self.assertEqual(out["unknown_field_count"],1)
        self.assertNotIn("opaqueField",json.dumps(out))
        self.assertNotIn("HIDDEN",json.dumps(out))

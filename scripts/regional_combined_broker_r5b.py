"""R5b.3e offline composition; real TLS is restricted to synthetic loopback.

Virtual historical URLs are scope checks only, never connection targets.
Reuses the #145 bounded Unix socket codec/server and #146 portal admission.
No live entrypoint or permission; no source URL is resolved or forwarded.
"""
from __future__ import annotations

import base64
import http.client
import re
import ssl
import time
from urllib.parse import urlsplit

from scripts import regional_checkpoint_r5 as r5
from scripts import regional_https_broker_r5b as tls
from scripts import regional_portal_probe_r5b as portal
from scripts.regional_report4_contract import assess

MAX_EVIDENCE = 180_000
FIXTURE_COOKIE = "fixture=ok"
FIXTURE_BODY = "synthetic-å".encode()


def unpack(value, limit):
    r5.require(isinstance(value, str) and len(value)<=4*((limit+2)//3), "bounded base64")
    data=base64.b64decode(value,validate=True)
    r5.require(len(data)<=limit,"bounded bytes")
    return data


class CombinedBroker:
    """Serial parent-owned gate, transport and independent evidence verdict."""
    def __init__(self, ledger, window, clock, candidate, requests, origin, ca_file, token,
                 *, monotonic=time.monotonic):
        self.origin=tls.fixture_origin(origin)
        r5.require(isinstance(token,str) and re.fullmatch(r"[a-f0-9]{64}",token),"fixture token")
        self.token=token
        self.gate=portal.PortalAdmission(ledger,window,clock,candidate,requests)
        self.tls=ssl.create_default_context(cafile=str(ca_file))
        self.ledger=ledger
        self.monotonic=monotonic
        self.deadline=monotonic()+60
        self.document_ok=False
        self.finished=False
        self.stopped=False
        self.reason=None
        self.evidence_sha=None

    def halt(self,reason):
        self.stopped=True
        if self.reason is None:self.reason=reason
        self.gate.stop("throttle" if reason=="throttle" else
                       "authorization" if reason=="authorization" else "uncertain")
        return {"status":"HOLD","reason":self.reason}

    def receipt(self):
        g=self.gate.receipt()
        charged=sum(self.ledger.totals().values())
        passed=(self.finished and not self.stopped and g["status"]=="REVIEW_PASS"
                and g["charged"]==charged==2 and g["report_charges"]==1)
        return {"status":"COMBINED_FIXTURE_PASS" if passed else "HOLD",
                "charges":charged,"report_charges":g["report_charges"],
                "reason":self.reason,"evidence_sha256":self.evidence_sha if passed else None,
                "source_execution_allowed":False,"activation_allowed":False,
                "publication_allowed":False}

    def process(self,msg):
        if self.stopped:return {"status":"HOLD","reason":self.reason}
        try:
            r5.require(self.monotonic()<self.deadline and not self.finished,"expired or finished")
            r5.require(msg.get("token")==self.token,"wrong token")
            op=msg.get("op")
            if op=="stop":
                r5.require(set(msg)=={"op","token"},"stop packet")
                return self.halt("browser_stop")
            if op=="arm":
                r5.require(set(msg)=={"op","token","state"} and self.document_ok,"arm packet")
                self.gate.arm(msg["state"])
                return {"status":"ARMED"}
            if op=="finish":
                r5.require(set(msg)=={"op","token","raw","csv"} and self.gate.report_count==1
                           and self.gate.receipt()["status"]=="REVIEW_PASS","finish packet")
                raw=unpack(msg["raw"],MAX_EVIDENCE); csv=unpack(msg["csv"],100_000)
                item=r5.read_json(raw)
                before,after=item["before_stats"],item["after_stats"]
                candidate=self.gate.candidate
                r5.require(portal.real_readback(before,candidate) and portal.real_readback(after,candidate)
                           and portal.one_button(before) and not portal.has_rendered_report_rows(before)
                           and assess(candidate,item["inspected_at_utc"][:10],raw,csv,exit_code=0,
                                      reserved_clicks=1)["status"]=="DATA_ROWS","finish parity")
                self.evidence_sha=r5.digest(r5.canonical({"raw":r5.digest(raw),"csv":r5.digest(csv)}))
                self.finished=True
                return {"status":"FINISHED"}
            r5.require(op=="request" and set(msg)=={"op","token","url","method","kind","headers","body","redirected"}
                       and type(msg["redirected"]) is bool,"request packet")
            doc=msg["url"]==portal.URL and msg["kind"]=="document" and msg["method"]=="GET"
            report=portal.exact_report_url(msg["url"]) and msg["method"]=="POST"
            # Only two invented fixture resources, not the other historical URLs.
            r5.require(doc or report,"fixture resource only")
            body=unpack(msg["body"],portal.MAX_BODY)
            admitted=self.gate.admit(msg["url"],msg["method"],msg["kind"],msg["headers"],
                                     body,redirected=msg["redirected"])
            if admitted is None:return self.halt("admission_hold")
            # Scope checked above; the only physical connection target is loopback.
            p=urlsplit(self.origin)
            conn=http.client.HTTPSConnection(p.hostname,p.port,context=self.tls,timeout=3)
            try:
                headers=dict(admitted["headers"])
                headers["x-fixture-charge"]=admitted["request_id"] # synthetic independent witness only
                conn.request(admitted["method"],"/" if doc else "/report",
                             body=admitted["body"] if report else None,headers=headers)
                res=conn.getresponse()
                if not 200<=res.status<300:
                    return self.halt("redirect" if 300<=res.status<400 else
                                     "throttle" if res.status==429 else
                                     "authorization" if res.status in (401,403) else "http_error")
                hdr=res.getheaders()
                r5.require(not any(k.lower()=="transfer-encoding" for k,v in hdr),"unsupported framing")
                packet=portal.response_packet(res.status,hdr,res.read(tls.MAX_REPLY+1))
                r5.require(len(packet["body"])<=tls.MAX_REPLY and self.monotonic()<self.deadline,"fixture reply bound")
                answer={"status":"OK","http_status":packet["http_status"],"headers":packet["headers"],
                        "body_b64":base64.b64encode(packet["body"]).decode()}
                tls.encode(answer) # ensure response fits before releasing
                if doc:self.document_ok=True
                return answer
            finally:conn.close()
        except ssl.SSLError:
            return self.halt("tls_verification")
        except Exception:
            return self.halt("request_or_transport_uncertain")

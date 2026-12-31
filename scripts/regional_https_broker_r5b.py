"""R5b.3c synthetic HTTPS broker. No actual portal origin or live workflow.

Only a private Unix socket crosses the browser's network namespace. The
broker owns all admission and TLS forwarding. It accepts invented, fixed
fixture requests only; no arbitrary HTTP proxy or backend client.
"""
from __future__ import annotations

import base64
import http.client
import json
import socket
import socketserver
import ssl
from urllib.parse import urlsplit

from scripts import regional_checkpoint_r5 as r5
from scripts.regional_metered_ui_r5b3 import shape
from scripts.regional_transport_boundary_r5b import DOC, REP

MAX_FRAME=400_000
MAX_BODY=1024
MAX_REPLY=200_000
COOKIE="fixture=ok"
FORM_VALUE="fixture-value"


def fixture_origin(url):
    p=urlsplit(url)
    r5.require(p.scheme=="https" and p.hostname=="127.0.0.1"
               and p.port is not None and 1024<=p.port<=65535
               and url==f"https://127.0.0.1:{p.port}","fixture HTTPS only")
    return url


def encode(value):
    out=json.dumps(value,separators=(",",":"),ensure_ascii=True).encode()+b"\n"
    r5.require(len(out)<=MAX_FRAME,"frame too large")
    return out


def decode(raw):
    r5.require(0<len(raw)<=MAX_FRAME and raw.endswith(b"\n"),"invalid frame")
    obj=r5.read_json(raw)
    r5.require(isinstance(obj,dict),"object required")
    return obj


class Broker:
    def __init__(self,ledger,window,clock,origin,ca_file,token):
        self.origin=fixture_origin(origin)
        self.ledger,self.window,self.clock=ledger,window,clock
        self.tls=ssl.create_default_context(cafile=str(ca_file))
        self.token=token
        r5.require(isinstance(token,str) and len(token)==64 and not ledger.totals(),"fresh fixture required")
        self.count=0
        self.report_count=0
        self.document_ok=False
        self.armed=False
        self.stopped=False
        self.reason=None

    def halt(self,reason):
        self.stopped=True
        if self.reason is None:self.reason=reason
        self.ledger.hold(self.clock(),"throttle" if reason=="throttle" else
                         "authorization" if reason=="authorization" else "uncertain")
        return {"status":"HOLD","reason":self.reason}

    def receipt(self):
        return {"status":"FIXTURE_PASS" if self.report_count==1 and not self.stopped else "HOLD",
                "charges":self.count,"report_charges":self.report_count,
                "reason":self.reason,"source_execution_allowed":False,"activation_allowed":False}

    def process(self,msg):
        if self.stopped:return {"status":"HOLD","reason":self.reason}
        try:
            r5.require(msg.get("token")==self.token,"bad fixture token")
            op=msg.get("op")
            if op=="stop":
                r5.require(set(msg)=={"token","op"},"bad stop")
                return self.halt("browser_stop")
            if op=="arm":
                r5.require(set(msg)=={"token","op"} and self.document_ok
                           and not self.armed and self.count==1,"one click gate")
                self.armed=True
                return {"status":"ARMED"}
            r5.require(op=="request" and set(msg)=={"op","token","url","method","kind","cookie","body"},
                       "invalid request packet")
            s=shape(msg["url"],msg["method"],msg["kind"],self.origin)
            r5.require(s in (DOC,REP) and self.count<2,"unobserved fixture shape")
            report=s==REP
            if report:
                r5.require(self.armed and self.count==1 and self.report_count==0
                           and msg["cookie"]==COOKIE and msg["body"]==FORM_VALUE,"report scope")
            else:
                r5.require(self.count==0 and not msg["cookie"] and not msg["body"],"document scope")
            rid="https-"+str(self.count+1)
            rec=self.ledger.admit(self.clock(),self.window,rid,"report4",
                                  "report" if report else "auxiliary")
            r5.require(rec["status"]=="CHARGED","rolling capacity denied")
            self.count+=1
            self.report_count+=int(report)
            # HTTPSConnection has no automatic redirects or application retries.
            p=urlsplit(self.origin)
            conn=http.client.HTTPSConnection(p.hostname,p.port,context=self.tls,timeout=3)
            try:
                # The witness header is strictly synthetic; it is not a proposed source header.
                headers={"x-fixture-charge":rid,"Accept-Encoding":"identity"}
                if report:headers.update({"Cookie":COOKIE,"Content-Type":"text/plain"})
                conn.request(msg["method"],s[0],body=msg["body"].encode() if report else None,headers=headers)
                res=conn.getresponse()
                if not 200<=res.status<300:
                    return self.halt("redirect" if 300<=res.status<400 else
                                     "throttle" if res.status==429 else
                                     "authorization" if res.status in (401,403) else "http_error")
                hdr={}
                for name,val in res.getheaders():
                    name=name.lower()
                    if name in {"content-type","set-cookie"}:
                        r5.require(name not in hdr,"duplicate response header")
                        hdr[name]=val
                    elif name in {"content-encoding","transfer-encoding"}:
                        raise ValueError("unqualified encoding")
                r5.require("content-type" in hdr,"missing content type")
                data=res.read(MAX_REPLY+1)
                r5.require(len(data)<=MAX_REPLY,"oversized reply")
                if not report:self.document_ok=True
                return {"status":"OK","http_status":res.status,"headers":hdr,
                        "body_b64":base64.b64encode(data).decode()}
            finally:conn.close()
        except ssl.SSLError:
            return self.halt("tls_verification")
        except Exception:
            return self.halt("request_or_transport_uncertain")


class SocketServer(socketserver.UnixStreamServer):
    """Serial broker loop; opens the socket only in caller-owned private directory."""
    def __init__(self,path,broker):
        self.broker=broker
        super().__init__(str(path),Handler)


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(4)
        try:
            msg=decode(self.rfile.readline(MAX_FRAME+1))
            answer=self.server.broker.process(msg)
        except Exception:
            answer=self.server.broker.halt("invalid_frame")
        try:self.wfile.write(encode(answer))
        except OSError:self.server.broker.halt("reply_uncertain")


def exchange(path,packet):
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as s:
        s.settimeout(6)
        s.connect(str(path))
        s.sendall(encode(packet))
        with s.makefile("rb") as f:return decode(f.readline(MAX_FRAME+1))

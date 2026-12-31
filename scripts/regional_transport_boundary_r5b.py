"""Loopback-only R5b.3b transport rehearsal; no live source adapter.

A browser route is forwarded only after durable charge. HTTP redirects never
reach the browser; websocket routes never connect. The dedicated test runs in
a loopback-only Linux network namespace. A server-side witness independently
counts actual HTTP requests. Neither this fixture nor its receipts authorize
source access.
"""
from __future__ import annotations

import asyncio
from collections import Counter
import socket
from urllib.parse import urlsplit

from scripts import regional_checkpoint_r5 as r5
from scripts.regional_metered_ui_r5b3 import CEILING, shape

REPORT="/report"
DOC=("/", "GET", "document", ())
REP=(REPORT, "POST", "fetch", ())


def require_loopback_namespace():
    r5.require({name for _,name in socket.if_nameindex()}=={"lo"},
               "isolated loopback-only network namespace required")


def loopback_origin(value):
    p=urlsplit(value)
    r5.require(p.scheme=="http" and p.hostname=="127.0.0.1"
               and p.port is not None and 1024<=p.port<=65535
               and value==f"http://127.0.0.1:{p.port}", "fixture origin only")
    return value


class TransportBoundary:
    def __init__(self, ledger, window, clock, origin, limits):
        self.origin=loopback_origin(origin)
        self.ledger,self.window,self.clock=ledger,window,clock
        self.limits=Counter(limits)
        r5.require(self.limits[DOC]==1 and self.limits[REP]==1
                   and all(type(n) is int and n>0 for n in self.limits.values())
                   and sum(self.limits.values())<=CEILING and not ledger.totals(),
                   "exact single-attempt fixture budget")
        self.counts=Counter()
        self.stopped=False
        self.click=False
        self.denied=Counter()
        self.lock=asyncio.Lock()

    @property
    def charged(self):
        return sum(self.counts.values())

    def hold(self, reason):
        self.stopped=True
        self.denied[reason]+=1
        self.ledger.hold(self.clock(),"throttle" if reason=="throttle" else
                         "authorization" if reason=="authorization" else "uncertain")

    def arm_click(self):
        r5.require(not self.stopped and not self.click and self.counts[DOC]==1,
                   "single fixture click after document")
        self.click=True

    def admit(self, url, method, kind, redirected=False):
        if self.stopped:return None
        try:
            r5.require(not redirected,"redirect")
            s=shape(url,method,kind,self.origin)
            r5.require(self.counts[s]<self.limits[s] and self.charged<CEILING,
                       "shape or total exhausted")
            report=s==REP
            r5.require(not report or self.click,"report before click")
            token="loopback-"+str(self.charged+1)
            rec=self.ledger.admit(self.clock(),self.window,token,"report4",
                                  "report" if report else "auxiliary")
            r5.require(rec["status"]=="CHARGED","rolling budget")
            self.counts[s]+=1
            return token
        except Exception:
            self.hold("request_denied")
            return None

    async def route(self, route):
        """No continue/fallback; use only the already initiated fixture request."""
        async with self.lock:
            req=route.request
            try:
                token=self.admit(req.url,req.method,req.resource_type,
                                 req.redirected_from is not None)
                if token is None:
                    await route.abort()
                    return
                # Synthetic witness header, never intended for the real portal.
                response=await route.fetch(headers={**req.headers,"x-fixture-charge":token},
                                           max_redirects=0,max_retries=0,timeout=2000)
                try:
                    code=response.status
                    if not 200<=code<300:
                        self.hold("redirect" if 300<=code<400 else
                                  "throttle" if code==429 else
                                  "authorization" if code in (401,403) else "http_error")
                        await route.abort()
                    elif self.stopped:
                        await route.abort()
                    else:
                        await route.fulfill(response=response)
                finally:
                    await response.dispose()
            except Exception:
                self.hold("transport_uncertain")
                try: await route.abort()
                except Exception: pass

    async def websocket(self, ws):
        self.hold("websocket_denied")
        await ws.close(code=1008,reason="fixture denied")

    async def install(self, context):
        require_loopback_namespace()
        await context.route("**/*",self.route)
        await context.route_web_socket("**/*",self.websocket)

    def receipt(self):
        return {"charged":self.charged,"report_charges":self.counts[REP],
                "status":"HOLD" if self.stopped or self.counts[REP]!=1 else "FIXTURE_PASS",
                "denials":dict(self.denied),"source_execution_allowed":False,
                "activation_allowed":False}

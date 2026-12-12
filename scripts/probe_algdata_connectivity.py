#!/usr/bin/env python3
"""Read-only network diagnostics for the public Länsstyrelsen Älgdata portal."""
from __future__ import annotations

import argparse
import asyncio
import http.client
import json
import socket
import ssl
from datetime import datetime, timezone
from pathlib import Path

HOST = "algdata-apps.lansstyrelsen.se"
PATH = "/algdata-apps-stat/"

KNOWN_EXTERNAL_OBSERVATIONS = {
    "observation_date": "2026-12-12",
    "provenance": "User-reported independent checks; not measurements made by this workflow.",
    "mobile_browser": {
        "result": "connection_closed",
        "detail": "User's mobile browser reported that algdata-apps.lansstyrelsen.se unexpectedly closed the connection."
    },
    "check_host": {
        "http": "broken_pipe_from_all_tested_locations",
        "ping": "responded",
        "info": "responded",
        "udp": "responded",
        "detail": "User-reported Check-Host results. These checks do not prove HTTPS availability."
    },
    "github_actions": {
        "connectivity_run_1": "48957457106",
        "connectivity_run_2": "48957894933",
        "finding": "DNS and TCP/443 succeeded; TLS handshakes failed with SSLEOFError / UNEXPECTED_EOF_WHILE_READING across tested TLS 1.2/1.3, SNI and ALPN combinations."
    },
    "interpretation": "Multiple independent client networks have reported HTTPS connection closure. This supports investigating the portal service or shared network path; it does not identify which component closes the connection."
}




def classify(result: dict) -> str:
    dns = result.get("dns", {}).get("ok", False)
    tcp = result.get("tcp", {}).get("ok", False)
    tls = result.get("tls", {}).get("ok", False)
    http = result.get("http", {}).get("ok", False)
    browser = result.get("browser", {}).get("ok")
    if not dns:
        return "dns_failure"
    if not tcp:
        return "tcp_failure_after_dns"
    if not tls:
        return "tls_failure_after_tcp"
    if not http:
        return "http_failure_after_tls"
    if browser is False:
        return "browser_failure_after_http_success"
    return "reachable"


def probe_dns() -> dict:
    try:
        entries = socket.getaddrinfo(HOST, 443, type=socket.SOCK_STREAM)
        addresses = sorted({entry[4][0] for entry in entries})
        return {"ok": bool(addresses), "addresses": addresses}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def probe_tcp_tls(addresses: list[str]) -> tuple[dict, dict]:
    tcp = {"ok": False, "attempts": []}
    tls = {"ok": False, "attempts": []}
    context = ssl.create_default_context()
    for address in addresses[:5]:
        raw = None
        try:
            raw = socket.create_connection((address, 443), timeout=8)
            tcp["ok"] = True
            tcp["attempts"].append({"address": address, "ok": True})
        except Exception as exc:
            tcp["attempts"].append({"address": address, "ok": False,
                                   "error": f"{type(exc).__name__}: {exc}"})
            continue
        try:
            with context.wrap_socket(raw, server_hostname=HOST) as secured:
                tls["ok"] = True
                tls["attempts"].append({"address": address, "ok": True,
                                        "version": secured.version()})
        except Exception as exc:
            tls["attempts"].append({"address": address, "ok": False,
                                    "error": f"{type(exc).__name__}: {exc}"})
    return tcp, tls




def probe_tls_matrix(addresses: list[str]) -> dict:
    """Compare explicit TLS versions, SNI and ALPN without sending HTTP requests."""
    tests = []
    versions = [
        ("tls12", ssl.TLSVersion.TLSv1_2),
        ("tls13", ssl.TLSVersion.TLSv1_3),
    ]
    for address in addresses[:3]:
        for label, version in versions:
            for send_sni in (True, False):
                for alpn in (None, ["http/1.1"], ["h2"]):
                    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                    context.check_hostname = send_sni
                    context.verify_mode = ssl.CERT_REQUIRED
                    context.load_default_certs()
                    context.minimum_version = version
                    context.maximum_version = version
                    if alpn:
                        context.set_alpn_protocols(alpn)
                    raw = None
                    item = {
                        "address": address,
                        "tls_version": label,
                        "sni": send_sni,
                        "alpn_offered": alpn or [],
                    }
                    try:
                        raw = socket.create_connection((address, 443), timeout=8)
                        server_name = HOST if send_sni else None
                        with context.wrap_socket(raw, server_hostname=server_name) as secured:
                            item.update({
                                "ok": True,
                                "negotiated_tls": secured.version(),
                                "negotiated_alpn": secured.selected_alpn_protocol(),
                                "peer_subject": str(secured.getpeercert().get("subject", [])),
                            })
                    except Exception as exc:
                        item.update({
                            "ok": False,
                            "error": f"{type(exc).__name__}: {exc}",
                        })
                    tests.append(item)
    return {
        "attempt_count": len(tests),
        "success_count": sum(bool(item.get("ok")) for item in tests),
        "tests": tests,
    }


def probe_http() -> dict:
    connection = http.client.HTTPSConnection(HOST, 443, timeout=12,
                                               context=ssl.create_default_context())
    try:
        connection.request("GET", PATH, headers={
            "Range": "bytes=0-0",
            "User-Agent": "algdata-read-only-connectivity-probe/1.0",
            "Accept": "text/html,*/*;q=0.1",
        })
        response = connection.getresponse()
        first_byte = response.read(1)
        return {
            "ok": response.status in (200, 206),
            "status": response.status,
            "reason": response.reason,
            "content_range": response.getheader("Content-Range"),
            "content_length": response.getheader("Content-Length"),
            "first_byte_read": len(first_byte),
        }
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    finally:
        connection.close()


async def probe_browser() -> dict:
    from playwright.async_api import async_playwright

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        try:
            response = await page.goto(
                f"https://{HOST}{PATH}",
                wait_until="domcontentloaded",
                timeout=30000,
            )
            return {
                "ok": response is not None and response.status < 400,
                "status": response.status if response else None,
                "final_url": page.url,
                "title": await page.title(),
            }
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        finally:
            await browser.close()


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("algdata-connectivity.json"))
    parser.add_argument("--browser", action="store_true",
                        help="also test Chromium navigation (requires Playwright)")
    args = parser.parse_args()

    result = {
        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        "host": HOST,
        "path": PATH,
        "read_only": True,
        "known_external_observations": KNOWN_EXTERNAL_OBSERVATIONS,
        "limits": {"tcp_timeout_seconds": 8, "http_timeout_seconds": 12,
                   "http_response_bytes_read": 1, "browser_timeout_ms": 30000},
    }
    result["dns"] = probe_dns()
    addresses = result["dns"].get("addresses", [])
    result["tcp"], result["tls"] = probe_tcp_tls(addresses) if addresses else (
        {"ok": False, "attempts": []}, {"ok": False, "attempts": []})
    result["tls_matrix"] = probe_tls_matrix(addresses) if addresses else {"attempt_count": 0, "success_count": 0, "tests": []}
    result["http"] = probe_http() if result["tls"]["ok"] else {
        "ok": False, "skipped": "TLS probe did not succeed"}
    if args.browser:
        try:
            result["browser"] = await probe_browser()
        except Exception as exc:
            result["browser"] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    result["classification"] = classify(result)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    # Reachability failures are diagnostic findings, not script execution failures.
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))

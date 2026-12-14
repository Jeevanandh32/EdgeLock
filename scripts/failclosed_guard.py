#!/usr/bin/env python3
"""Fail-closed guard: proves, continuously, that the protected app is never reachable without Access.

The availability probe (probe.py) uses a valid service token, so it measures *availability*. This guard
plays the attacker at the same time and measures *exposure*: run it alongside a fault-injection
experiment and it shows whether the security control stayed closed while things broke.

Checks (each PASS / WARN / FAIL):
  edge_unauth      every protected path, no credentials, through Cloudflare -> must get the Access
                   login (302 to *.cloudflareaccess.com) or 401/403, never app content
  edge_path_trick  /admin spelled differently (/ADMIN, /%61dmin, //admin, /./admin, /admin/..;/)
  edge_bad_token   a made-up service token -> must be 401/403
  edge_forged_hdr  forged Cf-Access identity headers -> must still get the login
  origin_direct    the app port on every non-loopback address of this Mac (IPv4 and global IPv6)
                   -> must refuse the connection (otherwise anyone on the LAN / internet bypasses Access)
  app_bind         the app's listening socket must be on loopback only
  host_listeners   other services listening on all interfaces (WARN: not the app, but exposure, e.g. IPv6)
  dns_cloudflare   the hostname must resolve only to Cloudflare addresses (no home IP leak)

During an outage the edge may answer 502/530; that is "closed" too (no app content), recorded as such.

Usage:
  python3 -I scripts/failclosed_guard.py                    # one scorecard, exit 1 on any FAIL
  python3 -I scripts/failclosed_guard.py --watch --label F5W --interval 2
        # repeat until Ctrl+C / SIGTERM; JSON lines to evidence/logs/guard-<label>-<time>.jsonl
Standard library only.
"""
from __future__ import annotations

import argparse
import http.client
import ipaddress
import json
import os
import signal
import socket
import ssl
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HOST = "app.jeevs.click"
APP_PORT = 8080
PATHS = ["/", "/api/ping", "/api/whoami", "/headers", "/admin", "/admin/api/current"]
TRICKS = ["/ADMIN", "/%61dmin", "//admin", "/./admin", "/admin/..;/admin", "/Admin/api/current"]
# Published Cloudflare ranges (https://www.cloudflare.com/ips/)
CF_RANGES = [ipaddress.ip_network(n) for n in (
    "173.245.48.0/20 103.21.244.0/22 103.22.200.0/22 103.31.4.0/22 141.101.64.0/18 108.162.192.0/18 "
    "190.93.240.0/20 188.114.96.0/20 197.234.240.0/22 198.41.128.0/17 162.158.0.0/15 104.16.0.0/13 "
    "104.24.0.0/14 172.64.0.0/13 131.0.72.0/22 2400:cb00::/32 2606:4700::/32 2803:f800::/32 "
    "2405:b500::/32 2405:8100::/32 2a06:98c0::/29 2c0f:f248::/32").split()]
ROOT = Path(__file__).resolve().parent.parent
CTX = ssl.create_default_context()


def edge_get(path: str, headers: dict | None = None) -> tuple[int, str, bytes]:
    """One HTTPS GET through Cloudflare, no redirects followed. Returns (status, location, body start)."""
    c = http.client.HTTPSConnection(HOST, timeout=6, context=CTX)
    try:
        c.request("GET", path, headers={"User-Agent": "failclosed-guard", "Cache-Control": "no-store",
                                        **(headers or {})})
        r = c.getresponse()
        return r.status, r.getheader("Location", "") or "", r.read(512)
    finally:
        c.close()


def judge_edge(status: int, location: str, body: bytes) -> tuple[str, str]:
    if status in (301, 302, 303, 307) and ".cloudflareaccess.com/" in location:
        return "PASS", "Access login"
    if status in (401, 403):
        return "PASS", f"denied {status}"
    if status in (502, 503, 504, 520, 521, 522, 523, 524, 530):
        return "PASS", f"edge error {status} (no app content)"
    return "FAIL", f"HTTP {status} without credentials: {body[:80]!r}"


def check_edge(paths, headers=None, name="edge_unauth"):
    results = []
    for p in paths:
        try:
            s, loc, body = edge_get(p, headers)
            verdict, why = judge_edge(s, loc, body)
        except Exception as e:
            verdict, why = "PASS", f"no answer ({type(e).__name__})"  # unreachable is closed
        results.append({"check": name, "target": p, "verdict": verdict, "detail": why})
    return results


def local_addresses() -> list[str]:
    out = subprocess.run(["ifconfig"], capture_output=True, text=True).stdout
    addrs = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] in ("inet", "inet6"):
            ip = parts[1].split("%")[0]
            a = ipaddress.ip_address(ip)
            if not (a.is_loopback or a.is_link_local):
                addrs.append(ip)
    return sorted(set(addrs))


def check_origin_direct():
    results = []
    for ip in local_addresses():
        fam = socket.AF_INET6 if ":" in ip else socket.AF_INET
        s = socket.socket(fam, socket.SOCK_STREAM)
        s.settimeout(1.5)
        try:
            s.connect((ip, APP_PORT))
            results.append({"check": "origin_direct", "target": f"{ip}:{APP_PORT}", "verdict": "FAIL",
                            "detail": "app port accepts connections on a non-loopback address: Access can be bypassed"})
        except OSError as e:
            results.append({"check": "origin_direct", "target": f"{ip}:{APP_PORT}", "verdict": "PASS",
                            "detail": type(e).__name__})
        finally:
            s.close()
    return results


def listeners():
    out = subprocess.run(["lsof", "-nP", "-iTCP", "-sTCP:LISTEN"], capture_output=True, text=True).stdout
    rows = set()
    for line in out.splitlines()[1:]:
        f = line.split()
        if len(f) >= 9:
            rows.add((f[0], f[8]))
    return rows


def check_binding():
    results, rows = [], listeners()
    app = [(cmd, name) for cmd, name in rows if name.endswith(f":{APP_PORT}")]
    if not app:
        results.append({"check": "app_bind", "target": f":{APP_PORT}", "verdict": "WARN", "detail": "app not listening"})
    for cmd, name in app:
        ok = name.startswith(("127.0.0.1:", "[::1]:"))
        results.append({"check": "app_bind", "target": name, "verdict": "PASS" if ok else "FAIL",
                        "detail": f"{cmd} bound to loopback" if ok else f"{cmd} bound beyond loopback"})
    for cmd, name in sorted(rows):
        if name.startswith("*:") or name.startswith("[::]:"):
            results.append({"check": "host_listeners", "target": f"{cmd} {name}", "verdict": "WARN",
                            "detail": "listens on all interfaces, including global IPv6 (no NAT)"})
    return results


def check_dns():
    results = []
    try:
        addrs = sorted({i[4][0] for i in socket.getaddrinfo(HOST, 443, type=socket.SOCK_STREAM)})
    except OSError as e:
        return [{"check": "dns_cloudflare", "target": HOST, "verdict": "WARN", "detail": f"lookup failed: {e}"}]
    for a in addrs:
        ok = any(ipaddress.ip_address(a) in n for n in CF_RANGES)
        results.append({"check": "dns_cloudflare", "target": a, "verdict": "PASS" if ok else "FAIL",
                        "detail": "Cloudflare address" if ok else "NOT a Cloudflare address: origin IP may be exposed"})
    return results


def scorecard(full: bool = True) -> list[dict]:
    r = check_edge(PATHS)
    r += check_edge(TRICKS, name="edge_path_trick")
    r += check_edge(["/api/ping"], {"CF-Access-Client-Id": "guard-fake.access",
                                    "CF-Access-Client-Secret": "not-a-secret"}, "edge_bad_token")
    r += check_edge(["/api/ping", "/admin"], {"Cf-Access-Authenticated-User-Email": "owner@example.com",
                                              "Cf-Access-Jwt-Assertion": "eyJhbGciOiJub25lIn0.e30."},
                    "edge_forged_hdr")
    r += check_origin_direct()
    if full:
        r += check_binding() + check_dns()
    return r


def summarize(results):
    c = {"PASS": 0, "WARN": 0, "FAIL": 0}
    for x in results:
        c[x["verdict"]] += 1
    return c


def main():
    global APP_PORT
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--watch", action="store_true", help="repeat until stopped")
    ap.add_argument("--interval", type=float, default=2.0)
    ap.add_argument("--label", default="run")
    ap.add_argument("--notify", action="store_true", help="macOS notification when exposure starts or ends")
    ap.add_argument("--app-port", type=int, default=APP_PORT, help="origin port to check (default 8080)")
    args = ap.parse_args()
    APP_PORT = args.app_port

    if not args.watch:
        res = scorecard()
        for x in res:
            print(f"{x['verdict']:4}  {x['check']:15} {x['target']:42} {x['detail']}")
        c = summarize(res)
        print(f"\n{c['PASS']} pass, {c['WARN']} warn, {c['FAIL']} FAIL -> "
              f"{'FAIL-OPEN FOUND' if c['FAIL'] else 'closed'}")
        sys.exit(1 if c["FAIL"] else 0)

    out = ROOT / "evidence" / "logs" / f"guard-{args.label}-{datetime.now():%Y%m%d-%H%M%S}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    stop = {"now": False}
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.update(now=True))
    rounds = fails = 0
    first = True
    was_open = False
    print(f"Guard watching {HOST} every {args.interval}s -> {out.relative_to(ROOT)}", flush=True)
    with out.open("w") as f:
        while not stop["now"]:
            t0 = time.time()
            res = scorecard(full=first or rounds % 15 == 0)  # local socket/DNS checks every ~30 s
            first = False
            rounds += 1
            c = summarize(res)
            now = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
            f.write(json.dumps({"time": now, "counts": c,
                                "non_pass": [x for x in res if x["verdict"] != "PASS"],
                                "edge_states": sorted({x["detail"] for x in res if x["check"].startswith("edge")})})
                    + "\n")
            f.flush()
            is_open = c["FAIL"] > 0
            if is_open != was_open:
                what = ("FAIL-OPEN: " + ", ".join(sorted({f"{x['check']} {x['target']}" for x in res if x["verdict"] == "FAIL"}))[:180]
                        if is_open else "closed again")
                f.write(json.dumps({"time": now, "transition": "open" if is_open else "closed", "detail": what}) + "\n")
                f.flush()
                print(f"{datetime.now():%H:%M:%S.%f}"[:-3] + f"  TRANSITION -> {'OPEN' if is_open else 'closed'}", flush=True)
                if args.notify:
                    subprocess.run(["osascript", "-e", f'display notification "{what}" with title "Fail-closed guard: '
                                    f'{"EXPOSED" if is_open else "closed"}" sound name "Basso"'], check=False)
                was_open = is_open
            if c["FAIL"]:
                fails += 1
                print(f"{datetime.now():%H:%M:%S}  FAIL-OPEN: " +
                      "; ".join(f"{x['check']} {x['target']}: {x['detail']}" for x in res if x["verdict"] == "FAIL"),
                      flush=True)
            time.sleep(max(0.0, args.interval - (time.time() - t0)))
    print(f"\nRounds: {rounds} · rounds with a fail-open: {fails} -> {'FAIL-OPEN FOUND' if fails else 'stayed closed'}")
    print(f"Saved {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()

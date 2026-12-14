#!/usr/bin/env python3
"""Tunnel watchdog: detects that outbound UDP 7844 (QUIC) is blocked and switches cloudflared to HTTP/2.

Why: experiment F5 measured a 176 s outage when QUIC was blocked. cloudflared's own "auto" fallback
waits for repeated QUIC dial failures under exponential backoff, so it takes minutes, even though
the cause can be diagnosed in about two seconds.

How it decides (checked every second, only acted on when the tunnel is degraded):
  * readyConnections from cloudflared's local /ready endpoint (fewer than 4 = degraded)
  * UDP probe: a QUIC packet with an unknown version sent to the tunnel edge on UDP 7844. Any QUIC
    server must answer with a Version Negotiation packet, so a reply proves the UDP path works.
  * TCP probe: a TCP connection to the same edge on port 7844 (what HTTP/2 uses).

  degraded + UDP fails + TCP works  -> QUIC is being filtered: pin HTTP/2      (F5)
  degraded + UDP fails + TCP fails  -> the network is down: switching won't help (F3), log only
  degraded + UDP works              -> not a transport problem, log only

Pinning writes /etc/cloudflared/config.yml with `protocol: http2` (a path cloudflared reads by
default) and restarts the service. While pinned, UDP is re-probed; after it works for REVERT_AFTER
consecutive checks, the file is removed and the service restarted back on QUIC.
The watchdog never edits a config file it didn't create.

Run (needs root to restart the service):
  sudo /usr/bin/python3 -I scripts/watchdog.py                 # watch and act
  sudo /usr/bin/python3 -I scripts/watchdog.py --dry-run       # watch, diagnose, never act
  /usr/bin/python3 -I scripts/watchdog.py --diagnose           # one diagnosis and exit (no root)
  sudo /usr/bin/python3 -I scripts/watchdog.py --unpin         # remove the pin and restart
Standard library only, so it runs with the system Python.
"""
from __future__ import annotations

import argparse
import json
import os
import select
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone

EDGE_HOSTS = ["region1.v2.argotunnel.com", "region2.v2.argotunnel.com"]
EDGE_PORT = 7844
READY_URL = "http://127.0.0.1:20241/ready"
SERVICE = "system/com.cloudflare.cloudflared"
CONFIG_DIR = "/etc/cloudflared"
CONFIG = os.path.join(CONFIG_DIR, "config.yml")
MARKER = "# managed by zt-watchdog"
EXPECTED_CONNECTIONS = 4

LOG_FILE = None


def log(event: str, **fields) -> None:
    rec = {"time": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), "event": event, **fields}
    line = json.dumps(rec)
    print(f"{datetime.now():%H:%M:%S.%f}"[:-3] + f"  {event}  " +
          " ".join(f"{k}={v}" for k, v in fields.items()), flush=True)
    if LOG_FILE:
        with open(LOG_FILE, "a") as f:
            f.write(line + "\n")


# ---------------------------------------------------------------- probes
def ready_connections() -> int | None:
    """Connections cloudflared reports as registered, or None if the connector isn't answering."""
    try:
        with urllib.request.urlopen(READY_URL, timeout=1) as r:
            return int(json.load(r).get("readyConnections", 0))
    except Exception as e:  # 503 when 0 connections: body still has readyConnections
        body = getattr(e, "read", None)
        if body:
            try:
                return int(json.loads(body()).get("readyConnections", 0))
            except Exception:
                pass
        return None


def edge_addresses(kind: int, per_host: int = 2) -> list[tuple]:
    out = []
    for host in EDGE_HOSTS:
        try:
            infos = socket.getaddrinfo(host, EDGE_PORT, type=kind)
        except OSError:
            continue
        out += [(fam, addr) for fam, _, _, _, addr in infos[:per_host]]
    return out


def udp_probe(timeout: float = 1.5) -> tuple[bool, str]:
    """Send a QUIC Version Negotiation trigger to several edge addresses at once; True on any reply."""
    socks, err = [], "no edge address resolved"
    for fam, addr in edge_addresses(socket.SOCK_DGRAM):
        pkt = bytes([0xC3]) + bytes.fromhex("1a2a3a4a")  # long header, reserved (greasing) version
        pkt += bytes([8]) + os.urandom(8) + bytes([8]) + os.urandom(8)
        pkt += os.urandom(1200 - len(pkt))  # servers ignore Initial-sized datagrams under 1200 bytes
        s = socket.socket(fam, socket.SOCK_DGRAM)
        s.setblocking(False)
        try:
            s.sendto(pkt, addr)
            socks.append((s, addr[0]))
        except OSError as e:
            s.close()
            err = f"{type(e).__name__}: {e.strerror or e}"
    if not socks:
        return False, err
    try:
        ready, _, _ = select.select([s for s, _ in socks], [], [], timeout)
        for s, ip in socks:
            if s in ready:
                data = s.recv(2048)
                if len(data) >= 5 and data[1:5] == b"\x00\x00\x00\x00":
                    return True, f"version negotiation from {ip}"
                return True, f"udp reply from {ip}"
        return False, f"no reply in {timeout}s"
    finally:
        for s, _ in socks:
            s.close()


def tcp_probe(timeout: float = 2.0) -> tuple[bool, str]:
    err = "no edge address resolved"
    for fam, addr in edge_addresses(socket.SOCK_STREAM, per_host=1):
        try:
            with socket.create_connection(addr[:2], timeout=timeout):
                return True, f"tcp connect to {addr[0]}"
        except OSError as e:
            err = f"{type(e).__name__}: {e.strerror or e}"
    return False, err


def diagnose() -> dict:
    t0 = time.time()
    udp_ok, udp_detail = udp_probe()
    tcp_ok, tcp_detail = tcp_probe()
    if not udp_ok and tcp_ok:
        verdict = "quic_blocked"
    elif not udp_ok and not tcp_ok:
        verdict = "network_down"
    else:
        verdict = "transport_ok"
    return {"verdict": verdict, "udp": udp_ok, "tcp": tcp_ok, "udp_detail": udp_detail,
            "tcp_detail": tcp_detail, "probe_ms": round((time.time() - t0) * 1000)}


# ---------------------------------------------------------------- actions
def pinned() -> bool:
    try:
        with open(CONFIG) as f:
            return f.readline().strip() == MARKER
    except FileNotFoundError:
        return False


def restart_service() -> None:
    subprocess.run(["launchctl", "kickstart", "-k", SERVICE], check=True)


def pin_http2() -> bool:
    if os.path.exists(CONFIG) and not pinned():
        log("refused", reason=f"{CONFIG} exists and was not created by the watchdog")
        return False
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(CONFIG, "w") as f:
        f.write(f"{MARKER}\n# QUIC (UDP 7844) was unreachable; written {datetime.now().isoformat(timespec='seconds')}\n"
                "protocol: http2\n")
    restart_service()
    return True


def unpin() -> bool:
    if not pinned():
        return False
    os.remove(CONFIG)
    restart_service()
    return True


# ---------------------------------------------------------------- main loop
def main() -> None:
    global LOG_FILE
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="diagnose but never change anything")
    ap.add_argument("--diagnose", action="store_true", help="print one diagnosis and exit")
    ap.add_argument("--unpin", action="store_true", help="remove the HTTP/2 pin, restart, exit")
    ap.add_argument("--log", help="append JSON events to this file")
    ap.add_argument("--confirm", type=int, default=2, help="degraded checks in a row before probing (default 2)")
    ap.add_argument("--revert-after", type=int, default=3, help="UDP successes in a row before unpinning (default 3)")
    ap.add_argument("--revert-interval", type=float, default=30, help="seconds between UDP checks while pinned")
    ap.add_argument("--cooldown", type=float, default=20, help="seconds to wait after acting")
    args = ap.parse_args()
    LOG_FILE = args.log

    if args.diagnose:
        print(json.dumps({"ready": ready_connections(), "pinned": pinned(), **diagnose()}, indent=2))
        return
    acting = not args.dry_run
    if acting and os.geteuid() != 0:
        sys.exit("Acting needs root (it restarts the cloudflared service). Use sudo, or --dry-run.")
    if args.unpin:
        log("unpin", done=unpin())
        return

    stop = {"now": False}
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.update(now=True))

    log("start", mode="dry-run" if args.dry_run else "act", pinned=pinned(), ready=ready_connections())
    degraded_streak = 0
    udp_ok_streak = 0
    last_state = None
    next_revert_check = time.time() + args.revert_interval
    while not stop["now"]:
        ready = ready_connections()
        state = "down" if ready is None else ("ok" if ready >= EXPECTED_CONNECTIONS else "degraded")
        if state != last_state:
            log("tunnel_state", state=state, ready=ready, pinned=pinned())
            last_state = state

        if state == "ok":
            degraded_streak = 0
        else:
            degraded_streak += 1

        if degraded_streak >= args.confirm and not pinned():
            d = diagnose()
            log("diagnosis", ready=ready, **d)
            if d["verdict"] == "quic_blocked":
                if acting and pin_http2():
                    log("action", what="pinned protocol http2 and restarted cloudflared")
                else:
                    log("action_skipped", what="would pin http2", dry_run=args.dry_run)
                time.sleep(args.cooldown)
            else:
                time.sleep(5)  # network down or not a transport issue: don't probe every second
            degraded_streak = 0
            continue

        if pinned() and time.time() >= next_revert_check:
            next_revert_check = time.time() + args.revert_interval
            ok, detail = udp_probe()
            udp_ok_streak = udp_ok_streak + 1 if ok else 0
            log("revert_check", udp=ok, detail=detail, streak=udp_ok_streak, needed=args.revert_after)
            if udp_ok_streak >= args.revert_after:
                if acting and unpin():
                    log("action", what="removed http2 pin and restarted cloudflared (back to QUIC)")
                udp_ok_streak = 0
                time.sleep(args.cooldown)
                continue

        time.sleep(1)
    log("stop", pinned=pinned())


if __name__ == "__main__":
    main()

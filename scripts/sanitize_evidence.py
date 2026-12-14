#!/usr/bin/env python3
"""Copy evidence/logs/ to evidence/published/ with identifying details replaced, for publishing.

Raw evidence stays in evidence/logs/ (ignored by Git). The published copy keeps everything needed to
check the numbers (timestamps, status codes, latencies, Cloudflare edge addresses and data centers)
and replaces:
  * IP addresses outside Cloudflare's published ranges: home public IPv6/IPv4 -> <home-ipv6> /
    <public-ipv4>, private LAN addresses -> <lan-ip>
  * the tunnel ID -> <tunnel-id>; every other UUID (connector, connection, run, policy IDs) -> <id-N>,
    numbered consistently so related lines still match up
  * /Users/<name>/ -> ~/, e-mail addresses -> <email>, the Mac's hostname -> <mac>
Then it scans the output again and refuses to finish if anything identifying is left.

  python3 -I scripts/sanitize_evidence.py
"""
from __future__ import annotations

import ipaddress
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC, DST = ROOT / "evidence" / "logs", ROOT / "evidence" / "published"
CF = [ipaddress.ip_network(n) for n in (
    "173.245.48.0/20 103.21.244.0/22 103.22.200.0/22 103.31.4.0/22 141.101.64.0/18 108.162.192.0/18 "
    "190.93.240.0/20 188.114.96.0/20 197.234.240.0/22 198.41.128.0/17 162.158.0.0/15 104.16.0.0/13 "
    "104.24.0.0/14 172.64.0.0/13 131.0.72.0/22 2400:cb00::/32 2606:4700::/32 2803:f800::/32 "
    "2405:b500::/32 2405:8100::/32 2a06:98c0::/29 2c0f:f248::/32 1.1.1.1/32 1.0.0.1/32").split()]
UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
IPV4 = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])")
IPV6 = re.compile(r"(?<![\w:])(?:[0-9a-f]{1,4}:){2,7}[0-9a-f]{0,4}(?::[0-9a-f]{1,4})*(?![\w:])", re.I)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
HOME = re.compile(r"/Users/[^/\s\"']+/")
HOSTNAME = re.compile(r"\b[\w-]+-MacBook(?:-[\w]+)*(?:\.local)?\b")
TUNNEL = re.compile(r"(tunnelID=|tunnel_id=)([0-9a-f-]{36})", re.I)

ids: dict[str, str] = {}


def ip_sub(m: re.Match) -> str:
    s = m.group(0)
    try:
        a = ipaddress.ip_address(s)
    except ValueError:
        return s  # not an address (e.g. a timestamp fragment)
    if any(a in n for n in CF) or a.is_loopback or a.is_unspecified or a.is_link_local and a.version == 4:
        return s
    if a.is_link_local:
        return "<link-local>"
    if a.is_private:
        return "<lan-ip>"
    return "<home-ipv6>" if a.version == 6 else "<public-ipv4>"


def clean(text: str) -> str:
    text = TUNNEL.sub(lambda m: m.group(1) + "<tunnel-id>", text)
    text = UUID.sub(lambda m: ids.setdefault(m.group(0).lower(), f"<id-{len(ids) + 1}>"), text)
    text = HOME.sub("~/", text)
    text = EMAIL.sub("<email>", text)
    text = HOSTNAME.sub("<mac>", text)
    text = IPV6.sub(ip_sub, text)
    text = IPV4.sub(ip_sub, text)
    return text


def leftovers(text: str) -> list[str]:
    bad = []
    for rx in (IPV4, IPV6):
        for m in rx.finditer(text):
            if ip_sub(m) != m.group(0):
                bad.append(m.group(0))
    bad += UUID.findall(text) + EMAIL.findall(text) + HOME.findall(text)
    return bad


def main() -> None:
    if DST.exists():
        shutil.rmtree(DST)
    DST.mkdir(parents=True)
    problems = 0
    for f in sorted(SRC.iterdir()):
        if not f.is_file():
            continue
        out = clean(f.read_text(errors="replace"))
        left = leftovers(out)
        if left:
            problems += 1
            print(f"LEFTOVER in {f.name}: {sorted(set(left))[:5]}")
        (DST / f.name).write_text(out)
    print(f"{len(list(DST.iterdir()))} files -> {DST.relative_to(ROOT)}; {len(ids)} IDs replaced")
    if problems:
        sys.exit("Refusing: identifying details remain (see above).")


if __name__ == "__main__":
    main()

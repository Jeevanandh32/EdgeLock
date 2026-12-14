"""Office-side diagnostics: checks the path from the Mac outward, layer by layer.

Order matters. A problem low in the stack (weak Wi-Fi) shows up as symptoms in
every layer above it (slow router ping, slow internet, slow tunnel), so the
verdict blames the *lowest* layer that is degraded.

    Office Wi-Fi -> Router (LAN) -> Internet -> DNS -> Cloudflare Tunnel -> App host
"""

from __future__ import annotations

import os
import re
import subprocess
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from . import wifi

STARTED = time.time()
METRICS_PORTS = range(20241, 20246)   # cloudflared's default metrics ports
_last_tunnel_counters: dict | None = None


def _check(layer, name, status, value, detail, advice=""):
    return {"layer": layer, "name": name, "status": status, "value": value,
            "detail": detail, "advice": advice}


def _run(cmd: list[str], timeout: float) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return ""


def ping(host: str, count: int = 10) -> dict | None:
    out = _run(["ping", "-c", str(count), "-i", "0.2", "-t", "5", "-q", host], timeout=8)
    loss = re.search(r"([\d.]+)% packet loss", out)
    rtt = re.search(r"= ([\d.]+)/([\d.]+)/([\d.]+)/([\d.]+) ms", out)
    if not loss:
        return None
    result = {"loss_pct": float(loss.group(1))}
    if rtt:
        result.update(min=float(rtt.group(1)), avg=float(rtt.group(2)),
                      max=float(rtt.group(3)), jitter=float(rtt.group(4)))
    return result


def default_gateway() -> str | None:
    m = re.search(r"gateway: (\S+)", _run(["route", "-n", "get", "default"], timeout=3))
    return m.group(1) if m else None


def dns_query_ms(server: str | None) -> int | None:
    cmd = ["dig", "example.com", "+tries=1", "+time=2"] + ([f"@{server}"] if server else [])
    m = re.search(r"Query time: (\d+) msec", _run(cmd, timeout=4))
    return int(m.group(1)) if m else None


def tunnel_metrics() -> dict | None:
    """Read cloudflared's local metrics endpoint (only reachable from this Mac)."""
    for port in METRICS_PORTS:
        try:
            ready = urllib.request.urlopen(f"http://127.0.0.1:{port}/ready", timeout=1).read().decode()
            text = urllib.request.urlopen(f"http://127.0.0.1:{port}/metrics", timeout=2).read().decode()
        except OSError:
            continue
        ready_conns = re.search(r'"readyConnections":(\d+)', ready)
        num = lambda name: (float(m.group(1)) if (m := re.search(rf"^{name} ([\d.e+]+)$", text, re.M)) else None)
        rtts = [float(v) for v in re.findall(r'^quic_client_smoothed_rtt\{[^}]*\} ([\d.]+)$', text, re.M)]
        return {
            "port": port,
            "ready_connections": int(ready_conns.group(1)) if ready_conns else 0,
            "locations": sorted(set(re.findall(r'edge_location="([^"]+)"', text))),
            "rtt_ms": rtts,
            "protocol": "quic" if rtts else "http2 (or unknown)",
            "total_requests": num("cloudflared_tunnel_total_requests"),
            "request_errors": num("cloudflared_tunnel_request_errors"),
        }
    return None


# --- Individual checks -------------------------------------------------------

def check_wifi(latest_scan: dict | None) -> list[dict]:
    layer = "Office Wi-Fi"
    try:
        c = wifi.current_connection()
    except RuntimeError as e:
        return [_check(layer, "Wi-Fi interface", "skip", "–", str(e))]
    if not c.get("connected"):
        return [_check(layer, "Wi-Fi link", "fail", "down", c.get("reason", "Not connected"),
                       "Reconnect the Mac to the office Wi-Fi, or use Ethernet.")]
    checks = []
    zone = c["zone"]
    status = {"covered": "ok", "grey area": "warn", "dead zone": "fail"}.get(zone, "warn")
    checks.append(_check(layer, "Signal at the sensor", status, f"{c['rssi']} dBm · SNR {c['snr']} dB",
                         f"{c['signal']} signal, {c['snr_quality']} SNR, zone: {zone}",
                         "" if status == "ok" else
                         "Move the Mac closer to the router, remove obstacles, or prefer 5/6 GHz. "
                         "Below −70 dBm the link still works but retries and slows down."))
    rate = c.get("tx_rate_mbps") or 0
    checks.append(_check(layer, "Link speed", "ok" if rate >= 100 else "warn" if rate >= 20 else "fail",
                         f"{round(rate)} Mbps", f"{c['band']} · channel {c['channel']} · {c['width_mhz']} MHz",
                         "" if rate >= 100 else "A low link rate usually means weak signal or interference."))
    if latest_scan:
        same = next((ch for ch in latest_scan["channels"]
                     if ch["channel"] == c["channel"] and ch["band"] == c["band"]), None)
        n = same["networks"] if same else 0
        checks.append(_check(layer, "Channel congestion", "ok" if n <= 3 else "warn", f"{n} networks",
                             f"Strong networks sharing channel {c['channel']} (from the last scan)",
                             "" if n <= 3 else "Change the router's channel to a quieter one (see Channel congestion)."))
    return checks


def check_router(gw: str | None) -> list[dict]:
    layer = "Router (LAN)"
    if not gw:
        return [_check(layer, "Default gateway", "fail", "none", "The Mac has no default route.",
                       "Check the Wi-Fi connection and the router.")]
    p = ping(gw)
    if not p or p["loss_pct"] == 100:
        return [_check(layer, f"Ping router {gw}", "fail", "no reply", "The router did not answer.",
                       "Some routers ignore ping; otherwise restart the router.")]
    status = "fail" if p["loss_pct"] > 20 or p.get("avg", 0) > 100 else \
             "warn" if p["loss_pct"] > 0 or p.get("avg", 0) > 20 or p.get("jitter", 0) > 10 else "ok"
    return [_check(layer, f"Ping router {gw}", status,
                   f"{p.get('avg', '–')} ms · loss {p['loss_pct']:g}%",
                   f"jitter {p.get('jitter', '–')} ms, max {p.get('max', '–')} ms",
                   "" if status == "ok" else
                   "Delay or loss to the router is a local Wi-Fi problem (signal, interference, "
                   "or a busy network), not the internet.")]


def check_internet() -> list[dict]:
    layer = "Internet"
    p = ping("1.1.1.1")
    if not p or p["loss_pct"] == 100:
        return [_check(layer, "Ping 1.1.1.1", "fail", "no reply", "No reply from the internet.",
                       "If the router check passed, the problem is the internet connection (ISP or modem).")]
    status = "fail" if p["loss_pct"] > 10 or p.get("avg", 0) > 150 else \
             "warn" if p["loss_pct"] > 0 or p.get("avg", 0) > 60 or p.get("jitter", 0) > 20 else "ok"
    return [_check(layer, "Ping 1.1.1.1", status, f"{p.get('avg', '–')} ms · loss {p['loss_pct']:g}%",
                   f"jitter {p.get('jitter', '–')} ms",
                   "" if status == "ok" else
                   "If the router check is fine but this is slow, the delay is in the ISP connection. "
                   "Check for large uploads/downloads on the network, then the modem.")]


def check_dns() -> list[dict]:
    layer = "DNS"
    out = []
    for label, server in (("System resolver", None), ("Cloudflare 1.1.1.1", "1.1.1.1")):
        ms = dns_query_ms(server)
        status = "fail" if ms is None else "warn" if ms > 200 else "ok"
        out.append(_check(layer, label, status, "no answer" if ms is None else f"{ms} ms",
                          "Lookup of example.com",
                          "" if status == "ok" else
                          "Slow or failing DNS makes every new site feel slow. Compare the two resolvers: "
                          "if only the system one is bad, change the router's DNS server."))
    return out


def check_tunnel() -> list[dict]:
    global _last_tunnel_counters
    layer = "Cloudflare Tunnel"
    m = tunnel_metrics()
    if not m:
        return [_check(layer, "Connector", "fail", "not found",
                       "cloudflared is not running, or its metrics port is not 20241–20245.",
                       "Start it: sudo launchctl bootstrap system "
                       "/Library/LaunchDaemons/com.cloudflare.cloudflared.plist")]
    n = m["ready_connections"]
    checks = [_check(layer, "Edge connections", "ok" if n >= 4 else "warn" if n >= 1 else "fail",
                     f"{n} of 4", "Locations: " + (", ".join(m["locations"]) or "none"),
                     "" if n >= 4 else "Fewer connections than normal: less redundancy. "
                     "Check the connector log: tail -f /Library/Logs/com.cloudflare.cloudflared.err.log")]
    if m["rtt_ms"]:
        avg = round(sum(m["rtt_ms"]) / len(m["rtt_ms"]))
        checks.append(_check(layer, "Tunnel round trip", "ok" if avg <= 60 else "warn" if avg <= 150 else "fail",
                             f"{avg} ms", f"QUIC smoothed RTT per connection: {m['rtt_ms']}",
                             "" if avg <= 60 else "High RTT to Cloudflare from the office: compare with the "
                             "Internet check to see if the whole uplink is slow."))
    else:
        checks.append(_check(layer, "Tunnel protocol", "warn", m["protocol"],
                             "No QUIC statistics: the tunnel may have fallen back to HTTP/2.",
                             "Check whether outbound UDP is blocked (experiment F5)."))
    total, errors = m["total_requests"] or 0, m["request_errors"] or 0
    if _last_tunnel_counters:
        d_total = total - _last_tunnel_counters["total"]
        d_err = errors - _last_tunnel_counters["errors"]
        rate = (d_err / d_total * 100) if d_total > 0 else 0
        checks.append(_check(layer, "Errors since last check", "ok" if d_err == 0 else "warn" if rate < 20 else "fail",
                             f"{d_err:g} of {d_total:g} requests",
                             "Requests cloudflared could not deliver to the app.",
                             "" if d_err == 0 else "The app was unreachable for some requests: "
                             "check it is running on 127.0.0.1:8080 and the route points there."))
    else:
        checks.append(_check(layer, "Errors since connector start", "info", f"{errors:g} of {total:g} requests",
                             "Cumulative. Run diagnostics again to see errors in the interval.", ""))
    _last_tunnel_counters = {"total": total, "errors": errors}
    return checks


def check_host(scan_interval: int) -> list[dict]:
    layer = "App host (Mac)"
    load1 = os.getloadavg()[0]
    cpus = os.cpu_count() or 1
    per_cpu = load1 / cpus
    up = int(time.time() - STARTED)
    checks = [
        _check(layer, "CPU load", "ok" if per_cpu < 1 else "warn" if per_cpu < 2 else "fail",
               f"{load1:.2f} ({cpus} cores)", "1-minute load average",
               "" if per_cpu < 1 else "The Mac is busy; responses will be slower. Close heavy apps."),
        _check(layer, "App uptime", "info", f"{up // 3600}h {up % 3600 // 60}m", "Since the app last started", ""),
    ]
    if scan_interval > 0:
        checks.append(_check(layer, "Background Wi-Fi scans", "info", f"every {scan_interval}s",
                             "Each scan takes the radio off-channel for ~8 s.",
                             "Restart with SCAN_INTERVAL=0 for latency tests or if users report periodic stalls."))
    return checks


# --- Run everything ------------------------------------------------------------

LAYER_ORDER = ["Office Wi-Fi", "Router (LAN)", "Internet", "DNS", "Cloudflare Tunnel", "App host (Mac)"]


def run_all(latest_scan: dict | None, scan_interval: int) -> dict:
    start = time.time()
    gw = default_gateway()
    with ThreadPoolExecutor(max_workers=5) as pool:
        jobs = [pool.submit(check_wifi, latest_scan), pool.submit(check_router, gw),
                pool.submit(check_internet), pool.submit(check_dns), pool.submit(check_tunnel)]
        checks = [c for j in jobs for c in j.result()]
    checks += check_host(scan_interval)

    worst_layer = None
    for layer in LAYER_ORDER:
        statuses = {c["status"] for c in checks if c["layer"] == layer}
        if "fail" in statuses or "warn" in statuses:
            worst_layer = (layer, "fail" if "fail" in statuses else "warn")
            break
    if worst_layer is None:
        verdict = {"status": "ok", "summary": "The office side looks healthy.",
                   "next": "If a user still reports problems, ask them to run 'Check my connection' "
                           "and send you the report: the problem is probably on their side."}
    else:
        layer, status = worst_layer
        verdict = {"status": status, "summary": f"Most likely cause: {layer}.",
                   "next": "Fix the lowest failing layer first: problems there also slow down every layer above it."}
    return {"time": start, "duration_s": round(time.time() - start, 1), "verdict": verdict,
            "layers": LAYER_ORDER, "checks": checks}

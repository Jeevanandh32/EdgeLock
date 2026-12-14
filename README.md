# EdgeLock

![EdgeLock: VPN-free zero-trust access to an internal app, broken on purpose, measured, and fixed](docs/cover.png)

📊 **[Full failure analysis](docs/failure-analysis.md)** · [portfolio](https://jeevanandh32.github.io/)

*Zero-trust remote access with no VPN and no open ports. I broke it on purpose 14 times, measured
every outage, and built two tools for the gaps I found.*

An internal app on a Mac is published through **Cloudflare Tunnel** and protected by **Cloudflare
Access**. The app listens only on `127.0.0.1`. The Mac dials out to Cloudflare, and every request
is checked for identity at the edge before it reaches the tunnel.
- **Build:** 2 Access applications (the main app for staff, and `/admin` for the owner only),
  reusable policies, and a service token for automated probing. DNS moved from Route 53 to Cloudflare.
- **Break:** connector stopped and crashed, origin killed, Wi-Fi dropped, a second replica added and
  removed, outbound QUIC blocked with macOS `pf`, and a dangerously permissive Access policy
  attached. A probe sent a request every 0.5 s throughout.
- **Fix:** a **QUIC watchdog** that diagnoses a blocked UDP path and fails over to HTTP/2 on its own,
  cutting that outage from **176 s to 25 s**.
- **Guard:** a **fail-closed guard** that checks the app from an attacker's point of view every 2 s.
  It alerts within one round when the app is reachable without a login.

> **Status (2026-12-13):** complete. 6 failure experiments plus the watchdog and guard tests ran
> on 2026-12-13. Raw logs stay local; the published evidence in
> [`evidence/published/`](evidence/published/) has home IPs, tunnel IDs and paths replaced by
> [`scripts/sanitize_evidence.py`](scripts/sanitize_evidence.py).

## How it works

![Animated: a logged-in user is let through by Access; an attacker gets a login redirect; a direct connection to the Mac is refused](docs/anim-flow.svg)

There is no inbound port to attack. The only way in is through Cloudflare, and Cloudflare asks
for an identity first. The question this project asks: **what happens when parts of this fail,
and does it fail open (exposed) or fail closed (down but safe)?**

## Results

Every number comes from a probe of `/api/ping` every 0.5 s, plus the connector's own logs.
Experiments are ranked by risk (severity × likelihood, 1–5 each). Full write-ups, timelines and
root causes: [`docs/failure-analysis.md`](docs/failure-analysis.md).

| Test | What was broken | Result | Risk |
|---|---|---|---|
| [F3](docs/failure-analysis.md#f3-mac-loses-network-for-60-s) | Wi-Fi off for 60 s (office loses internet) | Recovered in **66–74 s** on 3 runs; one run took **4 min 28 s** because the tunnel stayed in exponential backoff after the network was back | 16 |
| [F2](docs/failure-analysis.md#f2-origin-dies-tunnel-up) | The app (origin) stopped for 30 s | **30.7–31.3 s** of 502s on 3 runs; fails closed, the error leaks nothing | 12 |
| [F5](docs/failure-analysis.md#f5-quic-blocked) | Outbound UDP 7844 blocked (QUIC) | Built-in fallback: **176.4 s** outage. **With my watchdog: 25.2 s** (−86 %) | 12 |
| [F10](docs/failure-analysis.md#f10-accidentally-permissive-policy-with-the-fail-closed-guard) | A *Bypass · Everyone* policy attached to the app | **Guard flagged it in the first 2 s round**; `/admin` stayed protected by its own app; 3 min 52 s exposure, all of it human fix time | 10 |
| [F1](docs/failure-analysis.md#f1-connector-dies) | `cloudflared` stopped, then crashed | Clean stop: **no self-heal** (down until restarted). Crash: launchd restarted it in **26 ms**, users saw **5.5 s** | 8 |
| [F4](docs/failure-analysis.md#f4-two-replicas-kill-one) | 2 replicas, each one stopped and crashed | Clean stops: **0 failed requests**. Crashes: 3–5 s. 3 of 291 requests failed | 4 |

Across all 14 fault injections the app **never failed open**: every failure returned an error
(502 / 530) or a login redirect, never content. The only exposure was F10, a human policy mistake,
and that is exactly what the guard is for.

**What surprised me:**
- **A crash looks worse than a clean stop.** A crash leaves dead connections at the edge, which
  return 502s ("origin down") for seconds. A clean stop deregisters at once and returns
  530 / 1033 ("no connector"). The error code alone can send you to the wrong layer.
- **QUIC fallback is slow by design.** `cloudflared` only switches to HTTP/2 after repeated QUIC
  dial failures with exponential backoff (2 → 32 s). On a network that silently drops UDP, that
  means minutes of outage. HTTP/2 had no latency penalty here (p50 55 ms vs 71 ms on QUIC).
- **Recovery is limited by backoff, not by the network.** In F3 the transport was healthy 15 s
  before the tunnel re-registered.

## QUIC watchdog

![Animated: with UDP blocked, the built-in fallback takes 176.4 s; the watchdog restores service in 25.2 s](docs/anim-watchdog.svg)

[`scripts/watchdog.py`](scripts/watchdog.py) uses only the Python standard library and runs as root
next to `cloudflared`:
1. Polls the connector's local `/ready` metrics every second.
2. When the tunnel degrades, it **diagnoses before acting**. It sends a real QUIC Version Negotiation
   packet to Cloudflare's edge on UDP 7844 (any QUIC server must answer it) and opens a TCP
   connection to the same port.
3. UDP ✗ + TCP ✓ means QUIC is blocked: it pins `protocol: http2` and restarts the connector.
   Both ✗ means the network is down: it does nothing, because a restart cannot fix that.
4. While pinned, it re-tests UDP every 30 s and reverts to QUIC after 3 clean checks.

**Measured:** degraded at +9.2 s, diagnosed at +11.8 s, pinned at +15.3 s, users served at
**+25.2 s**. It reverted to QUIC on its own after the block was lifted, with a 1 s blip.
With Wi-Fi switched off it reported `network_down` 10 times and **never pinned: 0 false alarms**.

## Fail-closed guard

![Animated: guard checks turn red when a Bypass policy is attached and green when it is blocked; the admin app stays green throughout](docs/anim-guard.svg)

Health checks prove the app is **up**. [`scripts/failclosed_guard.py`](scripts/failclosed_guard.py)
proves it is **still locked**: it acts as an attacker with no identity, while the probe acts as the
authorized user. Each round, it checks that:
- every protected path (and path tricks like `/%61dmin`, `//admin`, `/admin/..;/admin`) gets a
  login redirect or a 401 / 403, with no session, with a **fake service token**, and with **forged
  identity headers**;
- the app port is refused on every non-loopback address of the Mac, including global IPv6;
- the app is bound to loopback, and no other process is listening on all interfaces;
- the hostname still resolves to Cloudflare, so DNS has not been pointed around the edge.

It runs once (exit 1 on any failure, CI-style) or continuously with `--watch --notify`, which sends
a macOS notification when the state changes between closed and **EXPOSED**. One round takes about 2 s.

**Measured:**
- **Negative control:** a decoy server bound to `::` was caught with **5 failures** in one round.
- **F10:** the Bypass policy was flagged in the first round.
- **During F2 and F3:** 0 fail-open rounds while the app was down or offline. It also found **3 real
  macOS services** (AirPlay receiver, rapportd) listening on all interfaces, including global IPv6.

## Run it

```bash
source .venv/bin/activate && pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8080       # the protected app (details: docs/app.md)

python scripts/failclosed_guard.py                       # one guard round, exit 1 if exposed
python scripts/failclosed_guard.py --watch --interval 2 --notify
sudo /usr/bin/python3 -I scripts/watchdog.py --dry-run   # diagnose and log, change nothing
python scripts/probe.py                                  # needs CF_ACCESS_CLIENT_ID/SECRET in .env
```

The experiment scripts (`scripts/f*.sh`) change the live system: they stop services, toggle Wi-Fi
and add `pf` rules, and each cleans up on exit. Read one before running it. The tunnel token is
passed with `--token-file` and never appears on the command line.

## What's in the repo

| Path | What it is |
|---|---|
| [`app/`](app/) | The protected app: a site network operations console (FastAPI). See [`docs/app.md`](docs/app.md) |
| [`scripts/watchdog.py`](scripts/watchdog.py) | QUIC watchdog: diagnose the UDP path, pin HTTP/2, revert automatically |
| [`scripts/failclosed_guard.py`](scripts/failclosed_guard.py) | Fail-closed guard: attacker-view checks every round |
| [`scripts/probe.py`](scripts/probe.py) | Availability probe with an Access service token, 0.5 s interval, CSV output |
| [`scripts/f1_…` – `f5_…`](scripts/) | One script per failure experiment, with cleanup traps |
| [`scripts/sanitize_evidence.py`](scripts/sanitize_evidence.py) | Strips IPs, IDs and paths from logs, then re-scans its own output |
| [`docs/failure-analysis.md`](docs/failure-analysis.md) | Every experiment: trigger, timeline, impact, root cause, risk score |
| [`docs/troubleshooting.md`](docs/troubleshooting.md) | Runbook: symptom → layer → fix |
| [`evidence/published/`](evidence/published/) | Sanitized probe CSVs, connector logs, watchdog and guard JSONL |
| `docs/cover.py`, `docs/animations.py` | Generate the cover and the animated SVGs above |

## Limits and next steps

- One connector host on a home network. The timings are measured, not modelled, but there are
  only 1–4 runs per test.
- Lab-impossible mitigations, such as a second site or replicas on separate networks, are listed
  in the failure analysis rather than claimed.
- **Next:** device posture with the WARP client, DNS filtering with Gateway, and the whole Access
  setup as Terraform, so the guard can run in CI against every policy change.

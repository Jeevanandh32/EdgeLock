# Failure analysis

Each experiment: write the **hypothesis before** running it, then fill in the rest from evidence
(probe CSVs, connector log extracts, watchdog and guard logs; sanitized copies in `evidence/published/`).

**Fail-open** = the control stops protecting while the service keeps working (unsafe).
**Fail-closed** = the service stops, but nothing becomes exposed (safe, but an outage).

**Risk (S×L):** severity × likelihood, each 1–5. Severity: 5 = exposure of protected data,
4 = full outage, 3 = partial outage or degraded security, 2 = degraded performance, 1 = cosmetic.
Likelihood: how often this happens to a small office running this setup.

## Scope

The experiments focus on **network security engineering**: tunnel availability and transport,
firewall filtering, and access-policy mistakes. Only experiments that were run are reported here,
plus F30 (IPv6 exposure), which is next.

## Summary

Ranked by risk once run. Status: ✅ done · ⬜ planned.

| ID | Experiment | Status | Hypothesis correct? | Fail-open / closed | User saw | Detected by | Downtime | Recovery | Risk (S×L) |
|---|---|---|---|---|---|---|---|---|---|
| F3 | Mac loses network 60 s | ✅ ×3 | **Mostly**: runs 2–3 yes, run 1 no | Closed | Timeouts / no answer | Connector log; probe | Runs 2–3 **~66–68 s**; run 1 **4 min 28 s** | Automatic. After the network returned: **+6–7 s** (runs 2–3), +3 min 28 s (run 1) | 4×4 = **16** |
| F2 | Origin dies, tunnel up | ✅ ×2 | Yes (reproduced) | Closed | 502 "Host Error" | Connector log (`connection refused`); probe | 30.7 s / 31.2 s | Within 0.5 s of the app answering | 4×3 = **12** |
| F10 | Accidentally permissive policy (Bypass + Everyone) | ✅ | Yes | **Open** (by design) | App content with no login; `/admin` stayed protected | **Fail-closed guard** + notification, first 2 s round | **3 min 52 s** exposure (human fix time) | Edit action to Block (delete refused while attached) | 5×2 = **10** |
| F5 | QUIC blocked (outbound UDP 7844) | ✅ | **No**: fallback took minutes, no latency penalty | Closed | 502 (~50 s, misleading), then 530 / 1033 | Connector log (pre-check UDP FAIL; `Switching to fallback protocol`) | **176 s**; with the watchdog **25.2 s** | No fallback within 90 s on its own; after restart 85 s to HTTP/2. Watchdog: HTTP/2 pinned at 15.3 s, users served at 25.2 s | 4×3 = **12** |
| F1 | Connector dies | ✅ ×3 | Crash self-heals, clean stop doesn't: **yes** (re-run) | Closed | Clean stop: 530 / error 1033. Crash: hang + 502 for ~5 s | Dashboard (Down); probe | Clean stop: until restarted. Crash: **5.5 s** | Clean stop: restart → served in 1.4 s, 4 connections in 2.8 s. Crash: launchd restart in 26 ms | 4×2 = **8** |
| F4 | Two replicas, kill one | ✅ | Yes | Closed | Clean stop: nothing. Crash: 1 request hangs ~3 s | Probe; replica count in dashboard | Clean stop **0 s**; crash 3.0–5.1 s | Automatic | 2×2 = **4** |
| F30 | IPv6 exposure | ⬜ | | | | | | | |

**What the error signals tell an operator** (F1–F5): **502** = tunnel up, app down; **530 / error 1033** =
no connector; **timeout** = the office itself is offline. **Caveat:** when connections die without a clean
unregister (crash, F1B/F4; UDP block, F5), the edge returns **502 for seconds to ~1 minute** before switching to
530, so a 502 is only trustworthy once the connector log confirms the tunnel is up.

---

## F1: Connector dies

- **Hypothesis:** not recorded before the run.
- **Trigger:** probe running → `sudo launchctl bootout system /Library/LaunchDaemons/com.cloudflare.cloudflared.plist` → wait → `sudo launchctl bootstrap system /Library/LaunchDaemons/com.cloudflare.cloudflared.plist`
- **Date / network:** 2026-12-13, home Wi-Fi. Run 1 at 12:24, repeat at 20:39.
- **Observed:**
  - Run 1 (`probe-F1-20261213-122412.csv`): connector stopped ~14 s → 1 × 502, then 29 × 530; **15.1 s** down; back ~2 s after restart.
  - Repeat (`probe-F1b-20261213-203906.csv`, plus phone): down from 20:43:12, **~12 min** (length set by when the connector was restarted, not by the system). 1 × 502, then 530 / **error 1033** on the phone. Dashboard showed **Down** throughout. The probe was stopped at 20:50:29 before the restart, so the end of the outage is from the checklist notes, not the CSV.
- **Recovery time after restart:** first connection 1 s, all 4 in 3 s; dashboard Healthy within seconds.
- **Re-run, 2026-12-13 21:33** (`sudo scripts/f1_connector_stop.sh 60` → `F1-20261213-213313.txt`, `probe-F1-20261213-213314.csv`):

  | Part | Trigger | Observed |
  |---|---|---|
  | A: clean stop | `launchctl bootout`, 60 s, `bootstrap` | Log: "Initiating graceful shutdown … Connection terminated" ×4. Probe: 1 × 502, then **530** for the whole stop. Still stopped after 60 s (**no self-healing, confirmed**). After `bootstrap`: first connection 0.6 s, all 4 in 2.8 s, users served again after **1.4 s**. Outage 61.5 s. |
  | B: crash | `kill -9` | launchd started a new process in **26 ms** (**crash self-heals, confirmed**); all 4 connections in 2.8 s. But users saw **1 request hang until the 3 s timeout, then 2 × 502**: outage **5.5 s**. |

- **Crash vs clean stop, as the user sees it:** a clean stop unregisters its connections, so Cloudflare immediately answers 530 (no connector). A crash unregisters nothing, so for a few seconds Cloudflare keeps sending requests down the dead connections: requests **hang**, then get **502**, a code that normally means "app down". During a crash the error code points at the wrong hop.
- **Not a problem:** each start logs `WRN No ingress rules were defined … will return 503`. Token-based tunnels get their routes from the dashboard right after startup; no request got a 503.
- **Fail-open or fail-closed?** Closed. Access stayed in front; nothing reached the Mac.
- **Detection:** the dashboard shows the tunnel Down. Nobody is notified unless a tunnel health alert is configured. A 5 s crash is unlikely to show on the dashboard at all.
- **Blast radius:** every hostname routed through this tunnel.
- **Root cause (confirmed by the re-run):** the launchd service has `KeepAlive → SuccessfulExit = false`, so launchd restarts `cloudflared` after a **crash** but not after a clean stop (`bootout`). A crash and an operator mistake therefore behave differently.
- **Mitigation:** a second connector on another host (beyond this one-Mac lab), which would also absorb the few seconds after a crash.
- **Severity × likelihood:** 4 × 2 = 8. Crashes self-heal in seconds; manual stops are rare but don't heal.
- **Residual risk:** a clean stop leaves the tunnel down until someone notices.

## F2: Origin dies, tunnel up

- **Hypothesis:** users get a clean 502 from Cloudflare while the app is down, and service returns as soon as the app restarts, with no tunnel restart.
- **Trigger:** probe running → stop uvicorn → wait ~30 s → start uvicorn again
- **Date / network:** 2026-12-13 21:03, home Wi-Fi, data center BOS.
- **Observed** (`probe-F2-20261213-210300.csv`): 98 requests: 37 × 200, **61 × 502 "Host Error"**. Down 21:03:10.232 → up 21:03:40.943 = **30.7 s**. Connector log during the outage: `dial tcp 127.0.0.1:8080: connect: connection refused … originService=http://127.0.0.1:8080`.
- **Re-run, 2026-12-13 21:29** (`scripts/f2_origin_stop.sh 30` → `F2-20261213-212920.txt`, `probe-F2-20261213-212920.csv`): app stopped with SIGINT at 21:29:30, started at 21:30:00, answering locally at 21:30:01. Probe: **62 × 502**, down **31.2 s**, up at 21:30:01.478. Same connector error; no tunnel reconnects. **Reproduced.**
- **Third run with the fail-closed guard, 2026-12-13 22:25** (`F2-20261213-222459.txt`, `guard-F2G-20261213-222459.jsonl`): 31.3 s of 502; the guard ran 29 rounds (unauthenticated, path tricks, fake token, forged headers, direct origin) and found **0 fail-open** while the app was down.
- **Is the error different from F1?** Yes. 502 means Cloudflare reached the connector, but the connector couldn't reach the app. 530 / 1033 (F1) means there was no connector at all.
- **Admin diagnostics during the outage:** unavailable. The admin console is served by the same app, so the diagnostic tool goes down with the thing it diagnoses. Monitoring has to run outside the origin (the probe, or a Cloudflare health check).
- **Fail-open or fail-closed?** Closed.
- **Detection:** connector log ERR lines and the external probe. The tunnel itself is healthy, so tunnel status alone does not reveal this failure.
- **Blast radius:** every route that points at `127.0.0.1:8080`.
- **Root cause:** nothing listening on the origin port.
- **Mitigation:** monitoring from outside the origin, on another network (beyond this lab: the probe runs on the same Mac).
- **Severity × likelihood:** 4 × 3 = 12. App restarts and crashes are routine.
- **Residual risk:** every app crash is a full outage until the app is started again.

## F3: Mac loses network for 60 s

- **Hypothesis:** the connector log shows the connections drop and re-register within seconds of Wi-Fi returning, with no manual restart.
- **Trigger:** `scripts/f3_network_drop.sh 120 60 en0`: runs the probe, turns Wi-Fi off for 60 s, turns it back on, and saves the connector log. Unattended, because turning off Wi-Fi also cuts any remote session.
- **Date / network (run 1):** 2026-12-13 21:12–21:22, home Wi-Fi (`en0`, IPv4 + global IPv6), `cloudflared` 2026.12.0, QUIC, 4 connections (bos01, ewr12, ewr12, bos03).
- **Timeline, run 1** (`F3-20261213-211228.txt`, `probe-F3-20261213-211228.csv`; local time, log in UTC = +5 h):

  | Time | Event |
  |---|---|
  | 21:14:28 | Wi-Fi off. Within 1 s all 4 connections fail (`sendmsg: no route to host`); probe goes DOWN (timeouts) |
  | 21:15:29 | Wi-Fi on |
  | 21:15:32 | Mac online again (`curl https://1.1.1.1` succeeds) |
  | 21:15:32–21:18:34 | Connector keeps failing: `write udp4 0.0.0.0:<port>->198.41.x.x:7844: sendmsg: network is unreachable` and `udp6 … no route to host`. Retry wait grows to "up to 32s" |
  | 21:18:57 | Connection 0 registers (bos01, QUIC). **Service restored** (verified: 3 × 200 at 21:19:21) |
  | 21:18:34–21:22:04 | Connections 1–3: no log lines at all (waiting to retry) |
  | 21:22:04 | Connections 1–3 register on their first attempt (ewr16, bos04, ewr14). **All 4 back** |

- **Probe (run 1):** 474 requests, 235 failed; the probe was stopped at 21:16:33, before service returned, so the end of the outage comes from the connector log and the manual check.
- **Run 1, time from Wi-Fi back on to all connections registered:** first connection **+3 min 28 s**, all 4 **+6 min 35 s**. User-facing outage **4 min 28 s**.
- **Run 2, 2026-12-13 21:35** (`scripts/f3_network_drop.sh 90 60 en0` → `F3-20261213-213534.txt`, `probe-F3-20261213-213534.csv`; probe now kept running until all 4 connections were back). The connector had been restarted by the F1 re-run ~2 min earlier.

  | Time | Event |
  |---|---|
  | 21:37:04 | Wi-Fi off. Same errors as run 1 within 1 s (`no route to host`, `network is unreachable`); retry wait grows to "up to 32s" |
  | 21:38:05 | Wi-Fi on |
  | 21:38:07 | Mac online again |
  | 21:38:12 | Connection 0 registers (bos01, QUIC); probe **UP** at 21:38:12.913, **+7 s** after Wi-Fi on |
  | 21:38:35–36 | Connections 1–3 register (ewr12, ewr15, bos03): **all 4 back +31 s** |

  Probe: 380 requests, 122 failed, outage **67.9 s** (only ~8 s longer than the network loss itself).

- **Comparison:**

  | | Run 1 (21:14) | Run 2 (21:37) | Run 3 (21:54) |
  |---|---|---|---|
  | Wi-Fi on → first connection (service back) | 3 min 28 s | **7 s** | **6 s** |
  | Wi-Fi on → all 4 connections | 6 min 35 s | **31 s** | **68 s** |
  | User-facing outage | 4 min 28 s | **67.9 s** | **66.0 s** |
  | `network is unreachable` after the Mac was online | ~3 min | none | none |
  | Connector uptime before the drop | ~19 min | ~2 min | ~19 min |
  | `Failed to refresh DNS local resolver` error | yes | no | yes |

  Run 3 (`F3-20261213-214131.txt`, `probe-F3-20261213-214132.csv`) was scheduled so the connector's uptime matched run 1.

- **Did it recover without intervention?** Yes, all three times.
- **Fail-open or fail-closed?** Closed, all three times.
- **Detection:** connector log. The dashboard status and the outside (phone) view weren't captured.
- **Blast radius:** the whole tunnel.
- **Root cause:**
  1. *Normal case (run 2):* the connector reconnects within seconds of the network returning; the extra delay is the retry backoff (up to 32 s per connection), which explains the ~25 s spread between the first and last connection.
  2. *Slow case (run 1), observed once:* for ~3 min after the Mac was back online, the `cloudflared` process kept getting `network is unreachable` while other processes could reach the internet, and connections 1–3 then idled ~3.5 min before retrying. **The cause is not known.** It did not reproduce in runs 2 or 3. Run 3 repeated run 1's connector uptime (~19 min) and showed the same `Failed to refresh DNS local resolver … [::1]:53` error, yet recovered in 6 s, so **neither uptime nor that DNS error explains it**. Remaining candidates (untested): how quickly macOS restored routes on that particular Wi-Fi re-join (DHCP / IPv6 router advertisement timing).
- **Mitigation:** a second connector on a **different host and network** (beyond this lab; F4 shows that a second replica on the same Mac doesn't help here).
- **Severity × likelihood:** 4 × 4 = 16. Wi-Fi drops and laptop sleep are common. Usually (2 of 3 runs) they cost the drop plus ~6–7 s, but once one cost 4.5 min.
- **Residual risk:** the slow case is unexplained and could recur.

### Post-mortem: F3 run 1

- **Summary:** a 60 s Wi-Fi loss caused a 4 min 28 s outage, because the tunnel took 3.5 min to reconnect after the network returned. Two re-runs, one matching run 1's conditions, recovered in 6–7 s.
- **Impact:** all users of `app.jeevs.click`; nothing exposed.
- **What went well:** fail-closed throughout; recovered without intervention; the connector log recorded every step with timestamps; re-running the test before acting on run 1 prevented a wrong root cause (stale sockets) from being written down as fact.
- **What went wrong:** run 1's probe stopped before service returned; the root cause of the slow case is still unknown; one run was nearly reported as the typical behavior.
- **Lesson:** a single run of a failure test is an anecdote. Repeat before drawing conclusions, and record the conditions (uptime, network, version) that might differ.
- **Action items:** none open in this lab. The remaining fix, a connector on a second host and network, is beyond a one-Mac setup.

---

## F4: Two replicas, kill one

- **Hypothesis:** with two connectors running, losing one causes little or no user-visible downtime.
- **Trigger:** `sudo scripts/f4_f5_failover.sh` (F4 part). It starts a second connector (replica 2) from the service's token file, waits for both to have 4 connections, then: **a)** crashes replica 2 (`kill -9`), restarts it; **b)** cleanly stops the service replica (`bootout`) for 30 s, restarts it; **c)** crashes the service replica (`kill -9`; launchd restarts it); **d)** gracefully stops replica 2 (SIGTERM).
- **Date / network:** 2026-12-13 21:57–21:59, home Wi-Fi, both replicas on the same Mac, QUIC.
- **Evidence:** `F4-20261213-215719.txt`, `F4-20261213-215719-replica2.log`, `probe-F4-20261213-215719.csv`
- **Observed:**

  | Step | What happened to the connector | Failed requests (probe every 0.5 s) |
  |---|---|---|
  | Replica 2 starts | 4 connections in 3.2 s; tunnel now has **2 replicas / 8 connections** | 0 |
  | **a)** crash replica 2 | — | **2**: 1 hung until the 3 s timeout, then 1 × 502 (2.1 s); **5.1 s** |
  | **b)** clean stop of the service replica, 30 s alone on replica 2 | Graceful shutdown unregisters its 4 connections | **0** |
  | service replica restarted | 4 connections in 2.9 s | 0 |
  | **c)** crash the service replica | launchd restart; 4 connections in 3.4 s | **1**: hung until the 3 s timeout; **3.0 s** |
  | **d)** graceful stop of replica 2 | — | **0** |

  291 requests in total, 3 failed (1.0%).
- **Do users notice?** Planned stops: **no** (0 failures in b and d). Crashes: **briefly**. Requests already routed to the dead replica's connections hang until Cloudflare notices, about 3–5 s. With F1's single replica a crash cost 5.5 s and a clean stop cost the whole stop; with two replicas a clean stop costs nothing.
- **Is this real redundancy on one Mac?** No. It covers a **process** failure (crash, upgrade, restart) only. Both replicas share the Mac, its Wi-Fi, its power and its internet link: F3 showed a network drop takes down every connection on the Mac at once, and a second replica there would fail at the same instant. Real redundancy needs the second connector on another machine and, ideally, another network.
- **Fail-open or fail-closed?** Closed.
- **Detection:** the dashboard shows the replica count; a single replica failing doesn't change the tunnel to Down, so it goes unnoticed unless someone checks the replica count.
- **Blast radius:** a few in-flight requests per crash.
- **Root cause of the crash hangs:** a crashed process can't unregister its connections, so the edge keeps routing to them until they time out (same mechanism as F1 part B).
- **Mitigation:** second connector on a different host/network; client retries for idempotent requests (a retry after the hang would succeed on the healthy replica).
- **Severity × likelihood:** 2 × 2 = 4 (with two replicas, a crash costs a few seconds).
- **Residual risk:** shared host and network (see above).

## F5: QUIC blocked

- **Hypothesis:** `cloudflared` falls back from QUIC (UDP 7844) to HTTP/2 (TCP 7844) on its own, quickly; latency rises a little.
- **Trigger:** `sudo scripts/f4_f5_failover.sh` (F5 part): 30 s baseline over QUIC → `pf` rule `block drop out quick proto udp from any to any port 7844` (anchor `com.apple/zt-f5`) → **a)** 90 s without restarting → **b)** restart the connector (`launchctl kickstart -k`) with the block still in place → 60 s on the fallback protocol → **c)** remove the block, watch 30 s, restart to restore QUIC.
- **Date / network:** 2026-12-13 22:00–22:05, home Wi-Fi.
- **Evidence:** `F5-20261213-215719.txt`, `probe-F5-20261213-215953.csv`
- **Timeline** (local; log in UTC = +5 h):

  | Time | Event | Users saw |
  |---|---|---|
  | 22:00:23 | UDP 7844 blocked | 1 request hangs (3 s timeout) |
  | 22:00:31–33 | Connector: all 4 QUIC connections `timeout: no recent network activity`; starts redialing **QUIC only**, backoff growing to 32 s | **502 "Host Error"** for ~50 s (misleading: the app was fine) |
  | 22:01:17 | Edge gives up on the dead connections | **530 / error 1033** |
  | 22:01:53 | After 90 s: **no fallback, 0 connections**. Connector restarted (5a ends) | 530 |
  | 22:02:03 | Pre-check: `UDP Connectivity FAIL`, `TCP Connectivity PASS`, "Environment ready with degraded transport. cloudflared will proceed using 'http2'" | 530 |
  | 22:02:04–22:03:09 | **Still dials QUIC** for ~9 more attempts with backoff up to 32 s, despite the pre-check | 530 |
  | 22:03:18 | `Switching to fallback protocol http2` | 530 |
  | 22:03:19–21 | 4 connections registered, `protocol=http2` | **200 again** |
  | 22:04:21–51 | Block removed; stays on HTTP/2 (no return to QUIC without a restart) | 200 |
  | 22:04:52 | Restart → 4 QUIC connections in 3.9 s | 1.5 s of 502/530 |

- **Outage:** **176.4 s**. Without a restart, fallback had **not** happened after 90 s; after a restart it took **85 s** (10 s pre-check + ~75 s of QUIC retries).
- **Latency, QUIC vs HTTP/2** (probe `/api/ping`, successful requests): QUIC baseline p50 71 ms / p95 157 ms (n=60); **HTTP/2 p50 55 ms / p95 146 ms** (n=175); QUIC after restore p50 63 ms / p95 286 ms (n=39). **No measurable penalty for HTTP/2** on this small request over a good home link. QUIC's advantages (no head-of-line blocking, connection migration) show under packet loss and roaming, which this test didn't create.
- **Fail-open or fail-closed?** Closed.
- **Detection:** connector log (`Serve tunnel error … timeout`, then the pre-check table with UDP FAIL, then `Switching to fallback protocol http2`). For the first ~50 s users saw 502, which points at the app, not the network.
- **Blast radius:** the whole tunnel.
- **Root cause:** with the default protocol setting (auto), the fallback to HTTP/2 is triggered by **repeated QUIC dial failures on a connection**, not by the pre-check result. Exponential backoff spaces those failures out, so reaching the fallback threshold takes over a minute, and a running connector whose established connections die mid-session hadn't fallen back after 90 s.
- **Mitigation:** none applied in this lab.
- **Severity × likelihood:** 4 × 3 = 12. A firewall change that blocks UDP causes a ~3 min outage, and the first minute shows a misleading error.
- **Residual risk:** each time the network starts filtering UDP 7844, expect an outage of minutes, including ~50 s of misleading 502s.

### Post-mortem: F5

- **Summary:** blocking outbound UDP 7844 caused a 176 s outage. The connector didn't fall back to HTTP/2 within 90 s on its own; after a restart its pre-check detected the block in 10 s but the connector kept trying QUIC for another 75 s before switching.
- **Impact:** all users; nothing exposed; ~50 s of misleading 502 "Host Error".
- **What went well:** fail-closed; the pre-check table states the cause plainly (UDP FAIL, TCP PASS); HTTP/2 performed as well as QUIC once connected.
- **What went wrong:** the expected "quick automatic fallback" took minutes; the pre-check's own conclusion ("will proceed using http2") wasn't acted on immediately.
- **Lesson:** "auto" fallback is a convenience, not a failover mechanism: it waits for repeated failures under exponential backoff.
- **Action items:** none open in this lab.

### F5 with the watchdog (F5W)

- **What changed:** `scripts/watchdog.py` ran as root next to the connector. When the tunnel is degraded it probes the edge on UDP 7844 (a QUIC packet with an unknown version, which any QUIC server must answer with Version Negotiation) and on TCP 7844. UDP silent + TCP working = QUIC filtered, so it writes `/etc/cloudflared/config.yml` with `protocol: http2` and restarts the connector; when UDP answers 3 checks in a row (30 s apart) it removes the file and restarts on QUIC.
- **Trigger:** `sudo scripts/f5_watchdog_test.sh`, 2026-12-13 22:19–22:23, same pf rule as F5.
- **Evidence:** `F5W-20261213-221924.txt`, `watchdog-20261213-221924.jsonl`, `probe-F5W-20261213-221925.csv`
- **Timeline:**

  | Time | Event | Since block |
  |---|---|---|
  | 22:19:55.05 | UDP 7844 blocked | 0 |
  | 22:20:04.29 | Watchdog sees the tunnel degraded (QUIC idle timeout) | 9.2 s |
  | 22:20:06.84 | Diagnosis `quic_blocked`: UDP no reply, TCP connects (probes took 1.5 s) | 11.8 s |
  | 22:20:10.34 | HTTP/2 pinned, connector restarted | 15.3 s |
  | 22:20:13.34 | 4 connections over HTTP/2 | 18.3 s |
  | 22:20:20.50 | **Users served again** (edge stopped using the dead QUIC connections) | **25.2 s** |
  | 22:21:13 | Block removed; watchdog's next UDP checks succeed at 22:21:31, 22:22:01, 22:22:32 | |
  | 22:22:32.38 | Pin removed, back on QUIC (4 connections at 22:22:35) | 1.0 s blip: 1 × 502, 1 × 530 |

- **Result:** outage **176.4 s → 25.2 s (−86%, 7× faster)**, fully automatic, and it returned to QUIC by itself 79 s after the block was lifted.
- **Latency:** QUIC before p50 72 ms / p95 214 ms (n=60); pinned HTTP/2 p50 54 ms / p95 201 ms (n=261); QUIC after p50 57 ms / p95 98 ms (n=37). As in F5, no penalty for HTTP/2.
- **Where the remaining 25 s goes:** ~9 s until the QUIC connections time out (the watchdog only probes once the tunnel is degraded), ~2.5 s diagnosis, ~3.5 s restart, ~3 s to register, then **~7 s of 502s** while Cloudflare's edge still routed requests into the dead QUIC connections (42 × 502). The last part is on Cloudflare's side and the watchdog can't shorten it.
- **Fail-open or fail-closed?** Closed. (The fail-closed guard was added to the test script after this run; this run did not include it.)
- **False-alarm test (2026-12-13 22:26, Wi-Fi off 60 s, watchdog in `--dry-run`, guard running; `F3-20261213-222601.txt`, `F3G-20261213-222601-watchdog.out`, `guard-F3G-20261213-222601.jsonl`):** while the network was down the watchdog diagnosed `network_down` 10 times (UDP and TCP both failing; edge names didn't even resolve) and **never** proposed pinning HTTP/2. From 3 s after Wi-Fi returned it diagnosed `transport_ok`. **0 false positives.** The guard ran 62 rounds and stayed closed.
- **New observation from that run:** the transport was healthy from 22:27:34 (UDP and TCP probes both fine), but the connector only registered its first connection at 22:27:49 and all 4 at 22:28:09. For **15 s the network was fine and the tunnel was still down**, waiting in its retry backoff. This is F3 run 4 (outage 74.1 s; Wi-Fi back to service +18 s, all 4 connections +38 s).

- **Test-harness note:** the run's script stopped with a syntax error after the last step, because the script file was edited while it was executing. The cleanup trap ran: no processes, pin or firewall rule were left behind.

---

## F10: Accidentally permissive policy (with the fail-closed guard)

- **Hypothesis:** a Bypass + Everyone policy on the main app makes it public without any warning; the guard flags it within one round (2 s) of the change reaching Cloudflare's edge, and `/admin`, a separate Access application, stays protected.
- **Trigger:** guard running (`scripts/failclosed_guard.py --watch --label F10 --interval 2 --notify`); in the dashboard, a reusable policy `F10-Delete Me` (Action Bypass, Include Everyone) was attached to the `app.jeevs.click` application; then contained and removed.
- **Date:** 2026-12-13 23:19–23:38. **Evidence:** `guard-F10-20261213-231919.jsonl` (527 rounds).
- **Timeline:**

  | Time | Event |
  |---|---|
  | ~23:20–23:32 | Policy created under Access controls → Policies but **not attached** to any app: guard saw no change (every round: Access login / 401) |
  | 23:33:15.8 | Policy attached. **Guard: FAIL-OPEN**, macOS notification "EXPOSED". 6 checks failing |
  | 23:34–23:35 | Delete attempt refused: "Access api error conflict: policy is being used by at least one app" |
  | 23:37:06.3 | Policy action changed Bypass → Block: guard sees a **mixed state** (3 checks still open, others closed) |
  | 23:37:08.0 | **Guard: closed**, notification "closed". Policy then detached and deleted |

- **Exposure window:** **3 min 52 s** (232 s), set by how long the fix took, not by detection.
- **What was exposed (no login, no credentials):** the staff page (`/`), `/api/ping`, `/api/whoami` and `/headers` (they echo the visitor's own IP, location and headers; `email` was null because no identity was checked). Requests with a **fake service token** or **forged identity headers** also got 200: Bypass ignores credentials entirely.
- **What stayed protected:** `/admin` and `/admin/api/current`: they belong to a separate, more specific Access application (Owner only), which kept requiring a login throughout. **Defense in depth worked.**
- **Detection:** the guard flagged it in the first round after the policy took effect (rounds are 2 s apart) and raised a notification. The time between clicking Save and the edge applying it wasn't recorded (no click timestamp), so total time-to-detection from the change is "propagation + ≤ 2 s".
- **Findings:**
  1. **An unattached reusable policy does nothing, and nothing flags it.** For ~12 minutes the "misconfiguration" existed but had no effect. The same applies in reverse: a deny policy that isn't attached protects nothing.
  2. **A policy in use can't be deleted.** The fastest containment is to **edit the policy's action to Block**, which takes effect on every app using it; then detach, then delete.
  3. **Policy changes don't reach every request at the same instant:** for ~1.7 s after the fix, some checks were still open while others were closed.
  4. **Detection was seconds; the exposure was minutes.** After detection, the bottleneck was a person finding the right fix (the delete error cost ~2 minutes).
- **Fail-open or fail-closed?** **Fail-open** (by design of the test): a policy change removed authentication for the main app.
- **Root cause:** Bypass policies skip identity checks entirely; Cloudflare accepted the change without a warning in this flow (to confirm against the dashboard).
- **Mitigation applied:** the guard itself (continuous external check + notification) and the containment order learned here: **Block first, then detach, then delete.**
- **Severity × likelihood:** 5 × 2 = 10. A single dashboard edit exposes the app; low likelihood for a one-person setup, higher with several admins.
- **Residual risk:** detection depends on the guard running; it runs on the same Mac, so it can't watch while the Mac is offline.

---

## Post-mortems

Write one for each experiment where the hypothesis was wrong: summary → timeline → impact →
root cause → what went well → what went wrong → action items. (F3 and F5 above.)

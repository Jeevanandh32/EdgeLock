# Troubleshooting runbook

How to find and fix problems with `app.jeevs.click`, from "completely down" to "works, but feels off".

**Principle: work bottom-up and split the path in half.** Every request crosses the same hops:

```
User device ──► user's network ──► Cloudflare edge ──► (Access) ──► Tunnel ──► Mac: cloudflared ──► app :8080
  └──────────── "Your connection" ────────────┘           └────────────── "Office side" ──────────────┘
```

First decide **which half** the problem is in, then which hop. The two dashboards do this for you:

| Tool | Who | Where | What it answers |
|---|---|---|---|
| **Check my connection** | Any approved user | `https://app.jeevs.click/` | Is the problem my connection or the office? |
| **Office diagnostics** | Admin | `https://app.jeevs.click/admin` → Run diagnostics | Which office layer is degraded: Wi-Fi, router, internet, DNS, tunnel, or the Mac? |

---

## 1. "It works, but it's slow, stalls, or fails sometimes"

The hardest case, because nothing is fully broken.

1. **User runs "Check my connection"** and reads the verdict.
   - *Latency to Cloudflare* is high, or jitter/loss shows up in "Your connection" → **user's side**. Switch Wi-Fi ↔ mobile data and re-run. If it improves, their first network is the cause.
   - "Your connection" is fine but *Delay added by the office side* is high, or office requests fail → **office side**. The user copies the report (it includes the Ray ID) and sends it to the admin.
2. **Admin opens `/admin` → Run diagnostics.** The verdict names the **lowest** degraded layer. Fix that first: a weak Wi-Fi link also makes the router, internet and tunnel checks look slow.

| Lowest failing layer | Likely cause | Fix |
|---|---|---|
| Office Wi-Fi: signal | Mac in a grey area (< −70 dBm) or noisy spot (SNR < 20 dB) | Move the Mac closer to the router, use 5/6 GHz, or use Ethernet |
| Office Wi-Fi: channel congestion | Many strong networks on the same channel | Change the router's channel (see Channel congestion on the admin page) |
| Router (LAN) | Local Wi-Fi interference or a busy home network | Check for heavy downloads/streams, restart the router |
| Internet | ISP or modem problem; upload saturated | Pause big uploads (backups, cloud sync); restart the modem; check the ISP status |
| DNS | Slow resolver | Compare the system resolver with 1.1.1.1; change the router's DNS if only the system one is slow |
| Cloudflare Tunnel: connections < 4 | Some edge connections dropped | Check the connector log (below); usually recovers on its own |
| Cloudflare Tunnel: high round trip | Whole office uplink slow, or bad routing to Cloudflare | Compare with the Internet check |
| Cloudflare Tunnel: no QUIC statistics | Fell back to HTTP/2 (UDP blocked?) | Check for a firewall blocking outbound UDP 7844 (experiment F5) |
| App host: CPU load | Mac busy | Close heavy apps |
| App host: background Wi-Fi scans | Each scan takes the radio off-channel for ~8 s, causing periodic stalls | Restart with `SCAN_INTERVAL=0` |

3. **If both sides look healthy**, the problem is intermittent. Ask the user to run the check *while it is happening*, and look up their Ray ID in the logs.

**Common "kinda off" causes in this setup**
- The Mac went to **sleep** → the tunnel drops for a moment. Run `caffeinate -i` during tests, or disable sleep when plugged in.
- **Periodic stalls every minute** → the background Wi-Fi scan.
- **Works on mobile data but not on one Wi-Fi network** → that network filters the domain (see section 5).
- **Fast at first, then slow** → another device on the office network started a big upload.

---

## 2. Cloudflare error pages

| Page | Meaning | Check | Fix |
|---|---|---|---|
| **"Host Error"** (502) | Cloudflare reached the tunnel, but `cloudflared` couldn't reach the app | `tail -n 20 /Library/Logs/com.cloudflare.cloudflared.err.log`: look at `originService=` | Start the app; check the route points to `http://127.0.0.1:8080` |
| **Error 1033** | No connector is running for the tunnel | `pgrep -fl cloudflared`, then `curl -s localhost:20241/ready` | `sudo launchctl bootstrap system /Library/LaunchDaemons/com.cloudflare.cloudflared.plist` |
| **524** timeout | The app took too long to respond | uvicorn terminal: is a request hanging? | Restart the app |
| **"Web Page Blocked"** (not a Cloudflare page) | The *user's* network filters the domain | Try mobile data | Nothing to fix on our side |

**Real incident (2026-12-13), the "Host Error":** the log showed
`dial tcp [::1]:3000: connect: connection refused originService=http://localhost:3000`.
There were two causes: the route used the wrong port (3000, not 8080), and `localhost` resolved to IPv6 `::1`
while the app listened only on IPv4 `127.0.0.1`. The fix was setting the route to `127.0.0.1:8080`.
**Lesson:** the browser only tells you *which hop* failed; the connector log tells you *why*.

---

## 3. Login and access problems

| Symptom | Cause | Fix |
|---|---|---|
| Login page appears again | Session expired (normal, e.g. 15 min) | Log in again |
| No one-time PIN email | Email not in any policy (Access doesn't reveal this), or spam folder | Check the policy; check spam |
| "You don't have access" on `/admin` | Email is in the staff policy only | Intended (least privilege). Add to `Owner` only if they really need it |
| Login loop | Stale or blocked cookies | Clear site cookies or use a private window; check the device clock is correct |
| Logged-in user denied after a policy change | Policy re-evaluated | Check Zero Trust → Logs → Access for the reason |

Where to look: **Zero Trust → Logs → Access**, which shows each login and denial with email, app, country and policy.

---

## 4. Tunnel commands

```bash
pgrep -fl cloudflared                                     # is the connector running?
curl -s localhost:20241/ready                             # {"status":200,"readyConnections":4}
curl -s localhost:20241/metrics | grep -E "ha_connections|server_locations|smoothed_rtt|request_errors"
tail -f /Library/Logs/com.cloudflare.cloudflared.err.log  # live connector log
sudo launchctl bootout   system /Library/LaunchDaemons/com.cloudflare.cloudflared.plist   # stop
sudo launchctl bootstrap system /Library/LaunchDaemons/com.cloudflare.cloudflared.plist   # start
```

## 5. DNS and network commands

```bash
dig NS jeevs.click +short          # should list *.ns.cloudflare.com
dig app.jeevs.click +short         # Cloudflare IPs (proxied), never your home IP
curl -sI https://app.jeevs.click   # with Access on: 302 redirect to jeevs.cloudflareaccess.com
curl -s https://1.1.1.1/cdn-cgi/trace | grep -E "ip=|colo="   # your public IP and nearest data center
curl -s 127.0.0.1:8080/hello       # is the app itself up? (run on the Mac)
```

If the site fails only on one network: compare `openssl s_client -connect <cloudflare-ip>:443 -servername app.jeevs.click`
with `-servername www.cloudflare.com`. If only your name is reset, that network filters by SNI.

---

## 6. Escalation checklist (what to collect before asking for help)

- Time it happened, and whether it's ongoing
- The user's report from "Check my connection" (verdict, Ray ID, data center)
- The admin's "Office diagnostics" result
- The last 20 lines of the connector log
- Any recent change: policy, route, router, app restart

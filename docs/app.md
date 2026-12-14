# The protected app: Site Network Operations Console

The app protected in this lab is a **Site Network Operations Console**: an internal tool for the IT
admin of a small office (played by a home network). The Mac is the on-site sensor. The app is bound to
`127.0.0.1` and reached only through a Cloudflare Tunnel at `app.jeevs.click`, behind Cloudflare Access.

Back to the [project README](../README.md). The troubleshooting runbook is in [troubleshooting.md](troubleshooting.md).

## Who sees what

| URL | Page | Access policy |
|---|---|---|
| `/` and `/api/*` | **Check my connection**: a staff troubleshooter | Owner + Friend (staff) |
| `/admin` and `/admin/api/*` | **Admin console**: office diagnostics, Wi-Fi monitor, coverage survey | Owner only |
| `/hello`, `/status`, `/headers` | Lab endpoints for tunnel tests and failure experiments | Owner + Friend |

Set this up in Cloudflare Access as **two self-hosted applications**: one for `app.jeevs.click`
(both policies) and one for `app.jeevs.click/admin` (Owner only). The more specific path wins, so
everything under `/admin` (the page and its API) gets the stricter policy.

## Staff page: Check my connection

Answers "is it me or the office?" by timing two paths separately:

- **Your connection:** `/cdn-cgi/trace` is answered by the Cloudflare data center itself, so its timing covers only the user's own network.
- **Office path:** `/api/ping` travels user → Cloudflare → tunnel → Mac. Subtracting the first timing gives the delay added by the office side.
- It also measures jitter, lost requests, download and upload speed to the office, the data center, HTTP/TLS version, WARP status, and whether Access verified the user.
- It gives a verdict with next steps, plus a **Copy report for admin** button (includes the Ray ID).

## Admin console

| Section | What it shows |
|---|---|
| **Office diagnostics** | Bottom-up checks: Wi-Fi signal, link speed and channel congestion → router ping → internet ping → DNS (system vs 1.1.1.1) → tunnel (edge connections, QUIC round trip, delivery errors from `cloudflared`'s local metrics) → Mac CPU. The verdict names the lowest degraded layer. |
| Office sensor connection | Signal, noise, SNR, link speed and band of the Mac's Wi-Fi |
| Signal range | Every nearby network on a −95 to −30 dBm scale |
| Nearby networks | Signal, band, channel, security, risk rating with reasons |
| Coverage survey | Record the signal room by room; rooms are rated covered, grey area or dead zone |
| Channel congestion | Strong networks per channel |

**Ratings**

| Signal (dBm) | Rating | | SNR (dB) | Rating |
|---|---|---|---|---|
| ≥ −50 | excellent | | ≥ 40 | excellent |
| −50 to −60 | good | | 25–40 | good |
| −60 to −70 | fair | | 15–25 | poor |
| −70 to −80 | weak (grey area) | | < 15 | bad |
| < −80 | unusable | | | |

Coverage zone: **grey area** if signal < −70 dBm or SNR < 20 dB; **dead zone** if signal < −80 dBm or SNR < 10 dB.

**Network risk** is best effort (macOS reports which security methods a network accepts, not always its exact mode):
- **High:** open (no encryption), WEP
- **Medium:** open with OWE transition, Enhanced Open (OWE), legacy WPA/TKIP, and (when names are visible) the same name advertised with different security, a possible evil twin
- **Low:** WPA2, WPA3, Enterprise

## Run it

```bash
cd zero-trust-lab
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8080
```

- Staff page: http://127.0.0.1:8080/ · Admin: http://127.0.0.1:8080/admin (or the same paths on `https://app.jeevs.click`)
- `SCAN_INTERVAL=0 uvicorn ...` turns off background Wi-Fi scans. **Use this during latency measurements:**
  a scan takes about 8 s and briefly takes the radio off-channel, adding delay.
- Survey data is stored in `data/wifi.db` (ignored by Git).

## Show network names (optional)

macOS treats Wi-Fi names and hardware addresses (BSSIDs) as **location data** and hides them unless
the app has Location permission. Everything else works without it.

```bash
.venv/bin/python scripts/request_location.py
```

Then restart uvicorn. Only do this **after Access is protecting `/admin`**: names and BSSIDs can be used to
geolocate the office.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/ping` | Tiny response for round-trip timing |
| GET | `/api/download?bytes=N` | Random bytes for the download test (max 25 MiB) |
| POST | `/api/upload` | Accepts a body for the upload test (max 25 MiB) |
| GET | `/api/whoami` | What Cloudflare tells the app about the visitor (Access email, IP, country, data center) |
| GET | `/admin/api/diagnostics` | Run office-side diagnostics (~2–5 s) |
| GET | `/admin/api/current` | Sensor Wi-Fi connection metrics |
| GET / POST | `/admin/api/networks` / `/admin/api/scan` | Latest cached scan / scan now (~8 s) |
| GET / POST / DELETE | `/admin/api/survey` | Survey summary / record a spot `{"location": "Kitchen"}` / delete (`?location=`) |

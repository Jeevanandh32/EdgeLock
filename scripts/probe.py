"""Availability probe for failure experiments.

Requests a URL through Cloudflare every INTERVAL seconds and records each
result, so outages can be timed precisely: when it went down, what error users
saw, and how long until it recovered.

Authentication: the app is behind Cloudflare Access, so the probe sends a
service token (a non-human identity) in the CF-Access-Client-Id /
CF-Access-Client-Secret headers. Put them in .env (ignored by Git):

    CF_ACCESS_CLIENT_ID=xxxx.access
    CF_ACCESS_CLIENT_SECRET=yyyy

Usage:
    .venv/bin/python scripts/probe.py                      # probes /api/ping every 0.5 s
    .venv/bin/python scripts/probe.py --label F1 --interval 0.25
Stop with Ctrl+C to print the summary. Results: evidence/logs/probe-<label>-<time>.csv

Caveat: the probe runs on the Mac, so it can't measure experiments that cut
the Mac's own network (F3). Use the phone for those.
"""

from __future__ import annotations

import argparse
import csv
import os
import signal
import time
from datetime import datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent

# What each failure looks like from outside. 530 is how Cloudflare reports
# tunnel errors such as 1033 (no connector).
MEANING = {
    200: "ok",
    302: "redirected to login: service token not accepted",
    403: "denied by Access policy",
    502: "origin unreachable (Host Error: app down or wrong route)",
    503: "service unavailable",
    524: "origin timeout",
    530: "tunnel error (e.g. 1033: no connector running)",
}


def load_env() -> None:
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--url", default="https://app.jeevs.click/api/ping")
    p.add_argument("--interval", type=float, default=0.5, help="seconds between requests")
    p.add_argument("--timeout", type=float, default=3.0)
    p.add_argument("--label", default="run", help="experiment ID for the file name, e.g. F1")
    args = p.parse_args()

    load_env()
    cid, secret = os.environ.get("CF_ACCESS_CLIENT_ID"), os.environ.get("CF_ACCESS_CLIENT_SECRET")
    if not cid or not secret:
        raise SystemExit("Missing CF_ACCESS_CLIENT_ID / CF_ACCESS_CLIENT_SECRET (put them in .env).")
    headers = {"CF-Access-Client-Id": cid, "CF-Access-Client-Secret": secret}

    out_dir = ROOT / "evidence" / "logs"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"probe-{args.label}-{datetime.now():%Y%m%d-%H%M%S}.csv"

    stopping = {"now": False}
    signal.signal(signal.SIGINT, lambda *_: stopping.update(now=True))

    total = fails = 0
    state_up: bool | None = None
    down_since: float | None = None
    last_error = ""
    outages: list[tuple[float, float, str]] = []
    latencies: list[float] = []

    print(f"Probing {args.url} every {args.interval}s. Ctrl+C to stop.\nWriting {path.relative_to(ROOT)}\n")
    with path.open("w", newline="") as f, httpx.Client(timeout=args.timeout, follow_redirects=False,
                                                        headers=headers) as client:
        w = csv.writer(f)
        w.writerow(["time_iso", "epoch", "status", "ms", "colo", "result"])
        while not stopping["now"]:
            t0 = time.time()
            status, ms, colo = 0, None, ""
            try:
                r = client.get(args.url, headers={"Cache-Control": "no-store"})
                ms = round((time.time() - t0) * 1000, 1)
                status = r.status_code
                ray = r.headers.get("cf-ray", "")
                colo = ray.rsplit("-", 1)[-1] if "-" in ray else ""
                result = MEANING.get(status, f"HTTP {status}")
            except httpx.TimeoutException:
                result = "timeout (no answer)"
            except httpx.HTTPError as e:
                result = f"network error: {type(e).__name__}"
            ok = status == 200
            total += 1
            if ok:
                latencies.append(ms)
            else:
                fails += 1
            w.writerow([datetime.fromtimestamp(t0).isoformat(timespec="milliseconds"), round(t0, 3),
                        status, ms, colo, result])
            f.flush()

            stamp = datetime.fromtimestamp(t0).strftime("%H:%M:%S.%f")[:-3]
            if state_up is None:
                print(f"{stamp}  START  {'UP' if ok else 'DOWN'}  ({result})")
            elif ok and not state_up:
                dur = t0 - down_since
                outages.append((down_since, dur, last_error))
                print(f"{stamp}  UP     after {dur:.1f}s down")
            elif not ok and state_up:
                down_since, last_error = t0, result
                print(f"{stamp}  DOWN   {result}")
            if not ok and state_up is None:
                down_since, last_error = t0, result
            state_up = ok
            time.sleep(max(0.0, args.interval - (time.time() - t0)))

    if state_up is False and down_since is not None:
        outages.append((down_since, time.time() - down_since, last_error + " (still down at stop)"))
    latencies.sort()
    q = lambda x: latencies[min(len(latencies) - 1, int(x * len(latencies)))] if latencies else None
    print(f"\nRequests: {total} · failed: {fails} ({fails / max(1, total) * 100:.1f}%)"
          f" · latency p50 {q(0.5)} ms, p95 {q(0.95)} ms")
    for start, dur, err in outages:
        print(f"  outage at {datetime.fromtimestamp(start):%H:%M:%S}  {dur:.1f}s  {err}")
    print(f"Saved {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()

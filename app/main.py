"""Site Network Operations Console: the app protected by the zero-trust lab.

Runs on the Mac (the on-site sensor), bound to 127.0.0.1, and is reached only
through the Cloudflare Tunnel at app.jeevs.click.

URL layout (matches the Access applications):
  /             staff page: "Check my connection" troubleshooter   -> Owner + Friend
  /api/...      staff API (ping, speed test, whoami)                -> Owner + Friend
  /admin        admin console: diagnostics, Wi-Fi, survey           -> Owner only
  /admin/api/.. admin API                                           -> Owner only
  /hello, /status, /headers   lab endpoints for tunnel experiments

Environment:
  SCAN_INTERVAL  seconds between background Wi-Fi scans (default 60; 0 = off,
                 use 0 during latency measurements)
"""

import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from . import diagnostics, wifi
from .store import SurveyStore

STATIC = Path(__file__).resolve().parent / "static"
SCAN_INTERVAL = int(os.environ.get("SCAN_INTERVAL", "60"))
scanner = wifi.Scanner(interval_s=SCAN_INTERVAL)
store = SurveyStore()

# 1 MiB of random bytes, reused for speed tests. Random data can't be
# compressed in transit, which would inflate the measured speed.
_CHUNK = os.urandom(1024 * 1024)
MAX_TRANSFER = 25 * 1024 * 1024
NO_STORE = {"Cache-Control": "no-store"}


@asynccontextmanager
async def lifespan(_: FastAPI):
    scanner.start()
    yield
    scanner.stop()


app = FastAPI(title="Site Network Operations Console", lifespan=lifespan)


# --- Pages -------------------------------------------------------------------

@app.get("/", include_in_schema=False)
def staff_page():
    return FileResponse(STATIC / "index.html", headers=NO_STORE)


@app.get("/admin", include_in_schema=False)
def admin_page():
    return FileResponse(STATIC / "admin.html", headers=NO_STORE)


# --- Staff API: connection check ---------------------------------------------

@app.get("/api/ping")
def api_ping():
    """Tiny response used to time the round trip phone -> Cloudflare -> tunnel -> Mac."""
    return Response(b"pong", media_type="text/plain", headers=NO_STORE)


@app.get("/api/download")
def api_download(bytes: int = Query(5_000_000, ge=1, le=MAX_TRANSFER)):
    full, rest = divmod(bytes, len(_CHUNK))
    body = _CHUNK * full + _CHUNK[:rest]
    return Response(body, media_type="application/octet-stream", headers=NO_STORE)


@app.post("/api/upload")
async def api_upload(request: Request):
    received = 0
    async for chunk in request.stream():
        received += len(chunk)
        if received > MAX_TRANSFER:
            raise HTTPException(413, "Upload too large")
    return Response(f'{{"received": {received}}}', media_type="application/json", headers=NO_STORE)


@app.get("/api/whoami")
def api_whoami(request: Request):
    """What Cloudflare tells the app about this visitor."""
    h = request.headers
    ray = h.get("cf-ray", "")
    return {
        "email": h.get("cf-access-authenticated-user-email"),   # set only when Access protects the app
        "ip": h.get("cf-connecting-ip"),
        "country": h.get("cf-ipcountry"),
        "city": h.get("cf-ipcity"),          # only if "Add visitor location headers" is enabled
        "region": h.get("cf-region"),
        "colo": ray.rsplit("-", 1)[-1] if "-" in ray else None,
        "ray": ray or None,
        "via_cloudflare": bool(ray),
    }


# --- Admin API -----------------------------------------------------------------
# Plain `def` (not async): CoreWLAN, ping and dig block, so FastAPI runs them in
# a worker thread instead of stalling the event loop.

@app.get("/admin/api/diagnostics")
def admin_diagnostics():
    """Run the office-side checks (takes ~3-5 s)."""
    latest = scanner.latest()["scan"]
    return diagnostics.run_all(latest, SCAN_INTERVAL)


@app.get("/admin/api/current")
def admin_current():
    try:
        return wifi.current_connection()
    except RuntimeError as e:
        raise HTTPException(503, str(e))


@app.get("/admin/api/networks")
def admin_networks():
    return scanner.latest()


@app.post("/admin/api/scan")
def admin_scan():
    return scanner.scan_now()


class SurveyPoint(BaseModel):
    location: str = Field(min_length=1, max_length=40)


@app.post("/admin/api/survey")
def admin_survey_add(point: SurveyPoint):
    location = point.location.strip()
    if not location:
        raise HTTPException(422, "Location name is empty")
    try:
        m = wifi.sample_current()
    except RuntimeError as e:
        raise HTTPException(503, str(e))
    store.add(location, m)
    return {"location": location, **m}


@app.get("/admin/api/survey")
def admin_survey():
    return store.summary()


@app.delete("/admin/api/survey")
def admin_survey_clear(location: str | None = None):
    return {"deleted": store.delete(location)}


# --- Lab endpoints (tunnel tests and failure experiments) --------------------

@app.get("/hello")
def hello():
    return {"message": "hello from the Mac"}


@app.get("/status")
def status():
    return {"ok": True, "time": datetime.now(timezone.utc).isoformat()}


@app.get("/headers")
def headers(request: Request):
    # Shows every header that reached the app, including the ones Cloudflare adds.
    return {"client": request.client.host, "headers": dict(request.headers)}

"""Wi-Fi scanning and classification for macOS (CoreWLAN via PyObjC).

macOS hides network names (SSID) and hardware addresses (BSSID) unless the
process has Location Services permission. Everything else (signal, noise,
channel, band, security) is available without it, so the code treats SSID and
BSSID as optional.
"""

from __future__ import annotations

import threading
import time
from collections import Counter
from dataclasses import asdict, dataclass, field

try:
    import CoreWLAN as W
except ImportError:  # not macOS, or pyobjc-framework-CoreWLAN missing
    W = None

BANDS = {1: "2.4 GHz", 2: "5 GHz", 3: "6 GHz"}
WIDTHS = {1: 20, 2: 40, 3: 80, 4: 160}

# Signal strength bands (dBm). Higher (closer to 0) is stronger.
SIGNAL_BANDS = [
    (-50, "excellent"),
    (-60, "good"),
    (-70, "fair"),
    (-80, "weak"),      # the "grey area": connects, but slow and unreliable
]
# Signal-to-noise ratio bands (dB). SNR matters more than raw signal.
SNR_BANDS = [(40, "excellent"), (25, "good"), (15, "poor")]


def signal_quality(rssi: int | None) -> str:
    if rssi is None:
        return "unknown"
    for floor, label in SIGNAL_BANDS:
        if rssi >= floor:
            return label
    return "unusable"


def snr_quality(snr: int | None) -> str:
    if snr is None:
        return "unknown"
    for floor, label in SNR_BANDS:
        if snr >= floor:
            return label
    return "bad"


def coverage_zone(rssi: float | None, snr: float | None) -> str:
    """Classify a spot for the coverage survey."""
    if rssi is None:
        return "unknown"
    if rssi < -80 or (snr is not None and snr < 10):
        return "dead zone"
    if rssi < -70 or (snr is not None and snr < 20):
        return "grey area"
    return "covered"


def _security_names() -> dict[int, str]:
    if W is None:
        return {}
    return {
        getattr(W, k): k.removeprefix("kCWSecurity")
        for k in dir(W)
        if k.startswith("kCWSecurity") and isinstance(getattr(W, k), int)
    }


SECURITY_NAMES = _security_names()


def classify_security(supported: set[str]) -> tuple[str, str, str]:
    """Return (label, risk, reason) from the security types a network accepts.

    CoreWLAN answers "could I join using method X?", which is looser than the
    exact mode a network advertises, so this is a best-effort reading. It errs
    toward flagging the weakest method a network accepts.
    """
    s = supported
    if "None" in s and "OWETransition" in s:
        return ("Open (OWE transition)", "medium", "Unencrypted for older devices; devices that "
                "support Enhanced Open get encryption. Usually paired with an OWE network "
                "on the same channel from the same router.")
    if "None" in s:
        return ("Open", "high", "No encryption: anyone nearby can read the traffic, "
                "and anyone can set up a network with this name.")
    if "WEP" in s or "DynamicWEP" in s:
        return ("WEP", "high", "WEP encryption is broken and can be cracked in minutes.")
    if "OWE" in s:
        return ("Enhanced Open (OWE)", "medium", "Encrypted, but anyone can join and "
                "there is no way to verify who runs the network.")
    if s & {"WPA3Enterprise", "WPA2Enterprise", "Enterprise", "WPAEnterprise"}:
        if "WPA3Enterprise" in s:
            return ("WPA3-Enterprise", "low", "Per-user login with modern encryption.")
        if "WPA2Enterprise" in s:
            return ("WPA2-Enterprise", "low", "Per-user login.")
        return ("WPA-Enterprise (legacy)", "medium", "Uses legacy WPA (TKIP).")
    if "WPAPersonal" in s:
        return ("WPA/WPA2", "medium", "Still accepts legacy WPA (TKIP), which is weak.")
    if "WPA3Personal" in s and "WPA2Personal" not in s:
        return ("WPA3", "low", "Modern password-based encryption.")
    if "WPA3Personal" in s:
        return ("WPA2/WPA3", "low", "Password-based encryption; WPA3 available.")
    if "WPA2Personal" in s:
        return ("WPA2", "low", "Password-based encryption. Safe only if you trust "
                "the network owner and the password is strong.")
    return ("Unknown", "medium", "Security type could not be determined.")


@dataclass
class Network:
    ssid: str | None
    bssid: str | None
    rssi: int
    noise: int | None
    snr: int | None
    channel: int
    band: str
    width_mhz: int | None
    security: str
    risk: str
    risk_reasons: list[str] = field(default_factory=list)
    signal: str = ""


@dataclass
class Scan:
    time: float
    duration_s: float
    names_visible: bool
    networks: list[Network]
    channels: list[dict]
    summary: dict


def _require_corewlan():
    if W is None:
        raise RuntimeError("CoreWLAN is unavailable: run on macOS with "
                           "pyobjc-framework-CoreWLAN installed.")
    iface = W.CWWiFiClient.sharedWiFiClient().interface()
    if iface is None:
        raise RuntimeError("No Wi-Fi interface found.")
    return iface


def current_connection() -> dict:
    """Metrics for the network the Mac is joined to. Fast: no scan needed."""
    iface = _require_corewlan()
    if not iface.powerOn():
        return {"connected": False, "reason": "Wi-Fi is off"}
    rssi = iface.rssiValue()
    if rssi == 0:
        return {"connected": False, "reason": "Not connected to a network"}
    noise = iface.noiseMeasurement() or None
    snr = rssi - noise if noise else None
    ch = iface.wlanChannel()
    sec_name = SECURITY_NAMES.get(iface.security(), "Unknown")
    label, risk, reason = classify_security({sec_name})
    return {
        "connected": True,
        "ssid": iface.ssid(),
        "rssi": rssi,
        "noise": noise,
        "snr": snr,
        "signal": signal_quality(rssi),
        "snr_quality": snr_quality(snr),
        "zone": coverage_zone(rssi, snr),
        "tx_rate_mbps": iface.transmitRate(),
        "channel": ch.channelNumber() if ch else None,
        "band": BANDS.get(ch.channelBand()) if ch else None,
        "width_mhz": WIDTHS.get(ch.channelWidth()) if ch else None,
        "security": label,
        "risk": risk,
        "risk_reasons": [reason] if risk != "low" else [],
    }


def scan() -> Scan:
    """Full scan of nearby networks. Takes several seconds, and briefly takes
    the radio off-channel, which adds latency for traffic on this Mac."""
    iface = _require_corewlan()
    start = time.time()
    found, err = iface.scanForNetworksWithName_error_(None, None)
    if err is not None:
        raise RuntimeError(f"Wi-Fi scan failed: {err}")
    duration = time.time() - start

    networks: list[Network] = []
    for n in found or []:
        supported = {name for value, name in SECURITY_NAMES.items()
                     if name != "Unknown" and n.supportsSecurity_(value)}
        label, risk, reason = classify_security(supported)
        noise = n.noiseMeasurement() or None
        ch = n.wlanChannel()
        networks.append(Network(
            ssid=n.ssid(),
            bssid=n.bssid(),
            rssi=n.rssiValue(),
            noise=noise,
            snr=n.rssiValue() - noise if noise else None,
            channel=ch.channelNumber(),
            band=BANDS.get(ch.channelBand(), "?"),
            width_mhz=WIDTHS.get(ch.channelWidth()),
            security=label,
            risk=risk,
            risk_reasons=[reason] if risk != "low" else [],
            signal=signal_quality(n.rssiValue()),
        ))

    _flag_impersonation(networks)
    networks.sort(key=lambda x: x.rssi, reverse=True)
    names_visible = any(n.ssid for n in networks)
    return Scan(
        time=start,
        duration_s=round(duration, 1),
        names_visible=names_visible,
        networks=networks,
        channels=_channel_load(networks),
        summary=_summary(networks),
    )


def _flag_impersonation(networks: list[Network]) -> None:
    """Possible evil twin: the same name advertised with different security.

    Only possible when names are visible. It's a heuristic: a mesh system or a
    guest network can legitimately cause this, so it raises risk to medium.
    """
    by_name: dict[str, set[str]] = {}
    for n in networks:
        if n.ssid:
            by_name.setdefault(n.ssid, set()).add(n.security)
    for n in networks:
        if n.ssid and len(by_name[n.ssid]) > 1:
            n.risk_reasons.append(
                f"Same name seen with different security ({', '.join(sorted(by_name[n.ssid]))}): "
                "possible impersonation (evil twin).")
            if n.risk == "low":
                n.risk = "medium"


def _channel_load(networks: list[Network]) -> list[dict]:
    """Networks per channel that are strong enough to interfere (> -80 dBm)."""
    load = Counter((n.band, n.channel) for n in networks if n.rssi > -80)
    return [{"band": b, "channel": c, "networks": k}
            for (b, c), k in sorted(load.items(), key=lambda x: (-x[1], x[0]))]


def _summary(networks: list[Network]) -> dict:
    return {
        "total": len(networks),
        "by_band": dict(Counter(n.band for n in networks)),
        "by_signal": dict(Counter(n.signal for n in networks)),
        "by_risk": dict(Counter(n.risk for n in networks)),
    }


def sample_current(samples: int = 5, interval_s: float = 0.5) -> dict:
    """Average several readings of the current connection, for a survey point."""
    readings = []
    for i in range(samples):
        c = current_connection()
        if not c.get("connected"):
            raise RuntimeError(c.get("reason", "Not connected"))
        readings.append(c)
        if i < samples - 1:
            time.sleep(interval_s)
    avg = lambda k: round(sum(r[k] for r in readings if r[k] is not None) /
                          max(1, sum(1 for r in readings if r[k] is not None)), 1)
    rssi, snr = avg("rssi"), avg("snr")
    return {
        "rssi": rssi,
        "noise": avg("noise"),
        "snr": snr,
        "tx_rate_mbps": avg("tx_rate_mbps"),
        "band": readings[-1]["band"],
        "channel": readings[-1]["channel"],
        "zone": coverage_zone(rssi, snr),
        "signal": signal_quality(int(rssi)),
    }


class Scanner:
    """Background scanner that keeps the latest scan in memory.

    interval_s = 0 disables background scans (use this during latency tests:
    scans take the radio off-channel and add delay).
    """

    def __init__(self, interval_s: int = 60, min_gap_s: int = 10):
        self.interval_s = interval_s
        self.min_gap_s = min_gap_s
        self._lock = threading.Lock()
        self._latest: Scan | None = None
        self._error: str | None = None
        self._stop = threading.Event()

    def latest(self) -> dict:
        with self._lock:
            return {
                "scan": asdict(self._latest) if self._latest else None,
                "error": self._error,
                "background_interval_s": self.interval_s,
            }

    def scan_now(self) -> dict:
        """Run a scan unless one finished in the last min_gap_s seconds."""
        with self._lock:
            fresh = self._latest and time.time() - self._latest.time < self.min_gap_s
        if not fresh:
            try:
                result = scan()
                with self._lock:
                    self._latest, self._error = result, None
            except Exception as e:  # keep the last good scan, report the error
                with self._lock:
                    self._error = str(e)
        return self.latest()

    def start(self) -> None:
        if self.interval_s <= 0:
            return
        threading.Thread(target=self._loop, daemon=True, name="wifi-scanner").start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            self.scan_now()
            self._stop.wait(self.interval_s)

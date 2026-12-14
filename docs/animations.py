"""Animated SVGs for the README (SMIL animations; GitHub plays them inline).

Regenerate:
    cd docs && python3 animations.py
Writes anim-flow.svg, anim-watchdog.svg, anim-guard.svg. Every number comes from the measured runs
(docs/failure-analysis.md).
"""
import pathlib

HERE = pathlib.Path(__file__).parent
FONT = "Inter, -apple-system, Segoe UI, Helvetica, Arial, sans-serif"
BG, PANEL, LINE, MUTED, TEXT = "#0b1220", "#121c30", "#33415c", "#9fb1cc", "#cdd7e6"
CF, GOOD, BAD, MAC, ACCENT = "#f38020", "#22c55e", "#ef4444", "#2f8cff", "#38bdf8"
EPS = 0.001


def svg(w, h, body, defs=""):
    grid = "".join(f'<line x1="{x}" y1="0" x2="{x}" y2="{h}" stroke="#fff" stroke-opacity="0.025"/>'
                   for x in range(0, w, 48))
    grid += "".join(f'<line x1="0" y1="{y}" x2="{w}" y2="{y}" stroke="#fff" stroke-opacity="0.025"/>'
                    for y in range(0, h, 48))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
            f'font-family="{FONT}"><defs>{defs}</defs><rect width="{w}" height="{h}" rx="18" fill="{BG}"/>'
            f'{grid}{body}</svg>\n')


def t(x, y, s, size, fill=TEXT, weight=400, anchor="start", extra=""):
    return (f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" font-weight="{weight}" '
            f'text-anchor="{anchor}"{extra}>{s}</text>')


def rect(x, y, w, h, stroke, fill, op=0.85, sw=3, rx=18):
    return (f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" fill-opacity="{op}" '
            f'stroke="{stroke}" stroke-width="{sw}"/>')


def show(start, end, dur):
    """Opacity animation: visible from start to end (seconds) in a loop of dur seconds."""
    a, b = start / dur, min(end / dur, 1 - 2 * EPS)
    return (f'<animate attributeName="opacity" values="0;0;1;1;0;0" '
            f'keyTimes="0;{a:.4f};{a + EPS:.4f};{b:.4f};{b + EPS:.4f};1" dur="{dur}s" repeatCount="indefinite"/>')


def move(path, start, end, dur, r, color):
    """A packet travelling along path between start and end seconds, hidden otherwise."""
    a, b = start / dur, end / dur
    return (f'<circle r="{r}" fill="{color}" opacity="0">'
            f'<animateMotion path="{path}" keyPoints="0;0;1;1" keyTimes="0;{a:.4f};{b:.4f};1" '
            f'calcMode="linear" dur="{dur}s" repeatCount="indefinite"/>{show(start, end, dur)}</circle>')


# ------------------------------------------------------------------ 1. request flow
def flow():
    D = 10
    b = []
    b.append(t(40, 52, "How a request reaches the app (and what doesn't)", 26, "#fff", 700))
    b.append(t(40, 84, "No VPN, no open port: the Mac dials out, and Cloudflare checks identity on every request.", 17, MUTED))
    # actors
    b.append(rect(40, 130, 250, 90, GOOD, "#0f2e1d"))
    b.append(t(165, 168, "User", 22, "#fff", 700, "middle") + t(165, 196, "logged in", 15, "#bfe8cf", 400, "middle"))
    b.append(rect(40, 290, 250, 90, BAD, "#3a1214"))
    b.append(t(165, 328, "Attacker", 22, "#fff", 700, "middle") + t(165, 356, "no identity", 15, "#f3c4c4", 400, "middle"))
    b.append(rect(40, 450, 250, 90, BAD, "#3a1214", 0.55, 2))
    b.append(t(165, 488, "Anyone on LAN / IPv6", 19, "#fff", 700, "middle") + t(165, 516, "goes straight at the Mac", 15, "#f3c4c4", 400, "middle"))
    # edge
    b.append(f'<circle cx="680" cy="255" r="190" fill="url(#gCF)"/>')
    b.append(rect(520, 170, 330, 170, CF, "#3a2410"))
    b.append(t(685, 228, "Cloudflare edge", 24, "#fff", 700, "middle"))
    b.append(t(685, 258, "Access: who are you?", 17, "#f1d9bf", 400, "middle"))
    # Mac
    b.append(f'<circle cx="1260" cy="460" r="190" fill="url(#gMac)"/>')
    b.append(rect(1080, 380, 360, 190, MAC, "#0f2a52"))
    b.append(t(1260, 418, "Mac · cloudflared", 22, "#fff", 700, "middle"))
    b.append(rect(1150, 450, 220, 70, ACCENT, "#0b1a33", 0.9, 2, 12))
    b.append(t(1260, 480, "app", 18, "#fff", 700, "middle") + t(1260, 504, "127.0.0.1:8080", 15, "#c9dcf5", 400, "middle"))
    b.append(t(1260, 552, "0 inbound ports", 15, ACCENT, 600, "middle"))
    # tunnel (outbound) with moving dashes
    tun = "M1100,380 C1000,300 930,280 850,270"
    b.append(f'<path d="{tun}" fill="none" stroke="{ACCENT}" stroke-width="5" stroke-dasharray="14 12">'
             f'<animate attributeName="stroke-dashoffset" from="0" to="52" dur="1s" repeatCount="indefinite"/></path>')
    b.append(t(985, 372, "tunnel · Mac dials out", 16, "#fff", 700, "middle"))
    # paths
    b.append(f'<path d="M290,175 L520,235" stroke="{GOOD}" stroke-opacity="0.35" stroke-width="3" fill="none"/>')
    b.append(f'<path d="M290,335 L520,300" stroke="{BAD}" stroke-opacity="0.35" stroke-width="3" fill="none"/>')
    b.append(f'<path d="M290,495 L1080,510" stroke="{BAD}" stroke-opacity="0.25" stroke-width="3" stroke-dasharray="6 8" fill="none"/>')
    # user: request in, response out
    req = "M290,175 L520,235 L685,255 L850,270 C930,280 1000,300 1100,380 L1260,485"
    b.append(move(req, 0.2, 2.6, D, 10, GOOD))
    b.append(f'<g opacity="0">{show(0.9, 2.4, D)}' + rect(560, 282, 250, 40, GOOD, "#0f2e1d", 0.95, 2, 10)
             + t(685, 308, "✓ identity verified", 17, "#fff", 700, "middle") + "</g>")
    resp = "M1260,485 L1100,380 C1000,300 930,280 850,270 L685,255 L520,235 L290,175"
    b.append(move(resp, 2.8, 4.4, D, 8, ACCENT))
    b.append(f'<g opacity="0">{show(4.3, 5.0, D)}' + t(165, 120, "200 OK", 17, GOOD, 700, "middle") + "</g>")
    # attacker: stopped at the edge
    b.append(move("M290,335 L520,300", 4.8, 5.8, D, 10, BAD))
    b.append(f'<g opacity="0">{show(5.8, 7.3, D)}' + rect(540, 282, 290, 40, BAD, "#3a1214", 0.95, 2, 10)
             + t(685, 308, "✗ 302 → login page", 17, "#fff", 700, "middle") + "</g>")
    # direct attempt: refused by the Mac
    b.append(move("M290,495 L1080,510", 7.2, 8.6, D, 10, BAD))
    b.append(f'<g opacity="0">{show(8.6, 9.9, D)}' + rect(880, 520, 190, 40, BAD, "#3a1214", 0.95, 2, 10)
             + t(975, 546, "✗ connection refused", 16, "#fff", 700, "middle") + "</g>")
    defs = (f'<radialGradient id="gCF"><stop offset="0" stop-color="{CF}" stop-opacity="0.22"/>'
            f'<stop offset="1" stop-color="{CF}" stop-opacity="0"/></radialGradient>'
            f'<radialGradient id="gMac"><stop offset="0" stop-color="{MAC}" stop-opacity="0.22"/>'
            f'<stop offset="1" stop-color="{MAC}" stop-opacity="0"/></radialGradient>')
    return svg(1480, 600, "".join(b), defs)


# ------------------------------------------------------------------ 2. watchdog race
def watchdog():
    D = 10.0
    X0, PX = 330, 6.0          # px per simulated second (180 s -> 1080 px)
    rate = 25.0                # simulated seconds per real second
    b = []
    b.append(t(40, 52, "Outbound UDP 7844 blocked (QUIC): how long until users are served again", 26, "#fff", 700))
    b.append(t(40, 84, "Measured with a probe every 0.5 s. Animation runs 25× faster than real time.", 17, MUTED))
    # axis
    for s in range(0, 181, 30):
        x = X0 + s * PX
        b.append(f'<line x1="{x}" y1="120" x2="{x}" y2="400" stroke="#fff" stroke-opacity="0.07"/>')
        b.append(t(x, 425, f"{s} s", 15, MUTED, 400, "middle"))
    rows = [
        (180, "Without watchdog", "cloudflared auto-fallback", 176.4, BAD,
         [(90, "90 s: still no fallback"), (176.4, "176.4 s")]),
        (300, "With watchdog", "diagnose + pin HTTP/2", 25.2, GOOD,
         [(25.2, "25.2 s")]),
    ]
    for y, name, sub, secs, color, marks in rows:
        b.append(t(40, y + 26, name, 21, "#fff", 700) + t(40, y + 52, sub, 15, MUTED))
        b.append(rect(X0, y, 180 * PX, 64, LINE, PANEL, 1, 1, 10))
        w = secs * PX
        end = secs / rate
        b.append(f'<rect x="{X0}" y="{y}" width="0" height="64" rx="10" fill="{color}" fill-opacity="0.85">'
                 f'<animate attributeName="width" values="0;{w:.0f};{w:.0f};0" keyTimes="0;{end / D:.4f};{1 - EPS:.4f};1" '
                 f'dur="{D}s" repeatCount="indefinite"/></rect>')
        for s, label in marks:
            x = X0 + s * PX
            at = s / rate
            anchor = "end" if s > 150 else "start"
            dx = -10 if s > 150 else 10
            b.append(f'<g opacity="0">{show(at, D - 0.05, D)}'
                     + t(x + dx, y + 41, label, 18, "#fff", 700, anchor) + "</g>")
    # watchdog breakdown
    steps = [(9.2, "9.2 s  QUIC connections time out → tunnel degraded"),
             (11.8, "11.8 s  diagnosis: UDP ✗  TCP ✓ → QUIC is blocked"),
             (15.3, "15.3 s  HTTP/2 pinned, connector restarted"),
             (25.2, "25.2 s  users served again")]
    for i, (s, label) in enumerate(steps):
        b.append(f'<g opacity="0">{show(s / rate, D - 0.05, D)}'
                 + t(X0 + 220, 480 + i * 30, label, 17, "#e5f6ec" if i == 3 else TEXT, 700 if i == 3 else 400) + "</g>")
    b.append(f'<g opacity="0">{show(176.4 / rate + 0.1, D - 0.05, D)}'
             + rect(1180, 452, 240, 110, GOOD, "#0f2e1d", 0.95, 3, 16)
             + t(1300, 512, "−86 %", 44, "#fff", 800, "middle") + t(1300, 545, "outage", 16, "#bfe8cf", 400, "middle")
             + "</g>")
    return svg(1480, 600, "".join(b))


# ------------------------------------------------------------------ 3. guard heartbeat
def guard():
    D = 13.0
    N, STEP, X0 = 44, 0.25, 330
    OPEN, CLOSE = 14, 31     # rounds (compressed) where the Bypass policy was attached / blocked
    b = []
    b.append(t(40, 52, "Fail-closed guard: an attacker's view, checked every 2 s", 26, "#fff", 700))
    b.append(t(40, 84, "Test F10: a Bypass policy for everyone attached to the app, then contained. "
                       "Compressed: the real exposure lasted 3 min 52 s (110 rounds).", 17, MUTED))
    rows = [(170, "Main app", "/  /api/*  /headers"), (290, "Admin app", "/admin  /admin/api/*")]
    for y, name, sub in rows:
        b.append(t(40, y + 6, name, 21, "#fff", 700) + t(40, y + 32, sub, 15, MUTED))
    for i in range(N):
        x = X0 + i * 25
        at = 0.3 + i * STEP
        for r, (y, _, _) in enumerate(rows):
            bad = r == 0 and OPEN <= i < CLOSE
            color = BAD if bad else GOOD
            b.append(f'<circle cx="{x}" cy="{y + 12}" r="9" fill="{color}" opacity="0">{show(at, D - 0.05, D)}</circle>')
    xo, xc = X0 + OPEN * 25, X0 + CLOSE * 25
    ao, ac = 0.3 + OPEN * STEP, 0.3 + CLOSE * STEP
    b.append(f'<g opacity="0">{show(ao, D - 0.05, D)}'
             f'<line x1="{xo - 12}" y1="130" x2="{xo - 12}" y2="350" stroke="{BAD}" stroke-width="2" stroke-dasharray="5 5"/>'
             + t(xo - 4, 140, "Bypass attached → flagged in the first round", 16, "#fca5a5", 700) + "</g>")
    b.append(f'<g opacity="0">{show(ac, D - 0.05, D)}'
             f'<line x1="{xc - 12}" y1="200" x2="{xc - 12}" y2="350" stroke="{GOOD}" stroke-width="2" stroke-dasharray="5 5"/>'
             + t(xc - 4, 378, "action → Block → closed", 16, "#86efac", 700) + "</g>")
    b.append(f'<g opacity="0">{show(ao + 0.5, D - 0.05, D)}'
             + t(X0, 420, "/admin stayed protected: it has its own, stricter Access application (defense in depth).",
                 16, TEXT) + "</g>")
    # notifications
    for start, end, title, color, fill in ((ao, ac, "Fail-closed guard: EXPOSED", BAD, "#3a1214"),
                                           (ac, D - 0.05, "Fail-closed guard: closed", GOOD, "#0f2e1d")):
        b.append(f'<g opacity="0">{show(start, end, D)}' + rect(1040, 456, 400, 86, color, fill, 0.95, 2, 14)
                 + t(1066, 492, title, 19, "#fff", 700) + t(1066, 522, "macOS notification", 15, MUTED) + "</g>")
    b.append(t(40, 520, "Detection: seconds.", 22, "#fff", 700))
    b.append(t(40, 552, "Fix: minutes (the policy couldn't be deleted while attached: Block first).", 17, MUTED))
    return svg(1480, 600, "".join(b))


for name, fn in (("anim-flow.svg", flow), ("anim-watchdog.svg", watchdog), ("anim-guard.svg", guard)):
    (HERE / name).write_text(fn())
    print("wrote", HERE / name)

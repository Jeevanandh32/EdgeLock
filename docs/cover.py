"""EdgeLock README cover, 2560 x 1280 (same style as CloudBridge / TradeHunt).

Regenerate:
    cd docs && python3 cover.py && rsvg-convert cover.svg -o cover.png
"""
import pathlib

NAME_A, NAME_B = "Edge", "Lock"
OUT = pathlib.Path(__file__).with_name("cover.svg")
W, H = 2560, 1280
FONT = "Inter, Helvetica Neue, Helvetica, Arial, sans-serif"
CF, USER, BAD, MAC, ACCENT, GOLD = "#f38020", "#22c55e", "#ef4444", "#2f8cff", "#38bdf8", "#facc15"
MUTED, SOFT = "#8ea3c4", "#cdd7e6"
parts = []


def text(x, y, s, size, fill, weight=400, anchor="start", spacing=0, extra=""):
    ls = f' letter-spacing="{spacing}"' if spacing else ""
    parts.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" font-weight="{weight}" '
                 f'text-anchor="{anchor}"{ls}{extra}>{s}</text>')


def box(x, y, w, h, stroke, fill, op=0.8, sw=4, rx=26, extra=""):
    parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" '
                 f'fill-opacity="{op}" stroke="{stroke}" stroke-width="{sw}"{extra}/>')


def chip(cx, y, label, color, size=26, h=58):
    w = size * len(label) * 0.56 + 64
    box(cx - w / 2, y, w, h, color, "#0b1220", 0.9, 2.5, h / 2)
    parts.append(f'<circle cx="{cx - w / 2 + 28}" cy="{y + h / 2}" r="7" fill="{color}"/>')
    text(cx + 12, y + h / 2 + size * 0.36, label, size, "#ffffff", 600, "middle")


def lock(x, y, s, color_body, color_shackle):
    """Padlock icon, top-left at (x, y), size s."""
    sw = s * 0.11
    parts.append(f'<path d="M{x + s * 0.27},{y + s * 0.48} V{y + s * 0.3} a{s * 0.23},{s * 0.23} 0 0 1 '
                 f'{s * 0.46},0 V{y + s * 0.48}" fill="none" stroke="{color_shackle}" stroke-width="{sw}" '
                 f'stroke-linecap="round"/>')
    parts.append(f'<rect x="{x + s * 0.1}" y="{y + s * 0.45}" width="{s * 0.8}" height="{s * 0.55}" '
                 f'rx="{s * 0.1}" fill="{color_body}"/>')
    parts.append(f'<circle cx="{x + s * 0.5}" cy="{y + s * 0.68}" r="{s * 0.07}" fill="#0b1220"/>')
    parts.append(f'<rect x="{x + s * 0.47}" y="{y + s * 0.7}" width="{s * 0.06}" height="{s * 0.15}" '
                 f'rx="{s * 0.03}" fill="#0b1220"/>')


# ---------- background ----------
parts.append(f'<rect width="{W}" height="{H}" fill="#0b1220"/>')
parts.append(f'<rect width="{W}" height="{H}" fill="url(#gBg)"/>')
for x in range(0, W, 64):
    parts.append(f'<line x1="{x}" y1="0" x2="{x}" y2="{H}" stroke="#ffffff" stroke-opacity="0.025"/>')
for y in range(0, H, 64):
    parts.append(f'<line x1="0" y1="{y}" x2="{W}" y2="{y}" stroke="#ffffff" stroke-opacity="0.025"/>')

# ---------- left: title block ----------
text(128, 160, "ZERO TRUST · NO VPN · FAILURE ENGINEERING", 34, MUTED, 700, spacing=5)
lock(122, 218, 150, "url(#gTitle)", "#e2e8f0")
parts.append(f'<text x="300" y="350" font-size="164" font-weight="800" letter-spacing="-3">'
             f'<tspan fill="#ffffff">{NAME_A}</tspan><tspan fill="url(#gTitle)">{NAME_B}</tspan></text>')
text(128, 452, "Zero-trust access to an internal app with", 48, SOFT)
text(128, 516, "<tspan font-weight='700' fill='#ffffff'>no VPN and no open ports.</tspan>", 48, SOFT)
text(128, 590, "Broken 14 times on purpose, measured, and fixed", 38, MUTED)
text(128, 638, "with a watchdog and a guard I built.", 38, MUTED)
# tech pills
px = 128
for label, dot in (("Cloudflare Tunnel + Access", CF), ("QUIC / HTTP/2", ACCENT), ("macOS pf", BAD),
                   ("Python", GOLD)):
    w = 24 * len(label) * 0.56 + 76
    box(px, 690, w, 64, "#33415c", "#121c30", 1, 2, 32)
    parts.append(f'<circle cx="{px + 32}" cy="722" r="8" fill="{dot}"/>')
    text(px + 50, 731, label, 25, SOFT, 500)
    px += w + 16
text(128, 830, "Jeevanandh Ravi · Network Security Engineer", 30, MUTED)

# ---------- right: diagram ----------
parts.append(f'<circle cx="1960" cy="430" r="360" fill="url(#gCF)"/>')
parts.append(f'<circle cx="1960" cy="840" r="320" fill="url(#gMac)"/>')

# clients
box(1500, 60, 340, 140, USER, "#0f2e1d", 0.9)
text(1670, 122, "User", 36, "#ffffff", 700, "middle")
text(1670, 166, "identity verified", 25, "#bfe8cf", 400, "middle")
box(2080, 60, 340, 140, BAD, "#3a1214", 0.9)
text(2250, 122, "Attacker", 36, "#ffffff", 700, "middle")
text(2250, 166, "no identity", 25, "#f3c4c4", 400, "middle")
parts.append(f'<path d="M1670,204 L1760,292" stroke="{USER}" stroke-width="7" stroke-linecap="round" '
             f'marker-end="url(#aU)"/>')
parts.append(f'<path d="M2250,204 L2170,280" stroke="{BAD}" stroke-width="7" stroke-linecap="round"/>')
parts.append(f'<g stroke="{BAD}" stroke-width="11" stroke-linecap="round">'
             f'<line x1="2142" y1="252" x2="2196" y2="306"/><line x1="2196" y1="252" x2="2142" y2="306"/></g>')

# Cloudflare edge + Access
box(1500, 310, 920, 230, CF, "#3a2410", 0.85, 4, 28, ' filter="url(#glow)"')
lock(1540, 338, 64, CF, "#f6c08a")
text(1622, 390, "Cloudflare edge · Access", 40, "#ffffff", 700)
text(1622, 432, "identity checked on every request", 27, "#f1d9bf")
chip(1735, 460, "user → forwarded", USER, 25, 54)
chip(2150, 460, "attacker → login page", BAD, 25, 54)

# tunnel: outbound from the Mac (a glowing pipe with flowing dashes)
parts.append(f'<rect x="1932" y="548" width="56" height="160" rx="28" fill="{ACCENT}" fill-opacity="0.12" '
             f'stroke="{ACCENT}" stroke-opacity="0.5" stroke-width="2"/>')
parts.append(f'<line x1="1960" y1="700" x2="1960" y2="566" stroke="{ACCENT}" stroke-width="8" '
             f'stroke-dasharray="20 14" stroke-linecap="round" marker-end="url(#aT)"/>')
text(1910, 616, "outbound only", 28, "#ffffff", 700, "end")
text(1910, 654, "the Mac dials out", 24, "#b9cbe3", 400, "end")
text(2012, 616, "QUIC ⇄ HTTP/2", 28, "#ffffff", 700)
text(2012, 654, "watchdog-managed failover", 24, "#b9cbe3")

# the Mac
box(1500, 716, 920, 250, MAC, "#0f2a52", 0.9, 4, 28)
text(1540, 782, "Mac · cloudflared", 40, "#ffffff", 700)
# "0 inbound ports" badge on the box's top-right corner
box(2150, 744, 236, 56, ACCENT, "#0b1a33", 1, 2.5, 28)
text(2268, 782, "0 inbound ports", 25, ACCENT, 700, "middle")
for i, (label, sub, color) in enumerate((("app", "127.0.0.1 only", "#c9dcf5"),
                                         ("QUIC watchdog", "pins HTTP/2", ACCENT),
                                         ("fail-closed guard", "attacker view · 2 s", USER))):
    x = 1540 + i * 288
    box(x, 826, 268, 110, color, "#0b1a33", 0.9, 2.5, 18)
    text(x + 134, 872, label, 28, "#ffffff", 700, "middle")
    text(x + 134, 910, sub, 22, "#b9cbe3", 400, "middle")

# the direct attempt: around the edge, straight at the Mac, refused
parts.append(f'<path d="M2420,150 C2500,150 2505,260 2505,420 L2505,700 C2505,760 2480,790 2424,790" '
             f'fill="none" stroke="{BAD}" stroke-width="5" stroke-dasharray="12 12" stroke-opacity="0.8"/>')
parts.append(f'<g stroke="{BAD}" stroke-width="11" stroke-linecap="round">'
             f'<line x1="2478" y1="600" x2="2532" y2="654"/><line x1="2532" y1="600" x2="2478" y2="654"/></g>')
text(2540, 480, "direct: refused", 24, "#fca5a5", 700, "middle", extra=' transform="rotate(90 2540 480)"')

# ---------- bottom: measured results ----------
cards = [
    (f'<tspan fill="#64748b">176</tspan><tspan fill="{MUTED}" dx="22">→</tspan><tspan fill="{USER}" dx="22">25 s</tspan>',
     "QUIC-block outage", "watchdog fails over to HTTP/2, −86 %", USER),
    (f'<tspan fill="{ACCENT}">1st</tspan><tspan fill="{MUTED}" dx="18">round</tspan>', "Bad policy flagged",
     "guard checks as an attacker every 2 s", ACCENT),
    (f'<tspan fill="{CF}">0</tspan><tspan fill="{MUTED}" dx="18">/</tspan><tspan fill="{MUTED}" dx="18">14</tspan>', "Fail-open in fault injections",
     "every failure failed closed", CF),
    (f'<tspan fill="{GOLD}">0</tspan>', "Watchdog false alarms", "in a network-down test", GOLD),
]
for i, (big, title, sub, color) in enumerate(cards):
    x = 128 + i * 584
    box(x, 1000, 556, 216, "#33415c", "#121c30", 1, 2, 24)
    parts.append(f'<rect x="{x + 24}" y="1000" width="120" height="6" rx="3" fill="{color}"/>')
    text(x + 36, 1094, big, 78, "#ffffff", 800)
    text(x + 36, 1152, title, 32, "#ffffff", 700)
    text(x + 36, 1192, sub, 25, "#9fb1cc", 400)

defs = f"""<defs>
<radialGradient id="gBg" cx="0.15" cy="0.1" r="0.9"><stop offset="0" stop-color="#16233d"/><stop offset="1" stop-color="#0b1220" stop-opacity="0"/></radialGradient>
<linearGradient id="gTitle" gradientUnits="userSpaceOnUse" x1="120" y1="0" x2="1060" y2="0"><stop offset="0" stop-color="{CF}"/><stop offset="1" stop-color="{ACCENT}"/></linearGradient>
<radialGradient id="gCF"><stop offset="0" stop-color="{CF}" stop-opacity="0.24"/><stop offset="1" stop-color="{CF}" stop-opacity="0"/></radialGradient>
<radialGradient id="gMac"><stop offset="0" stop-color="{MAC}" stop-opacity="0.24"/><stop offset="1" stop-color="{MAC}" stop-opacity="0"/></radialGradient>
<filter id="glow" x="-10%" y="-20%" width="120%" height="140%"><feDropShadow dx="0" dy="0" stdDeviation="14" flood-color="{CF}" flood-opacity="0.35"/></filter>
<marker id="aU" markerWidth="8" markerHeight="8" refX="5" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8 z" fill="{USER}"/></marker>
<marker id="aT" markerWidth="8" markerHeight="8" refX="5" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8 z" fill="{ACCENT}"/></marker>
</defs>"""
OUT.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
               f'font-family="{FONT}">{defs}{"".join(parts)}</svg>\n')
print("wrote", OUT)

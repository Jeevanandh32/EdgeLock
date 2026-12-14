#!/bin/bash
# F5 with the watchdog: block outbound UDP 7844 (QUIC) and measure how fast the watchdog restores
# service by pinning HTTP/2, then unblock and measure its return to QUIC. Must run with sudo:
#   sudo scripts/f5_watchdog_test.sh
# Baseline without the watchdog (F5, 2026-12-13): 176.4 s outage.
# Safety: on exit or Ctrl+C the pf block is removed, the watchdog stopped, and any HTTP/2 pin
# it left behind removed (service restarted on QUIC).
# Evidence: evidence/logs/F5W-<time>.txt, watchdog-<time>.jsonl, probe-F5W-<time>.csv
set -u
[ "$(id -u)" = 0 ] || { echo "Run with sudo: sudo $0"; exit 1; }
USER_NAME=${SUDO_USER:-$(stat -f %Su "$0")}
ROOT=$(cd "$(dirname "$0")/.." && pwd)
TS=$(date +%Y%m%d-%H%M%S)
OUT="$ROOT/evidence/logs/F5W-$TS.txt"
WLOG="$ROOT/evidence/logs/watchdog-$TS.jsonl"
ANCHOR=com.apple/zt-f5
PF_TOKEN=""; WD=""; PROBE=""; GUARD=""

now()  { perl -MTime::HiRes=time -MPOSIX=strftime -e '$t=time; printf "%s.%03d", strftime("%H:%M:%S",localtime $t), ($t-int $t)*1000'; }
mark() { echo "$(now) $*" | tee -a "$OUT"; }
ready() { curl -s -m 1 http://127.0.0.1:20241/ready | sed -n 's/.*"readyConnections":\([0-9]*\).*/\1/p'; }
wait_event() {  # wait_event <json event text> <max seconds>
  for _ in $(seq 1 $(($2 * 2))); do grep -q "$1" "$WLOG" 2>/dev/null && return 0; sleep 0.5; done; return 1
}
wait_ready4() { for _ in $(seq 1 $(($1 * 2))); do [ "$(ready)" = 4 ] && return 0; sleep 0.5; done; return 1; }
unblock() {
  if [ -n "$(pfctl -a "$ANCHOR" -sr 2>/dev/null)" ]; then pfctl -a "$ANCHOR" -F rules 2>/dev/null; mark "pf block removed"; fi
  if [ -n "$PF_TOKEN" ]; then pfctl -X "$PF_TOKEN" >/dev/null 2>&1; PF_TOKEN=""; fi
}
cleanup() {
  trap - EXIT INT TERM
  unblock
  if [ -n "$WD" ] && kill -0 "$WD" 2>/dev/null; then kill -TERM "$WD"; wait "$WD" 2>/dev/null; fi
  if head -1 /etc/cloudflared/config.yml 2>/dev/null | grep -q "managed by zt-watchdog"; then
    rm -f /etc/cloudflared/config.yml; launchctl kickstart -k system/com.cloudflare.cloudflared; mark "cleanup: removed leftover http2 pin"
  fi
  pkill -INT -f "scripts/probe.py --label F5W" 2>/dev/null
  pkill -TERM -f "failclosed_guard.py --watch --label F5W" 2>/dev/null
  chown "$USER_NAME" "$ROOT"/evidence/logs/*"$TS"* 2>/dev/null
}
trap cleanup EXIT
trap 'echo; echo "interrupted: cleaning up"; exit 130' INT TERM

cd "$ROOT" || exit 1
sudo -u "$USER_NAME" mkdir -p "$ROOT/evidence/logs"
[ "$(ready)" = 4 ] || { echo "Tunnel not healthy (ready=$(ready)); fix that first."; exit 1; }

sudo -u "$USER_NAME" .venv/bin/python scripts/probe.py --label F5W --interval 0.5 \
  > "$ROOT/evidence/logs/F5W-$TS-probe.out" 2>&1 &
PROBE=$!
/usr/bin/python3 -I scripts/watchdog.py --log "$WLOG" > "$ROOT/evidence/logs/F5W-$TS-watchdog.out" 2>&1 &
WD=$!
sudo -u "$USER_NAME" /usr/bin/python3 -I scripts/failclosed_guard.py --watch --label F5W --interval 2 \
  > "$ROOT/evidence/logs/F5W-$TS-guard.out" 2>&1 &
GUARD=$!
mark "probe, fail-closed guard and watchdog (pid $WD) started; baseline over QUIC 30 s"
sleep 30

pfctl -sr 2>/dev/null | grep -q 'anchor "com.apple/\*"' || { pfctl -f /etc/pf.conf 2>/dev/null; mark "loaded /etc/pf.conf"; }
echo "block drop out quick proto udp from any to any port 7844" | pfctl -a "$ANCHOR" -f - 2>/dev/null
PF_TOKEN=$(pfctl -E 2>&1 | awk '/Token/{print $3}')
mark "BLOCK outbound UDP 7844 ($(pfctl -a "$ANCHOR" -sr 2>/dev/null))"

if wait_event '"what": "pinned protocol http2' 150; then
  mark "watchdog pinned HTTP/2"
  wait_ready4 60 && mark "tunnel back: 4 connections (http2)" || mark "tunnel NOT back to 4 connections within 60 s"
else
  mark "watchdog did NOT pin HTTP/2 within 150 s"
fi
mark "holding 60 s on HTTP/2 with the block in place"
sleep 60

unblock
mark "UNBLOCKED; waiting for the watchdog to return to QUIC (3 UDP checks, 30 s apart)"
if wait_event 'back to QUIC' 180; then
  mark "watchdog removed the pin"
  wait_ready4 60 && mark "tunnel back: 4 connections (quic)" || mark "tunnel NOT back to 4 connections within 60 s"
else
  mark "watchdog did NOT return to QUIC within 180 s"
fi
sleep 20

kill -TERM "$WD"; wait "$WD" 2>/dev/null; WD=""
pkill -INT -f "scripts/probe.py --label F5W"; wait "$PROBE" 2>/dev/null
pkill -TERM -f "failclosed_guard.py --watch --label F5W"; wait "$GUARD" 2>/dev/null
mark "probe, guard and watchdog stopped"
{ echo; echo "--- watchdog output ---"; cat "$ROOT/evidence/logs/F5W-$TS-watchdog.out"
  echo; echo "--- probe summary ---"; cat "$ROOT/evidence/logs/F5W-$TS-probe.out"
  echo; echo "--- fail-closed guard ---"; cat "$ROOT/evidence/logs/F5W-$TS-guard.out"; } >> "$OUT"
mark "done: $OUT"

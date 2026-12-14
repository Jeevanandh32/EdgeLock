#!/bin/bash
# F3: the Mac loses its network for OFF seconds; measure how the tunnel recovers.
#
# Runs unattended, because turning Wi-Fi off also cuts any remote session driving it.
#   scripts/f3_network_drop.sh [LEAD_SECONDS] [OFF_SECONDS] [WIFI_DEVICE]
# Defaults: 120 s lead-in (time to get the phone ready), 60 s off, en0.
#
# Evidence written to evidence/logs/:
#   F3-<time>.txt        timeline + connector log lines from the run
#   probe-F3-<time>.csv  probe from the Mac (end-to-end recovery after Wi-Fi returns)
set -u
LEAD=${1:-120}
OFF=${2:-60}
DEV=${3:-en0}
ROOT=$(cd "$(dirname "$0")/.." && pwd)
TS=$(date +%Y%m%d-%H%M%S)
OUT="$ROOT/evidence/logs/F3-$TS.txt"
LOG=/Library/Logs/com.cloudflare.cloudflared.err.log
mkdir -p "$ROOT/evidence/logs"

mark() { echo "$(date +%H:%M:%S) $*" | tee -a "$OUT"; }

START_LINE=$(wc -l < "$LOG")
"$ROOT/.venv/bin/python" "$ROOT/scripts/probe.py" --label F3 --interval 0.5 \
  > "$ROOT/evidence/logs/F3-$TS-probe.out" 2>&1 &
PROBE=$!

mark "probe started (pid $PROBE); Wi-Fi goes off in ${LEAD}s"
sleep "$LEAD"

OFF_LINE=$(wc -l < "$LOG")
mark "WIFI OFF ($DEV)"
networksetup -setairportpower "$DEV" off; mark "  networksetup exit $?"
sleep "$OFF"
networksetup -setairportpower "$DEV" on; mark "WIFI ON  (exit $?)"

for _ in $(seq 1 180); do
  curl -s -m 2 -o /dev/null https://1.1.1.1 && break
  sleep 1
done
mark "internet reachable again"

# Keep probing until all 4 tunnel connections have re-registered (max 10 min), so the probe
# records the end of the outage too.
seen=0
for _ in $(seq 1 120); do
  n=$(tail -n +"$((OFF_LINE + 1))" "$LOG" | grep -c "Registered tunnel connection")
  if [ "$n" -gt "$seen" ]; then seen=$n; mark "$n/4 tunnel connections registered"; fi
  [ "$n" -ge 4 ] && break
  sleep 5
done
[ "$seen" -ge 4 ] || mark "only $seen/4 connections after 10 min"
sleep 15
kill -INT "$PROBE" 2>/dev/null
for _ in $(seq 1 10); do kill -0 "$PROBE" 2>/dev/null || break; sleep 1; done
kill "$PROBE" 2>/dev/null
mark "probe stopped"

{
  echo
  echo "--- connector log during the run (UTC), origin request noise removed ---"
  tail -n +"$((START_LINE + 1))" "$LOG" | grep -v -e "Request failed" -e "originService="
  echo
  echo "--- probe summary ---"
  cat "$ROOT/evidence/logs/F3-$TS-probe.out"
} >> "$OUT"
mark "done: $OUT"

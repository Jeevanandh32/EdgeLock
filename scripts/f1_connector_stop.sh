#!/bin/bash
# F1: the connector (cloudflared service) dies. Must run with sudo:
#   sudo scripts/f1_connector_stop.sh [DOWN_SECONDS]      default 60
#
# Part A, clean stop: launchctl bootout, wait DOWN seconds (does anything restart it?), bootstrap.
# Part B, crash: kill -9 the connector and time how fast launchd restarts it on its own
#         (the plist has KeepAlive/SuccessfulExit=false, so a crash should self-heal, a clean stop not).
# The probe runs as the normal user the whole time.
# Evidence: evidence/logs/F1-<time>.txt and probe-F1-<time>.csv
set -u
[ "$(id -u)" = 0 ] || { echo "Run with sudo: sudo $0 $*"; exit 1; }
DOWN=${1:-60}
USER_NAME=${SUDO_USER:-$(stat -f %Su "$0")}
ROOT=$(cd "$(dirname "$0")/.." && pwd)
TS=$(date +%Y%m%d-%H%M%S)
OUT="$ROOT/evidence/logs/F1-$TS.txt"
PLIST=/Library/LaunchDaemons/com.cloudflare.cloudflared.plist
LOG=/Library/Logs/com.cloudflare.cloudflared.err.log
PATTERN="cloudflared tunnel run --token-file"

now()  { perl -MTime::HiRes=time -MPOSIX=strftime -e '$t=time; printf "%s.%03d", strftime("%H:%M:%S",localtime $t), ($t-int $t)*1000'; }
mark() { echo "$(now) $*" | tee -a "$OUT"; }
regs_since() { tail -n +"$(($1 + 1))" "$LOG" | grep -c "Registered tunnel connection"; }
wait_regs() {   # wait_regs <log line> <label>: report each newly registered connection, up to 120 s
  local seen=0 n
  for _ in $(seq 1 240); do
    n=$(regs_since "$1")
    if [ "$n" -gt "$seen" ]; then seen=$n; mark "$2: $n/4 connections registered"; fi
    [ "$n" -ge 4 ] && return 0
    sleep 0.5
  done
  mark "$2: only $seen/4 connections after 120 s"
}

cd "$ROOT" || exit 1
sudo -u "$USER_NAME" mkdir -p "$ROOT/evidence/logs"
sudo -u "$USER_NAME" touch "$OUT"
START_LINE=$(wc -l < "$LOG")
sudo -u "$USER_NAME" .venv/bin/python scripts/probe.py --label F1 --interval 0.5 \
  > "$ROOT/evidence/logs/F1-$TS-probe.out" 2>&1 &
PROBE=$!
mark "probe started; connector pid $(pgrep -f "$PATTERN"); baseline 10 s"
sleep 10

# ---- Part A: clean stop ----
mark "A: CLEAN STOP (launchctl bootout)"
launchctl bootout system "$PLIST"
mark "A: connector running? $(pgrep -f "$PATTERN" >/dev/null && echo yes || echo no)"
sleep "$DOWN"
mark "A: after ${DOWN}s, connector running? $(pgrep -f "$PATTERN" >/dev/null && echo 'yes (self-healed)' || echo 'no (no self-healing)')"
L=$(wc -l < "$LOG")
mark "A: START (launchctl bootstrap)"
launchctl bootstrap system "$PLIST"
wait_regs "$L" "A"
sleep 20

# ---- Part B: crash ----
OLD=$(pgrep -f "$PATTERN")
L=$(wc -l < "$LOG")
mark "B: CRASH (kill -9 pid $OLD)"
kill -9 "$OLD"
NEW=""
for _ in $(seq 1 120); do
  NEW=$(pgrep -f "$PATTERN")
  [ -n "$NEW" ] && [ "$NEW" != "$OLD" ] && break
  NEW=""; sleep 0.25
done
if [ -n "$NEW" ]; then mark "B: launchd restarted it on its own (new pid $NEW)"
else mark "B: NOT restarted after 30 s; starting it manually"; launchctl kickstart system/com.cloudflare.cloudflared; fi
wait_regs "$L" "B"
sleep 20

# Signal the Python probe itself: sudo may not pass on a signal sent from the same process group.
pkill -INT -f "scripts/probe.py --label F1"; wait "$PROBE"
mark "probe stopped"
{
  echo
  echo "--- connector log during the run (UTC); origin request noise removed ---"
  tail -n +"$((START_LINE + 1))" "$LOG" | grep -v -e "Request failed" -e "originService=" \
    | grep -E "Starting tunnel|Registered|Unregistered|Initiating graceful|terminated|precheck complete|ERR|WRN"
  echo
  echo "--- probe summary ---"
  cat "$ROOT/evidence/logs/F1-$TS-probe.out"
} >> "$OUT"
chown "$USER_NAME" "$OUT"
mark "done: $OUT"

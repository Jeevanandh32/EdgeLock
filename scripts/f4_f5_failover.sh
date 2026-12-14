#!/bin/bash
# F4 (two replicas, kill one) and F5 (QUIC blocked) in one run. Must run with sudo:
#   sudo scripts/f4_f5_failover.sh            # both
#   sudo scripts/f4_f5_failover.sh f4 | f5    # only one
#
# F4: starts a second connector (replica 2) from the service's token file, then
#     a) crashes replica 2           b) cleanly stops the service replica for 30 s
#     c) crashes the service replica d) gracefully stops replica 2
# F5: blocks outbound UDP 7844 (QUIC) with pf, then
#     a) watches 90 s without restarting   b) restarts the connector with the block in place
#     c) removes the block, watches 30 s, restarts the connector to get back to QUIC
# Safety: on exit or Ctrl+C the pf block is removed and replica 2 is stopped.
# Evidence: evidence/logs/F4-<time>.txt, F5-<time>.txt, probe-F4-*.csv, probe-F5-*.csv
set -u
[ "$(id -u)" = 0 ] || { echo "Run with sudo: sudo $0 $*"; exit 1; }
WHAT=${1:-both}
USER_NAME=${SUDO_USER:-$(stat -f %Su "$0")}
ROOT=$(cd "$(dirname "$0")/.." && pwd)
CF=/opt/homebrew/bin/cloudflared
TOKEN_FILE="/Library/Application Support/com.cloudflare.cloudflared/token"
PLIST=/Library/LaunchDaemons/com.cloudflare.cloudflared.plist
LOG=/Library/Logs/com.cloudflare.cloudflared.err.log
PATTERN="cloudflared tunnel run --token-file"
ANCHOR=com.apple/zt-f5
OUT=""; R2PID=""; R2LOG=""; PF_TOKEN=""

now()  { perl -MTime::HiRes=time -MPOSIX=strftime -e '$t=time; printf "%s.%03d", strftime("%H:%M:%S",localtime $t), ($t-int $t)*1000'; }
mark() { echo "$(now) $*" | tee -a "$OUT"; }
lines() { wc -l < "$1" | tr -d ' '; }
svc_pid() { pgrep -f "$PATTERN" | grep -vx "${R2PID:-none}" | head -1; }
wait_regs() {   # wait_regs <log file> <start line> <label>: up to 120 s for 4 registrations
  local seen=0 n
  for _ in $(seq 1 240); do
    n=$(tail -n +"$(($2 + 1))" "$1" | grep -c "Registered tunnel connection")
    if [ "$n" -gt "$seen" ]; then
      seen=$n
      mark "$3: $n/4 registered ($(tail -n +"$(($2 + 1))" "$1" | grep "Registered tunnel connection" | tail -1 | grep -o 'protocol=[a-z0-9]*'))"
    fi
    [ "$n" -ge 4 ] && return 0
    sleep 0.5
  done
  mark "$3: only $seen/4 registered after 120 s"
}
probe_start() {
  sudo -u "$USER_NAME" "$ROOT/.venv/bin/python" "$ROOT/scripts/probe.py" --label "$1" --interval 0.5 \
    > "$ROOT/evidence/logs/$1-$TS-probe.out" 2>&1 &
  PROBE=$!
}
probe_stop() { pkill -INT -f "scripts/probe.py --label $1"; wait "$PROBE" 2>/dev/null; }
unblock() {
  if [ -n "$(pfctl -a "$ANCHOR" -sr 2>/dev/null)" ]; then pfctl -a "$ANCHOR" -F rules 2>/dev/null; mark "pf block removed"; fi
  if [ -n "$PF_TOKEN" ]; then pfctl -X "$PF_TOKEN" >/dev/null 2>&1; PF_TOKEN=""; fi
}
stop_r2() { if [ -n "$R2PID" ] && kill -0 "$R2PID" 2>/dev/null; then kill -TERM "$R2PID"; wait "$R2PID" 2>/dev/null; fi; R2PID=""; }
cleanup() {
  trap - EXIT INT TERM
  unblock; stop_r2
  pkill -INT -f "scripts/probe.py --label F[45]" 2>/dev/null
  launchctl print system/com.cloudflare.cloudflared >/dev/null 2>&1 || launchctl bootstrap system "$PLIST"
  [ -n "$OUT" ] && chown "$USER_NAME" "$ROOT"/evidence/logs/F[45]-* 2>/dev/null
}
trap cleanup EXIT
trap 'echo; echo "interrupted: cleaning up"; exit 130' INT TERM
finish() {   # finish <label> <start line of main log>
  {
    echo
    echo "--- service connector log (UTC); origin request noise removed ---"
    tail -n +"$(($2 + 1))" "$LOG" | grep -v -e "Request failed" -e "originService=" \
      | grep -E "Starting tunnel|Registered|Unregistered|graceful|terminated|precheck|protocol|fallback|Retrying|ERR|WRN" | cut -c1-300
    if [ -n "$R2LOG" ] && [ -f "$R2LOG" ]; then
      echo; echo "--- replica 2 log ---"
      grep -v -e "Request failed" -e "originService=" "$R2LOG" \
        | grep -E "Starting tunnel|Registered|graceful|terminated|ERR|WRN" | cut -c1-300
    fi
    echo; echo "--- probe summary ---"; cat "$ROOT/evidence/logs/$1-$TS-probe.out"
  } >> "$OUT"
  chown "$USER_NAME" "$OUT" "$ROOT/evidence/logs/$1-$TS-probe.out" 2>/dev/null
  mark "done: $OUT"
}

cd "$ROOT" || exit 1
TS=$(date +%Y%m%d-%H%M%S)
sudo -u "$USER_NAME" mkdir -p "$ROOT/evidence/logs"

# ================= F4: two replicas =================
if [ "$WHAT" = both ] || [ "$WHAT" = f4 ]; then
  OUT="$ROOT/evidence/logs/F4-$TS.txt"; R2LOG="$ROOT/evidence/logs/F4-$TS-replica2.log"
  START=$(lines "$LOG")
  probe_start F4
  mark "F4: probe started; service replica pid $(svc_pid); baseline 10 s"
  sleep 10

  "$CF" tunnel run --token-file "$TOKEN_FILE" > "$R2LOG" 2>&1 &
  R2PID=$!
  mark "F4: replica 2 started (pid $R2PID)"
  wait_regs "$R2LOG" 0 "F4 replica 2"
  mark "F4: two replicas up; settling 20 s"
  sleep 20

  mark "F4a: CRASH replica 2 (kill -9 $R2PID)"
  kill -9 "$R2PID"; wait "$R2PID" 2>/dev/null; R2PID=""
  sleep 20

  L=$(lines "$R2LOG")
  "$CF" tunnel run --token-file "$TOKEN_FILE" >> "$R2LOG" 2>&1 &
  R2PID=$!
  mark "F4: replica 2 restarted (pid $R2PID)"
  wait_regs "$R2LOG" "$L" "F4 replica 2"
  sleep 15

  mark "F4b: CLEAN STOP service replica (bootout); replica 2 alone for 30 s"
  launchctl bootout system "$PLIST"
  sleep 30
  L=$(lines "$LOG")
  mark "F4b: service replica START (bootstrap)"
  launchctl bootstrap system "$PLIST"
  wait_regs "$LOG" "$L" "F4b service"
  sleep 15

  P=$(svc_pid); L=$(lines "$LOG")
  mark "F4c: CRASH service replica (kill -9 $P)"
  kill -9 "$P"
  wait_regs "$LOG" "$L" "F4c service (launchd restart)"
  sleep 15

  mark "F4d: GRACEFUL STOP replica 2 (SIGTERM $R2PID)"
  stop_r2
  mark "F4d: replica 2 exited; back to one replica"
  sleep 15

  probe_stop F4
  finish F4 "$START"
fi

# ================= F5: QUIC blocked =================
if [ "$WHAT" = both ] || [ "$WHAT" = f5 ]; then
  OUT="$ROOT/evidence/logs/F5-$TS.txt"; R2LOG=""
  START=$(lines "$LOG")
  probe_start F5
  mark "F5: probe started; baseline over QUIC 30 s"
  sleep 30

  # The rule goes into an anchor under com.apple/*, which the main ruleset (/etc/pf.conf) includes.
  pfctl -sr 2>/dev/null | grep -q 'anchor "com.apple/\*"' || { pfctl -f /etc/pf.conf 2>/dev/null; mark "F5: loaded /etc/pf.conf"; }
  echo "block drop out quick proto udp from any to any port 7844" | pfctl -a "$ANCHOR" -f - 2>/dev/null
  PF_TOKEN=$(pfctl -E 2>&1 | awk '/Token/{print $3}')
  mark "F5a: BLOCK outbound UDP 7844 (rule: $(pfctl -a "$ANCHOR" -sr 2>/dev/null)); no restart, watching 90 s"
  sleep 90
  mark "F5a: protocols registered since block: $(tail -n +"$((START + 1))" "$LOG" | grep "Registered tunnel" | grep -o 'protocol=[a-z0-9]*' | sort | uniq -c | tr '\n' ' ')"

  L=$(lines "$LOG")
  mark "F5b: RESTART connector with the block in place (kickstart -k)"
  launchctl kickstart -k system/com.cloudflare.cloudflared
  wait_regs "$LOG" "$L" "F5b"
  mark "F5b: steady state on fallback protocol, 60 s"
  sleep 60

  unblock
  mark "F5c: unblocked; watching 30 s for a return to QUIC without restart"
  sleep 30
  L=$(lines "$LOG")
  mark "F5c: RESTART connector to restore QUIC"
  launchctl kickstart -k system/com.cloudflare.cloudflared
  wait_regs "$LOG" "$L" "F5c"
  sleep 20

  probe_stop F5
  finish F5 "$START"
fi

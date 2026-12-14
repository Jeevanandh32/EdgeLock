#!/bin/bash
# F2: the origin (uvicorn) dies while the tunnel stays up.
#   scripts/f2_origin_stop.sh [DOWN_SECONDS]      default 30
# Stops the app listening on 127.0.0.1:8080 with SIGINT (same as Ctrl+C), waits, starts it again
# in the background (output: data/uvicorn.log), and records everything.
# Evidence: evidence/logs/F2-<time>.txt and probe-F2-<time>.csv
set -u
DOWN=${1:-30}
ROOT=$(cd "$(dirname "$0")/.." && pwd)
TS=$(date +%Y%m%d-%H%M%S)
OUT="$ROOT/evidence/logs/F2-$TS.txt"
LOG=/Library/Logs/com.cloudflare.cloudflared.err.log
mkdir -p "$ROOT/evidence/logs" "$ROOT/data"
mark() { echo "$(date +%H:%M:%S) $*" | tee -a "$OUT"; }
cd "$ROOT" || exit 1

PID=$(lsof -tiTCP:8080 -sTCP:LISTEN)
[ -n "$PID" ] || { mark "no app listening on 8080; start it first"; exit 1; }
START_LINE=$(wc -l < "$LOG")

.venv/bin/python scripts/probe.py --label F2 --interval 0.5 > "$ROOT/evidence/logs/F2-$TS-probe.out" 2>&1 &
PROBE=$!
mark "probe started; baseline 10 s"
sleep 10

mark "APP STOP (SIGINT to pid $PID)"
kill -INT "$PID"
for _ in $(seq 1 20); do kill -0 "$PID" 2>/dev/null || break; sleep 0.5; done
mark "app exited: $(kill -0 "$PID" 2>/dev/null && echo NO || echo yes)"
sleep "$DOWN"

nohup .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8080 >> "$ROOT/data/uvicorn.log" 2>&1 &
mark "APP START (pid $!)"
for _ in $(seq 1 40); do curl -s -o /dev/null http://127.0.0.1:8080/hello && break; sleep 0.25; done
mark "app answering locally"
sleep 20

kill -INT "$PROBE"; wait "$PROBE"
mark "probe stopped"
{
  echo
  echo "--- connector log during the run (UTC); repeated lines collapsed ---"
  tail -n +"$((START_LINE + 1))" "$LOG" | grep -v "Request failed" | awk '{k=$0; sub(/^[^ ]+ /,"",k); if(k!=p){print; p=k} else n++} END{print "(" n+0 " repeated lines omitted)"}'
  echo
  echo "--- probe summary ---"
  cat "$ROOT/evidence/logs/F2-$TS-probe.out"
} >> "$OUT"
mark "done: $OUT"

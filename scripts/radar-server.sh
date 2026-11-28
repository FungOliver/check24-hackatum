#!/usr/bin/env bash
# Start/stop the Code Quality Radar server (API + dashboard + background worker) on port 8080.
# Usage: scripts/radar-server.sh start|stop|restart|status   (log: radar-data/server.log)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
UV="${UV:-$(command -v uv || echo "$HOME/.local/bin/uv")}"
PORT="${RADAR_PORT:-8080}"
HOST="${RADAR_HOST:-0.0.0.0}"
LOG="$ROOT/radar-data/server.log"

pgids() { ps -eo pgid,args | awk '$2 ~ /(^|\/)(uv|radar|python[0-9.]*)$/ && / radar serve --host / {print $1}' | sort -u; }

stop() {
  for g in $(pgids); do kill -TERM -- "-$g" 2>/dev/null || true; done
  for _ in $(seq 1 20); do [ -z "$(pgids)" ] && return 0; sleep 0.5; done
  for g in $(pgids); do kill -KILL -- "-$g" 2>/dev/null || true; done
}

start() {
  [ -n "$(pgids)" ] && { echo "already running"; return 0; }
  mkdir -p "$ROOT/radar-data"
  (cd "$ROOT/analyzer" && setsid nohup "$UV" run radar serve --host "$HOST" --port "$PORT" >>"$LOG" 2>&1 </dev/null &)
  for _ in $(seq 1 60); do
    curl -fs "http://127.0.0.1:$PORT/api/repos" >/dev/null 2>&1 && { echo "running on http://$HOST:$PORT"; return 0; }
    sleep 1
  done
  echo "did not start; see $LOG"; return 1
}

case "${1:-status}" in
  start) start ;;
  stop) stop ;;
  restart) stop; start ;;
  status) if [ -n "$(pgids)" ]; then echo "running (process groups: $(pgids | tr '\n' ' '))"; else echo "stopped"; fi ;;
  *) echo "usage: $0 start|stop|restart|status"; exit 2 ;;
esac

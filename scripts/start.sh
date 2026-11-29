#!/usr/bin/env bash
# Start/stop the domains backend (`domains serve`, port 8090) and the frontend dev server (Vite, port 5173).
# Usage: scripts/start.sh [start|stop|restart|status]   (default: start; logs: .run/backend.log, .run/frontend.log)
# Installs the Python and Node dependencies on the first start. Restarting stops any running analysis job.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
UV="${UV:-$(command -v uv || echo "$HOME/.local/bin/uv")}"
RUN="$ROOT/.run"
BACKEND_URL="http://127.0.0.1:8090/api/domains/models"
FRONTEND_URL="http://localhost:5173/domains.html"

# Process groups of each server (both are started with setsid, so killing the group stops every child).
backend_pgids() { ps -eo pgid,args | awk '/(^|\/)domains serve( |$)/ && !/awk/ {print $1}' | sort -u; }
frontend_pgids() { ps -eo pgid,args | awk -v dir="$ROOT/web/" 'index($0, dir "node_modules/.bin/vite") && !/awk/ {print $1}' | sort -u; }

stop_one() { # name, pgid function
  local name="$1" fn="$2"
  for g in $($fn); do kill -TERM -- "-$g" 2>/dev/null || true; done
  for _ in $(seq 1 20); do [ -z "$($fn)" ] && { echo "$name stopped"; return 0; }; sleep 0.5; done
  for g in $($fn); do kill -KILL -- "-$g" 2>/dev/null || true; done
  echo "$name killed"
}

wait_for() { # name, url, log
  for _ in $(seq 1 60); do
    curl -fs -o /dev/null "$2" && { echo "$1 running"; return 0; }
    sleep 1
  done
  echo "$1 did not start; see $3"; return 1
}

start() {
  mkdir -p "$RUN"
  [ -f "$ROOT/.env" ] || echo "note: no .env (copy .env.example and set LLM_API_KEY); only cached LLM answers are used"
  [ -d "$ROOT/analyzer/.venv" ] || (cd "$ROOT/analyzer" && "$UV" sync)
  [ -d "$ROOT/web/node_modules" ] || (cd "$ROOT/web" && npm install)

  if [ -n "$(backend_pgids)" ]; then echo "backend already running"; else
    (cd "$ROOT/analyzer" && setsid nohup "$UV" run domains serve >>"$RUN/backend.log" 2>&1 </dev/null &)
    wait_for backend "$BACKEND_URL" "$RUN/backend.log"
  fi
  if [ -n "$(frontend_pgids)" ]; then echo "frontend already running"; else
    (cd "$ROOT/web" && setsid nohup npm run dev >>"$RUN/frontend.log" 2>&1 </dev/null &)
    wait_for frontend "$FRONTEND_URL" "$RUN/frontend.log"
  fi
  echo "open $FRONTEND_URL  (backend alone: http://127.0.0.1:8090/domains.html, needs npm run build)"
}

stop() { stop_one frontend frontend_pgids; stop_one backend backend_pgids; }

status() {
  if [ -n "$(backend_pgids)" ]; then echo "backend running"; else echo "backend stopped"; fi
  if [ -n "$(frontend_pgids)" ]; then echo "frontend running"; else echo "frontend stopped"; fi
}

case "${1:-start}" in
  start) start ;;
  stop) stop ;;
  restart) stop; start ;;
  status) status ;;
  *) echo "usage: $0 [start|stop|restart|status]"; exit 2 ;;
esac

#!/usr/bin/env bash
# Starts the backend (127.0.0.1:8000) and the frontend (localhost:5173) in the background.
# With NETWORK_PASSWORD set in .env, port 8000 also serves the dashboard to other devices, behind a login.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUN="$ROOT/runtime"
mkdir -p "$RUN"

if [[ ! -f "$ROOT/.env" ]]; then
  echo "Missing .env. Run: scripts/setup.sh" >&2
  exit 1
fi
if [[ ! -x "$ROOT/backend/.venv/bin/python" ]]; then
  echo "Backend venv missing. Run: scripts/setup.sh" >&2
  exit 1
fi
if [[ ! -d "$ROOT/frontend/node_modules" ]]; then
  echo "Frontend dependencies missing. Run: scripts/setup.sh" >&2
  exit 1
fi

if [[ -f "$RUN/backend.pid" ]] && kill -0 "$(cat "$RUN/backend.pid")" 2>/dev/null; then
  echo "Backend already running (pid $(cat "$RUN/backend.pid"))."
else
  cd "$ROOT/backend"
  HOST="$("$ROOT/backend/.venv/bin/python" -c 'from app.config import get_settings; print(get_settings().bind_host)')"
  if [[ "$HOST" != "127.0.0.1" ]]; then
    echo "Preparing the dashboard for other devices..."
    (cd "$ROOT/frontend" && npm run -s build > "$RUN/build.log" 2>&1) \
      || { echo "Dashboard build failed (log: runtime/build.log)" >&2; exit 1; }
    echo "Other devices: http://$(scutil --get LocalHostName).local:8000  or  http://$(ipconfig getifaddr en0 || echo '<this Mac IP>'):8000"
    echo "               (password: NETWORK_PASSWORD in .env)"
  elif grep -qE '^NETWORK_PASSWORD=.+' "$ROOT/.env"; then
    echo "NETWORK_PASSWORD is shorter than 10 characters, so network access stays off." >&2
  fi
  nohup "$ROOT/backend/.venv/bin/uvicorn" app.main:app --host "$HOST" --port 8000 \
    > "$RUN/backend.log" 2>&1 &
  echo $! > "$RUN/backend.pid"
  cd "$ROOT"
  echo "Backend starting on http://127.0.0.1:8000 (log: runtime/backend.log)"
fi

if [[ -f "$RUN/frontend.pid" ]] && kill -0 "$(cat "$RUN/frontend.pid")" 2>/dev/null; then
  echo "Frontend already running (pid $(cat "$RUN/frontend.pid"))."
else
  cd "$ROOT/frontend"
  nohup npm run dev > "$RUN/frontend.log" 2>&1 &
  echo $! > "$RUN/frontend.pid"
  cd "$ROOT"
  echo "Frontend starting on http://localhost:5173 (log: runtime/frontend.log)"
fi

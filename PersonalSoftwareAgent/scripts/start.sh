#!/usr/bin/env bash
# Starts the backend (127.0.0.1:8000) and the frontend (localhost:5173) in the background.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUN="$ROOT/runtime"
mkdir -p "$RUN"

if [[ ! -f "$ROOT/.env" ]]; then
  echo "Missing .env. Run: cp .env.example .env  and set IOS_PROJECT_PATH." >&2
  exit 1
fi
if [[ ! -x "$ROOT/backend/.venv/bin/python" ]]; then
  echo "Backend venv missing. Run the install steps in README.md first." >&2
  exit 1
fi
if [[ ! -d "$ROOT/frontend/node_modules" ]]; then
  echo "Frontend dependencies missing. Run: (cd frontend && npm install)" >&2
  exit 1
fi

if [[ -f "$RUN/backend.pid" ]] && kill -0 "$(cat "$RUN/backend.pid")" 2>/dev/null; then
  echo "Backend already running (pid $(cat "$RUN/backend.pid"))."
else
  cd "$ROOT/backend"
  nohup "$ROOT/backend/.venv/bin/uvicorn" app.main:app --host 127.0.0.1 --port 8000 \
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

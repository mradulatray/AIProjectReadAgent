#!/bin/zsh
# Double-click in Finder (or run ./start.command): starts the agent if needed and opens the dashboard.
# Keep this window open while you work - closing it (or Ctrl+C) stops the agent.
cd "${0:A:h}" || exit 1
URL="http://localhost:5173/"
API="http://127.0.0.1:8000/api/health"

frontend_up() { curl -s -o /dev/null --max-time 5 "$URL"; }
backend_up()  { curl -s -o /dev/null --max-time 5 "$API"; }
alive()       { kill -0 "$(cat "runtime/$1.pid" 2>/dev/null)" 2>/dev/null; }
fail() {
  echo "✗ $1"
  [[ -n "$lock" ]] && zsystem flock -u $lock   # let a new start try again while this window waits
  read -r "?Press Enter to close"
  exit 1
}

if frontend_up && backend_up; then
  echo "Already running - opening $URL"
  open "$URL"
  exit 0
fi

# Only one start at a time: a second one would take the first one's port and stop it.
# The lock is released by itself when this window closes.
zmodload zsh/system
mkdir -p runtime && : >> runtime/start.lock
if ! zsystem flock -t 0 -f lock runtime/start.lock 2>/dev/null; then
  lock=""
  echo "Already starting in another window - waiting for it..."
  for _ in {1..60}; do
    sleep 1
    if frontend_up && backend_up; then open "$URL"; exit 0; fi
  done
  fail "The other window did not get ready. Close it and try again."
fi

# A pid file left over from a crash or reboot can point at an unrelated process.
frontend_up || rm -f runtime/frontend.pid
backend_up  || rm -f runtime/backend.pid

if [[ ! -f .env || ! -x backend/.venv/bin/python || ! -d frontend/node_modules ]]; then
  echo "First run on this Mac - running setup."
  scripts/setup.sh || fail "Setup did not finish."
fi

stop_agent() {
  trap '' INT TERM HUP
  echo; echo "Stopping the agent..."
  scripts/stop.sh
}
trap 'stop_agent; exit 0' INT TERM HUP

scripts/start.sh || fail "Could not start the agent."

ready=0
for _ in {1..60}; do
  sleep 1
  for name in backend frontend; do
    alive $name && continue
    echo; tail -n 15 "runtime/$name.log"
    stop_agent
    fail "The $name failed to start - see runtime/$name.log"
  done
  if frontend_up && backend_up; then ready=1; break; fi
done
(( ready )) || { stop_agent; fail "Not ready after 60 seconds - see the logs in runtime/"; }

echo
echo "Dashboard: $URL   (Ctrl+C or close this window to stop)"
open "$URL"

while alive backend && alive frontend; do sleep 2; done
sleep 2
if [[ ! -f runtime/backend.pid && ! -f runtime/frontend.pid ]]; then
  echo "Agent stopped."   # stopped on purpose, by stop.command or scripts/stop.sh
  exit 0
fi
stop_agent
fail "The agent stopped - see the logs in runtime/"

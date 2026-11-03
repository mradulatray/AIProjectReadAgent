#!/usr/bin/env bash
# Stops the backend and frontend started by scripts/start.sh.
# Only the PIDs recorded in runtime/ are signalled, along with their child processes.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUN="$ROOT/runtime"

kill_tree() {
  local pid="$1" child
  for child in $(pgrep -P "$pid" 2>/dev/null); do
    kill_tree "$child"
  done
  kill "$pid" 2>/dev/null
}

for name in backend frontend; do
  pid_file="$RUN/$name.pid"
  if [[ ! -f "$pid_file" ]]; then
    echo "$name: no pid file, nothing to stop."
    continue
  fi
  pid="$(cat "$pid_file")"
  if kill -0 "$pid" 2>/dev/null; then
    kill_tree "$pid"
    echo "Stopped $name (pid $pid and its children)."
  else
    echo "$name was not running."
  fi
  rm -f "$pid_file"
done

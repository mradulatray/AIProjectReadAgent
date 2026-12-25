#!/bin/zsh
# Double-click in Finder (or run ./stop.command): stops the running agent (backend + frontend).
cd "${0:A:h}" || exit 1
ROOT="$PWD"

# True only for processes working inside this project, so nothing else is ever stopped.
ours() { [[ "$(lsof -a -p "$1" -d cwd -Fn 2>/dev/null | sed -n 's/^n//p')" == "$ROOT"/* ]]; }
listeners() { lsof -nP -tiTCP:8000 -iTCP:5173 -sTCP:LISTEN 2>/dev/null; }

found=0
for name in backend frontend; do
  pid="$(cat "runtime/$name.pid" 2>/dev/null)"
  [[ -n "$pid" ]] || continue
  if ours "$pid"; then found=1; else rm -f "runtime/$name.pid"; fi
done
(( found )) && scripts/stop.sh

# Wait for a graceful exit; then stop anything of ours still holding the ports.
for signal in NONE TERM KILL; do
  for _ in {1..5}; do
    left=()
    for pid in $(listeners); do ours "$pid" && left+=("$pid"); done
    (( ${#left} )) || break 2
    found=1
    [[ $signal == NONE ]] || kill -$signal $left 2>/dev/null
    sleep 1
  done
done

if (( ${#left} )); then
  echo "✗ Could not stop: pid $left"
  exit 1
elif (( found )); then
  echo "✓ Agent stopped."
else
  echo "The agent is not running."
fi

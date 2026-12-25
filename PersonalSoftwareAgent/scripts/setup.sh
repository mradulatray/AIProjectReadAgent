#!/usr/bin/env bash
# One-time setup on a new Mac: checks requirements, installs dependencies,
# and asks for the iOS / Android / Web / M Site repo paths, then writes them to .env.
# Safe to re-run at any time to change paths: press Enter to keep a value.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
VENV_PY="$ROOT/backend/.venv/bin/python"

fail() { echo "✗ $*" >&2; exit 1; }
ok() { echo "✓ $*"; }

echo "== 1/3  Checking requirements"
command -v python3 >/dev/null || fail "python3 not found. Install Python 3.9+ (xcode-select --install, or python.org)."
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' \
  || fail "Python 3.9+ is required (found $(python3 -V))."
ok "$(python3 -V)"
command -v npm >/dev/null || fail "npm not found. Install Node.js 18+ from https://nodejs.org."
node -e 'process.exit(+process.versions.node.split(".")[0] >= 18 ? 0 : 1)' \
  || fail "Node.js 18+ is required (found $(node -v))."
ok "Node $(node -v)"
if command -v claude >/dev/null; then
  ok "Claude Code $(claude --version 2>/dev/null | head -1)"
else
  echo "! Claude Code CLI not found. Install it (https://claude.com/claude-code), run 'claude' once and log in."
  echo "  Setup continues, but questions will fail until it is installed."
fi

echo
echo "== 2/3  Installing dependencies"
# A venv copied from another Mac or folder does not work; rebuild it if it is broken.
if [[ -x "$VENV_PY" ]] && ! "$VENV_PY" -c 'import fastapi' >/dev/null 2>&1; then
  echo "Existing backend/.venv is broken (copied from elsewhere?). Recreating it."
  rm -rf "$ROOT/backend/.venv"
fi
[[ -x "$VENV_PY" ]] || python3 -m venv "$ROOT/backend/.venv"
"$VENV_PY" -m pip install -q --disable-pip-version-check -r "$ROOT/backend/requirements-dev.txt"
ok "Backend packages"
(cd "$ROOT/frontend" && npm install --no-audit --no-fund --loglevel=error >/dev/null)
ok "Frontend packages"

echo
echo "== 3/3  Repository paths"
if [[ ! -f "$ROOT/.env" ]]; then
  cp "$ROOT/.env.example" "$ROOT/.env"
  # The example holds a placeholder path; start from empty values instead.
  "$VENV_PY" - "$ROOT/.env" <<'EOF'
import re, sys
p = sys.argv[1]
s = open(p).read()
s = re.sub(r"^(IOS_PROJECT_PATH)=.*$", r"\1=", s, flags=re.M)
open(p, "w").write(s)
EOF
  ok "Created .env from .env.example"
fi

get_env() {
  "$VENV_PY" - "$ROOT/.env" "$1" <<'EOF'
import sys
path, key = sys.argv[1:]
for line in open(path):
    if line.startswith(key + "="):
        print(line.split("=", 1)[1].strip())
        break
EOF
}

set_env() {
  "$VENV_PY" - "$ROOT/.env" "$1" "$2" <<'EOF'
import re, sys
path, key, value = sys.argv[1:]
s = open(path).read()
line = f"{key}={value}"
if re.search(rf"^{key}=.*$", s, flags=re.M):
    s = re.sub(rf"^{key}=.*$", lambda _: line, s, count=1, flags=re.M)
else:
    s = s.rstrip("\n") + "\n" + line + "\n"
open(path, "w").write(s)
EOF
}

# Normalises a typed or Finder-dragged path: strips quotes and "\ " escapes, expands ~.
clean_path() {
  "$VENV_PY" - "$1" <<'EOF'
import os, sys
p = sys.argv[1].strip()
if len(p) >= 2 and p[0] == p[-1] and p[0] in "'\"":
    p = p[1:-1]
p = p.replace("\\ ", " ").rstrip("/") or "/"
print(os.path.abspath(os.path.expanduser(p)))
EOF
}

# Prints the repo name if the path is a valid repo for the platform; else the reason, exit 1.
check_repo() {
  (cd "$ROOT/backend" && "$VENV_PY" - "$1" "$2" <<'EOF'
import sys
from app.config import Settings
from app.repo import RepoError, validate_repo
platform, path = sys.argv[1:]
try:
    info = validate_repo(Settings(_env_file=None, **{f"{platform}_project_path": path}), platform)
    print(info.name)
except RepoError as e:
    print(e.message)
    sys.exit(1)
EOF
  )
}

configured=0
for entry in "ios:iOS:IOS_PROJECT_PATH" "android:Android:ANDROID_PROJECT_PATH" "web:Web:WEB_PROJECT_PATH" "msite:M Site:MSITE_PROJECT_PATH"; do
  IFS=: read -r platform label key <<<"$entry"
  current="$(get_env "$key")"
  echo
  echo "$label repo folder (drag the folder here from Finder, or type the path)."
  if [[ -n "$current" ]]; then
    echo "  Enter = keep \"$current\",  '-' = clear"
  else
    echo "  Enter = skip $label"
  fi
  while true; do
    read -r -p "  $label path: " answer || answer=""
    if [[ -z "$answer" ]]; then
      value="$current"
    elif [[ "$answer" == "-" ]]; then
      value=""
    else
      value="$(clean_path "$answer")"
    fi
    if [[ -z "$value" ]]; then
      set_env "$key" ""
      echo "  – $label skipped"
      break
    fi
    if msg="$(check_repo "$platform" "$value")"; then
      set_env "$key" "$value"
      ok "$label: $msg  ($value)"
      configured=$((configured + 1))
      break
    fi
    echo "  ✗ $msg  Try again, or press '-' to skip."
    if [[ -z "$answer" ]]; then
      current=""  # the kept value was invalid; don't offer it again
    fi
  done
done

echo
[[ $configured -gt 0 ]] || fail "No repository set. Re-run scripts/setup.sh and give at least one path."
ok "Saved paths to .env ($configured repo(s))."

echo
read -r -p "Start the agent now? [Y/n] " start || start="n"
if [[ "$start" =~ ^([Yy]|)$ ]]; then
  "$ROOT/scripts/stop.sh" >/dev/null 2>&1 || true
  "$ROOT/scripts/start.sh"
  echo "Open http://localhost:5173/"
else
  echo "Start later with: scripts/start.sh   then open http://localhost:5173/"
fi

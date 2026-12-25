#!/usr/bin/env bash
# Zips the agent for sharing, without anything specific to this Mac:
# your .env (repo paths), the Python venv, node_modules, logs and build output.
# The receiver unzips it and runs scripts/setup.sh.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
NAME="$(basename "$ROOT")"
OUT="${1:-$HOME/Desktop/$NAME.zip}"
case "$OUT" in /*) ;; *) OUT="$PWD/$OUT" ;; esac

rm -f "$OUT"
cd "$(dirname "$ROOT")"
zip -qr "$OUT" "$NAME" \
  -x "$NAME/.env" \
  -x "$NAME/backend/.venv/*" \
  -x "$NAME/frontend/node_modules/*" \
  -x "$NAME/frontend/dist/*" \
  -x "$NAME/frontend/tsconfig.tsbuildinfo" \
  -x "$NAME/runtime/*" \
  -x "$NAME/.git/*" \
  -x "*/__pycache__/*" -x "*/.pytest_cache/*" -x "*.pyc" -x "*.DS_Store"

if unzip -l "$OUT" | grep -qE "$NAME/\.env$"; then
  rm -f "$OUT"
  echo "✗ .env ended up in the zip; aborted." >&2
  exit 1
fi
echo "✓ Created $OUT ($(du -h "$OUT" | cut -f1))"
echo "  Receiver: unzip it, then run  scripts/setup.sh"

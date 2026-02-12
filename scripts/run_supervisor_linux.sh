#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

PY="$ROOT_DIR/.venv/bin/python"
if [ ! -x "$PY" ]; then
  echo "missing venv python: $PY"
  exit 2
fi

exec "$PY" -m tools.supervisor --quick --fast-gate-minutes 10 --watch-interval-sec 60 --soak-mode 2h

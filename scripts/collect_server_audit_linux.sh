#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

PY="$ROOT_DIR/.venv/bin/python"
if [ ! -x "$PY" ]; then
  echo "missing venv python: $PY"
  exit 2
fi

ENV_FILE="${ENV_FILE:-/etc/quant-sosofl/env}"
PROFILE="${PROFILE:-smoke}"

exec "$PY" -m tools.ops_audit_pack \
  --repo-dir "$ROOT_DIR" \
  --env-file "$ENV_FILE" \
  --profile "$PROFILE" \
  --include-production-gate \
  --include-daily-status \
  --include-system-logs

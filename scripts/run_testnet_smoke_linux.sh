#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

PY="$ROOT_DIR/.venv/bin/python"
if [ ! -x "$PY" ]; then
  echo "missing venv python: $PY"
  exit 2
fi

PIPELINE_CONFIG_PATH="${PIPELINE_CONFIG:-configs/daily_pipeline_testnet_live.json}"
export PIPELINE_CONFIG="$PIPELINE_CONFIG_PATH"
export SKIP_EXECUTOR_ON_PIPELINE=1
OUTPUT_DIR="${OUTPUT_DIR:-/opt/quant-sosofl/reports}"
export OUTPUT_DIR
mkdir -p "$OUTPUT_DIR"

PIPELINE_LOG="$OUTPUT_DIR/testnet_smoke_last_pipeline.log"
"$PY" run_daily_pipeline.py >"$PIPELINE_LOG" 2>&1 || true

CONFIRM="${CONFIRM_EXECUTE_PLAN:-${CONFIRM_LIVE:-0}}"
if [ "${CONFIRM}" != "1" ] && [ "${CONFIRM}" != "YES" ] && [ "${CONFIRM}" != "yes" ] && [ "${CONFIRM}" != "true" ] && [ "${CONFIRM}" != "TRUE" ]; then
  echo "SKIP testnet live smoke: CONFIRM_EXECUTE_PLAN!=1 (OUTPUT_DIR=$OUTPUT_DIR)"
  exit 0
fi

export BINANCE_TESTNET=1
export EXECUTOR_MODE=live

exec "$PY" -m tools.testnet_live_smoke

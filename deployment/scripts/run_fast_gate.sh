#!/bin/bash

QUICK=false
PROFILE=""

while [[ $# -gt 0 ]]; do
  case $1 in
    --quick)
      QUICK=true
      shift
      ;;
    --profile)
      PROFILE="$2"
      shift
      shift
      ;;
    *)
      shift
      ;;
  esac
done

export PYTHONPATH="$(pwd)"
export PYTHONUNBUFFERED=1
export ACCEPTANCE_PROFILE="$PROFILE"

ROOT_DIR="$(pwd)"
VENV_PYTHON="$ROOT_DIR/.venv/bin/python"

if [ ! -f "$VENV_PYTHON" ]; then
    echo "missing_venv_python=$VENV_PYTHON"
    exit 1
fi

mkdir -p logs reports

STAMP=$(date +"%Y%m%d_%H%M%S")
LOG_PATH="logs/fast_gate_${STAMP}.log"

ARGS="tools/fast_gate.py"
if [ "$QUICK" = "true" ]; then
    ARGS="$ARGS --quick"
fi

# Run and capture output (tee)
$VENV_PYTHON $ARGS 2>&1 | tee -a "$LOG_PATH"
CODE=${PIPESTATUS[0]} # Get exit code of python, not tee

# Post-processing logic (simplified from PS1)
# Updates acceptance_state and alerts
# We rely on python script to do most work, but here we just replicate the summary logic if needed
# The python script likely handles the core logic. The PS1 had some report copying.

RUN_ID=""
STATE_PATH="reports/acceptance_state.json"

if [ -f "$STATE_PATH" ]; then
    RUN_ID=$(jq -r '.current_run_id // empty' "$STATE_PATH" 2>/dev/null || true)
fi

if [ -n "$RUN_ID" ]; then
    RUN_DIR="reports/acceptance_runs/$RUN_ID"
    mkdir -p "$RUN_DIR"
    cp "$LOG_PATH" "$RUN_DIR/"
    
    STATUS="FAIL"
    [ "$CODE" -eq 0 ] && STATUS="PASS"
    
    # Create summary json
    TS_MS=$(date +%s%3N)
    cat <<EOF > "$RUN_DIR/fast_gate_summary_${STAMP}.json"
{
  "ts_ms": $TS_MS,
  "run_id": "$RUN_ID",
  "kind": "fast_gate",
  "status": "$STATUS",
  "exit_code": $CODE,
  "quick": $QUICK,
  "log": "$LOG_PATH"
}
EOF
fi

STATUS="FAIL"
[ "$CODE" -eq 0 ] && STATUS="PASS"
TS_MS=$(date +%s%3N)

# Append to alerts.jsonl
echo "{\"ts_ms\": $TS_MS, \"run_id\": \"$RUN_ID\", \"kind\": \"fast_gate\", \"status\": \"$STATUS\", \"exit_code\": $CODE, \"quick\": $QUICK, \"log\": \"$LOG_PATH\"}" >> reports/alerts.jsonl

sleep 0.2
exit $CODE

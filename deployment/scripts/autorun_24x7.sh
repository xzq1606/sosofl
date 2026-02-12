#!/bin/bash

# Configuration
FAST_GATE_MINUTES=${1:-10}
SOAK_MODE=${2:-"2h"}
SOAK_CFG=${3:-""}
WATCH_INTERVAL_SEC=${4:-60}
BACKOFF_SEC_ON_FAIL=${5:-300}
ONCE=${6:-false}

# Setup environment
export PYTHONPATH="$(pwd)"
ROOT_DIR="$(pwd)"
VENV_PYTHON="$ROOT_DIR/.venv/bin/python"

# Ensure log directories exist
mkdir -p reports logs

# Helper for logging alerts
write_alert() {
    local kind=$1
    local note=$2
    local ts_ms=$(date +%s%3N)
    local json="{\"ts_ms\": $ts_ms, \"kind\": \"$kind\", \"note\": \"$note\"}"
    echo "$json" >> reports/alerts.jsonl
}

if [ ! -f "$VENV_PYTHON" ]; then
    write_alert "missing_venv_python" "$VENV_PYTHON"
    exit 13
fi

if [ -n "$QUANT_ENV_FILE" ] && [ -f "$QUANT_ENV_FILE" ]; then
    set -a
    source "$QUANT_ENV_FILE"
    set +a
    write_alert "env_file_loaded" "path=$QUANT_ENV_FILE"
fi

PROBE_OUT=$($VENV_PYTHON -m tools.binance_private_probe --output-dir reports --timeout-sec 8.0 2>&1)
PROBE_RC=$?
if [ $PROBE_RC -ne 0 ]; then
    TAIL=$(echo "$PROBE_OUT" | tr '\n' ' ' | tail -c 300 | tr '"' "'")
    write_alert "binance_private_probe_fail" "rc=$PROBE_RC out_tail=$TAIL"
    exit 14
else
    write_alert "binance_private_probe_ok" "ok=true"
fi

# Single instance check using flock
exec 200>/var/tmp/quant-sosofl.lock
flock -n 200 || exit 0

EXECUTOR_PID=""

ensure_executor_loop() {
    if [ -n "$EXECUTOR_PID" ] && kill -0 "$EXECUTOR_PID" 2>/dev/null; then
        return
    fi
    
    # Check if already running via ps (simplified check)
    local existing_pid=$(pgrep -f "run_executor_loop.py" | head -n 1)
    if [ -n "$existing_pid" ]; then
        EXECUTOR_PID=$existing_pid
        write_alert "executor_loop_adopted" "pid=$EXECUTOR_PID"
        return
    fi

    nohup $VENV_PYTHON run_executor_loop.py > /dev/null 2>&1 &
    EXECUTOR_PID=$!
    write_alert "executor_loop_started" "pid=$EXECUTOR_PID"
}

stop_executor_loop() {
    if [ -n "$EXECUTOR_PID" ]; then
        kill "$EXECUTOR_PID" 2>/dev/null || true
    fi
}

# Determine config
case $SOAK_MODE in
    "2h")
        [ -z "$SOAK_CFG" ] && SOAK_CFG="configs/m6_acceptance_2h.json"
        ;;
    "3h")
        [ -z "$SOAK_CFG" ] && SOAK_CFG="configs/m6_acceptance.json"
        ;;
    "24h")
        [ -z "$SOAK_CFG" ] && SOAK_CFG="configs/m6_acceptance_24h.json"
        ;;
esac

NEXT_FAST_GATE=$(date +%s)

while true; do
    ensure_executor_loop

    NOW=$(date +%s)
    if [ $NOW -ge $NEXT_FAST_GATE ]; then
        write_alert "autorun_fast_gate_start" "quick=true next_minutes=$FAST_GATE_MINUTES"
        
        $VENV_PYTHON tools/ops_pause.py off || true
        
        if ./deployment/scripts/run_fast_gate.sh --quick; then
            write_alert "autorun_fast_gate_end" "status=PASS exit_code=0"
            $VENV_PYTHON tools/ops_pause.py off || true
        else
            CODE=$?
            write_alert "autorun_fast_gate_end" "status=FAIL exit_code=$CODE"
            write_alert "autorun_fast_gate_fail" "exit_code=$CODE"
            $VENV_PYTHON tools/ops_pause.py on || true
        fi
        
        NEXT_FAST_GATE=$(($(date +%s) + FAST_GATE_MINUTES * 60))
    fi

    if ! ./deployment/scripts/maintenance_retention.sh; then
        CODE=$?
        write_alert "autorun_maintenance_fail" "exit_code=$CODE"
        sleep $BACKOFF_SEC_ON_FAIL
        if [ "$ONCE" = "true" ]; then stop_executor_loop; exit $CODE; fi
        continue
    fi

    write_alert "autorun_soak_start" "cfg=$SOAK_CFG"
    if ! $VENV_PYTHON tools/m6_soak_start.py; then
        CODE=$?
        write_alert "autorun_soak_start_fail" "exit_code=$CODE"
        sleep $BACKOFF_SEC_ON_FAIL
        if [ "$ONCE" = "true" ]; then stop_executor_loop; exit $CODE; fi
        continue
    fi

    write_alert "autorun_soak_watch_start" "cfg=$SOAK_CFG interval_sec=$WATCH_INTERVAL_SEC"
    if ! $VENV_PYTHON tools/m6_watch.py "$SOAK_CFG" "$WATCH_INTERVAL_SEC"; then
        CODE=$?
        write_alert "autorun_soak_watch_end" "status=FAIL exit_code=$CODE"
        write_alert "autorun_soak_fail" "exit_code=$CODE cfg=$SOAK_CFG"
        $VENV_PYTHON tools/ops_pause.py on || true
        sleep $BACKOFF_SEC_ON_FAIL
        if [ "$ONCE" = "true" ]; then stop_executor_loop; exit $CODE; fi
        continue
    else
        write_alert "autorun_soak_watch_end" "status=PASS exit_code=0"
    fi

    if [ "$ONCE" = "true" ]; then stop_executor_loop; exit 0; fi
done

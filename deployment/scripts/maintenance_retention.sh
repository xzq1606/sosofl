#!/bin/bash
set -e

LOGS_KEEP_DAYS=${1:-14}
INCIDENTS_KEEP_DAYS=${2:-30}
MIN_FREE_GB=${3:-10}

write_alert() {
    local kind=$1
    local note=$2
    local ts_ms=$(date +%s%3N)
    local json="{\"ts_ms\": $ts_ms, \"kind\": \"$kind\", \"note\": \"$note\"}"
    echo "$json" >> reports/alerts.jsonl
}

# Check disk space
# Available space in KB
FREE_KB=$(df -k . | awk 'NR==2 {print $4}')
FREE_GB=$(echo "scale=2; $FREE_KB / 1024 / 1024" | bc)

if (( $(echo "$FREE_GB < $MIN_FREE_GB" | bc -l) )); then
    write_alert "low_disk" "free_gb=$FREE_GB min_gb=$MIN_FREE_GB"
    exit 12
fi

# Cleanup Logs
find logs -type f -mtime +$LOGS_KEEP_DAYS -delete

# Cleanup Incidents
if [ -d "reports/incidents" ]; then
    find reports/incidents -type d -mtime +$INCIDENTS_KEEP_DAYS -exec rm -rf {} +
fi

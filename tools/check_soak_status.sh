#!/usr/bin/env bash
set -euo pipefail

OUTPUT_DIR="${OUTPUT_DIR:-/var/lib/quant-sosofl/phase_e_current}"
RUNS_DIR="${OUTPUT_DIR%/}/acceptance_runs"
N="${1:-4}"
N="${N//$'\r'/}"

if ! [[ "$N" =~ ^[0-9]+$ ]]; then
  printf 'ERROR: N must be an integer, got: %q\n' "$N" >&2
  exit 2
fi

if [[ ! -d "$RUNS_DIR" ]]; then
  printf 'ERROR: acceptance_runs not found: %s\n' "$RUNS_DIR" >&2
  exit 2
fi

printf 'OUTPUT_DIR=%s\n' "$OUTPUT_DIR"
printf 'RUNS_DIR=%s\n' "$RUNS_DIR"
printf 'N=%s\n' "$N"
printf '\n'

mapfile -t runs < <(ls -1dt "$RUNS_DIR"/2026* 2>/dev/null | head -n "$N" || true)

if [[ "${#runs[@]}" -eq 0 ]]; then
  printf 'No acceptance runs found under %s\n' "$RUNS_DIR"
  exit 0
fi

printf '=== Recent %s Gate Results ===\n' "${#runs[@]}"
for run_path in "${runs[@]}"; do
  run_id="$(basename "$run_path")"
  log_path="$run_path/production_gate.log"
  report_path="$run_path/production_gate_report.json"

  printf -- '-- %s --\n' "$run_id"

  if [[ -f "$log_path" ]]; then
    grep -m1 '"order_error_count"' "$log_path" 2>/dev/null || printf 'order_error_count: N/A\n'
    grep -m1 '"dry_run"' "$log_path" 2>/dev/null || printf 'dry_run: N/A\n'
    grep -m1 '"stop_evidence_count"' "$log_path" 2>/dev/null || printf 'stop_evidence_count: N/A\n'
  else
    printf 'production_gate.log: missing\n'
  fi

  if [[ -f "$report_path" ]]; then
    grep -m1 '"ok"' "$report_path" 2>/dev/null || true
    grep -m1 '"profile"' "$report_path" 2>/dev/null || true
    grep -m1 '"failed"' "$report_path" 2>/dev/null || true
  else
    printf 'production_gate_report.json: missing\n'
  fi

  printf '\n'
done

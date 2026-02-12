$ErrorActionPreference = "Stop"

$env:PYTHONPATH = "E:\quant-sosofl"
$env:EXECUTOR_MODE = "dry_run"
$env:APPLY_EXECUTION_PLAN = "1"
$env:APPLY_PLAN_MIN_INTERVAL_SEC = "0"

python run_executor.py
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$outDir = $env:OUTPUT_DIR
if ([string]::IsNullOrWhiteSpace($outDir)) { $outDir = "reports" }
python -m tools.m9_execution_check --output-dir $outDir --max-age-sec 900 --require-apply --require-no-order-errors
exit $LASTEXITCODE

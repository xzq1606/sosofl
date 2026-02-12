$ErrorActionPreference = "Stop"

if (-not $env:BINANCE_API_KEY -or -not $env:BINANCE_API_SECRET) {
  throw "Missing BINANCE_API_KEY/BINANCE_API_SECRET in environment"
}

$env:PYTHONPATH = "E:\quant-sosofl"
$env:PIPELINE_CONFIG = "configs/daily_pipeline_testnet_live.json"
$env:SKIP_EXECUTOR_ON_PIPELINE = "1"

$env:BINANCE_TESTNET = "1"
$env:EXECUTOR_MODE = "live"
$env:APPLY_EXECUTION_PLAN = "1"

if (-not $env:CONFIRM_EXECUTE_PLAN -and -not $env:CONFIRM_LIVE) {
  throw "Refusing to run live without CONFIRM_EXECUTE_PLAN=1 (or CONFIRM_LIVE=1)"
}

python run_daily_pipeline.py
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
python -m tools.m6_soak_start
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
python run_executor_loop.py
exit $LASTEXITCODE

$ErrorActionPreference = "Stop"

$env:PYTHONPATH = "E:\quant-sosofl"
$env:PIPELINE_CONFIG = "configs/daily_pipeline_testnet_live_universe8.json"
$env:SKIP_EXECUTOR_ON_PIPELINE = "1"
$env:RISK_POLICY_PATH = "configs/risk_policy_universe8.json"

python run_daily_pipeline.py
python -m tools.m6_soak_start
python run_executor_loop.py

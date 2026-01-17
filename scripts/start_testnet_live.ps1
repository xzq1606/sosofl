$ErrorActionPreference = "Stop"

$env:PYTHONPATH = "E:\quant-sosofl"
$env:PIPELINE_CONFIG = "configs/daily_pipeline_testnet_live.json"
$env:SKIP_EXECUTOR_ON_PIPELINE = "1"

python run_daily_pipeline.py
python tools/m6_soak_start.py
python run_executor_loop.py

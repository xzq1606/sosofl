param(
  [switch]$DryRun
)

$ErrorActionPreference = "Stop"

$env:PYTHONPATH = "E:\quant-sosofl"

$env:LOOP_SECONDS = "15"
$env:MAX_LOOPS = "720"

if (-not $DryRun) {
  python -m tools.m6_soak_start
  Start-Process -FilePath "python" -ArgumentList "run_executor_loop.py" -WindowStyle Hidden
}

Write-Output "STARTED run_executor_loop.py (3h target). After ~3h, run:"
Write-Output "python -m tools.m6_soak_check configs/m6_acceptance.json"
Write-Output "python -m tools.production_gate"

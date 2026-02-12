$ErrorActionPreference = "Stop"

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Push-Location $repoRoot
try {
  $secretsPath = $env:BINANCE_SECRETS_FILE
  if (-not $secretsPath) { $secretsPath = Join-Path $PSScriptRoot "..\\secrets\\binance.json" }

  if ((-not $env:BINANCE_API_KEY -or -not $env:BINANCE_API_SECRET) -and (Test-Path $secretsPath)) {
    $obj = Get-Content $secretsPath -Raw | ConvertFrom-Json

    $apiKey = $obj.BINANCE_API_KEY
    if (-not $apiKey) { $apiKey = $obj.api_key }
    if (-not $apiKey) { $apiKey = $obj.key }

    $apiSecret = $obj.BINANCE_API_SECRET
    if (-not $apiSecret) { $apiSecret = $obj.api_secret }
    if (-not $apiSecret) { $apiSecret = $obj.secret }

    if ($apiKey -and $apiSecret) {
      $env:BINANCE_API_KEY = $apiKey
      $env:BINANCE_API_SECRET = $apiSecret
    }
  }

  if (-not $env:BINANCE_API_KEY -or -not $env:BINANCE_API_SECRET) {
    throw "Missing BINANCE_API_KEY/BINANCE_API_SECRET in environment (or via BINANCE_SECRETS_FILE / secrets/binance.json)"
  }

  $env:PYTHONPATH = $repoRoot
  $env:PIPELINE_CONFIG = "configs/daily_pipeline_testnet_live_universe8.json"
  $env:SKIP_EXECUTOR_ON_PIPELINE = "1"
  $env:RISK_POLICY_PATH = "configs/risk_policy_universe8_testnet.json"

  $env:BINANCE_TESTNET = "1"
  $env:EXECUTOR_MODE = "live"
  $env:APPLY_EXECUTION_PLAN = "1"
  if ($env:OS -eq "Windows_NT" -and -not $env:ALLOW_LOCAL_SOAK) { $env:ALLOW_LOCAL_SOAK = "1" }

  if (-not $env:CONFIRM_EXECUTE_PLAN -and -not $env:CONFIRM_LIVE) {
    throw "Refusing to run live without CONFIRM_EXECUTE_PLAN=1 (or CONFIRM_LIVE=1)"
  }

  python run_daily_pipeline.py
  if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
  python -m tools.m6_soak_start
  if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
  python run_executor_loop.py
  exit $LASTEXITCODE
}
finally {
  Pop-Location
}

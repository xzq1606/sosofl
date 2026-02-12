$ErrorActionPreference = "Stop"
$env:PYTHONPATH = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path

$secretsPath = Join-Path $PSScriptRoot "..\\secrets\\binance.json"
if (-not (Test-Path $secretsPath)) {
  throw "Missing secrets file: $secretsPath (recommended: set BINANCE_SECRETS_FILE to a path outside the repo, or set BINANCE_API_KEY/BINANCE_API_SECRET env vars)"
}

$obj = Get-Content $secretsPath -Raw | ConvertFrom-Json
if (-not $obj.BINANCE_API_KEY -and -not $obj.api_key -and -not $obj.key) {
  throw "secrets/binance.json must contain BINANCE_API_KEY (or api_key/key)"
}
if (-not $obj.BINANCE_API_SECRET -and -not $obj.api_secret -and -not $obj.secret) {
  throw "secrets/binance.json must contain BINANCE_API_SECRET (or api_secret/secret)"
}

$apiKey = $obj.BINANCE_API_KEY
if (-not $apiKey) { $apiKey = $obj.api_key }
if (-not $apiKey) { $apiKey = $obj.key }

$apiSecret = $obj.BINANCE_API_SECRET
if (-not $apiSecret) { $apiSecret = $obj.api_secret }
if (-not $apiSecret) { $apiSecret = $obj.secret }

if (-not $apiKey -or -not $apiSecret) {
  throw "secrets/binance.json must contain BINANCE_API_KEY and BINANCE_API_SECRET"
}

$env:BINANCE_API_KEY = $apiKey
$env:BINANCE_API_SECRET = $apiSecret
$env:BINANCE_TESTNET = "1"
$env:EXECUTOR_MODE = "live"
$env:REQUIRE_ACHIEVEMENT = "1"
$env:MAX_ACHIEVEMENT_BPS = $env:MAX_ACHIEVEMENT_BPS
if (-not $env:MAX_ACHIEVEMENT_BPS) { $env:MAX_ACHIEVEMENT_BPS = "300" }

$confirm = $env:CONFIRM_EXECUTE_PLAN
if (-not $confirm) { $confirm = $env:CONFIRM_LIVE }
if (-not $confirm) {
  throw "Refusing to run live without CONFIRM_EXECUTE_PLAN=1 (or CONFIRM_LIVE=1)"
}

python -m tools.testnet_live_smoke
exit $LASTEXITCODE

param(
  [switch]$BinanceOffline = $false
)

$ErrorActionPreference = "Stop"
$env:PYTHONPATH = "E:\quant-sosofl"

$cmd = @(
  "python",
  "-m",
  "tools.rolling_whitelist_gated_update",
  "--active-whitelist-csv",
  "configs/whitelists/universe_active.csv",
  "--acceptance",
  "configs/profitability_backtest_matrix_acceptance.json"
)

if ($BinanceOffline) {
  $cmd += "--binance-offline"
}

& $cmd[0] $cmd[1..($cmd.Length-1)]
exit $LASTEXITCODE

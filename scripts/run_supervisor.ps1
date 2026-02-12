param(
  [int]$FastGateMinutes = 10,
  [ValidateSet("2h","3h","24h")]
  [string]$SoakMode = "2h",
  [string]$SoakCfg = "",
  [string]$Profile = "",
  [int]$WatchIntervalSec = 60,
  [int]$BackoffSecOnFail = 300,
  [switch]$Quick,
  [switch]$Once
)

$ErrorActionPreference = "Stop"
$env:PYTHONPATH = "E:\quant-sosofl"
$env:ACCEPTANCE_PROFILE = $Profile
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$py = Join-Path $root ".venv\\Scripts\\python.exe"
if (-not (Test-Path $py)) { throw "missing_venv_python=$py" }

$args = @(
  "-m", "tools.supervisor",
  "--fast-gate-minutes", "$FastGateMinutes",
  "--watch-interval-sec", "$WatchIntervalSec",
  "--backoff-sec-on-fail", "$BackoffSecOnFail",
  "--soak-mode", "$SoakMode"
)
if ($SoakCfg) { $args += @("--soak-cfg", "$SoakCfg") }
if ($Quick) { $args += @("--quick") }
if ($Once) { $args += @("--once") }

& $py @args
exit $LASTEXITCODE

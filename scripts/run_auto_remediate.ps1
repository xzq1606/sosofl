param(
  [string]$Profile = "smoke",
  [int]$MinIntervalSec = 1800
)

$ErrorActionPreference = "Stop"
$env:PYTHONPATH = "E:\quant-sosofl"
$env:AUTO_REMEDIATE_PROFILE = $Profile
$env:AUTO_REMEDIATE_MIN_INTERVAL_SEC = "$MinIntervalSec"

$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$py = Join-Path $root ".venv\\Scripts\\python.exe"
if (-not (Test-Path $py)) { throw "missing_venv_python=$py" }

& $py -m tools.auto_remediate
exit $LASTEXITCODE

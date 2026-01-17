param()

$ErrorActionPreference = "Stop"
$env:PYTHONPATH = "E:\quant-sosofl"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$py = Join-Path $root ".venv\\Scripts\\python.exe"
if (-not (Test-Path $py)) { throw "missing_venv_python=$py" }

& $py "tools\\daily_status.py"
exit $LASTEXITCODE

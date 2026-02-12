$ErrorActionPreference = "Stop"

$env:PYTHONPATH = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
python -m tools.ops_pause off

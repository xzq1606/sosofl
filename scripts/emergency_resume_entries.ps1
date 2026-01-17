$ErrorActionPreference = "Stop"

$env:PYTHONPATH = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
python tools/ops_pause.py off


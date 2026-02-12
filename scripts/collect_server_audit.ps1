param(
  [string]$EnvFile = "/etc/quant-sosofl/env",
  [string]$Profile = "smoke",
  [switch]$IncludeQaCheck,
  [switch]$IncludeFastGateQuick,
  [switch]$IncludeProductionGate,
  [switch]$IncludeDailyStatus,
  [switch]$IncludeSystemLogs
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$py = Join-Path $root ".venv\\Scripts\\python.exe"
if (-not (Test-Path $py)) { throw "missing_venv_python=$py" }

$args = @(
  "-m", "tools.ops_audit_pack",
  "--repo-dir", "$root",
  "--env-file", "$EnvFile",
  "--profile", "$Profile"
)
if ($IncludeQaCheck) { $args += @("--include-qa-check") }
if ($IncludeFastGateQuick) { $args += @("--include-fast-gate-quick") }
if ($IncludeProductionGate) { $args += @("--include-production-gate") }
if ($IncludeDailyStatus) { $args += @("--include-daily-status") }
if ($IncludeSystemLogs) { $args += @("--include-system-logs") }

& $py @args
exit $LASTEXITCODE

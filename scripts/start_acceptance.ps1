param(
  [string]$Profile = "soak_2h",
  [int]$GateIntervalMinutes = 15,
  [ValidateSet("2h","3h","24h")]
  [string]$SoakMode = "2h",
  [int]$FastGateMinutes = 10,
  [string]$AutoRunTaskName = "QuantSoSoFl-AutoRun-24x7",
  [string]$GateTaskName = "QuantSoSoFl-FastGate-Periodic",
  [string]$Note = "",
  [switch]$DryRun
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$py = Join-Path $root ".venv\\Scripts\\python.exe"
if (-not (Test-Path $py)) { throw "missing_venv_python=$py" }

$env:PYTHONPATH = $root
$env:ACCEPTANCE_PROFILE = $Profile
$outDir = $env:OUTPUT_DIR
if ([string]::IsNullOrWhiteSpace($outDir)) { $outDir = "reports" }

$noteArg = $Note
if (-not $noteArg) { $noteArg = "start_acceptance" }

$profilePath = Join-Path $root ("configs\\profiles\\{0}.json" -f $Profile)
$fastGateQuick = $false
if (Test-Path $profilePath) {
  try {
    $prof = Get-Content $profilePath -Raw | ConvertFrom-Json
    if ($prof.fast_gate_quick) { $fastGateQuick = [bool]$prof.fast_gate_quick }
  } catch {}
}

if ($DryRun) {
  "DRY_RUN=1"
  "PROFILE=$Profile"
  "SOAK_MODE=$SoakMode"
  "FAST_GATE_MIN=$FastGateMinutes"
  "GATE_INTERVAL_MIN=$GateIntervalMinutes"
  "FAST_GATE_QUICK=$fastGateQuick"
  "AUTORUN_TASK=$AutoRunTaskName"
  "GATE_TASK=$GateTaskName"
  "REPLAY=./scripts/replay_acceptance_run.ps1 -RunId <run_id> -WorkingDirectory $root"
  exit 0
}

$runId = (& $py -m tools.acceptance_run_registry start --profile "$Profile" --note "$noteArg" --force-new).Trim()
if (-not $runId) { throw "failed to create run_id" }

& .\\scripts\\register_autorun_24x7_task.ps1 -TaskName $AutoRunTaskName -SoakMode $SoakMode -FastGateMinutes $FastGateMinutes -Profile $Profile -WorkingDirectory $root | Out-Null
if ($fastGateQuick) {
  & .\\scripts\\register_fast_gate_periodic_task.ps1 -TaskName $GateTaskName -IntervalMinutes $GateIntervalMinutes -Profile $Profile -Quick -WorkingDirectory $root | Out-Null
} else {
  & .\\scripts\\register_fast_gate_periodic_task.ps1 -TaskName $GateTaskName -IntervalMinutes $GateIntervalMinutes -Profile $Profile -WorkingDirectory $root | Out-Null
}

try { Start-ScheduledTask -TaskName $AutoRunTaskName } catch {}
try { Start-ScheduledTask -TaskName $GateTaskName } catch {}

"RUN_ID=$runId"
"RUN_DIR=$root\\$outDir\\acceptance_runs\\$runId"
"AUTORUN_TASK=$AutoRunTaskName"
"GATE_TASK=$GateTaskName"
"PROFILE=$Profile"
"SOAK_MODE=$SoakMode"
"GATE_INTERVAL_MIN=$GateIntervalMinutes"
"FAST_GATE_QUICK=$fastGateQuick"
"REPLAY=./scripts/replay_acceptance_run.ps1 -RunId $runId -WorkingDirectory $root"

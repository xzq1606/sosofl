param(
  [ValidateSet("supervisor","split")]
  [string]$Mode = "supervisor",
  [string]$WorkingDirectory = "",
  [string]$Profile = "smoke",
  [ValidateSet("2h","3h","24h")]
  [string]$SoakMode = "2h",
  [int]$FastGateMinutes = 10,
  [string]$DailyStatusAt = "09:05",
  [string]$MaintenanceAt = "03:30",
  [string]$SoakAt = "02:10"
)

$ErrorActionPreference = "Stop"

$wd = $WorkingDirectory
if (-not $wd) { $wd = Split-Path -Parent $PSScriptRoot }
$wd = (Resolve-Path $wd).Path

if ($Mode -eq "supervisor") {
  & "$wd\\scripts\\register_autorun_24x7_task.ps1" -SoakMode $SoakMode -FastGateMinutes $FastGateMinutes -Quick -Profile $Profile -WorkingDirectory $wd
  & "$wd\\scripts\\register_keepalive_task.ps1" -WorkingDirectory $wd -IntervalMinutes 5
  & "$wd\\scripts\\register_daily_status_task.ps1" -WorkingDirectory $wd -StartTime $DailyStatusAt
  & "$wd\\scripts\\register_maintenance_task.ps1" -WorkingDirectory $wd -StartTime $MaintenanceAt
  & "$wd\\scripts\\register_auto_remediate_task.ps1" -WorkingDirectory $wd -IntervalMinutes 30 -Profile $Profile -MinIntervalSec 1800
  Write-Output "REGISTERED release pipeline mode=supervisor profile=$Profile soak=$SoakMode fast_gate_min=$FastGateMinutes"
  exit 0
}

& "$wd\\scripts\\register_watchdog_task.ps1" -WorkingDirectory $wd -LoopSeconds 15 -CheckIntervalSec 30 -SnapshotStaleSec 180 -MaxRestartsPerHour 6
& "$wd\\scripts\\register_fast_gate_periodic_task.ps1" -WorkingDirectory $wd -IntervalMinutes $FastGateMinutes -Quick -Profile $Profile
& "$wd\\scripts\\register_m6_soak_task.ps1" -WorkingDirectory $wd -Mode $SoakMode -StartTime $SoakAt -Profile $Profile
& "$wd\\scripts\\register_daily_status_task.ps1" -WorkingDirectory $wd -StartTime $DailyStatusAt
& "$wd\\scripts\\register_maintenance_task.ps1" -WorkingDirectory $wd -StartTime $MaintenanceAt
& "$wd\\scripts\\register_auto_remediate_task.ps1" -WorkingDirectory $wd -IntervalMinutes 30 -Profile $Profile -MinIntervalSec 1800
Write-Output "REGISTERED release pipeline mode=split profile=$Profile soak=$SoakMode fast_gate_min=$FastGateMinutes"
exit 0

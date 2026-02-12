param(
  [string]$TaskName = "QuantSoSoFl-AutoRun-24x7",
  [ValidateSet("2h","3h","24h")]
  [string]$SoakMode = "2h",
  [int]$FastGateMinutes = 10,
  [switch]$Quick,
  [string]$Profile = "",
  [string]$WorkingDirectory = ""
)

$ErrorActionPreference = "Stop"

$wd = $WorkingDirectory
if (-not $wd) { $wd = Split-Path -Parent $PSScriptRoot }
$wd = (Resolve-Path $wd).Path

$ps = "$env:SystemRoot\\System32\\WindowsPowerShell\\v1.0\\powershell.exe"
$args = "-NoProfile -ExecutionPolicy Bypass -File `"$wd\\scripts\\run_supervisor.ps1`" -SoakMode $SoakMode -FastGateMinutes $FastGateMinutes"
if ($Quick) { $args += " -Quick" }
if ($Profile) { $args += " -Profile `"$Profile`"" }

$action = New-ScheduledTaskAction -Execute $ps -Argument $args -WorkingDirectory $wd
$trigger = New-ScheduledTaskTrigger -AtStartup
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -MultipleInstances IgnoreNew -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
try {
  if (Get-ScheduledTask -TaskName "QuantSoSoFl-ExecutorLoop-Watchdog" -ErrorAction SilentlyContinue) {
    Disable-ScheduledTask -TaskName "QuantSoSoFl-ExecutorLoop-Watchdog" | Out-Null
  }
} catch {}
Write-Output "REGISTERED $TaskName soak=$SoakMode fast_gate_min=$FastGateMinutes at startup"

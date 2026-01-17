param(
  [string]$TaskName = "QuantSoSoFl-FastGate-Periodic",
  [int]$IntervalMinutes = 10,
  [switch]$Quick,
  [string]$Profile = "",
  [string]$WorkingDirectory = ""
)

$ErrorActionPreference = "Stop"

$wd = $WorkingDirectory
if (-not $wd) { $wd = Split-Path -Parent $PSScriptRoot }
$wd = (Resolve-Path $wd).Path

$ps = "$env:SystemRoot\\System32\\WindowsPowerShell\\v1.0\\powershell.exe"
$args = "-NoProfile -ExecutionPolicy Bypass -File `"$wd\\scripts\\run_fast_gate.ps1`""
if ($Quick) { $args += " -Quick" }
if ($Profile) { $args += " -Profile `"$Profile`"" }

$action = New-ScheduledTaskAction -Execute $ps -Argument $args -WorkingDirectory $wd

$startAt = (Get-Date).AddMinutes(1)
$trigger = New-ScheduledTaskTrigger -Once -At $startAt -RepetitionInterval (New-TimeSpan -Minutes $IntervalMinutes) -RepetitionDuration (New-TimeSpan -Days 3650)
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -MultipleInstances IgnoreNew -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
Write-Output "REGISTERED $TaskName interval_min=$IntervalMinutes quick=$Quick"

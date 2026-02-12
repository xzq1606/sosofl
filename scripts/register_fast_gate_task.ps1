param(
  [string]$TaskName = "QuantSoSoFl-FastGate",
  [switch]$Quick,
  [string]$StartTime = "09:00",
  [string]$WorkingDirectory = "E:\\quant-sosofl"
)

$ErrorActionPreference = "Stop"

$ps = "$env:SystemRoot\\System32\\WindowsPowerShell\\v1.0\\powershell.exe"
$args = "-NoProfile -ExecutionPolicy Bypass -File `"$WorkingDirectory\\scripts\\run_fast_gate.ps1`""
if ($Quick) { $args += " -Quick" }

$action = New-ScheduledTaskAction -Execute $ps -Argument $args -WorkingDirectory $WorkingDirectory
$trigger = New-ScheduledTaskTrigger -Daily -At ([DateTime]::ParseExact($StartTime, "HH:mm", $null))
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
Write-Output "REGISTERED $TaskName quick=$Quick at $StartTime"


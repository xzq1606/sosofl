param(
  [string]$TaskName = "QuantSoSoFl-DailyStatus",
  [string]$WorkingDirectory = "E:\\quant-sosofl",
  [string]$StartTime = "09:05"
)

$ErrorActionPreference = "Stop"

$ps = "$env:SystemRoot\\System32\\WindowsPowerShell\\v1.0\\powershell.exe"
$args = "-NoProfile -ExecutionPolicy Bypass -File `"$WorkingDirectory\\scripts\\run_daily_status.ps1`""

$action = New-ScheduledTaskAction -Execute $ps -Argument $args -WorkingDirectory $WorkingDirectory
$trigger = New-ScheduledTaskTrigger -Daily -At ([DateTime]::ParseExact($StartTime, "HH:mm", $null))
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
Write-Output "REGISTERED $TaskName at $StartTime"


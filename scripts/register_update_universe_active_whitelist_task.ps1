param(
  [string]$TaskName = "QuantSoSoFl-UpdateUniverseActiveWhitelist",
  [string]$WorkingDirectory = "E:\\quant-sosofl",
  [string]$StartTime = "08:55",
  [ValidateSet("Sunday","Monday","Tuesday","Wednesday","Thursday","Friday","Saturday")]
  [string]$DayOfWeek = "Sunday"
)

$ErrorActionPreference = "Stop"

$ps = "$env:SystemRoot\\System32\\WindowsPowerShell\\v1.0\\powershell.exe"
$args = "-NoProfile -ExecutionPolicy Bypass -File `"$WorkingDirectory\\scripts\\update_universe_active_whitelist.ps1`""

$action = New-ScheduledTaskAction -Execute $ps -Argument $args -WorkingDirectory $WorkingDirectory
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek $DayOfWeek -At ([DateTime]::ParseExact($StartTime, "HH:mm", $null))
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
Write-Output "REGISTERED $TaskName at $DayOfWeek $StartTime"

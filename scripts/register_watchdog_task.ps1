param(
  [string]$TaskName = "QuantSoSoFl-ExecutorLoop-Watchdog",
  [string]$WorkingDirectory = "E:\\quant-sosofl"
)

$ErrorActionPreference = "Stop"

$ps = "$env:SystemRoot\\System32\\WindowsPowerShell\\v1.0\\powershell.exe"
$args = "-NoProfile -ExecutionPolicy Bypass -File `"$WorkingDirectory\\scripts\\watchdog_executor_loop.ps1`""

$action = New-ScheduledTaskAction -Execute $ps -Argument $args -WorkingDirectory $WorkingDirectory
$trigger = New-ScheduledTaskTrigger -AtStartup
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
Write-Output "REGISTERED $TaskName at startup"


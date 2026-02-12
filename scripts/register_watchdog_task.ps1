param(
  [string]$TaskName = "QuantSoSoFl-ExecutorLoop-Watchdog",
  [string]$WorkingDirectory = "E:\\quant-sosofl",
  [int]$LoopSeconds = 15,
  [int]$CheckIntervalSec = 30,
  [int]$MaxRestartsPerHour = 6,
  [int]$SnapshotStaleSec = 180
)

$ErrorActionPreference = "Stop"

$ps = "$env:SystemRoot\\System32\\WindowsPowerShell\\v1.0\\powershell.exe"
$args = @(
  "-NoProfile",
  "-ExecutionPolicy", "Bypass",
  "-File", "`"$WorkingDirectory\\scripts\\watchdog_executor_loop.ps1`"",
  "-LoopSeconds", "$LoopSeconds",
  "-CheckIntervalSec", "$CheckIntervalSec",
  "-MaxRestartsPerHour", "$MaxRestartsPerHour",
  "-SnapshotStaleSec", "$SnapshotStaleSec"
) -join " "

$action = New-ScheduledTaskAction -Execute $ps -Argument $args -WorkingDirectory $WorkingDirectory
$trigger = New-ScheduledTaskTrigger -AtStartup
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
Write-Output "REGISTERED $TaskName at startup"

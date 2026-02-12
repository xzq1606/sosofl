param(
  [string]$TaskName = "QuantSoSoFl-M6-Soak-AutoVerify",
  [ValidateSet("2h","3h","24h")]
  [string]$Mode = "2h",
  [string]$ScriptPath = "E:\\quant-sosofl\\scripts\\start_m6_soak_autoverify.ps1",
  [string]$WorkingDirectory = "E:\\quant-sosofl",
  [string]$StartTime = "02:10",
  [string]$Profile = ""
)

$ErrorActionPreference = "Stop"

$ps = "$env:SystemRoot\\System32\\WindowsPowerShell\\v1.0\\powershell.exe"
$argsList = @(
  "-NoProfile",
  "-ExecutionPolicy", "Bypass",
  "-File", "`"$ScriptPath`"",
  "-Mode", "$Mode"
)
if ($Profile) {
  $argsList += @("-Profile", "$Profile")
}
$args = $argsList -join " "

$action = New-ScheduledTaskAction -Execute $ps -Argument $args -WorkingDirectory $WorkingDirectory
$trigger = New-ScheduledTaskTrigger -Daily -At ([DateTime]::ParseExact($StartTime, "HH:mm", $null))
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
Write-Output "REGISTERED $TaskName mode=$Mode at $StartTime"

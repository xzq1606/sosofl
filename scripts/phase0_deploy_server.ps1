param(
  [string]$Server = "quant-sosofl-server",
  [string]$User = "root",
  [string]$KeyPath = "C:/Users/Sosofl/.ssh/sosof.pem",
  [string]$RemoteRepoDir = "/opt/quant-sosofl",
  [string]$EnvFile = "/etc/quant-sosofl/env",
  [string]$OutputDir = "/var/lib/quant-sosofl",
  [string]$BackupRoot = "/var/backups/quant-sosofl",
  [string]$ZipPath = "",
  [string]$Sha256SumPath = "",
  [switch]$VerifyRelease,
  [switch]$NoStartServices,
  [switch]$DryRun
)

$ErrorActionPreference = "Stop"

if ($KeyPath -eq "auto") { $KeyPath = "" }

function Invoke-Checked {
  param(
    [Parameter(Mandatory=$true)][string]$Exe,
    [Parameter(Mandatory=$true)][string[]]$Args
  )
  $line = $Exe + " " + ($Args -join " ")
  Write-Host $line
  if ($DryRun) { return }
  $out = & $Exe @Args 2>&1
  $rc = $LASTEXITCODE
  if ($out) { $out | ForEach-Object { $_ } }
  if ($rc -ne 0) { throw "Command failed: $line" }
}

function Invoke-Retry {
  param(
    [Parameter(Mandatory=$true)][string]$Exe,
    [Parameter(Mandatory=$true)][string[]]$Args,
    [int]$Attempts = 5,
    [int]$SleepSec = 5
  )
  for ($i = 1; $i -le $Attempts; $i++) {
    try {
      Invoke-Checked $Exe $Args
      return
    } catch {
      $msg = $_.Exception.Message
      if ($i -ge $Attempts) { throw }
      Write-Host "Retry $i/$Attempts failed: $msg"
      Start-Sleep -Seconds ([Math]::Min(30, $SleepSec * $i))
    }
  }
}

$zip = $ZipPath
if (-not $zip) {
  $zip = (python -m tools.package_repo)
  if (-not $zip) { throw "Failed to build repo package" }
  $zip = $zip.Trim()
}
if (-not (Test-Path -LiteralPath $zip)) { throw "Zip not found: $zip" }

if ($VerifyRelease -and (-not $Sha256SumPath)) { throw "VerifyRelease requires -Sha256SumPath <path-to-sha256sum.txt>" }
if ($VerifyRelease -and (-not (Test-Path -LiteralPath $Sha256SumPath))) { throw "Sha256SumPath not found: $Sha256SumPath" }

$ts = [int][double]::Parse((Get-Date -UFormat %s))
$remoteZip = "/tmp/quant-sosofl_deploy_$ts.zip"
$remoteSha = "/tmp/quant-sosofl_sha256sum_$ts.txt"
$target = $Server
if ($Server -notmatch ".+@.+" ) {
  $target = "$User@$Server"
}
$targetWithColon = "${target}:$remoteZip"
$sshArgsBase = @("-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new", "-o", "ConnectTimeout=8", "-o", "ConnectionAttempts=1", "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=2")
$scpArgsBase = @("-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new", "-o", "ConnectTimeout=8", "-o", "ConnectionAttempts=1")
if ($KeyPath) {
  $sshArgsBase = @("-i", $KeyPath) + $sshArgsBase
  $scpArgsBase = @("-i", $KeyPath) + $scpArgsBase
}

Invoke-Retry "ssh" ($sshArgsBase + @($target, "mkdir -p $BackupRoot/$ts && mkdir -p $RemoteRepoDir")) -Attempts 6 -SleepSec 5

Invoke-Retry "scp" ($scpArgsBase + @($zip, $targetWithColon)) -Attempts 6 -SleepSec 5
if ($VerifyRelease) {
  $targetShaWithColon = "${target}:$remoteSha"
  Invoke-Retry "scp" ($scpArgsBase + @($Sha256SumPath, $targetShaWithColon)) -Attempts 6 -SleepSec 5
}

$extractCmd = @'
set -euo pipefail
cd __REPO__
if command -v unzip >/dev/null 2>&1; then
  unzip -oq __ZIP__ -d __REPO__
else
  python3 - "__ZIP__" "__REPO__" <<'PY'
import os,sys,zipfile
z=sys.argv[1]; dst=sys.argv[2]
with zipfile.ZipFile(z,'r') as f:
  f.extractall(dst)
print('extracted')
PY
fi
'@
$extractCmd = $extractCmd.Replace("__REPO__", $RemoteRepoDir).Replace("__ZIP__", $remoteZip)

Invoke-Retry "ssh" ($sshArgsBase + @($target, $extractCmd)) -Attempts 6 -SleepSec 5

$startOpt = ""
if ($NoStartServices) { $startOpt = "--no-start" }

Invoke-Retry "ssh" ($sshArgsBase + @($target, "bash $RemoteRepoDir/deploy/bootstrap/bootstrap_linux.sh --repo $RemoteRepoDir --env-file $EnvFile --output-dir $OutputDir --backup-root $BackupRoot $startOpt")) -Attempts 4 -SleepSec 10

if ($VerifyRelease) {
  $verifyReleaseCmd = @'
set -euo pipefail
cd __REPO__
PY="__REPO__/.venv/bin/python"
if [ ! -x "$PY" ]; then PY="python3"; fi
"$PY" -m tools.release_verify --repo-dir __REPO__ --sha256sum __SHA__
'@
  $verifyReleaseCmd = $verifyReleaseCmd.Replace("__REPO__", $RemoteRepoDir).Replace("__SHA__", $remoteSha)
  Invoke-Retry "ssh" ($sshArgsBase + @($target, $verifyReleaseCmd)) -Attempts 4 -SleepSec 10
}

$verifyCmd = @'
set -euo pipefail
cd __REPO__
PY="__REPO__/.venv/bin/python"
if [ ! -x "$PY" ]; then PY="python3"; fi
"$PY" -m py_compile tools/binance_error_classify.py tools/binance_call_policy.py tools/soak_summary.py
'@
$verifyCmd = $verifyCmd.Replace("__REPO__", $RemoteRepoDir)
Invoke-Retry "ssh" ($sshArgsBase + @($target, $verifyCmd)) -Attempts 6 -SleepSec 5

$smokeCmd = @'
set -euo pipefail
cd __REPO__
set -a
source __ENV__
set +a
"__REPO__/.venv/bin/python" -m tools.production_gate --profile smoke
'@
$smokeCmd = $smokeCmd.Replace("__REPO__", $RemoteRepoDir).Replace("__ENV__", $EnvFile)
Invoke-Retry "ssh" ($sshArgsBase + @($target, $smokeCmd)) -Attempts 4 -SleepSec 10

Write-Host "PHASE0_DEPLOY OK: server=$Server repo=$RemoteRepoDir"

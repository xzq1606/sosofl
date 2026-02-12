param(
  [string]$ReleaseId = "",
  [string]$SshAlias = "quant-sosofl-server",
  [string]$KeyPath = "C:\\Users\\Sosofl\\.ssh\\sosof.pem",
  [string]$RemoteBase = "/opt/quant-sosofl_releases",
  [string]$RemoteCurrent = "/opt/quant-sosofl",
  [string]$RemoteOutputDir = "/var/lib/quant-sosofl/phase_e_current",
  [switch]$EnablePhaseeTimers,
  [switch]$SkipStop,
  [switch]$SkipStart
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if ([string]::IsNullOrWhiteSpace($ReleaseId)) {
  $ReleaseId = "sync_{0}" -f (Get-Date -Format "yyyyMMdd_HHmmss")
}

$artifactDir = Join-Path -Path "release_artifacts" -ChildPath $ReleaseId
New-Item -ItemType Directory -Force -Path $artifactDir | Out-Null

python -m tools.release_bundle --release-name $ReleaseId --mode runtime_phasee

$zipPath = Join-Path $artifactDir ("quant-sosofl_{0}.zip" -f $ReleaseId)
$shaPath = Join-Path $artifactDir "sha256sum.txt"
$buildInfoPath = Join-Path $artifactDir "build_info.json"

if (!(Test-Path $zipPath)) { throw "Missing $zipPath" }
if (!(Test-Path $shaPath)) { throw "Missing $shaPath" }
if (!(Test-Path $buildInfoPath)) { throw "Missing $buildInfoPath" }

$remoteDir = "{0}/{1}" -f $RemoteBase.TrimEnd("/"), $ReleaseId

ssh -i $KeyPath $SshAlias "mkdir -p $remoteDir"

scp -i $KeyPath $zipPath $shaPath $buildInfoPath "${SshAlias}:${remoteDir}/"

$localDeployLinux = Join-Path $PSScriptRoot "deploy_release_linux.sh"
if (!(Test-Path $localDeployLinux)) { throw "Missing $localDeployLinux" }
ssh -i $KeyPath $SshAlias "mkdir -p $RemoteCurrent/scripts/release"
scp -i $KeyPath $localDeployLinux "${SshAlias}:${RemoteCurrent}/scripts/release/deploy_release_linux.sh"
ssh -i $KeyPath $SshAlias "chmod +x $RemoteCurrent/scripts/release/deploy_release_linux.sh"

if (-not $SkipStop) {
  ssh -i $KeyPath $SshAlias "systemctl stop quant-sosofl-phasee-executor-loop.service || true"
  ssh -i $KeyPath $SshAlias "systemctl stop quant-sosofl-phasee-alert-notifier.timer quant-sosofl-phasee-auto-remediate.timer quant-sosofl-phasee-auto-upgrade.timer quant-sosofl-phasee-auto-rollback.timer quant-sosofl-phasee-capital-readiness.timer quant-sosofl-phasee-cost-deviation-report.timer quant-sosofl-phasee-daily-attribution.timer quant-sosofl-phasee-daily-gate.timer quant-sosofl-phasee-daily-status.timer quant-sosofl-phasee-error-budget.timer quant-sosofl-phasee-multi-symbol-evidence.timer quant-sosofl-phasee-official-alignment.timer quant-sosofl-phasee-overlay-calibration.timer quant-sosofl-phasee-pipeline-controller.timer quant-sosofl-phasee-plan-publish.timer quant-sosofl-phasee-production-gate.timer quant-sosofl-phasee-production-gate-evidence.timer quant-sosofl-phasee-profitability-soft-gate.timer quant-sosofl-phasee-status-snapshot.timer quant-sosofl-phasee-strategy-refresh.timer quant-sosofl-phasee-weekly-profit-review.timer || true"
}

$remoteZip = "{0}/quant-sosofl_{1}.zip" -f $remoteDir, $ReleaseId
$remoteSha = "{0}/sha256sum.txt" -f $remoteDir
$remoteBuild = "{0}/build_info.json" -f $remoteDir

$envPrefix = ""
if ($EnablePhaseeTimers) { $envPrefix = "ENABLE_PHASEE_TIMERS=1" }
if (-not $SkipStart) {
  if ([string]::IsNullOrWhiteSpace($envPrefix)) { $envPrefix = "START_PHASEE_TIMERS=1" }
  else { $envPrefix = "$envPrefix START_PHASEE_TIMERS=1" }
}
$deployCmd = "$envPrefix $RemoteCurrent/scripts/release/deploy_release_linux.sh $ReleaseId $remoteZip $remoteSha $remoteBuild"
ssh -i $KeyPath $SshAlias $deployCmd

if ($EnablePhaseeTimers) {
  $enableCmd = "systemctl daemon-reload && systemctl enable quant-sosofl-phasee-alert-notifier.timer quant-sosofl-phasee-auto-remediate.timer quant-sosofl-phasee-auto-upgrade.timer quant-sosofl-phasee-auto-rollback.timer quant-sosofl-phasee-capital-readiness.timer quant-sosofl-phasee-cost-deviation-report.timer quant-sosofl-phasee-daily-attribution.timer quant-sosofl-phasee-daily-gate.timer quant-sosofl-phasee-daily-status.timer quant-sosofl-phasee-error-budget.timer quant-sosofl-phasee-multi-symbol-evidence.timer quant-sosofl-phasee-official-alignment.timer quant-sosofl-phasee-overlay-calibration.timer quant-sosofl-phasee-pipeline-controller.timer quant-sosofl-phasee-production-gate.timer quant-sosofl-phasee-production-gate-evidence.timer quant-sosofl-phasee-profitability-soft-gate.timer quant-sosofl-phasee-status-snapshot.timer quant-sosofl-phasee-unattended-ops-check.timer quant-sosofl-phasee-weekly-profit-review.timer || true"
  ssh -i $KeyPath $SshAlias $enableCmd
}

if (-not $SkipStart) {
  ssh -i $KeyPath $SshAlias "systemctl start quant-sosofl-phasee-executor-loop.service || true"
  ssh -i $KeyPath $SshAlias "systemctl start quant-sosofl-phasee-alert-notifier.timer quant-sosofl-phasee-auto-remediate.timer quant-sosofl-phasee-auto-upgrade.timer quant-sosofl-phasee-auto-rollback.timer quant-sosofl-phasee-capital-readiness.timer quant-sosofl-phasee-cost-deviation-report.timer quant-sosofl-phasee-daily-attribution.timer quant-sosofl-phasee-daily-gate.timer quant-sosofl-phasee-daily-status.timer quant-sosofl-phasee-error-budget.timer quant-sosofl-phasee-multi-symbol-evidence.timer quant-sosofl-phasee-official-alignment.timer quant-sosofl-phasee-overlay-calibration.timer quant-sosofl-phasee-pipeline-controller.timer quant-sosofl-phasee-production-gate.timer quant-sosofl-phasee-production-gate-evidence.timer quant-sosofl-phasee-profitability-soft-gate.timer quant-sosofl-phasee-status-snapshot.timer quant-sosofl-phasee-unattended-ops-check.timer quant-sosofl-phasee-weekly-profit-review.timer || true"
}

$statCmd = "stat -c '%n %s %y' $RemoteOutputDir/healthcheck.json $RemoteOutputDir/executor_events.jsonl $RemoteOutputDir/live_pnl_snapshot.jsonl"
ssh -i $KeyPath $SshAlias $statCmd

$evidenceCmd = "test -x /opt/quant-sosofl/.venv/bin/python && cd /opt/quant-sosofl && mkdir -p $RemoteOutputDir/evidence/releases && /opt/quant-sosofl/.venv/bin/python -m tools.release_evidence --repo-dir /opt/quant-sosofl --release-id $ReleaseId --write $RemoteOutputDir/evidence/releases/release_evidence_${ReleaseId}.json || true"
ssh -i $KeyPath $SshAlias $evidenceCmd

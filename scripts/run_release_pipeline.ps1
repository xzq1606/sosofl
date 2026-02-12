param(
  [ValidateSet("smoke","prod","prod_strict")]
  [string]$Profile = "smoke",
  [ValidateSet("quick","smoke","2h","3h","24h")]
  [string]$Stage = "quick",
  [switch]$Bundle,
  [string]$BundleReleaseName = "",
  [switch]$ForceNewRun
)

$ErrorActionPreference = "Stop"

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$env:PYTHONPATH = $repoRoot

$outRoot = $env:OUTPUT_DIR
if (-not $outRoot) { $outRoot = "reports" }
$env:OUTPUT_DIR = $outRoot

$note = "run_release_pipeline stage=$Stage profile=$Profile"
$startArgs = @("-m","tools.acceptance_run_registry","start","--profile",$Profile,"--note",$note)
if ($ForceNewRun) { $startArgs += "--force-new" }
$runId = (& python @startArgs | Out-String).Trim()
if (-not $runId) { throw "Failed to create acceptance run id" }

if ($Bundle) {
  $releaseName = $BundleReleaseName
  if (-not $releaseName) {
    $releaseName = "bundle_${Profile}_${Stage}_" + (Get-Date -Format "yyyyMMdd_HHmmss")
  }
  $runDir = Join-Path $outRoot ("acceptance_runs\" + $runId)
  $bundleOut = Join-Path $runDir "release_bundle"
  python -m tools.release_bundle --release-name $releaseName --out-dir $bundleOut
  if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
  $payload = @{ release_name = $releaseName; out_dir = $bundleOut } | ConvertTo-Json -Compress
  python -m tools.acceptance_run_registry event release_bundle --note ("release=" + $releaseName) --json $payload
}

switch ($Stage) {
  "quick" {
    python -m tools.fast_gate --quick
    exit $LASTEXITCODE
  }
  "smoke" {
    python -m tools.preflight_gate --m6-cfg configs/m6_acceptance_smoke.json --profile $Profile
    exit $LASTEXITCODE
  }
  "2h" {
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts/start_m6_soak_autoverify.ps1 -Mode 2h -Profile $Profile
    exit $LASTEXITCODE
  }
  "3h" {
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts/start_m6_soak_autoverify.ps1 -Mode 3h -Profile $Profile
    exit $LASTEXITCODE
  }
  "24h" {
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts/start_m6_soak_autoverify.ps1 -Mode 24h -Profile $Profile
    exit $LASTEXITCODE
  }
}

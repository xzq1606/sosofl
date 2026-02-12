param(
  [switch]$Quick,
  [string]$Profile = ""
)

$ErrorActionPreference = "Stop"
$env:PYTHONPATH = "E:\quant-sosofl"
$env:PYTHONUNBUFFERED = "1"
$env:ACCEPTANCE_PROFILE = $Profile
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$py = Join-Path $root ".venv\\Scripts\\python.exe"
if (-not (Test-Path $py)) { throw "missing_venv_python=$py" }
$outDir = $env:OUTPUT_DIR
if ([string]::IsNullOrWhiteSpace($outDir)) { $outDir = "reports" }

New-Item -ItemType Directory -Path "logs" -Force | Out-Null
New-Item -ItemType Directory -Path $outDir -Force | Out-Null

$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$logPath = "logs\\fast_gate_${stamp}.log"

Start-Transcript -Path $logPath -Append | Out-Null

$args = @("-m", "tools.fast_gate")
if ($Quick) { $args += "--quick" }

& $py @args
$code = $LASTEXITCODE

Stop-Transcript | Out-Null

try {
  $runId = ""
  $statePath = Join-Path (Get-Location) (Join-Path $outDir "acceptance_state.json")
  if (Test-Path $statePath) {
    try { $st = Get-Content $statePath -Raw | ConvertFrom-Json } catch { $st = $null }
    if ($st -and $st.current_run_id) { $runId = [string]$st.current_run_id }
  }
  if ($runId) {
    $runDir = Join-Path (Get-Location) (Join-Path (Join-Path $outDir "acceptance_runs") $runId)
    New-Item -ItemType Directory -Path $runDir -Force | Out-Null
    Copy-Item -Path $logPath -Destination (Join-Path $runDir (Split-Path -Leaf $logPath)) -Force -ErrorAction SilentlyContinue
    $fgSummary = @{ ts_ms = [int64]([DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()); run_id = $runId; kind = "fast_gate"; status = ($(if ($code -eq 0) { "PASS" } else { "FAIL" })); exit_code = $code; quick = [bool]$Quick; log = $logPath }
    $fgSummaryPath = Join-Path $runDir ("fast_gate_summary_{0}.json" -f $stamp)
    $fgSummary | ConvertTo-Json -Depth 10 | Set-Content -Path $fgSummaryPath -Encoding UTF8
  }
  $obj = @{ ts_ms = [int64]([DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()); run_id = ($(if ($runId) { $runId } else { $null })); kind = "fast_gate"; status = ($(if ($code -eq 0) { "PASS" } else { "FAIL" })); exit_code = $code; quick = [bool]$Quick; log = $logPath }
  [System.IO.File]::AppendAllText((Join-Path (Get-Location) (Join-Path $outDir "alerts.jsonl")), ((ConvertTo-Json $obj -Compress) + "`n"), [System.Text.Encoding]::UTF8)
  Start-Sleep -Milliseconds 200
} catch {}

exit $code

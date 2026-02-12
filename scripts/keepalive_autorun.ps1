param(
  [string]$AutoRunTaskName = "QuantSoSoFl-AutoRun-24x7"
)

$ErrorActionPreference = "SilentlyContinue"
$outDir = $env:OUTPUT_DIR
if ([string]::IsNullOrWhiteSpace($outDir)) { $outDir = "reports" }

function Append-Alert($kind, $note) {
  try {
    New-Item -ItemType Directory -Path $outDir -Force | Out-Null
    $obj = @{ ts_ms = [int64]([DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()); kind = $kind; note = $note }
    [System.IO.File]::AppendAllText((Join-Path (Get-Location) (Join-Path $outDir "alerts.jsonl")), ((ConvertTo-Json $obj -Compress) + "`n"), [System.Text.Encoding]::UTF8)
  } catch {}
}

$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$procs = @(Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -like '*-m tools.supervisor*' })
if ($procs.Count -gt 0) { exit 0 }

try {
  Start-ScheduledTask -TaskName $AutoRunTaskName | Out-Null
  Append-Alert "keepalive_start_autorun" ("task=" + $AutoRunTaskName)
} catch {
  Append-Alert "keepalive_start_autorun_fail" ($_.Exception.Message)
}

exit 0

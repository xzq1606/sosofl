param(
  [int]$LoopSeconds = 15,
  [int]$CheckIntervalSec = 30,
  [int]$MaxRestartsPerHour = 6,
  [int]$SnapshotStaleSec = 180
)

$ErrorActionPreference = "Stop"
$env:PYTHONPATH = "E:\quant-sosofl"
$root = "E:\quant-sosofl"
Set-Location $root
$outDir = $env:OUTPUT_DIR
if ([string]::IsNullOrWhiteSpace($outDir)) { $outDir = "reports" }
$py = Join-Path $root ".venv\\Scripts\\python.exe"
if (-not (Test-Path $py)) {
  Write-AlertJsonl "missing_venv_python" $py
  exit 13
}
$mutex = New-Object System.Threading.Mutex($false, "Global\QuantSoSoFl-Watchdog")
try {
  $acquired = $mutex.WaitOne(0)
} catch [System.Threading.AbandonedMutexException] {
  $acquired = $true
}
if (-not $acquired) { exit 0 }

function Write-AlertJsonl($kind, $note) {
  try {
    New-Item -ItemType Directory -Path $outDir -Force | Out-Null
    $obj = @{ ts_ms = [int64]([DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()); kind = $kind; note = $note }
    [System.IO.File]::AppendAllText((Join-Path (Get-Location) (Join-Path $outDir "alerts.jsonl")), ((ConvertTo-Json $obj -Compress) + "`n"), [System.Text.Encoding]::UTF8)
  } catch {}
}

$restartTimes = @()

function Get-LastSnapshotTsMs() {
  try {
    $p = Join-Path (Get-Location) (Join-Path $outDir "live_pnl_snapshot.jsonl")
    if (-not (Test-Path $p)) { return $null }
    $lines = Get-Content -Path $p -Encoding UTF8 -Tail 50
    for ($i = $lines.Count - 1; $i -ge 0; $i--) {
      $ln = ($lines[$i] + "").Trim()
      if ($ln.Length -eq 0) { continue }
      $obj = $ln | ConvertFrom-Json
      if ($null -ne $obj -and $null -ne $obj.ts_ms) { return [int64]$obj.ts_ms }
    }
    return $null
  } catch {
    return $null
  }
}

while ($true) {
  $procs = @(Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -like '*run_executor_loop.py*' })
  $nowMs = [int64]([DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds())
  $lastTsMs = Get-LastSnapshotTsMs
  if ($procs.Count -gt 0 -and $null -ne $lastTsMs) {
    $ageMs = $nowMs - $lastTsMs
    if ($ageMs -gt ([int64]$SnapshotStaleSec * 1000)) {
      foreach ($p in $procs) {
        try {
          Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
          Write-AlertJsonl "watchdog_killed_stale_loop" ("age_ms=" + $ageMs + " cap_ms=" + ([int64]$SnapshotStaleSec * 1000))
        } catch {}
      }
      $procs = @()
    }
  }
  if ($procs.Count -eq 0) {
    $env:LOOP_SECONDS = "$LoopSeconds"
    $env:MAX_LOOPS = "0"
    $loop = Join-Path $root "run_executor_loop.py"
    Start-Process -FilePath $py -ArgumentList $loop -WorkingDirectory $root -WindowStyle Hidden | Out-Null
    $restartTimes += (Get-Date)
    Write-AlertJsonl "watchdog_restart" ("loop_seconds=" + $LoopSeconds)
  }

  $cutoff = (Get-Date).AddHours(-1)
  $restartTimes = @($restartTimes | Where-Object { $_ -ge $cutoff })
  if ($restartTimes.Count -ge $MaxRestartsPerHour) {
    Write-AlertJsonl "watchdog_too_many_restarts" ("count=" + $restartTimes.Count + " per_hour=" + $MaxRestartsPerHour)
    try { & $py -m tools.ops_pause on | Out-Null } catch {}
  }

  Start-Sleep -Seconds ([Math]::Max(5, $CheckIntervalSec))
}

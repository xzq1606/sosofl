param(
  [int]$FastGateMinutes = 10,
  [ValidateSet("2h","3h","24h")]
  [string]$SoakMode = "2h",
  [string]$SoakCfg = "",
  [int]$WatchIntervalSec = 60,
  [int]$BackoffSecOnFail = 300,
  [switch]$Once
)

$ErrorActionPreference = "Stop"
$env:PYTHONPATH = "E:\quant-sosofl"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$outDir = $env:OUTPUT_DIR
if ([string]::IsNullOrWhiteSpace($outDir)) { $outDir = "reports" }

function Write-AlertJsonl($kind, $note) {
  try {
    New-Item -ItemType Directory -Path $outDir -Force | Out-Null
    $obj = @{ ts_ms = [int64]([DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()); kind = $kind; note = $note }
    [System.IO.File]::AppendAllText((Join-Path (Get-Location) (Join-Path $outDir "alerts.jsonl")), ((ConvertTo-Json $obj -Compress) + "`n"), [System.Text.Encoding]::UTF8)
  } catch {}
}

$py = Join-Path $root ".venv\\Scripts\\python.exe"
if (-not (Test-Path $py)) {
  Write-AlertJsonl "missing_venv_python" $py
  exit 13
}
$mutex = New-Object System.Threading.Mutex($false, "Global\QuantSoSoFl-AutoRun")
try {
  $acquired = $mutex.WaitOne(0)
} catch [System.Threading.AbandonedMutexException] {
  $acquired = $true
}
if (-not $acquired) { exit 0 }

$script:executorPid = $null

function Ensure-ExecutorLoop() {
  try {
    if ($script:executorPid) {
      $p = Get-Process -Id $script:executorPid -ErrorAction SilentlyContinue
      if ($p) { return }
    }
  } catch {}
  try {
    $procs = @(Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -like '*run_executor_loop.py*' })
    if ($procs.Count -gt 0) {
      $venv = @($procs | Where-Object { $_.CommandLine -like '*\\.venv\\Scripts\\python.exe*' -or $_.CommandLine -like '*\\.venv/Scripts/python.exe*' })
      $pick = if ($venv.Count -gt 0) { $venv[0] } else { $procs[0] }
      $script:executorPid = $pick.ProcessId
      Write-AlertJsonl "executor_loop_adopted" ("pid=" + $script:executorPid)
      return
    }
  } catch {}
  try {
    $loop = Join-Path $root "run_executor_loop.py"
    $p = Start-Process -FilePath $py -ArgumentList $loop -WorkingDirectory $root -WindowStyle Hidden -PassThru
    $script:executorPid = $p.Id
    Write-AlertJsonl "executor_loop_started" ("pid=" + $script:executorPid)
  } catch {
    Write-AlertJsonl "executor_loop_start_fail" ($_.Exception.Message)
    throw
  }
}

function Stop-ExecutorLoop() {
  try {
    if ($script:executorPid) {
      Stop-Process -Id $script:executorPid -Force -ErrorAction SilentlyContinue
    }
  } catch {}
}

switch ($SoakMode) {
  "2h"  { if (-not $SoakCfg) { $SoakCfg = "configs\\m6_acceptance_2h.json" } }
  "3h"  { if (-not $SoakCfg) { $SoakCfg = "configs\\m6_acceptance.json" } }
  "24h" { if (-not $SoakCfg) { $SoakCfg = "configs\\m6_acceptance_24h.json" } }
}

$nextFastGate = Get-Date

while ($true) {
  Ensure-ExecutorLoop

  if ((Get-Date) -ge $nextFastGate) {
    try {
      Write-AlertJsonl "autorun_fast_gate_start" ("quick=true next_minutes=" + [Math]::Max(1, $FastGateMinutes))
      try { & $py -m tools.ops_pause off | Out-Null } catch {}
      powershell -NoProfile -ExecutionPolicy Bypass -File scripts\\run_fast_gate.ps1 -Quick | Out-Null
      if ($LASTEXITCODE -ne 0) {
        Write-AlertJsonl "autorun_fast_gate_end" ("status=FAIL exit_code=" + $LASTEXITCODE)
        Write-AlertJsonl "autorun_fast_gate_fail" ("exit_code=" + $LASTEXITCODE)
        try { & $py -m tools.ops_pause on | Out-Null } catch {}
      } else {
        Write-AlertJsonl "autorun_fast_gate_end" "status=PASS exit_code=0"
        try { & $py -m tools.ops_pause off | Out-Null } catch {}
      }
    } catch {
      Write-AlertJsonl "autorun_fast_gate_exception" ($_.Exception.Message)
      try { & $py -m tools.ops_pause on | Out-Null } catch {}
    }
    $nextFastGate = (Get-Date).AddMinutes([Math]::Max(1, $FastGateMinutes))
  }

  try {
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\\maintenance_retention.ps1 | Out-Null
    if ($LASTEXITCODE -ne 0) {
      Write-AlertJsonl "autorun_maintenance_fail" ("exit_code=" + $LASTEXITCODE)
      Start-Sleep -Seconds ([Math]::Max(30, $BackoffSecOnFail))
      if ($Once) { Stop-ExecutorLoop; exit $LASTEXITCODE }
      continue
    }
  } catch {}

  try {
    Write-AlertJsonl "autorun_soak_start" ("cfg=" + $SoakCfg)
    & $py -m tools.m6_soak_start | Out-Null
    if ($LASTEXITCODE -ne 0) {
      Write-AlertJsonl "autorun_soak_start_fail" ("exit_code=" + $LASTEXITCODE)
      Start-Sleep -Seconds ([Math]::Max(30, $BackoffSecOnFail))
      if ($Once) { Stop-ExecutorLoop; exit $LASTEXITCODE }
      continue
    }

    Write-AlertJsonl "autorun_soak_watch_start" ("cfg=" + $SoakCfg + " interval_sec=" + $WatchIntervalSec)
    & $py -m tools.m6_watch $SoakCfg $WatchIntervalSec | Out-Null
    $code = $LASTEXITCODE
    if ($code -ne 0) {
      Write-AlertJsonl "autorun_soak_watch_end" ("status=FAIL exit_code=" + $code)
      Write-AlertJsonl "autorun_soak_fail" ("exit_code=" + $code + " cfg=" + $SoakCfg)
      try { & $py -m tools.ops_pause on | Out-Null } catch {}
      Start-Sleep -Seconds ([Math]::Max(30, $BackoffSecOnFail))
      if ($Once) { Stop-ExecutorLoop; exit $code }
      continue
    }
    Write-AlertJsonl "autorun_soak_watch_end" "status=PASS exit_code=0"
  } catch {
    Write-AlertJsonl "autorun_soak_exception" ($_.Exception.Message)
    try { & $py -m tools.ops_pause on | Out-Null } catch {}
    Start-Sleep -Seconds ([Math]::Max(30, $BackoffSecOnFail))
    if ($Once) { Stop-ExecutorLoop; exit 1 }
    continue
  }

  if ($Once) { Stop-ExecutorLoop; exit 0 }
}

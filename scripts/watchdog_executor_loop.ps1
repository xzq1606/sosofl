param(
  [int]$LoopSeconds = 15,
  [int]$CheckIntervalSec = 30,
  [int]$MaxRestartsPerHour = 6
)

$ErrorActionPreference = "Stop"
$env:PYTHONPATH = "E:\quant-sosofl"
$root = "E:\quant-sosofl"
Set-Location $root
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
    New-Item -ItemType Directory -Path "reports" -Force | Out-Null
    $obj = @{ ts_ms = [int64]([DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()); kind = $kind; note = $note }
    [System.IO.File]::AppendAllText((Join-Path (Get-Location) "reports\\alerts.jsonl"), ((ConvertTo-Json $obj -Compress) + "`n"), [System.Text.Encoding]::UTF8)
  } catch {}
}

$restartTimes = @()

while ($true) {
  $procs = @(Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -like '*run_executor_loop.py*' })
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
    try { & $py "tools\\ops_pause.py" on | Out-Null } catch {}
  }

  Start-Sleep -Seconds ([Math]::Max(5, $CheckIntervalSec))
}

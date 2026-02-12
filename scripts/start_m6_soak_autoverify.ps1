param(
  [ValidateSet("2h","3h","24h")]
  [string]$Mode = "3h",
  [string]$Cfg = "",
  [int]$WatchIntervalSec = 60,
  [string]$Profile = ""
)

$ErrorActionPreference = "Stop"
$env:PYTHONPATH = "E:\quant-sosofl"
$env:ACCEPTANCE_PROFILE = $Profile

switch ($Mode) {
  "2h"   { $env:LOOP_SECONDS = "15"; $env:MAX_LOOPS = "480"; if (-not $Cfg) { $Cfg = "configs/m6_acceptance_2h.json" } }
  "3h"   { $env:LOOP_SECONDS = "15"; $env:MAX_LOOPS = "720"; if (-not $Cfg) { $Cfg = "configs/m6_acceptance.json" } }
  "24h"  { $env:LOOP_SECONDS = "15"; $env:MAX_LOOPS = "5760"; if (-not $Cfg) { $Cfg = "configs/m6_acceptance_24h.json" } }
}

python -m tools.m6_soak_start --reset
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

New-Item -ItemType Directory -Path "logs" -Force | Out-Null
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$logPath = "logs\\m6_soak_${Mode}_${stamp}.log"

try { $loopSeconds = [int]$env:LOOP_SECONDS } catch { $loopSeconds = 15 }
$p = Start-Process -FilePath "powershell" -ArgumentList @(
  "-ExecutionPolicy", "Bypass",
  "-File", "scripts/watchdog_executor_loop.ps1",
  "-LoopSeconds", "$loopSeconds"
) -WindowStyle Hidden -PassThru

Start-Transcript -Path $logPath -Append | Out-Null
if ($Profile) {
  python -m tools.m6_watch $Cfg $WatchIntervalSec --profile $Profile
} else {
  python -m tools.m6_watch $Cfg $WatchIntervalSec
}
if ($LASTEXITCODE -ne 0) { Stop-Transcript | Out-Null; try { if ($p -and (!$p.HasExited)) { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue } } catch {}; try { @(Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -like '*run_executor_loop.py*' }) | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue } } catch {}; exit $LASTEXITCODE }
python run_executor.py
if ($LASTEXITCODE -ne 0) { Stop-Transcript | Out-Null; try { if ($p -and (!$p.HasExited)) { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue } } catch {}; try { @(Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -like '*run_executor_loop.py*' }) | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue } } catch {}; exit $LASTEXITCODE }
Start-Sleep -Seconds 10
python run_executor.py
if ($LASTEXITCODE -ne 0) { Stop-Transcript | Out-Null; try { if ($p -and (!$p.HasExited)) { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue } } catch {}; try { @(Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -like '*run_executor_loop.py*' }) | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue } } catch {}; exit $LASTEXITCODE }
Stop-Transcript | Out-Null

try {
  if ($p -and (!$p.HasExited)) { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue }
} catch {}
try { @(Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -like '*run_executor_loop.py*' }) | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue } } catch {}

param(
  [string]$Cfg = "configs/m6_acceptance_2h.json",
  [int]$LoopSeconds = 15,
  [int]$MaxLoops = 480,
  [int]$WatchIntervalSec = 60
)

$ErrorActionPreference = "Stop"
$env:PYTHONPATH = "E:\quant-sosofl"

python tools/m6_soak_start.py
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$env:LOOP_SECONDS = "$LoopSeconds"
$env:MAX_LOOPS = "$MaxLoops"

New-Item -ItemType Directory -Path "logs" -Force | Out-Null
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$logPath = "logs\\m6_soak_2h_${stamp}.log"

$p = Start-Process -FilePath "python" -ArgumentList "run_executor_loop.py" -WindowStyle Hidden -PassThru

Start-Transcript -Path $logPath -Append | Out-Null
python tools/m6_watch.py $Cfg $WatchIntervalSec
if ($LASTEXITCODE -ne 0) { Stop-Transcript | Out-Null; try { if (!$p.HasExited) { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue } } catch {}; exit $LASTEXITCODE }
python run_executor.py
if ($LASTEXITCODE -ne 0) { Stop-Transcript | Out-Null; try { if (!$p.HasExited) { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue } } catch {}; exit $LASTEXITCODE }
Start-Sleep -Seconds 10
python run_executor.py
if ($LASTEXITCODE -ne 0) { Stop-Transcript | Out-Null; try { if (!$p.HasExited) { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue } } catch {}; exit $LASTEXITCODE }
Stop-Transcript | Out-Null

try {
  if (!$p.HasExited) { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue }
} catch {}

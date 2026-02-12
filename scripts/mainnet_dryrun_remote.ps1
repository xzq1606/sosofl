param(
  [ValidateSet("help","tail","stats","proc","start","restart")]
  [string]$Action = "help",
  [string]$RemoteHost = "quant-sosofl-server",
  [string]$User = "root",
  [string]$KeyPath = "$HOME\.ssh\sosof.pem",
  [string]$ProjectDir = "/opt/quant-sosofl",
  [switch]$DryRun
)

$ErrorActionPreference = "Stop"

if ($KeyPath -eq "auto") { $KeyPath = "" }

$target = $RemoteHost
if ($RemoteHost -notmatch ".+@.+" ) {
  $target = "$User@$RemoteHost"
}

function Invoke-Remote([string]$RemoteCommand) {
  if ($DryRun) {
    if ($KeyPath) {
      ('ssh -i "{0}" {1} "{2}"' -f $KeyPath, $target, $RemoteCommand)
    } else {
      ('ssh {0} "{1}"' -f $target, $RemoteCommand)
    }
    return
  }
  $args = @()
  if ($KeyPath) { $args += @("-i", $KeyPath) }
  $args += @($target, $RemoteCommand)
  & ssh @args
  $code = $LASTEXITCODE
  if ($code -ne 0) { exit $code }
}

if ($Action -eq "help") {
  "USAGE:"
  "  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\\mainnet_dryrun_remote.ps1 -Action <help|tail|stats|proc|start|restart> -KeyPath <pem_or_empty> -RemoteHost <host_or_alias> [-DryRun]"
  ""
  "EXAMPLES:"
  "  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\\mainnet_dryrun_remote.ps1 -Action tail -KeyPath C:\\Users\\Sosofl\\.ssh\\sosof.pem"
  "  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\\mainnet_dryrun_remote.ps1 -Action proc -KeyPath C:\\Users\\Sosofl\\.ssh\\sosof.pem"
  "  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\\mainnet_dryrun_remote.ps1 -Action restart -KeyPath C:\\Users\\Sosofl\\.ssh\\sosof.pem"
  "  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\\mainnet_dryrun_remote.ps1 -Action tail -KeyPath auto -RemoteHost quant-sosofl-server"
  ""
  "ONE-LINERS (PowerShell copy/paste friendly):"
  if ($KeyPath) {
    ('  ssh -i "{0}" {1} "tail -f {2}/reports_mainnet/dryrun.log"' -f $KeyPath, $target, $ProjectDir)
    ('  ssh -i "{0}" {1} "cd {2}; wc -l reports_mainnet/*.jsonl 2>/dev/null; tail -3 reports_mainnet/live_pnl_snapshot.jsonl 2>/dev/null"' -f $KeyPath, $target, $ProjectDir)
    ('  ssh -i "{0}" {1} "pgrep -af run_mainnet_dryrun.sh || ps aux | grep ''[r]un_mainnet_dryrun.sh'' || true"' -f $KeyPath, $target)
  } else {
    ('  ssh {0} "tail -f {1}/reports_mainnet/dryrun.log"' -f $target, $ProjectDir)
    ('  ssh {0} "cd {1}; wc -l reports_mainnet/*.jsonl 2>/dev/null; tail -3 reports_mainnet/live_pnl_snapshot.jsonl 2>/dev/null"' -f $target, $ProjectDir)
    ('  ssh {0} "pgrep -af run_mainnet_dryrun.sh || ps aux | grep ''[r]un_mainnet_dryrun.sh'' || true"' -f $target)
  }
  exit 0
}

switch ($Action) {
  "tail" {
    Invoke-Remote ("tail -f {0}/reports_mainnet/dryrun.log" -f $ProjectDir)
  }
  "stats" {
    Invoke-Remote ("cd {0}; wc -l reports_mainnet/*.jsonl 2>/dev/null; tail -3 reports_mainnet/live_pnl_snapshot.jsonl 2>/dev/null" -f $ProjectDir)
  }
  "proc" {
    Invoke-Remote ("pgrep -af run_mainnet_dryrun.sh || ps aux | grep '[r]un_mainnet_dryrun.sh' || true")
  }
  "start" {
    $cmd = 'cd {0}; sed -i ''s/\r$//'' scripts/run_mainnet_dryrun.sh; chmod +x scripts/run_mainnet_dryrun.sh; nohup bash scripts/run_mainnet_dryrun.sh >/dev/null 2>&1 & sleep 2; pgrep -af run_mainnet_dryrun.sh || true; tail -8 reports_mainnet/dryrun.log 2>/dev/null'
    Invoke-Remote ($cmd -f $ProjectDir)
  }
  "restart" {
    $cmd = 'cd {0}; sed -i ''s/\r$//'' scripts/run_mainnet_dryrun.sh; chmod +x scripts/run_mainnet_dryrun.sh; pkill -f ''scripts/run_mainnet_dryrun.sh'' 2>/dev/null || true; nohup bash scripts/run_mainnet_dryrun.sh >/dev/null 2>&1 & sleep 2; pgrep -af run_mainnet_dryrun.sh || true; tail -8 reports_mainnet/dryrun.log 2>/dev/null'
    Invoke-Remote ($cmd -f $ProjectDir)
  }
}

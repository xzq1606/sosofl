param(
  [ValidateSet("help","status","wait","gate","open","rollback")]
  [string]$Action = "status",
  [string]$RemoteHost = "quant-sosofl-server",
  [string]$User = "root",
  [string]$KeyPath = "$HOME\.ssh\sosof.pem",
  [string]$ProjectDir = "/opt/quant-sosofl",
  [string]$OutputDir = "/var/lib/quant-sosofl/phase_e_current",
  [string]$Profile = "rollout_15k",
  [int]$PollSeconds = 300,
  [int]$TimeoutMinutes = 1440,
  [string]$OpenNote = "m14_pass_open",
  [string]$RollbackNote = "manual_rollback",
  [switch]$DryRun
)

$ErrorActionPreference = "Stop"

if ($KeyPath -eq "auto") { $KeyPath = "" }

$target = $RemoteHost
if ($RemoteHost -notmatch ".+@.+" ) {
  $target = "$User@$RemoteHost"
}

function Invoke-Remote([string]$RemoteCommand) {
  $cmdNorm = ($RemoteCommand -replace "`r`n", "`n") -replace "`r", ""
  if ($DryRun) {
    if ($KeyPath) {
      ('ssh -i "{0}" {1} "{2}"' -f $KeyPath, $target, $cmdNorm)
    } else {
      ('ssh {0} "{1}"' -f $target, $cmdNorm)
    }
    return $null
  }
  $args = @()
  if ($KeyPath) { $args += @("-i", $KeyPath) }
  $args += @($target, $cmdNorm)
  $out = & ssh @args
  $code = $LASTEXITCODE
  if ($code -ne 0) { throw "remote_exit_code=$code" }
  return $out
}

function Invoke-RemotePy([string]$PyCode) {
  $remoteCmd = "cd $ProjectDir && /opt/quant-sosofl/.venv/bin/python -"
  if ($DryRun) {
    if ($KeyPath) {
      ('ssh -T -i "{0}" {1} "{2}" <(python_stdin)' -f $KeyPath, $target, $remoteCmd)
    } else {
      ('ssh -T {0} "{1}" <(python_stdin)' -f $target, $remoteCmd)
    }
    return $null
  }

  $args = @()
  if ($KeyPath) { $args += @("-i", $KeyPath) }
  $args += @("-T", $target, $remoteCmd)
  $out = $PyCode | & ssh @args
  $code = $LASTEXITCODE
  if ($code -ne 0) { throw "remote_exit_code=$code" }
  return $out
}

if ($Action -eq "help") {
  "USAGE:"
  "  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\\phasee_wait_m14_then_open.ps1 -Action <help|status|wait|gate|open|rollback> -KeyPath <pem_or_empty_or_auto> -RemoteHost <host_or_alias>"
  ""
  "DEFAULTS:"
  ("  OutputDir={0}" -f $OutputDir)
  ("  Profile={0}" -f $Profile)
  ""
  "EXAMPLES:"
  "  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\\phasee_wait_m14_then_open.ps1 -Action status -KeyPath C:\\Users\\Sosofl\\.ssh\\sosof.pem"
  "  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\\phasee_wait_m14_then_open.ps1 -Action wait -KeyPath auto -RemoteHost quant-sosofl-server"
  "  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\\phasee_wait_m14_then_open.ps1 -Action gate -KeyPath auto -RemoteHost quant-sosofl-server"
  "  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\\phasee_wait_m14_then_open.ps1 -Action open -KeyPath auto -RemoteHost quant-sosofl-server"
  "  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\\phasee_wait_m14_then_open.ps1 -Action rollback -KeyPath auto -RemoteHost quant-sosofl-server"
  exit 0
}

function Get-RemoteM14StatusJson() {
  $py = @"
import csv, json, time
from pathlib import Path
OD = Path(r"$OutputDir")
p = OD / "live_pnl_daily.csv"
rows = []
if p.exists():
  rows = list(csv.DictReader(p.read_text(encoding="utf-8", errors="ignore").splitlines()))
distinct = []
for r in reversed(rows):
  d = str(r.get("date","") or "").strip()
  if d and d not in distinct:
    distinct.append(d)
  if len(distinct) >= 7:
    break
out = {
  "ts_ms": int(time.time()*1000),
  "output_dir": str(OD),
  "rows": len(rows),
  "latest_date": str(rows[-1].get("date","") or "").strip() if rows else "",
  "days_covered": len(distinct),
  "last_dates": list(reversed(distinct)),
}
print(json.dumps(out, ensure_ascii=False))
"@
  (Invoke-RemotePy $py) | Select-Object -Last 1
}

function Get-RemoteGateSummaryJson() {
  $py = @"
import json, time
from pathlib import Path
OD = Path(r"$OutputDir")
acc = {}
try:
  acc = json.loads((OD / "acceptance_state.json").read_text(encoding="utf-8"))
except Exception:
  acc = {}
rid = str(acc.get("current_run_id","") or "")
pg = {}
try:
  pg = json.loads((OD / "acceptance_runs" / rid / "production_gate_report.json").read_text(encoding="utf-8"))
except Exception:
  pg = {}
out = {"ts_ms": int(time.time()*1000), "run_id": rid, "ok": pg.get("ok"), "profile": pg.get("profile"), "failed": pg.get("failed")}
print(json.dumps(out, ensure_ascii=False))
"@
  (Invoke-RemotePy $py) | Select-Object -Last 1
}

switch ($Action) {
  "status" {
    $m14 = Get-RemoteM14StatusJson
    $gate = Get-RemoteGateSummaryJson
    "M14_STATUS=$m14"
    "PRODUCTION_GATE=$gate"
  }
  "wait" {
    $deadline = (Get-Date).AddMinutes([double]$TimeoutMinutes)
    while ($true) {
      $m14Line = Get-RemoteM14StatusJson
      if ($DryRun) { exit 0 }
      $m14 = $m14Line | ConvertFrom-Json
      ("ts={0} days_covered={1} latest_date={2} last_dates={3}" -f (Get-Date).ToString("s"), $m14.days_covered, $m14.latest_date, ($m14.last_dates -join ",")) 
      if ([int]$m14.days_covered -ge 7) { exit 0 }
      if ((Get-Date) -ge $deadline) { throw "timeout_minutes=$TimeoutMinutes" }
      Start-Sleep -Seconds $PollSeconds
    }
  }
  "gate" {
    $cmd = ("cd {0}; export OUTPUT_DIR={1}; /opt/quant-sosofl/.venv/bin/python -m tools.production_gate --profile {2}" -f $ProjectDir, $OutputDir, $Profile)
    Invoke-Remote $cmd | Out-Host
  }
  "open" {
    if ($DryRun) { exit 0 }
    $m14Line = Get-RemoteM14StatusJson
    $m14 = $m14Line | ConvertFrom-Json
    if ([int]$m14.days_covered -lt 7) { throw ("m14_not_ready days_covered={0} latest_date={1}" -f $m14.days_covered, $m14.latest_date) }

    $cmdGate = ("cd {0}; export OUTPUT_DIR={1}; /opt/quant-sosofl/.venv/bin/python -m tools.production_gate --profile {2}" -f $ProjectDir, $OutputDir, $Profile)
    Invoke-Remote $cmdGate | Out-Host

    $gateLine = Get-RemoteGateSummaryJson
    $gate = $gateLine | ConvertFrom-Json
    $failed = @()
    if ($gate.failed) { $failed = @($gate.failed) }
    if ($gate.ok -ne $true -or $failed.Count -gt 0) {
      throw ("gate_not_ok ok={0} failed={1}" -f $gate.ok, ($failed -join ",")) 
    }

    $cmdOpen = @"
cd $ProjectDir
export OUTPUT_DIR=$OutputDir
/opt/quant-sosofl/.venv/bin/python -m tools.ops_pause off
sed -i 's/^CONFIRM_EXECUTE_PLAN=.*/CONFIRM_EXECUTE_PLAN=1/' /etc/quant-sosofl/env.phase_e || echo 'CONFIRM_EXECUTE_PLAN=1' >> /etc/quant-sosofl/env.phase_e
systemctl restart quant-sosofl-phasee-executor-loop.service
"@
    Invoke-Remote $cmdOpen | Out-Host

    $pyAudit = @"
import json, time
from pathlib import Path
OD = Path(r"$OutputDir")
OD.mkdir(parents=True, exist_ok=True)
payload = {"ts_ms": int(time.time()*1000), "kind": "phase_e_open", "severity": "WARNING", "status": "PASS", "note": "$OpenNote", "profile": "$Profile"}
with (OD / "alerts.jsonl").open("a", encoding="utf-8") as f:
  f.write(json.dumps(payload, ensure_ascii=False) + "\n")
print(json.dumps(payload, ensure_ascii=False))
"@
    Invoke-RemotePy $pyAudit | Out-Host
  }
  "rollback" {
    $cmdRollback = @"
cd $ProjectDir
export OUTPUT_DIR=$OutputDir
/opt/quant-sosofl/.venv/bin/python -m tools.ops_pause on
sed -i 's/^CONFIRM_EXECUTE_PLAN=.*/CONFIRM_EXECUTE_PLAN=0/' /etc/quant-sosofl/env.phase_e || echo 'CONFIRM_EXECUTE_PLAN=0' >> /etc/quant-sosofl/env.phase_e
systemctl restart quant-sosofl-phasee-executor-loop.service
"@
    Invoke-Remote $cmdRollback | Out-Host

    $pyAudit = @"
import json, time
from pathlib import Path
OD = Path(r"$OutputDir")
OD.mkdir(parents=True, exist_ok=True)
payload = {"ts_ms": int(time.time()*1000), "kind": "phase_e_rollback", "severity": "WARNING", "status": "PASS", "note": "$RollbackNote", "profile": "$Profile"}
with (OD / "alerts.jsonl").open("a", encoding="utf-8") as f:
  f.write(json.dumps(payload, ensure_ascii=False) + "\n")
print(json.dumps(payload, ensure_ascii=False))
"@
    Invoke-RemotePy $pyAudit | Out-Host
  }
}

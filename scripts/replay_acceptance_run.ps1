param(
  [string]$RunId = "",
  [string]$WorkingDirectory = "E:\\quant-sosofl"
)

$ErrorActionPreference = "Stop"
Set-Location $WorkingDirectory
$outDir = $env:OUTPUT_DIR
if ([string]::IsNullOrWhiteSpace($outDir)) { $outDir = "reports" }

$statePath = Join-Path $WorkingDirectory (Join-Path $outDir "acceptance_state.json")
if (-not $RunId) {
  if (Test-Path $statePath) {
    $st = Get-Content $statePath -Raw | ConvertFrom-Json
    if ($st.current_run_id) { $RunId = [string]$st.current_run_id }
  }
}
if (-not $RunId) { throw ("missing RunId and no " + $statePath) }

$runDir = Join-Path $WorkingDirectory (Join-Path (Join-Path $outDir "acceptance_runs") $RunId)
$metaPath = Join-Path $runDir "acceptance_run.json"
if (-not (Test-Path $metaPath)) { throw "missing run meta: $metaPath" }

$meta = Get-Content $metaPath -Raw | ConvertFrom-Json
"RUN_ID=$($meta.run_id)"
"PROFILE=$($meta.profile)"
"STATUS=$($meta.status)"
"START_TS_MS=$($meta.ts_ms_start)"
"END_TS_MS=$($meta.ts_ms_end)"
"DIR=$runDir"
""

$eventsPath = Join-Path $runDir "acceptance_events.jsonl"
if (Test-Path $eventsPath) {
  "== Events (tail) =="
  Get-Content $eventsPath -Tail 50
  ""
}

$fg = Get-ChildItem $runDir -Filter "fast_gate_summary*.json" -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 1
if ($fg) {
  "== Latest Fast Gate Summary =="
  Get-Content $fg.FullName -Raw
  ""
}

$incidents = Join-Path $WorkingDirectory (Join-Path $outDir "incidents")
if (Test-Path $incidents) {
  $hits = Get-ChildItem $incidents -Directory -ErrorAction SilentlyContinue | Where-Object { $_.Name -like "*$RunId*" }
  if ($hits) {
    "== Incidents (matched by RunId in folder name) =="
    $hits | Select-Object FullName
    ""
  }
}

$alertsPath = Join-Path $WorkingDirectory (Join-Path $outDir "alerts.jsonl")
if (Test-Path $alertsPath) {
  "== Alerts (filtered by run_id) =="
  $pat = '"run_id":"' + $RunId + '"'
  Get-Content $alertsPath -Tail 5000 | Select-String -SimpleMatch -Pattern $pat
}

param(
  [int]$LogsKeepDays = 14,
  [int]$IncidentsKeepDays = 30,
  [int]$MinFreeGB = 10
)

$ErrorActionPreference = "Stop"
$outDir = $env:OUTPUT_DIR
if ([string]::IsNullOrWhiteSpace($outDir)) { $outDir = "reports" }

function Write-AlertJsonl($kind, $note) {
  try {
    New-Item -ItemType Directory -Path $outDir -Force | Out-Null
    $obj = @{ ts_ms = [int64]([DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()); kind = $kind; note = $note }
    [System.IO.File]::AppendAllText((Join-Path (Get-Location) (Join-Path $outDir "alerts.jsonl")), ((ConvertTo-Json $obj -Compress) + "`n"), [System.Text.Encoding]::UTF8)
  } catch {}
}

$drive = Get-Item -Path (Get-Location)
$root = [System.IO.Path]::GetPathRoot($drive.FullName)
$free = (Get-PSDrive -Name $root.TrimEnd('\\') -ErrorAction SilentlyContinue).Free
if ($free -ne $null) {
  $freeGB = [math]::Round($free / 1GB, 2)
  if ($freeGB -lt $MinFreeGB) {
    Write-AlertJsonl "low_disk" ("free_gb=" + $freeGB + " min_gb=" + $MinFreeGB)
    exit 12
  }
}

$now = Get-Date
if (Test-Path "logs") {
  Get-ChildItem "logs" -File -Recurse | Where-Object { $_.LastWriteTime -lt $now.AddDays(-$LogsKeepDays) } | Remove-Item -Force -ErrorAction SilentlyContinue
}
$incDir = Join-Path $outDir "incidents"
if (Test-Path $incDir) {
  Get-ChildItem $incDir -Directory | Where-Object { $_.LastWriteTime -lt $now.AddDays(-$IncidentsKeepDays) } | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
}

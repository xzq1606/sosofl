param(
  [string]$PythonExe = "python",
  [string]$ServerName = "Time",
  [string]$LocalTimezone = "",
  [string]$VenvDir = "",
  [switch]$Global
)

$ErrorActionPreference = "Stop"

function Backup-File([string]$Path) {
  if (-not (Test-Path -LiteralPath $Path)) { return $null }
  $stamp = (Get-Date).ToString("yyyyMMdd_HHmmss")
  $bak = "$Path.bak.$stamp"
  Copy-Item -LiteralPath $Path -Destination $bak -Force
  return $bak
}

function Resolve-Python([string]$Exe) {
  if ($Exe -and (Test-Path -LiteralPath $Exe)) { return $Exe }
  $cmd = Get-Command $Exe -ErrorAction Stop
  return $cmd.Source
}

$pythonPath = Resolve-Python $PythonExe

if (-not $VenvDir) {
  $VenvDir = (Join-Path $HOME ".mcp\time\.venv")
}

if ($Global) {
  $runPython = $pythonPath
  Write-Host "Using global python: $runPython"
  & $runPython -m pip install -U mcp-server-time
} else {
  New-Item -ItemType Directory -Force -Path $VenvDir | Out-Null
  $venvPython = Join-Path $VenvDir "Scripts\python.exe"
  if (-not (Test-Path -LiteralPath $venvPython)) {
    Write-Host "Creating venv: $VenvDir"
    & $pythonPath -m venv $VenvDir
  }
  $runPython = $venvPython
  Write-Host "Using venv python: $runPython"
  & $runPython -m pip install -U pip
  & $runPython -m pip install -U mcp-server-time
}

$pythonNorm = $runPython.Replace("\", "/")

$mcpPath = Join-Path $env:APPDATA "Trae\User\mcp.json"
if (-not (Test-Path -LiteralPath $mcpPath)) {
  New-Item -ItemType Directory -Force -Path (Split-Path $mcpPath) | Out-Null
  $obj = @{ mcpServers = @{} }
} else {
  $bak = Backup-File $mcpPath
  $raw = Get-Content -LiteralPath $mcpPath -Raw -ErrorAction SilentlyContinue
  try { $obj = $raw | ConvertFrom-Json -ErrorAction Stop } catch { $obj = @{ mcpServers = @{} } }
  if (-not $obj.mcpServers) { $obj.mcpServers = @{} }
  if ($bak) { Write-Host "Backup: $bak" }
}

$args = @("-m", "mcp_server_time")
if ($LocalTimezone) {
  $args += @("--local-timezone", $LocalTimezone)
}

$obj.mcpServers.$ServerName = @{
  command  = $pythonNorm
  args     = $args
  disabled = $false
}

($obj | ConvertTo-Json -Depth 20) | Set-Content -LiteralPath $mcpPath -Encoding utf8

Write-Host "Trae MCP config updated: $mcpPath"
Write-Host "Next steps: restart Trae, then enable/use MCP server '$ServerName'"

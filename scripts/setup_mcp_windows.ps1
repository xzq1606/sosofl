param(
  [string]$Alias = "quant-sosofl-server",
  [string]$ServerHostName = "8.209.220.129",
  [string]$User = "quantmcp",
  [string]$KeyPath = "",
  [switch]$AlsoUpdateQuantTokyo
)

$ErrorActionPreference = "Stop"

if (-not $KeyPath) {
  $KeyPath = (Join-Path $HOME ".ssh\sosof.pem")
}
$KeyPathNorm = $KeyPath.Replace("\", "/")

function Backup-File([string]$Path) {
  if (-not (Test-Path -LiteralPath $Path)) { return $null }
  $stamp = (Get-Date).ToString("yyyyMMdd_HHmmss")
  $bak = "$Path.bak.$stamp"
  Copy-Item -LiteralPath $Path -Destination $bak -Force
  return $bak
}

function Update-SshConfig() {
  $cfgPath = Join-Path $HOME ".ssh\config"
  New-Item -ItemType Directory -Force -Path (Split-Path $cfgPath) | Out-Null
  $bak = Backup-File $cfgPath

  $lines = @()
  if (Test-Path -LiteralPath $cfgPath) {
    $lines = Get-Content -LiteralPath $cfgPath -ErrorAction SilentlyContinue
  }

  $skipHosts = @($Alias)
  if ($AlsoUpdateQuantTokyo) { $skipHosts += "quant-tokyo" }

  $out = New-Object System.Collections.Generic.List[string]
  $skip = $false
  foreach ($ln in $lines) {
    $t = $ln.Trim()
    if ($t.StartsWith("Host ")) {
      $h = $t.Substring(5).Trim()
      if ($skipHosts -contains $h) { $skip = $true; continue }
      $skip = $false
      $out.Add($ln)
      continue
    }
    if (-not $skip) { $out.Add($ln) }
  }

  if ($out.Count -gt 0 -and ($out[$out.Count - 1]).Trim() -ne "") { $out.Add("") }

  $block = @(
    "Host $Alias",
    "  HostName $ServerHostName",
    "  User $User",
    "  Port 22",
    "  IdentityFile $KeyPathNorm",
    "  IdentitiesOnly yes",
    "  BatchMode yes",
    "  PreferredAuthentications publickey",
    "  PubkeyAuthentication yes",
    "  StrictHostKeyChecking accept-new",
    "  ServerAliveInterval 10",
    "  ServerAliveCountMax 2",
    "  IPQoS throughput",
    "  KexAlgorithms curve25519-sha256",
    "  HostKeyAlgorithms ssh-ed25519",
    ""
  )
  $out.AddRange([string[]]$block)

  if ($AlsoUpdateQuantTokyo) {
    $block2 = @(
      "Host quant-tokyo",
      "  HostName $ServerHostName",
      "  User $User",
      "  Port 22",
      "  IdentityFile $KeyPathNorm",
      "  IdentitiesOnly yes",
      "  BatchMode yes",
      "  PreferredAuthentications publickey",
      "  PubkeyAuthentication yes",
      "  StrictHostKeyChecking accept-new",
      "  ServerAliveInterval 10",
      "  ServerAliveCountMax 2",
      "  IPQoS throughput",
      "  KexAlgorithms curve25519-sha256",
      "  HostKeyAlgorithms ssh-ed25519",
      ""
    )
    $out.AddRange([string[]]$block2)
  }

  Set-Content -LiteralPath $cfgPath -Value $out -Encoding utf8

  Write-Host "SSH config updated: $cfgPath"
  if ($bak) { Write-Host "Backup: $bak" }
}

function Update-TraeMcpConfig() {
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

  $args = @(
    "-T",
    "-o", "ConnectTimeout=15",
    "-o", "ConnectionAttempts=1",
    "-o", "BatchMode=yes",
    "-o", "StrictHostKeyChecking=accept-new",
    "-o", "ServerAliveInterval=10",
    "-o", "ServerAliveCountMax=2",
    "-o", "IPQoS=throughput",
    "-o", "KexAlgorithms=curve25519-sha256",
    "-o", "HostKeyAlgorithms=ssh-ed25519",
    $Alias,
    "bash",
    "/opt/quant-sosofl/tools/mcp_start.sh"
  )

  $obj.mcpServers."quant-sosofl-server" = @{
    command  = "ssh"
    args     = $args
    disabled = $false
  }

  ($obj | ConvertTo-Json -Depth 20) | Set-Content -LiteralPath $mcpPath -Encoding utf8
  Write-Host "Trae MCP config updated: $mcpPath"
}

Update-SshConfig
Update-TraeMcpConfig

Write-Host ""
Write-Host "Next steps:"
Write-Host "1) Run: ssh $Alias \"echo ok\""
Write-Host "2) Restart Trae, then retry MCP connection"

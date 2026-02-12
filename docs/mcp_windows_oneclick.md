# Windows 一键配置 MCP（针对 SSH 握手偶发超时）

适用场景：Windows 下 MCP 连接偶发报 `Connection aborted / Connection closed`，并且你已经确认 22 端口 TCP 可达。

该脚本会做两件事：

- 更新 `~/.ssh/config`，为 `quant-sosofl-server` 固化稳定握手参数（KEX/HostKey/IPQoS/keepalive）
- 更新 Trae 的 MCP 配置：`%APPDATA%\\Trae\\User\\mcp.json`，让 MCP 通过 alias 启动远端 `tools/mcp_server.py`
  - 实际启动命令走 `bash /opt/quant-sosofl/tools/mcp_start.sh`（由远端脚本再 exec python），避免 Windows 侧引号与路径坑
  - 额外固化 SSH 参数：ConnectTimeout/KeepAlive/KEX/HostKey/IPQoS（对抗握手偶发超时/Connection aborted）

## 1) 运行脚本

在本机 PowerShell 执行（把 KeyPath 改成你的真实私钥路径）：

```powershell
powershell -ExecutionPolicy Bypass -File E:\\quant-sosofl\\scripts\\setup_mcp_windows.ps1 `
  -ServerHostName 8.209.220.129 `
  -KeyPath C:/Users/Sosofl/.ssh/sosof.pem
```

如果你还希望同时把 `quant-tokyo` 这个 alias 也加上同样的稳定参数：

```powershell
powershell -ExecutionPolicy Bypass -File E:\\quant-sosofl\\scripts\\setup_mcp_windows.ps1 `
  -ServerHostName 8.209.220.129 `
  -KeyPath C:/Users/Sosofl/.ssh/sosof.pem `
  -AlsoUpdateQuantTokyo
```

## 2) 自检（必须）

```powershell
ssh quant-sosofl-server "echo ok"
```

## 3) 重启 Trae 并重连 MCP

Trae 的 MCP 配置落在：
- `%APPDATA%\\Trae\\User\\mcp.json`

修改后建议重启 Trae 再重连。

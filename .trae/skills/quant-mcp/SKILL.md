---
name: "quant-mcp"
description: "远程接入与排障（MCP over SSH/Host alias/known_hosts）。当用户要配置/排障 MCP、连不上服务器或要收敛到低权限用户时调用。"
---

# Quant MCP（远程接入：MCP/SSH）

## 何时调用

- 需要配置 Trae/VSCode/Claude 的 MCP 远程接入（SSH stdio）
- MCP 启动报 “Connection closed / client closed / Permission denied / host key” 等
- 服务器公网 IP 变动、换机/重装导致 host key 变化，影响脚本与 MCP

## 你需要提供

- 本机平台：Windows / Linux / macOS
- 连接方式：直接 ssh 命令是否能连通（能/不能 + 报错）
- 远端信息：repo 目录、venv python 路径（不含任何 secrets）
- 你希望的安全级别：默认只读（SAFE_MODE）或临时写入（unsafe）

## 助手应做

- 优先建议使用 SSH Host alias（例如 quant-sosofl-server），避免把 IP 写死到配置与脚本
- 优先使用低权限用户 `quantmcp`（非 root），并在 sshd 侧禁用转发/TTY/密码登录
- 给出可复制的最短 MCP 配置（推荐 `ssh -T ... quantmcp@... bash /opt/quant-sosofl/tools/mcp_start.sh`）
- 排查顺序：KeyPath 是否可读 → host key 是否阻塞/不匹配 → 远端命令是否真的启动 MCP server（避免把 MCP 消息当 shell 执行）
- 必要时给出 known_hosts 修复动作：`ssh-keygen -R <alias>`
- 读日志优先走 `fs_tail`/`fs_read(offset,max_bytes)`，避免大文件被 1MB 上限卡住
- 确认 `journalctl` 仅允许 `quant-sosofl-*` 单元（通过 `MCP_JOURNALCTL_UNITS` 控制）

## 交付内容

- 1 份“可直接粘贴”的 MCP 配置示例
- 1 条本机直连自检命令（echo ok）与 1 条远端 MCP 启动自检命令
- 常见错误码/报错与对应修复动作清单
- 1 条服务器侧一键自检命令（`python -m tools.mcp_selfcheck`）

## 参考

- MCP 接入说明：`docs/mcp_setup.md`
- 运维手册（含连接与排障）：`docs/ops_runbook.md`

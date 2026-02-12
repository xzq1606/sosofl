# MCP（Model Context Protocol）远程接入（通过 SSH）

本仓库提供一个最小 MCP Server：在服务器上通过 SSH 启动，客户端通过标准输入/输出与之通信，不需要在服务器开放端口。

## 0. 服务器连接信息（不含任何密钥）

- 服务器：`quantmcp@quant-sosofl-server`（推荐使用 SSH Host alias，避免服务器公网 IP 变动导致配置失效）
- 项目目录：`/opt/quant-sosofl`
- Python（服务器 venv）：`/opt/quant-sosofl/.venv/bin/python`
- MCP server：`/opt/quant-sosofl/tools/mcp_server.py`

### 0.1 服务器 IP 可能变动时的推荐做法

优先级从高到低：

1) 云厂商绑定“弹性公网 IP / 固定公网 IP”（最省心）
2) 绑定一个域名（DDNS 或云 DNS），让域名指向当前公网 IP
3) 使用 SSH Host alias（本机维护一次 `~/.ssh/config`，MCP/脚本都只写 alias）

Host alias 示例见：[ssh_config.example](file:///e:/quant-sosofl/deploy/ssh_config.example)

如果你把 `IdentityFile` 写进 `~/.ssh/config`，那么 MCP 的 JSON 配置里也可以不写 `-i <pem_path>`，从而避免 Windows 路径/转义问题。

如果服务器“换机/重装”导致 host key 变化，非交互模式下可能直接失败或报 host key mismatch。处理方式是在本机删除旧记录后重连：

```bash
ssh-keygen -R quant-sosofl-server
```

建议的 SSH 参数（避免“客户端已关闭/卡准备中”）：

- `-o BatchMode=yes`（禁交互，失败就立刻报错）
- `-o StrictHostKeyChecking=accept-new`（首次连接自动接受 host key）
- `-T`（关闭伪终端，stdio 更干净）

如果你遇到“TCP 22 端口能通，但 SSH 偶发在握手阶段超时”（典型表现：`ssh -vvv` 显示 `SSH2_MSG_KEXINIT sent` 后卡住），建议额外固化两类参数：

- **固定密钥交换/主机密钥算法**（减少在复杂网络/代理路径上的协商不确定性）：\n
  - `-o KexAlgorithms=curve25519-sha256`\n
  - `-o HostKeyAlgorithms=ssh-ed25519`\n
- **降低链路抖动影响**：\n
  - `-o ServerAliveInterval=10 -o ServerAliveCountMax=2`\n
  - `-o IPQoS=throughput`（部分网络环境下更稳）

## 1. 服务器准备

在服务器 `/opt/quant-sosofl` 下已有脚本：

- `tools/mcp_server.py`
- `tools/mcp_smoke_test.py`

它默认只允许访问仓库根目录（`/opt/quant-sosofl`）内的文件，并对命令执行做了 allowlist 限制。

### 1.0 大文件读取/搜索的限制与推荐做法

- `fs_read`/`fs_tail`：默认按 `MCP_MAX_READ_BYTES` 截断（防止一次读入超大文件），适合读 JSON、tail 日志。
- `fs_grep`：当目标文件很大时，会按“尾部窗口”搜索（窗口大小由 `MCP_MAX_GREP_BYTES` 控制，默认 2MB），并在返回结果里标注 `truncated=true`、`file_size`、`searched_bytes`。也可在工具参数里显式传 `max_bytes`（上限 2MB）与 `max_windows`（从文件尾向前最多扫描 N 个窗口）。
- 如果你要在超大日志全量搜索（例如 `executor_events.jsonl` 这种 300MB+），推荐在服务器直接用 `grep`（SSH）或先 `fs_tail` 拉回本地再筛。

### 1.1 默认安全模式（推荐）

MCP server 默认开启安全模式（只读）：

- 允许：`fs_list`、`fs_read`、`run`（受 allowlist 限制）
- 禁止：`fs_write`、`fs_patch`

如需临时开启写权限（谨慎使用），在远端命令里追加 `--unsafe`：

```text
/opt/quant-sosofl/.venv/bin/python -u /opt/quant-sosofl/tools/mcp_server.py --unsafe
```

### 1.2 审计日志

默认会把 MCP 请求/工具调用记录到：

`/opt/quant-sosofl/.mcp/mcp_audit.jsonl`

可通过环境变量覆盖：

`MCP_AUDIT_PATH=/opt/quant-sosofl/.mcp/mcp_audit.jsonl`

## 2. Claude Desktop 配置示例

编辑 `claude_desktop_config.json`，增加：

```json
{
  "mcpServers": {
    "quant-sosofl-server": {
      "command": "ssh",
      "args": [
        "-i",
        "/ABS/PATH/TO/sosof.pem",
        "quantmcp@quant-sosofl-server",
        "bash",
        "-lc",
        "cd /opt/quant-sosofl && ./.venv/bin/python tools/mcp_server.py"
      ]
    }
  }
}
```

## 2.2 本机 Time MCP（本地进程）

如果你需要一个“只提供时间/时区工具”的 MCP server（不涉及 SSH/远端），推荐直接使用官方的 `mcp-server-time`（PyPI 包名）：

### Windows 一键脚本（推荐）

在本仓库根目录执行（默认创建独立 venv，避免污染系统 Python/产生依赖冲突；然后写入 Trae 的 `%APPDATA%\\Trae\\User\\mcp.json`）：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup_mcp_time_windows.ps1 -PythonExe "E:\python-3.11.9\python.exe" -LocalTimezone "Asia/Shanghai"
```

### 手工安装与配置

1) 安装（强烈建议装到独立 venv；如果你确认没有依赖冲突风险，也可以装到全局 python）：

```powershell
E:\python-3.11.9\python.exe -m pip install -U mcp-server-time
```

2) Trae MCP 配置示例（建议用 python 绝对路径，避免 PATH 串台）：

```json
{
  "mcpServers": {
    "Time": {
      "command": "E:/python-3.11.9/python.exe",
      "args": ["-m", "mcp_server_time", "--local-timezone", "Asia/Shanghai"],
      "env": {}
    }
  }
}
```

对于 Trae（你当前场景）更推荐直接让 `ssh` 执行远端 Python（最稳，不依赖 `bash -lc` 的工作目录与引号）：

```json
{
  "mcpServers": {
    "quant-sosofl-server": {
      "command": "ssh",
      "args": [
        "-T",
        "-i",
        "C:/Users/Sosofl/.ssh/sosof.pem",
        "-o",
        "BatchMode=yes",
        "-o",
        "StrictHostKeyChecking=accept-new",
        "quantmcp@quant-sosofl-server",
        "/opt/quant-sosofl/.venv/bin/python",
        "-u",
        "/opt/quant-sosofl/tools/mcp_server.py"
      ]
    }
  }
}
```

## 2.3 服务器侧“一键入口”（推荐与沙盒兼容）

当你的本机终端处在“沙盒/严格命令行解析”环境时，复杂引号、重定向、`bash -lc` 组合容易失败。推荐把常用运维动作固化在服务器（server-side），然后用最短的 `ssh ... python /opt/.../xxx.py` 去触发。

推荐入口（在服务器执行）：

- 看状态：`/opt/quant-sosofl/tools/oneclick_status.py`
- 看结论：`/opt/quant-sosofl/tools/oneclick_conclude.py`
- 判断/执行恢复开仓：`/opt/quant-sosofl/tools/oneclick_resume.py`（默认只判定，`--apply` 才会修改 `ops_state.json`）

说明：这些一键工具的输出固定为“结论 + 证据三元组”，适合作为群内留痕与交接材料入口。详细说明见：`docs/ops_oneclick_tools.md`。

如果你希望统一入口（本地/服务器都同一套命令），也可以直接用：

`/opt/quant-sosofl/tools/quantctl.py oneclick ...`

### 2.4 MCP 内置 oneclick 工具（只读）

为适配 Trae 的“沙盒命令行”与减少引号/重定向问题，MCP server 已内置三个只读工具，直接返回结构化 JSON（不需要你手写 ssh 命令）：

- `oneclick_status`：读取状态一行（health + gate + conclude）
- `oneclick_conclude`：读取结论一行（不会触发生成/写盘）
- `oneclick_resume_check`：只做“是否允许恢复开仓”的判定（不会执行 `ops_pause off`）
- `oneclick_bundle`：一次拿到 status+conclude+resume_check（A：极简+建议更好贴群）

### 2.1 连接自检（推荐先跑一遍）

在本机终端确认 SSH 直连能通过：

```bash
ssh -i C:/Users/Sosofl/.ssh/sosof.pem -o BatchMode=yes -o StrictHostKeyChecking=accept-new quantmcp@quant-sosofl-server "echo ok"
```

确认远端 MCP server 可启动（不会输出非 JSON 内容）：

```bash
ssh -T -i C:/Users/Sosofl/.ssh/sosof.pem -o BatchMode=yes -o StrictHostKeyChecking=accept-new quantmcp@quant-sosofl-server /opt/quant-sosofl/.venv/bin/python -u /opt/quant-sosofl/tools/mcp_server.py </dev/null
```

远端也可以用更短、更不容易写错的启动脚本（推荐）：

```text
cd /opt/quant-sosofl && bash tools/mcp_start.sh
```

如果遇到 `bash: tools/mcp_start.sh: No such file or directory`（通常是工作目录或字符串末尾隐藏字符导致），改用绝对路径最稳：

```text
bash /opt/quant-sosofl/tools/mcp_start.sh
```

如果你在 Windows 上运行客户端，请把 `-i` 的路径改成真实存在的 Windows 路径。推荐用正斜杠，避免 JSON 反斜杠转义问题，例如：

```json
{
  "mcpServers": {
    "quant-sosofl-server": {
      "command": "ssh",
      "args": [
        "-i",
        "C:/Users/Sosofl/.ssh/sosof.pem",
        "-o",
        "StrictHostKeyChecking=accept-new",
        "quantmcp@quant-sosofl-server",
        "bash",
        "-lc",
        "bash /opt/quant-sosofl/tools/mcp_start.sh"
      ]
    }
  }
}
```

如果仍提示 `Permission denied (publickey)`，先在本机终端确认 SSH 能直连通过：

```bash
ssh -i C:/Users/Sosofl/.ssh/sosof.pem quantmcp@quant-sosofl-server "echo ok"
```

## 3.2 代理/网络抖动导致的握手超时（常见于 Windows + 代理环境）

现象：
- `Test-NetConnection <ip> -Port 22` 显示 TCP 可达
- `ssh -vvv` 能看到远端 banner，但在 `SSH2_MSG_KEXINIT sent` 后超时

解释：
- 这类问题通常是网络路径抖动、MTU、或代理/安全软件对 SSH 握手阶段的包做了丢弃/限速，不是 MCP 协议本身问题。

推荐做法（从易到难）：
1) 在 `~/.ssh/config` 里对 host alias 固化：`KexAlgorithms`、`HostKeyAlgorithms`、`ServerAliveInterval`、`IPQoS`（见 `deploy/ssh_config.example`）\n
2) 确保 MCP 启动命令使用 `ssh -T ... /opt/.../python -u .../tools/mcp_server.py`（避免 `bash -lc` 额外引号与交互）\n
3) 如果你使用了系统代理/透明代理：优先让 SSH 直连（不要通过 HTTP 代理），并避免网络频繁切换（Wi‑Fi/有线/手机热点）\n

## 3. Trae / VSCode 系列客户端常见失败原因（“客户端已关闭”）

这类报错通常不是 MCP 协议问题，而是底层启动命令（多为 `ssh`）在非交互环境中直接退出，最常见原因：

1) **私钥路径不可读/不存在**：`-i` 仍是占位路径，或 Trae 进程没有权限读取该文件。
2) **HostKey 提示阻塞**：首次连接会弹出 host key 确认，但 MCP 启动是非交互的，导致直接失败。
3) **SSH 需要交互输入**：私钥有 passphrase、或服务器端需要密码，非交互会直接退出。

推荐在 `ssh` 参数里加上：

- `-o BatchMode=yes`（禁止交互，失败就立刻报错）
- `-o StrictHostKeyChecking=accept-new`（首次连接自动接受 host key）

示例：

```json
{
  "command": "ssh",
  "args": [
    "-i",
    "C:/Users/Sosofl/.ssh/sosof.pem",
    "-o",
    "BatchMode=yes",
    "-o",
    "StrictHostKeyChecking=accept-new",
    "quantmcp@quant-sosofl-server",
    "bash",
    "-lc",
    "cd /opt/quant-sosofl && bash tools/mcp_start.sh"
  ]
}
```

如果你看到类似 `bash: line 1: method:initialize: command not found`，这通常表示**远端没有正确启动 MCP server**，而是把 MCP 消息当成 shell 脚本执行了（也就是远端在跑交互 shell，而不是 `python tools/mcp_server.py`）。

这时建议绕开 `bash -lc`，直接让 `ssh` 执行远端 Python（最稳、最不怕引号/空格问题）：

```json
{
  "command": "ssh",
  "args": [
    "-T",
    "-i",
    "C:/Users/Sosofl/.ssh/sosof.pem",
    "-o",
    "BatchMode=yes",
    "-o",
    "StrictHostKeyChecking=accept-new",
    "quantmcp@quant-sosofl-server",
    "/opt/quant-sosofl/.venv/bin/python",
    "-u",
    "/opt/quant-sosofl/tools/mcp_server.py"
  ]
}
```

如需限制根目录，可在远端命令前设置环境变量：

```bash
MCP_ROOT=/opt/quant-sosofl
```

如需读取仓库外的少量“运维必需文件”（仍保持最小权限），可额外放行路径：

```bash
MCP_ALLOW_PATHS=/var/lib/quant-sosofl/phase_e_current
```

如确需读取 `/etc/quant-sosofl/env.phase_e`（注意其中可能包含敏感信息），请显式追加：

```bash
MCP_ALLOW_PATHS=/var/lib/quant-sosofl/phase_e_current,/etc/quant-sosofl/env.phase_e
```

## 3. Cursor 配置示例（命令行 MCP）

如果 Cursor 支持自定义 MCP server 命令，同样使用 `ssh ... python tools/mcp_server.py` 这种方式即可。

## 4. 安全建议

- 不要把私钥路径写进公开仓库；只在本机配置文件中引用。
- 默认使用安全模式（只读）。确需写入时，使用 `--unsafe` 且仅限短时间窗口。
- 建议尽量用 `fs_read/fs_tail` 读文件，不要用 `run` 去读系统路径文件。
- 如需远程自助更新 `/opt/quant-sosofl`（避免每次都让人手动 git pull），使用 `repo_update`（固定执行 `git pull --ff-only`，不开放任意 git 命令）。

## 附录 A：MCP Server 检查清单（命令 + 验收口径）

### A.1 功能与性能（自用运维视角）

- 能否列目录：`fs_list` 能访问仓库内目录，且路径不允许越界到仓库外。
- 能否读大文件尾部：使用 `fs_tail` 或 `fs_read(offset/max_bytes)` 读取 `executor_events.jsonl` / `production_gate.log` 末尾不报错。
- 能否快速检索内容：使用 `fs_grep` 对单个文件做子串搜索（限制大小与返回行数）。
- 执行命令是否受限：SAFE_MODE 下 `run` 仅用于只读命令与 `journalctl`，拒绝 `python -c` 等执行。
- systemd 状态查询：使用 `systemctl_status`（限制为 `quant-sosofl-*` unit）。

### A.2 兼容性（Trae/Windows）

- SSH 直连自检：

```bash
ssh -i C:/Users/Sosofl/.ssh/sosof.pem -o BatchMode=yes -o StrictHostKeyChecking=accept-new quantmcp@quant-sosofl-server "echo ok"
```

- MCP 启动自检（stdio，无额外输出）：

```bash
ssh -T -i C:/Users/Sosofl/.ssh/sosof.pem -o BatchMode=yes -o StrictHostKeyChecking=accept-new quantmcp@quant-sosofl-server /opt/quant-sosofl/.venv/bin/python -u /opt/quant-sosofl/tools/mcp_server.py </dev/null
```

### A.3 安全与审计

- 根目录沙箱：`MCP_ROOT` 默认 `/opt/quant-sosofl`，任何 `path/cwd` 必须在 root 内。
- 审计日志：默认写入 `/opt/quant-sosofl/reports/mcp_audit.jsonl`（应可落盘、可轮转）。
- journalctl 单元白名单：默认只允许 `quant-sosofl-*.service` 与 `quant-sosofl-*.timer`。可通过环境变量覆盖：

```bash
MCP_JOURNALCTL_UNITS=quant-sosofl-*.service,quant-sosofl-*.timer
```

### A.4 一键自检（服务器）

```bash
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.mcp_selfcheck
```

验收口径：输出 JSON，且 `ok=true`；否则返回非 0 退出码，并在 `checks` 中给出失败项。

## 附录 B：低权限用户（quantmcp）与回滚

推荐将 MCP 接入用户改为 `quantmcp`（非 root），并通过 `systemd-journal` 组只读查看日志。

如需回滚到原先 root 接入：

```bash
sudo rm -f /etc/ssh/sshd_config.d/90-quant-sosofl-mcp.conf
sudo /usr/sbin/sshd -t && sudo systemctl reload ssh
sudo userdel -r quantmcp || true
```
- 如需更严格权限，建议：
  - 使用非 root 用户运行该 MCP server；
  - 将 `tools/mcp_server.py` 中的 allowlist 再收紧；
  - 使用只读模式（移除 `fs_write`）。

## 5. 账号切换交接

如果你需要切换 Trae 账号/新会话但想保留进度与上下文，使用交接文档：

`docs/trae_account_switch_handoff.md`


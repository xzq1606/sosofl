# 服务器资产清单（模板 + 已知事实）

## 使用说明

- 本表用于交接会议期间一次性把“资产/账号/网络/证书/备份/演练”对齐到可审计口径
- 已知事实仅引用仓库已有文档（例如 [08_server_facts.md](file:///e:/quant-sosofl/docs/handover/08_server_facts.md)）；其余字段留空等待现场补全
- 不在仓库记录任何明文密钥/私钥/口令；仅记录“存放路径、轮换人、轮换流程、到期时间、验证命令”

## 1) 服务器资产清单（交接必须补全）

| 环境 | 角色 | 主机名/Alias | 公网 IP / 域名 | 内网 IP | 机房/区域 | OS 版本 | CPU | 内存 | 系统盘/数据盘 | 关键挂载点 | 责任人 | 备注 |
|---|---|---|---|---|---|---|---:|---:|---|---|---|---|
| prod | Phase E 主节点 | quant-sosofl-server | 8.209.220.129 | TBD | TBD | Ubuntu 24.04.x | TBD | TBD | TBD | /opt, /var/lib | TBD | 事实来源：handover/08 |
| prod | 备份节点 | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD | 需补全 |
| dev | 开发机 | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD | 需补全 |
| test | 测试/回归机 | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD | 需补全 |

## 2) 网络拓扑（模板）

```mermaid
flowchart LR
  subgraph Dev[开发/本地]
    DevPC[开发机/CI] -->|SSH| Jump[跳板机(如有)]
  end

  subgraph Prod[生产环境]
    Jump -->|SSH| Host[quant-sosofl-server]
    Host -->|HTTPS/WebSocket| Binance[(Binance API)]
    Host -->|SMTP/HTTPS| Alert[告警通道]
    Host -->|rsync/s3/nfs| Backup[备份存储]
  end
```

需要在交接会上明确：
- 出入口策略：SSH 仅白名单；是否有跳板机；生产机是否直连公网
- 对外依赖：交易所 API、NTP/DNS、告警渠道、对象存储/备份存储
- 端口与安全组：22/443 以及自定义端口（如有）

## 3) OS/依赖服务基线（现场核验清单）

| 类别 | 期望/约束 | 核验命令（在服务器执行） | 证据落盘位置 |
|---|---|---|---|
| OS | Ubuntu 24.04.x；时区 Asia/Shanghai | `cat /etc/os-release`、`timedatectl` | 贴在交接记录里 |
| 时间同步 | NTP/chrony 正常；偏差可控 | `chronyc tracking` | 贴在交接记录里 |
| Python | 使用 `/opt/quant-sosofl/.venv/bin/python` | `ls -la /opt/quant-sosofl/.venv/bin/python` | 贴在交接记录里 |
| 磁盘空间 | 关键挂载点空间充足 | `df -h /opt /var/lib` | 贴在交接记录里 |
| systemd | Phase E 单元存在且启用 | `systemctl list-units --type=service --all \| grep quant-sosofl` | 贴在交接记录里 |

## 4) 权限与账号（只记录“谁管/在哪/怎么轮换”）

| 账号类型 | 账号/组 | 权限范围 | 认证方式 | 存放位置（不含密钥） | 轮换人 | 轮换频率 | 验证命令 |
|---|---|---|---|---|---|---|---|
| Linux | root / sudoer | 运维全权 | SSH key | `~/.ssh/authorized_keys` | TBD | TBD | `ssh root@<host> "id && whoami"` |
| Linux | 低权限运行用户（如有） | 仅运行服务 | SSH/密码 TBD | TBD | TBD | TBD | TBD |
| 交易所 API | Binance key（prod/testnet） | 下单/账户读取 | API Key + Secret | `/etc/quant-sosofl/*`（建议 secrets 文件） | TBD | TBD | `python -m tools.binance_umfutures_signed_canary ...` |
| 告警通道 | SMTP/Telegram/Webhook | 告警推送 | token/密码文件 | `/etc/quant-sosofl/secrets/*` | TBD | TBD | `python -m tools.telegram_notifier --send-test` |

## 5) SSL 证书清单与有效期（模板）

| 使用场景 | 域名 | 证书路径 | 私钥路径（不入库） | 颁发机构 | 到期时间 | 自动续期 | 责任人 | 核验命令 |
|---|---|---|---|---|---|---|---|---|
| Webhook/面板（如有） | TBD | TBD | TBD | TBD | TBD | TBD | TBD | `openssl x509 -enddate -noout -in <cert.pem>` |

## 6) 磁盘使用率与增长预警（模板）

| 目录/挂载点 | 用途 | 当前使用率 | 增长源 | 告警阈值 | 告警通道 | 清理策略 | 核验命令 |
|---|---|---:|---|---:|---|---|---|
| `/var/lib/quant-sosofl/phase_e_current` | 产物输出 | TBD | JSONL/日报/acceptance_runs | 80% | TBD | 保留策略 TBD | `du -sh ...` / `df -h ...` |
| `/var/log` | systemd/journal | TBD | journalctl | 80% | TBD | logrotate/journald | `journalctl --disk-usage` |

## 7) 备份策略与最近一次恢复演练结果（模板）

### 7.1 备份策略（必须可还原）

| 备份对象 | 路径/范围 | 频率 | 保留期 | 介质/位置 | 加密 | 责任人 | 还原验证点 |
|---|---|---|---|---|---|---|---|
| 运行配置 | `/etc/quant-sosofl/` | TBD | TBD | TBD | TBD | TBD | env 可被 systemd 加载 |
| 代码版本 | `/opt/quant-sosofl/`（或 git 镜像） | TBD | TBD | TBD | TBD | TBD | build_info 可追溯 |
| 关键产物 | `OUTPUT_DIR`（谨慎：体量） | TBD | TBD | TBD | TBD | TBD | 能重放 gate/日报 |
| 回滚点 | `/var/backups/quant-sosofl/*` | 发布时自动 | N 份 | 本机磁盘 | 否/是 TBD | TBD | 可一键回滚并启动 |

说明：本仓库发布脚本会在失败时回滚到 `/var/backups/quant-sosofl/<timestamp>`（参考 [ops_runbook.md](file:///e:/quant-sosofl/docs/ops_runbook.md) 中的“标准发布”）。

### 7.2 最近一次恢复演练（交接必须提供证据）

| 演练日期 | 演练范围 | RTO | RPO | 演练人 | 结果 | 证据（日志/截图/产物） | 遗留问题 |
|---|---|---|---|---|---|---|---|
| TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD |


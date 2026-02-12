# 服务器事实表与验收命令清单

> 本文档补充 handover 交接包中缺失的生产运行态关键事实，确保交接后可直接验证与运维。

---

## 1. 服务器清单

| 用途 | 主机名/Alias | IP/域名 | SSH 端口 | 环境标签 | 备注 |
|------|-------------|---------|----------|----------|------|
| 生产主节点 | `quant-sosofl-server` | `8.209.220.129` | 22 | prod | Linux/systemd；SSH 用户 `root` |
| 测试网节点 | — | — | — | testnet | 可选/与生产隔离 |

**SSH 连接示例**
```bash
ssh root@quant-sosofl-server   # 需提前配置 ~/.ssh/config alias
```

---

## 2. OS 基线

| 项 | 期望值 | 验收命令 |
|----|--------|----------|
| 发行版 | Ubuntu 24.04.2 LTS（已验收） | `cat /etc/os-release` |
| 时区 | Asia/Shanghai（已验收） | `timedatectl` |
| 时间同步 | NTP active；偏差约 0.1ms（已验收） | `chronyc tracking` |
| Python | 3.12.3（已验收） | `python3 --version` |
| 磁盘空间 | `/` 49G 可用约 39G（已验收） | `df -h /opt /var/lib` |

**必装包（示例）**
```bash
apt install -y python3-pip python3-venv git chrony jq
```

---

## 3. 目录布局

| 路径 | 用途 |
|------|------|
| `/opt/quant-sosofl` | 代码仓库 |
| `/var/lib/quant-sosofl/phase_e_current` | 产物输出（Phase E 当前输出目录；由 env.phase_e 设定） |
| `/etc/quant-sosofl/env.phase_e` | Phase E 环境变量文件（systemd Phase E units 读取） |
| `/etc/quant-sosofl/env` | 旧/兼容环境变量文件（用于 legacy units 或人工命令） |
| `/etc/systemd/system/` | systemd unit/timer 文件 |

---

## 4. systemd 清单

| Unit 名称 | 类型 | 触发策略 | 说明 |
|-----------|------|----------|------|
| `quant-sosofl-phasee-executor-loop.service` | service | enabled | 24×7 执行循环（当前运行中） |
| `quant-sosofl-supervisor.service` | service | enabled | 当前 inactive（需要确认是否废弃/被 Phase E 取代） |
| `quant-sosofl-phasee-alert-notifier.timer` | timer | 每分钟 | 推送 alerts（通道由 env 配置决定） |
| `quant-sosofl-phasee-auto-remediate.timer` | timer | 每 10 分钟 | 自动修复/止血辅助（失败会写 alerts） |
| `quant-sosofl-phasee-auto-rollback.timer` | timer | 每分钟 | 自动回滚检查（止血/ONLY_REDUCE） |
| `quant-sosofl-phasee-auto-upgrade.timer` | timer | 每分钟 | 自动升档检查（受门禁/资金就绪约束） |
| `quant-sosofl-phasee-production-gate.timer` | timer | 每 5 分钟 | 生产门禁（写 acceptance_runs 证据链） |
| `quant-sosofl-phasee-production-gate-evidence.timer` | timer | 每 5 分钟 | 打包 production gate 证据（evidence/production_gate） |
| `quant-sosofl-phasee-status-snapshot.timer` | timer | 每 15 分钟 | 产出单页状态汇总（status_snapshot.json） |
| `quant-sosofl-phasee-capital-readiness.timer` | timer | 每 15 分钟 | 资金就绪判断（capital_readiness_report.json） |
| `quant-sosofl-phasee-error-budget.timer` | timer | 每 15 分钟 | 冻结变更/错误预算（error_budget_report.json） |
| `quant-sosofl-phasee-daily-gate.timer` | timer | 每 6 小时 | 日门禁与日报汇总（daily_reports/*） |
| `quant-sosofl-phasee-daily-status.timer` | timer | 每日 09:05 CST | 日报（daily_status_simple.md） |
| `quant-sosofl-phasee-profitability-soft-gate.timer` | timer | 每日 09:10 CST | 盈利软门禁（phase_e_profitability_soft_gate_report.json） |
| `quant-sosofl-phasee-weekly-profit-review.timer` | timer | 每周 | 周度复盘（weekly_profit_review.json） |
| `quant-sosofl-phasee-plan-publish.timer` | timer | 每小时 | 生成/发布 execution_plan（如启用；与 controller 二选一） |
| `quant-sosofl-phasee-strategy-refresh.timer` | timer | 每 6 小时 | 筛选→锁参→发布（如启用；与 controller 二选一） |
| `quant-sosofl-phasee-pipeline-controller.timer` | timer | 每 6 小时 | 控制面统一编排（推荐最终形态） |

推荐最终形态（避免控制面并发写盘）：启用 `quant-sosofl-phasee-pipeline-controller.timer`，并禁用 `plan-publish.timer` 与 `strategy-refresh.timer`。更完整映射见：[phase_e_artifacts_matrix.md](file:///e:/quant-sosofl/docs/phase_e_artifacts_matrix.md)。

## 4.1 运行态核验（2026-02-12）

以下为服务器侧实测结果（不含敏感值），用于交接与审计复现。

**env.phase_e（关键键）**

- `OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current`
- `LOCK_DIR=/var/lib/quant-sosofl/phase_e_locks`
- `EXECUTOR_MODE=LIVE`，`BINANCE_TESTNET=1`
- `ACCEPTANCE_PROFILE=rollout_300_canary`，`PHASEE_PRODUCTION_GATE_PROFILE=rollout_300_canary`（且存在 systemd override）
- `RISK_POLICY_PATH=configs/risk_policies/risk_policy_rollout_1k.json`，`MAX_TOTAL_NOTIONAL=1000`
- `APPLY_EXECUTION_PLAN=1`，`CONFIRM_EXECUTE_PLAN=1`
- `PHASEE_AUTO_ROLLBACK_ENABLED=0`

**systemd（关键结论）**

- `quant-sosofl-phasee-executor-loop.service`：enabled + active(running)
- `quant-sosofl-phasee-production-gate.timer`：enabled + active(waiting)
- `quant-sosofl-phasee-pipeline-controller.timer`：enabled；仓库 timer 配置 `OnUnitActiveSec=2h`，与 `phase_e_artifact_contracts.json` 中 `pipeline_report/decision_bundle max_age_sec=7200` 一致

**A 模式结论（oneclick）**

- `oneclick_bundle`：`GO action=UPGRADE_OK blockers=none`
- 证据三元组：`/var/lib/quant-sosofl/phase_e_current/decision_bundle.json / 1770897313879 / /var/lib/quant-sosofl/phase_e_current/acceptance_runs/20260212_115451_a02f11b5/production_gate_report.json`

**数据连续性体检（OUTPUT_DIR）**

- `phase_e_continuity_report.json`：`ok=true`（无 NO_GO 项）；当前 issues 以 `risk_events_stale`、`daily_summary_missing_days` 为主。
- 日报落盘：`daily_summary_*.json` 共 19 天；最近 30 天缺失 11 天（集中在 `20260114-20260124`）
- 日报缺口处理：可用 `tools/daily_reports_backfill.py --mode stub` 对历史缺失日生成 backfill stub；连续性体检会把其计入 `daily_summary_stub_days`（仍保留 WARN），避免误以为真实产出连续。
- 可重建性扫描：`tools/daily_reports_backfill.py --mode report` 会给出 per-day 证据齐全度与 `reconstructable` 结论；当前缺口窗口（`20260114-20260124`）扫描结果为 `reconstructable=0`（当时确实没有相关日报输入产物）。
- 收益归因输入（TESTNET 已按方案 A 软化）：`income_cursor.json.last_time_ms=1770508800000` 且 `income_events.jsonl` 最近事件 `time=1770508800000`，说明 income 数据游标停留在该时间点；在 TESTNET 阶段不作为升级阻断信号，主网 Canary 会硬化为门禁。

**常用命令**
```bash
# 状态
systemctl status quant-sosofl-supervisor.service
systemctl list-timers --all | grep quant

# 日志
journalctl -u quant-sosofl-supervisor.service -f --since "1 hour ago"

# 启停
sudo systemctl start quant-sosofl-supervisor.service
sudo systemctl stop quant-sosofl-supervisor.service

# 重载 unit 文件
sudo systemctl daemon-reload
```

---

## 5. Windows 任务计划清单

| 任务名称 | 触发策略 | 运行账户 | 入口脚本 | 错过补跑 |
|----------|----------|----------|----------|----------|
| `Quant-Autorun-24x7` | 登录时 / 每日 00:05 | 当前用户 | `scripts\autorun_24x7.ps1` | 否 |
| `Quant-Universe8-Weekly` | 每周日 20:00 | 当前用户 | `scripts\start_testnet_live_execute_universe8.ps1` | 否 |

> **TODO**: 根据实际注册补全任务名与触发策略。

**注册示例**
```powershell
# 注册每日自动运行任务
.\scripts\register_autorun_24x7_task.ps1
```

---

## 6. 告警配置

| 告警项 | 通道 | 接收人 | 阈值/规则 | 演练记录 |
|--------|------|--------|-----------|----------|
| 执行器异常退出 | 邮件（SMTP） | `SMTP_TO` | exit code ≠ 0 | `tools.telegram_notifier --send-test` |
| PnL 触发 NO-GO | 邮件（SMTP） | `SMTP_TO` | 见 risk_policy / gates | `tools.telegram_notifier --send-test` |
| 磁盘空间不足 | 邮件（SMTP） | `SMTP_TO` | <5GB | `tools.telegram_notifier --send-test` |

> **TODO**: 补全实际启用的告警通道、接收人、阈值。

### 邮件（SMTP）配置要点

本项目的告警推送入口统一走 [telegram_notifier.py](file:///e:/quant-sosofl/tools/telegram_notifier.py)（支持 telegram/webhook/serverchan/email）。如采用邮件通道，关键环境变量如下（不要把密码写进仓库文件）：

```bash
ALERT_NOTIFY_ENABLED=1
ALERT_NOTIFY_CHANNEL=email
ALERT_NOTIFY_MIN_SEVERITY=CRITICAL

SMTP_HOST=TODO
SMTP_PORT=587
SMTP_USE_TLS=1
SMTP_USE_SSL=0
SMTP_USER=TODO
SMTP_PASSWORD_FILE=/etc/quant-sosofl/secrets/smtp_password

SMTP_FROM=TODO
SMTP_TO=TODO
SMTP_SUBJECT=quant-sosofl alert
```

### 本地是否有告警？

- 服务器（Linux/systemd）：notifier 会自动尝试加载 `/etc/quant-sosofl/env.alerts_phase_e` 与 `/etc/quant-sosofl/env.phase_e`，适合无人值守长期运行。
- 本地（Windows/开发机）：默认不会有上述 `/etc` 环境文件，且 `ALERT_NOTIFY_ENABLED` 默认不启用；需要你在当前会话显式设置环境变量后再手动触发测试发送。

### 服务器侧已验证项（不含敏感值）

- `/etc/quant-sosofl/env.alerts_phase_e` 已存在且包含 `SMTP_*` 与 `ALERT_NOTIFY_*` 键
- `python -m tools.telegram_notifier --send-test` 已在服务器执行成功（邮件通道返回 ok）

---

## 7. 验收命令速查

```bash
# ===== 服务器连通性 =====
ssh root@quant-sosofl-server "hostname && uptime"

# ===== OS 基线 =====
cat /etc/os-release
timedatectl
chronyc tracking
python3 --version
df -h /opt /var/lib

# ===== 目录存在性 =====
ls -ld /opt/quant-sosofl /var/lib/quant-sosofl /etc/quant-sosofl/env

# ===== systemd 状态 =====
systemctl is-active quant-sosofl-supervisor.service
systemctl list-timers --all | grep quant

# ===== 最近日志 =====
journalctl -u quant-sosofl-supervisor.service --since "1 hour ago" --no-pager | tail -50

# ===== 产物完整性（示例） =====
ls -lt /var/lib/quant-sosofl/runs/ | head -5
```

---

## 8. 交接确认清单

| 项 | 交接人确认 | 接收人确认 |
|----|-----------|-----------|
| SSH 可登录 | [ ] | [ ] |
| systemd 状态正常 | [ ] | [ ] |
| 最近 24h 无异常日志 | [ ] | [ ] |
| 告警通道可收到测试消息 | [ ] | [ ] |
| 密钥/env 已交接（非明文） | [ ] | [ ] |

---

*文档版本: v0.1 (骨架)*
*最后更新: 2026-01-29*

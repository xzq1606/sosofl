# 关键服务启停与故障排查手册（交接版）

## 1) 关键原则（交接口径）

- 排障以 `OUTPUT_DIR` 的真相产物为准，不以“进程在跑/门禁 GO”替代“系统在交易/系统健康”
- 先止血再排障：出现不确定性或对账异常，优先进入 ONLY_REDUCE 并留证据
- 不在生产现场手改代码/配置：发布与回滚走既定脚本与 systemd；必要的临时动作必须写入交接记录

## 2) 关键服务列表（Phase E / Linux systemd）

参考部署手册：[server_phase_e_deploy.md](file:///e:/quant-sosofl/docs/server_phase_e_deploy.md) 与服务器事实表：[08_server_facts.md](file:///e:/quant-sosofl/docs/handover/08_server_facts.md)。

| 类别 | Unit（示例） | 作用 | 常见故障点 |
|---|---|---|---|
| 常驻 | `quant-sosofl-phasee-executor-loop.service` | 24×7 执行循环 | 频繁重启、卡死、产物不更新 |
| 定时 | `quant-sosofl-phasee-plan-publish.timer` | 每小时生成/发布 execution_plan | plan 不更新/发布失败/并发写盘 |
| 定时 | `quant-sosofl-phasee-strategy-refresh.timer` | 筛选→锁参→发布（可替代 plan-publish） | 筛选产物缺失/锁参失败 |
| 定时 | `quant-sosofl-phasee-pipeline-controller.timer` | 控制面统一编排（刷新→门禁→决策→可选止血/升档） | 决策口径缺失/持续 NO-GO/锁冲突 |
| 定时 | `quant-sosofl-phasee-daily-gate.timer` | 生产门禁与证据链 | gate 不产出/一直 NO-GO |
| 定时 | `quant-sosofl-phasee-daily-status.timer` | 日报产出 | 日报缺失/口径不一致 |
| 定时 | `quant-sosofl-phasee-status-snapshot.timer` | 状态快照 | 快照不更新 |
| 定时 | `quant-sosofl-phasee-error-budget.timer` | 错误预算/冻结变更 | freeze 一直 true |
| 定时 | `quant-sosofl-phasee-capital-readiness.timer` | 资金就绪决策 | decision 缺失/过期 |
| 定时 | `quant-sosofl-phasee-auto-upgrade.timer` | 自动升档（受门禁与风控约束） | “假放量”、未按预期升档 |
| 定时 | `quant-sosofl-phasee-auto-rollback.timer` | 自动回滚/止血 | 回滚误触发或未触发 |
| 定时 | `quant-sosofl-phasee-alert-notifier.timer` | alerts.jsonl 推送 | 无告警、重复告警、token 失效 |

## 3) 常用启停命令（Linux）

```bash
# 状态
sudo systemctl status quant-sosofl-phasee-executor-loop.service --no-pager
sudo systemctl list-timers --all | grep quant-sosofl || true

# 启停（服务）
sudo systemctl restart quant-sosofl-phasee-executor-loop.service
sudo systemctl stop quant-sosofl-phasee-executor-loop.service
sudo systemctl start quant-sosofl-phasee-executor-loop.service

# 启停（timer）
sudo systemctl disable --now quant-sosofl-phasee-alert-notifier.timer || true
sudo systemctl enable --now quant-sosofl-phasee-alert-notifier.timer

# 日志
sudo journalctl -u quant-sosofl-phasee-executor-loop.service -n 200 --no-pager
sudo journalctl -u quant-sosofl-phasee-executor-loop.service -f
```

补充：`pipeline-controller` 属于 oneshot 控制面任务，可能出现“无变更/无需动作”的退出码（例如 2）。这种情况应以 `OUTPUT_DIR/pipeline_report.json` 与 `decision_bundle.json` 是否刷新为准，不要只看 systemd 的 exit code。

## 4) 排障总流程（强制顺序）

### 4.1 先确认“产物是否在推进”

1. `healthcheck.json` 的 `ts_ms` 是否持续更新
2. `live_pnl_snapshot.jsonl` 是否持续新增
3. `alerts.jsonl` 是否出现 CRITICAL

若产物不更新：优先看 `executor-loop` 日志与磁盘（挂载满会导致写盘失败）。

### 4.2 再确认“是否被止血锁住”

判据（任一满足即视为止血态）：
- `healthcheck.json.pause_entries=true`
- `ops_state.json.pause_entries=true`（由 `tools/ops_pause.py` 写入）
- `risk_events.jsonl` 最后一条 `new_mode != NORMAL`

常见组合解释：
- `pause_entries=true` + `risk_mode=ONLY_REDUCE`：系统仍在跑，但禁止新开仓，只允许减仓/平仓
- gate=GO 但无订单：通常就是被止血，属于安全策略而非“系统没跑”

恢复开仓（必须在明确风险已解除后执行）：

```bash
export OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current
/opt/quant-sosofl/.venv/bin/python -m tools.ops_pause off
```

### 4.3 再看对账与风险原因

- `reconciliation_report.jsonl`：看 `severity` 与差异类型
- `risk_events.jsonl`：定位触发 ONLY_REDUCE/HALT 的原因字段（并记录证据）
- `executor_events.jsonl`：确认是否执行了 CANCEL/FLATTEN 等动作

### 4.4 最后才看 gate / 放量 / 升档

- `acceptance_runs/*/production_gate_report.json`：找到最近 4 次 run，提取 ok/profile/failed
- `phase_e_auto_upgrade_state.json`：确认是否因 pause/ONLY_REDUCE 被阻断（防止假放量）
- 若需要“升档/回滚”决策，一律以 gate 证据链 + 执行证据链为准

## 5) 典型故障场景速查

| 现象 | 最可能原因 | 优先证据 | 最小动作 |
|---|---|---|---|
| 0 单、0 新仓位 | pause_entries=true 或 ONLY_REDUCE | healthcheck/ops_state/risk_events | 明确原因后再 `ops_pause off` |
| gate 反复 NO-GO | 某个门禁子项失败/产物缺失 | production_gate_report.failed | 修复产物链路或配置 |
| 告警不推送 | notifier timer 未启用/凭据失效 | systemd 状态 + alerts.jsonl 增量 | 启用 timer + 试发 |
| 日报缺失 | daily_status timer 未跑/产物写盘失败 | daily_reports/ + timer 状态 | 重启 timer/检查磁盘 |
| executor 频繁重启 | 异常退出/资源不足 | journalctl + alerts | 降级到 ONLY_REDUCE 并排障 |

## 6) Windows（如使用任务计划）

参考 [08_server_facts.md](file:///e:/quant-sosofl/docs/handover/08_server_facts.md) 的任务计划表骨架与 [ops_runbook.md](file:///e:/quant-sosofl/docs/ops_runbook.md) 的 PowerShell 速查。

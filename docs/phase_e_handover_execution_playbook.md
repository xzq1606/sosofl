# Phase E 交接执行手册（SOP + 决策树 + 证据链）

本手册用于让接手团队在不依赖原开发者口述的情况下，能够独立完成 Phase E 的日常运维、升档/回档决策与复盘，并保证每次动作可审计。

## 1. 一页全景（系统地图）

### 1.1 唯一真相：OUTPUT_DIR

线上所有证据、门禁结论与自动化状态都落在同一个 OUTPUT_DIR（示例：`/var/lib/quant-sosofl/phase_e_current`）。\n
接手团队所有判断以 OUTPUT_DIR 产物为准，不以“口头描述”或“服务感觉”作为依据。

### 1.1.1 唯一裁判：decision_bundle.json

接手团队对“现在能不能升档/为什么/下一步做什么”的最终结论，以 `decision_bundle.json` 为准：

- `decision`：`GO | NO_GO | FREEZE`
- `action`：`CONTINUE | HOLD | BLOCK`
- `reasons[]`：为什么不是 GO（可直接复述）
- `suggested_actions[]`：下一步最小动作（例如 `DO_NOT_UPGRADE/CONTINUE_SOAK/HOLD_UPGRADE`）
- `refs{...}`：证据链路径（跳转到 production_gate/daily_gate/m17 等报告）
- `sequential.production_gate_consecutive_ok.consecutive_ok`：连续 GO 计数（看距离门槛还差几次）

### 1.2 四个入口（按职责记）

- 计划发布（生成并原子发布当日计划）：`python -m tools.phase_e_plan_publish`\n
- 安全门禁（总门禁，输出在 acceptance_runs）：`python -m tools.production_gate --profile <rollout_*>`\n
- Pipeline 决策汇总（冻结/门禁/升级链路聚合）：`python -m tools.phase_e_pipeline_controller`\n
- 自动化升档/止血：`python -m tools.phase_e_auto_upgrade` / `python -m tools.phase_e_auto_rollback`

### 1.3 必看产物（只看这些就足够做决策）

- 唯一裁判：`decision_bundle.json`\n
- 运行状态：`healthcheck.json`、`executor_events.jsonl`、`alerts.jsonl`、`ops_state.json`\n
- 门禁证据：`acceptance_runs/<run_id>/production_gate_report.json`\n
- 冻结与止血：`error_budget_report.json`（freeze_change）、`pipeline_report.json`（ok/reasons/steps）\n
- 成本/执行质量：`exec_quality_redline_report.json`、`cost_deviation_redline_report.json`\n
- 盈利：`live_pnl_daily.csv`、`daily_status.json`（含 attribution）\n
- 自动升档轨迹：`phase_e_auto_upgrade_state.json`

## 2. 日常 SOP（每天 15 分钟，不跳步）

### 2.1 先确认“产物在更新”

1) `acceptance_runs/` 是否持续新增 run 目录\n
2) `live_pnl_daily.csv` 是否有最新日期\n
3) `healthcheck.json.ts_ms` 是否在合理新鲜度内

任何一项不满足：先定位“为何没有产物”（timer/service/权限/磁盘/网络），不要进入升档讨论。

### 2.2 再确认“是否冻结/止血”

- 若 `error_budget_report.json.freeze_change=true`：本次结论必为 NO-GO，只允许止血/回档/降风险。\n
- 若 `healthcheck.json.pause_entries=true` 或 `ops_state.json.pause_entries=true`：视为止血状态，先排查触发原因（reason）。

### 2.3 再做“升档资格判定”（四个硬条件）

升档必须同时满足：

1) `decision_bundle.json.decision=GO` 且 `suggested_actions` 不包含 `DO_NOT_UPGRADE/HOLD_UPGRADE`\n
2) 最近 N 次 `production_gate` 全部 GO（建议 N=8，对应 `decision_bundle.sequential.production_gate_consecutive_ok.consecutive_ok`）\n
2) `execute_plan_result.json.dry_run=false`（执行确认）\n
3) `exec_quality_redline_report.json.ok=true` 且 `cost_deviation_redline_report.json.ok=true`\n
4) `error_budget_report.json.freeze_change=false`

任一不满足：结论 NO-GO，进入 3. 决策树（按原因给最小动作）。

### 2.4 最后看“盈利门槛（soft gate）”

- `phase_e_profitability_soft_gate_report.json.status=PASS` 才允许升档\n
- 若 FAIL：保持档位不升，优先降成本/降换手/优化 carry 过滤，不用“放宽门槛”掩盖问题

## 3. GO/NO-GO 决策树（如果…就…）

### 3.1 如果 freeze_change=true

- 结论：NO-GO\n
- 动作：仅允许止血/回档/降风险；禁止升档、禁止放宽阈值、禁止启用新增增强策略

### 3.2 如果 pause_entries=true 或 ONLY_REDUCE 抖动

- 结论：NO-GO\n
- 动作：先修触发原因（官方对齐、对账、时间偏差、网络、限频），不要先改门禁阈值

### 3.3 如果 production_gate 失败

- 结论：NO-GO\n
- 动作：按 `failed` 列表逐项定位（m10/m12/m16/m17/m21/m22/m23…），修复后重新累计连续 GO

### 3.4 如果盈利软门槛 FAIL，但其他均 OK

- 结论：暂缓升档\n
- 动作：留在当前档位继续运行，降低成本与换手，观察 3–7 天窗口改善后再评估

## 4. 放量路线（Ladder）与动作原则

### 4.1 Ladder 原则

- 每次升档只改三件事：`profile`、`RISK_POLICY_PATH`、`MAX_TOTAL_NOTIONAL`\n
- 任何“策略增强/参数调整”必须与“升档动作”分开做，避免因果混淆

### 4.2 典型 Ladder

| 档位 | profile | 目的 |\n
|---:|---|---|\n
| 100 | rollout_100 | 小资金灰度 |\n
| 300 | rollout_300 | 扩大样本验证成本 |\n
| 800 | rollout_800 | 进入稳定性统计 |\n
| 1k | rollout_1k | 小规模稳态 |\n
| 2k | rollout_2k | 自动升档门槛开始生效 |\n
| 5k/15k/25k | rollout_5k/15k/25k | 放量期（必须有明确回档条件） |

## 5. 常见坑位（优先排查）

- dry-run 覆盖真实执行结果，导致 m9 误判\n
- RESEARCH/LIVE 输出目录串档，导致门禁与报表混杂\n
- 多个自动化服务并发写 env/重启 executor（必须全局互斥）\n
- controller 通过但 production_gate 失败（裁判割裂，需要以统一裁判为准）\n
- secrets 缺失导致 production_gate FATAL（不是策略问题）

## 6. 附：最小必备命令（只列“接手团队要会的”）

在服务器上（示例）：

```bash
export OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current
cd /opt/quant-sosofl

python -m tools.production_gate --profile rollout_300
python -m tools.error_budget_report --output-dir "$OUTPUT_DIR" --cfg configs/phase_e_error_budget_policy.json
python -m tools.exec_quality_redline_report --output-dir "$OUTPUT_DIR" --cfg configs/exec_quality_redline_policy_live.json --write-report
python -m tools.cost_deviation_redline_report --output-dir "$OUTPUT_DIR" --cfg configs/cost_deviation_redline_policy_live.json --write-report
```

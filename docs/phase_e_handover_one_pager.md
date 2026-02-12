# Phase E 一页全景（交接给下一团队）

目标：让新团队在不依赖原作者口述的情况下，能在 30 分钟内回答三件事：现在能不能升档、为什么、下一步做什么；并能在 10 分钟内止血与回滚。

## 0. 唯一真相

- 唯一真相目录：`OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current`
- 唯一真相文件：`decision_bundle.json`（任何结论以它为准）

## 1. 系统地图（从产物到动作）

- 执行面（24x7）：`run_executor_loop.py` → `healthcheck.json / executor_events.jsonl / alerts.jsonl / risk_events.jsonl / live_pnl_*`
- 安全门禁（高频证据）：`tools.production_gate` → `acceptance_runs/<run_id>/production_gate_report.json`
- 升档资格（低频证据）：`tools.directional_daily_gate` / `tools.m17_a_to_b_gate` → `daily_reports/*`
- 唯一裁判（决策汇总）：`tools.phase_e_pipeline_controller` → `decision_bundle.json / pipeline_report.json`
- 自动化动作（只听裁判）：`tools.phase_e_auto_upgrade` / `tools.phase_e_auto_rollback` → `*_state.json`

## 2. 你只需要读的 6 个文件

- 最终结论：`decision_bundle.json`
- 可复述摘要：`decision_summary.md`
- 安全证据：`acceptance_runs/<run_id>/production_gate_report.json`
- 升档资格证据：`daily_reports/daily_summary_YYYYMMDD.json` + `daily_reports/m17_a_to_b_gate_report_YYYYMMDD.json`（或 `m17_a_to_b_gate_report.json`）
- 预算冻结：`error_budget_report.json`（`freeze_change`）
- 执行状态：`healthcheck.json` + `ops_state.json`
- 自动升档轨迹：`phase_e_auto_upgrade_state.json`

## 3. decision_bundle 读法（10 秒定位）

- `decision`：`GO | NO_GO | FREEZE`
- `action`：`CONTINUE | HOLD | BLOCK`
- `reasons[]`：为什么不是 GO（可直接复述给业务方）
- `suggested_actions[]`：下一步最小动作（比如 `DO_NOT_UPGRADE/CONTINUE_SOAK/HOLD_UPGRADE`）
- `refs{...}`：证据链路径（按路径打开具体报告）
- `sequential.production_gate_consecutive_ok.consecutive_ok`：连续 GO 计数（看“还差几次到门槛”）

## 4. 日常 SOP（每天 15 分钟，不跳步）

1) 先看 `healthcheck.json.ts_ms` 是否新鲜 + `acceptance_runs/` 是否持续新增
2) 再看 `decision_bundle.json` 的 `decision/action/reasons/suggested_actions`
3) 如果 `decision=GO`：确认 `freeze_change=false` 且 `suggested_actions` 不包含 `DO_NOT_UPGRADE/HOLD_UPGRADE`
4) 如果 `decision=NO_GO/FREEZE`：只做 `suggested_actions` 的最小动作，不做“顺手优化”

## 5. 放量/回滚原则（必须遵守）

- 升档动作与策略/参数增强必须拆开做，避免因果混淆
- 冻结（FREEZE）表示“继续跑但禁止变更/禁止升档”，不是停跑
- 任何升档失败都以 `*_state.json` 留痕为证据链（不要口头对账）

## 6. 最小止血与回滚（10 分钟兜底）

- 止血：`python -m tools.ops_pause on`（只暂停开仓，不改仓位）
- 回滚：\n  - 若升档已触发：回到上一档（以 `phase_e_auto_upgrade_state.json` 记录为准）\n  - 若出现 only-reduce/halt：先止血，再按 `alerts.jsonl / risk_events.jsonl` 定位原因

## 7. 接手团队的“首日验收”

1) 能在 OUTPUT_DIR 找到并解释 `decision_bundle.json`
2) 能从 `refs` 打开一份 production_gate_report 并解释 `failed`
3) 能读 daily_reports 并解释为什么 `a_to_b_gate_ok` false/true
4) 演练 `ops_pause on/off`，确认系统恢复正常

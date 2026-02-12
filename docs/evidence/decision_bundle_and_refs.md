# decision_bundle 与 refs 约定

目标：把 “结论 → 证据文件 → 入口脚本” 串成可追溯链路，适配你们以 `OUTPUT_DIR` 为唯一真相的运行方式。

## 唯一裁判

- 唯一真相目录：`OUTPUT_DIR`
- 唯一真相文件：`decision_bundle.json`

任何“是否升档/是否止血/下一步做什么”的结论，以 `decision_bundle.json` 为准。

## decision_bundle 读法（固定顺序）

1) `decision`：`GO | NO_GO | FREEZE`
2) `action`：`CONTINUE | HOLD | BLOCK`
3) `reasons[]`：为什么不是 GO（能直接复述）
4) `suggested_actions[]`：下一步最小动作（必须按它做）
5) `refs{...}`：证据链（指向具体报告/事件流/快照文件）
6) `signals{...}`：关键只读信号快照（用于快速裁决，不替代 refs）
   - `signals.reconciliation`：对账信号快照（ok/severity/category/blockers/counts/diffs/ts）
   - `signals.health`：健康信号快照（fresh/stale/paused）
   - `signals.only_reduce`：ONLY_REDUCE 风险模式快照（触发窗口/最近触发原因）
   - `signals.execute_plan`：执行确认信号（dry_run/新鲜度/ts；并标记 dry_run 结果文件是否存在/更“新”）
   - `signals.exec_quality`：执行质量红线信号（ok/category/failed 摘要 + age_sec/cap_age_sec）
   - `signals.cost_deviation`：成本偏离红线信号（ok/category/failed 摘要 + age_sec/cap_age_sec）
   - `signals.error_budget`：错误预算/冻结信号（freeze_change 是否触发 + age_sec/cap_age_sec）

## 升档/放量的最小口径（短仓盈利项目）

- 是否允许升档：看 `suggested_actions` 是否包含 `HOLD_UPGRADE` 或 `DO_NOT_UPGRADE`
- 常见升级阻断来源（对应 refs）：
  - 执行质量红线：`exec_quality:*` → `refs.exec_quality_redline_report`
  - 成本偏离红线：`cost_deviation:*` → `refs.cost_deviation_redline_report`
  - 资金费率风险：`profitability:FUNDING_RISK` → `refs.m14_profitability_report`
  - 净盈利被滑点吞噬：`profitability:NET_AFTER_SLIPPAGE_NEG` → `refs.cost_deviation_report`
  - 挤仓/短仓极端风险：`squeeze_risk:*` → `refs.pump_fade_gate_report`
  - 冻结变更（错误预算）：`signals.error_budget.category=FREEZE` → `refs.error_budget_report`
  - 风险约束缩量建议：`notional_scaler:*` → `refs.notional_scaler_report`
  - 归因覆盖率证据：`signals.profitability.stats.attribution_abs_income_symbol_ratio` → `refs.daily_attribution_report`
  - 盈利主要成本驱动：`signals.profitability.stats.dominant_cost_driver`（FUNDING/FEES/SLIPPAGE）

补充：裁判文件带版本字段，避免字段漂移影响工具链/LLM：

- `schema_version`
- `signals_version`
- `actions_version`

对应的 JSON Schema：`docs/evidence/decision_bundle_schema_v2.json`

建议：打包审计材料时优先以 `decision_bundle.refs` 为准（避免手工漏文件）。

历史与治理：

- `refs.decision_bundle_events`：裁判快照事件流（jsonl，便于做触发频率/误报治理统计）

## refs 的契约（建议统一约定，方便自动化与排障）

建议把所有 `refs` 的路径都视为 **相对 `OUTPUT_DIR` 的相对路径**，并满足：

- 任何 refs 指到的文件必须存在（或在“可选项”里明确允许缺失）
- refs 指到的报告应能被人类读取（json/md/txt）并包含 run_id 或日期

典型 refs 指向（示例，不限定）：

- `acceptance_runs/<run_id>/production_gate_report.json`
- `daily_reports/*`
- `error_budget_report.json`
- `reconciliation_report.jsonl`

## 从证据回到入口脚本（快速倒推）

当你拿到一个证据文件，按以下顺序倒推：

1) 文件路径（acceptance_runs / daily_reports / runs / 根目录关键文件）
2) 找对应工具入口（tools/production_gate.py / tools/daily_status.py / tools/phase_e_pipeline_controller.py 等）
3) 找测试用例（tests/ 里同名或相近的 test_*）

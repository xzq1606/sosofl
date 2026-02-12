# 一眼看懂 quant-sosofl（接手者 10 分钟版）

目的：让接手者不翻代码也能理解“系统在做什么、怎么跑、怎么看结论、哪里回滚”。

## 1) 系统一句话

最终目标：全自动 Binance 智能做空盈利性量化系统；实现路径以“可验收、可观测、可追溯、可回滚”为前置。每天自动生成 `execution_plan_YYYYMMDD.csv`，执行器按计划下单并持续产出证据链；Phase E/production_gate 用门禁决定是否放量或止血；日报给出“今天做不做、做多少、为什么”。  

## 2) 三条主链路（从输入到证据链）

### A. Pipeline（生成计划）
- 入口：`run_daily_pipeline.py`
- 输入：`configs/daily_pipeline_*.json` + 白名单 + 成本假设
- 输出（OUTPUT_DIR 根目录）：`execution_plan_YYYYMMDD.csv`、`pump_fade_canary.*`、`pump_fade_stability_matrix.*`
- 每次运行都会写 `runs/<run_id>/manifest.json`（追溯用）

### B. Executor（按计划执行）
- 入口：`run_executor_loop.py` → `run_executor.py`
- 核心输出：`healthcheck.json`、`executor_events.jsonl`、`risk_events.jsonl`、`reconciliation_report.jsonl`
- 执行结果证据：
  - 真实执行（dry_run=false）：`execute_plan_result.json`
  - 仅演练/预跑（dry_run=true）：`execute_plan_result_dry_run.json`

### C. Gates/Phase E（门禁与放量/回滚）
- 聚合门禁：`tools/production_gate.py`（落盘到 `acceptance_runs/<run_id>/production_gate_report.json`）
- Phase E 唯一裁判：`decision_bundle.json`（最终口径：decision/action/reasons/suggested_actions/refs）
- Phase E 决策明细：`pipeline_report.json`、`artifact_contracts_report.json`、`error_budget_report.json`
- Pump-Fade 门禁：`pump_fade_gate_report.json`（ok/reasons/decision_weight_mult）

## 3) 每天只看一个结论（日报）

- 入口：`tools/daily_status.py`
- 输出：`daily_status_simple.md`
- 重点：
  - Pump-Fade：启用/关闭、建议仓位系数、Top 候选、关闭原因
  - 归因与成本偏差：`daily_attribution.json`、`cost_deviation_report.json`

## 4) 当前“策略→产线”的标准姿势

策略先走“研究产物”，再走“门禁”，最后才影响真实规模：
- candidates（候选/解释字段）
- stability matrix（稳健性矩阵）
- gate report（ok/reasons/decision_weight_mult）

模板：`docs/strategy_module_template.md`

## 5) 放量与回滚怎么做（最短路径）

- 看放量 SOP：`docs/phase_e_rollout_runbook.md`
- 看交接版索引：`docs/handover/README.md`
- 看“本次关键改动与验收清单”：`docs/handover/14_recent_changes_2026-02-05.md`

# Phase E 事件复盘模板（证据链驱动）

## 0. 摘要

- 事件类型：NO-GO / 自动止血 / 回档 / 成本红线 / 执行错误 / 对账异常 / 官方对齐异常\n
- 发生时间窗口（UTC）：\n
- 影响档位（profile/MAX_TOTAL_NOTIONAL）：\n
- 影响范围（symbols/positions）：\n

## 1. 结论（一句话）

- 根因：\n
- 直接触发器（门禁/阈值/系统）：\n
- 最小修复动作：\n

## 2. 证据链（必须可点击/可复现）

- OUTPUT_DIR：\n
- acceptance_runs（最近 4 次）：\n
  - run_id1：production_gate_report.json（ok/failed）\n
  - run_id2：\n
- decision_bundle.json：decision/action/reasons/suggested_actions/refs（最终口径）\n
- pipeline_report.json：ok/reasons/steps\n
- error_budget_report.json：freeze_change/freeze_reasons\n
- exec_quality_redline_report.json：ok/failed/stats\n
- cost_deviation_redline_report.json：ok/failed/stats\n
- execute_plan_result.json：dry_run/mode/actions/order_error_count\n
- healthcheck.json：pause_entries/time_skew_ms/connectivity\n
- risk_events.jsonl：HALT/ONLY_REDUCE 触发记录（含 reason）\n
- alerts.jsonl：CRITICAL/WARNING 时间线\n

## 3. 时间线（按 ts_ms 复盘）

| ts_ms | 事件 | 证据（文件/字段） | 说明 |\n
|---:|---|---|---|\n
|  |  |  |  |\n

## 4. 根因分析（按类别写，不要混在一起）

- 策略/计划：\n
- 执行/成本：\n
- 风控/门禁：\n
- 系统/运维：\n

## 5. 修复与预防（必须可验收）

- 立刻修复（1 天内）：\n
- 机制修复（1 周内）：\n
- 长期优化（1 月内）：\n

## 6. 回归验证（必须写清楚怎么证明修好了）

- 单测/脚本：\n
- 复跑窗口：\n
- 通过标准：\n

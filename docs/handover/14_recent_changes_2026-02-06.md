---
title: 最近改动（2026-02-06）
---

# 最近改动（2026-02-06）

## Phase E 裁判信号补强：盈利 / Funding / 挤空风险

- decision_bundle 增加 signals.profitability：基于 `m14_profitability_report.json` 输出 OK/LOW_SAMPLE/REGRESSION/FUNDING_RISK，并带 age/cap 与误差带相关统计
- m14 盈利门禁显式纳入 funding：从 `income_events.jsonl` 聚合窗口内 FUNDING_FEE，写入 `m14_profitability_report.json`（支持 `min_sum_funding_usdt` / `require_income_events_present`）
- pump_fade_gate → decision_bundle.signals.squeeze_risk：输出 OK/CAUTION/HIGH_RISK，并在 HIGH_RISK 时建议 `DO_NOT_RESUME_ENTRIES_UNTIL_GATE_GO`（保守空仓/延长观察）

## 研究门禁：DSR/PBO 代理准入

- 新增 `research_stat_gate_report.json`：基于 `strategy_screening_report.json` 给出 DSR 概率代理与 PBO 代理；失败/告警时建议 `HOLD_UPGRADE`
- pipeline 的 `research_guardrails` gate 会自动生成该报表，并写入 refs，形成可审计证据链

## 研究统计升级：Trial 序列 + PSR/DSR/PBO（CSCV）

- `strategy_screening_report` 增加 trials_export：输出 `strategy_trials/strategy_trials_report.json`（可选保存 returns_tail），为正式 PSR/DSR/PBO 统计提供输入
- `research_stat_gate_report.json` 升级为 v2：当存在 trials_report 时计算 PSR/DSR（含自相关有效样本数）与 PBO-CSCV；否则回退到弱代理
- decision_bundle 增加 `signals.research_stat`，将研究统计门禁结果纳入统一裁判口径

## 容量敏感性门禁：放量前的成本压力预测

- 新增 `capacity_sensitivity_report.json`：基于 effective_cost_floor + risk_budget + m14 盈利代理，预测放量到不同 utilization 下的成本地板与 size_mult，并在风险过大时建议 `HOLD_UPGRADE/DO_NOT_UPGRADE`
- decision_bundle 增加 `signals.capacity`，把容量敏感性结论纳入裁判口径

## 自动化口径收敛：只读裁判优先

- auto_rollback 在 `PHASEE_AUTO_ROLLBACK_REQUIRE_M14_OK=1` 时优先从 `decision_bundle.signals.profitability` 判定盈利失败，并把 decision_bundle 摘要写入告警 payload（含 dry-run）

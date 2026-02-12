---
title: 最近改动（2026-02-07）
---

# 最近改动（2026-02-07）

## 交接模板更新

- 更新交接包模板，新增交接胶囊字段，便于复用与审计

## 方案进度交接（全自动盈利落地方案）

- 已覆盖阶段 1 与阶段 2 的关键落地：研究统计门禁（PSR/DSR/PBO-CSCV）与容量敏感性门禁，并接入 Phase E 裁判口径
- 已把 research_stat 与 capacity 统一纳入 decision_bundle.signals，并通过 Phase E pipeline 落盘证据链
- 下一步建议按方案推进：阶段 3（短空尾部风险自动治理，已起步 tail_risk gate）→ 阶段 4（Shadow/Champion-Challenger）

## 一键交接入口

- quantctl 新增 handoff pack，一键生成审计包、证据包并输出交接胶囊

### 交接胶囊

- 本次目标：把阶段 3（tail_risk 自动治理）与阶段 4（Shadow/Champion-Challenger）落地为可审计闭环
- 现状诊断（确认了哪些事实）：阶段 1/2 已完成并接入裁判口径；阶段 3 已具备 apply 自动止血；阶段 4 已具备只读对比 + 可选门禁
- 我做了什么（关键文件/入口）：tail_risk 高风险时 apply 自动写 ops_state.json.pause_entries=true；新增 shadow_cc_compare（写 shadow_cc_latest.json）与 shadow_cc_gate（写 shadow_cc_gate_report.json）；Phase E pipeline refs/decision_bundle.signals 接入 shadow_cc（signals_version=3）；quantctl 新增 phasee report shadow-cc
- 我没做什么（刻意不碰的范围）：未实现 champion↔challenger 的自动晋级/切换（promote）；未默认开启 gates.shadow_cc.enforce（默认只产出证据与建议动作）；未在服务器 systemd 上强制接入 shadow-cc 定时任务
- 验证（跑了什么/看了哪些产物路径）：运行 python -m tools.qa_check（全部通过）
- 结论（READY/HOLD/GO/NO-GO 等）：READY（代码与文档落盘完成；线上执行仍需按 runbook 启用与观测）
- 证据三元组（路径 + ts_ms + gate report）：路径=docs/handover/14_recent_changes_2026-02-07.md ts_ms=not_applicable gate_report=not_applicable
- 风险与回滚（撤销步骤与影响范围）：回滚这些变更会导致 Phase E 缺失 tail_risk 治理闭环与 Shadow 对比证据链；若只需止血可保持 gates.shadow_cc.enabled/enforce=false
- 下一步（按优先级 1-3 条）：1) 在线上 OUTPUT_DIR 跑 quantctl phasee report shadow-cc 并观察 shadow_cc_latest/报告稳定性 2) 校准 shadow_cc_gate 阈值并按需打开 gates.shadow_cc.enabled 3) 设计 promote 规则与回滚路径（champion/challenger 切换）并固化门禁

## 阶段 3 起步：tail_risk gate（短空尾部风险）

- 新增 tail_risk_gate（基于 live_pnl_daily.csv 的回撤/连亏检测）并接入 Phase E pipeline
- decision_bundle.signals 新增 tail_risk 信号，产物为 tail_risk_gate_report.json
- 配置入口：configs/tail_risk_gate_policy.json（支持按 MAX_TOTAL_NOTIONAL 的回撤百分比阈值）
- tail_risk 高风险时提供治理建议：DO_NOT_RESUME_ENTRIES_UNTIL_GATE_GO + ENFORCE_ONLY_REDUCE；在 --apply 模式会自动写入 ops_state.json.pause_entries=true

## 阶段 4 起步：Shadow / Champion-Challenger（只读对比）

- 新增 tools/shadow_cc_compare.py：在独立 shadow_dir 生成 challenger（不 publish），并与当前 champion execution_plan 做重合度/集中度（HHI）等对比，落盘 shadow_cc_report.json
- 默认配置：configs/shadow_cc_policy.json
- shadow_cc_compare 会写 OUTPUT_DIR/shadow_cc_latest.json；Phase E pipeline refs 会在存在时自动引用
- 新增 tools/shadow_cc_gate.py + configs/shadow_cc_gate_policy.json（可选门禁）：基于 shadow_cc_latest.json 输出 GO/CAUTION/NO_GO/SKIP，并写 shadow_cc_gate_report.json
- 新增 tools/shadow_cc_calibration_report.py：汇总 shadow_runs 历史给出 shadow_cc_gate_policy 阈值建议（写 shadow_cc_calibration_report.json/.md）
- 新增 tools/phase_e_auto_promote.py：基于 shadow_cc_gate 连续 GO 自动写 champion_strategy_override.json（可选 refresh_now），并落盘 auto_promote_report.json 与 promotions 备份目录；支持 rollback
- Phase E pipeline refresh 支持读取 champion_strategy_override.json 覆盖 screening_cfg/whitelist/max_positions 等，实现“策略切换”持久化
- 增加 systemd 参考单元：deploy/systemd/quant-sosofl-phasee-shadow-cc.service|.timer（定时产出 shadow_cc_latest.json）

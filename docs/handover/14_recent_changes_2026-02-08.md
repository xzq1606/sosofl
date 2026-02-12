---
title: 最近改动（2026-02-08）
---

# 最近改动（2026-02-08）

## Phase E：TESTNET stage（配置驱动软门禁）

- 新增 `configs/phase_e_pipeline_policy.json` 的 `stages.TESTNET`：将 testnet 环境下的多项门禁降级为“产出报告但不阻断（enforce=false）”
- controller 在 `BINANCE_TESTNET=1` 且 policy 存在 `TESTNET` stage 时，会优先使用 TESTNET stage（即使 `pipeline_state.json.stage` 旧值为 LIVE，也会自动覆盖）
- 目的：让 testnet 环境持续产生产物与证据链，不被 low-sample / only-reduce 等现实噪声长期卡死

## Phase E：产物契约与 pump_fade 稳定性矩阵修复

- 补齐 Phase E 产物契约必需字段：`status_snapshot/weekly_profit_review/cost_deviation/daily_attribution` 顶层补 `ok`
- 修复 `pump_fade_stability_matrix` 在净值比率 `<=0` 时 CAGR 产生 complex 导致 JSON 序列化失败的问题（CAGR 写为 `None`）

## 交付契约：代码/配置变更必须同步文档（FAIL 护栏）

- `tools/docs_sync_check.py` 升级为强制：只要检测到代码/配置变更，必须同时更新 1 个 `docs/*`（runbook/ADR 等）与当天 `docs/handover/14_recent_changes_YYYY-MM-DD.md`，否则直接 FAIL
- `tools/qa_check.py` 默认强制执行 `docs_sync_check`，缺失或失败则 qa_check 直接失败，从机制上避免“需要人提醒写文档”
- 补齐 skills 文档结构：`quant-docs-sync/quant-oneclick/quant-phasee` 增加“你需要提供/输出格式”小节以减少会话偏差

## Phase E：Testnet Day0 一键验收（真实成交样本起点）

- 新增 `tools/oneclick_day0.py`：以 `healthcheck/executor_events/live_pnl_snapshot/reconciliation/execute_plan_result` 为输入，输出 Day0 是否 READY 与 blockers，并提供 A 模式证据三元组
- 更新 runbook：`docs/phase_e_testnet_runbook.md` 与 `docs/phase_e_rollout_runbook.md` 增加一键入口

## Phase E：Stop/条件单链路一键验收（-4120 防线）

- 新增 `tools/oneclick_stop.py`：基于 `m9_stop_coverage_check` + 近窗口 `-4120/STOP_ORDER_INCOMPATIBLE` 证据，输出 STOP 链路是否 READY 与 blockers
- 更新 runbook：`docs/phase_e_testnet_runbook.md` 与 `docs/phase_e_rollout_runbook.md` 增加一键入口（升档前必跑）

## Phase E：oneclick_bundle 升级为“证据驱动 GO/NO-GO + 下一步动作”

- `tools/oneclick_bundle.py` 聚合 `oneclick_day0 + oneclick_stop + oneclick_conclude + oneclick_resume_check`，输出 GO/NO_GO、action、blockers，并固定输出 NEXT 建议动作（只读，不自动 apply）
- 更新运维文档：`docs/ops_oneclick_tools.md` 补充 bundle 已覆盖 Day0/Stop 的说明与输出结构

## Phase E：decision_bundle 成为副作用动作硬门控 + 一键执行器

- `tools/execute_plan.py`：当检测到将进行真实下单（do_live=true）时，默认要求 `decision_bundle` 为 `GO/CONTINUE` 且无 `HOLD_UPGRADE/DO_NOT_UPGRADE/PAUSE_ENTRIES` 等阻断建议，否则拒绝下单（可用 `--no-require-decision-bundle-go` 逃生）
- `tools/phase_e_apply_env_profile.py`：写 env 前可对齐 `decision_bundle`（有 OUTPUT_DIR 时默认执行该门控；无 OUTPUT_DIR 时仅记录未启用）
- `tools/oneclick_resume.py`：`--apply` 前强制 `decision_bundle` 门控，避免在裁判阻断/冻结时解封开仓
- 新增 `tools/oneclick_execute.py`：读取 `oneclick_bundle` 的 action，在你显式 `--apply` 时执行白名单动作并写 `alerts.jsonl` 留痕

## 运维入口：quantctl oneclick 补齐 day0/stop/execute

- `tools/quantctl.py oneclick` 增加 `day0/stop/execute` 子命令，统一服务器/本地入口与输出契约

## 运维入口：phasee autopilot 一键裁判 + 一键执行

- `tools/quantctl.py phasee autopilot`：先跑 pipeline controller 产出 decision_bundle，再调用 oneclick_execute（显式 --apply 才会执行副作用动作）

## 交接胶囊（A 模式：极简 + 建议）

### 极简结论（机器可审计）

- 结论：testnet Phase E pipeline 可稳定产生产物且不再长期 FREEZE
- 证据三元组：`/var/lib/quant-sosofl/phase_e_current/decision_bundle.json / 1770481648171 / /var/lib/quant-sosofl/phase_e_current/acceptance_runs/20260207_163139_fb138b69/production_gate_report.json`

### 深度建议（人可决策）

- 关键判断：TESTNET stage 只影响“是否阻断”，不影响报告生成；真正风险信号仍在各 gate report 内
- 风险与边界：务必确保 mainnet 环境 `BINANCE_TESTNET` 不被误设为 1（否则会误套 TESTNET stage）
- 下一步：
  - 如需更严格 testnet 验收：把 `stages.TESTNET` 内对应 gate 的 `enforce` 逐项打开，而不是改代码
  - 要推进到主网全自动：将 “TESTNET→LIVE（主网）” 的门禁与回滚路径写入 Phase E 主运行手册，并用 production_gate 连续 GO 作为升档依据

## 交接胶囊（A 模式：Phase E 升档阻断排查）

- 本次目标：定位 Phase E 升档阻断证据链并给出结论
- 现状诊断（确认了哪些事实）：production_gate 的 m9_execution_check 因 apply 过旧失败；pump_fade_gate 在 4h 区间 mean_return<0 且 eligible<3；daily_summary 显示 exec_samples=0 且 gate_ok 连续缺口；decision_bundle 要求 DO_NOT_RESUME_ENTRIES_UNTIL_GATE_GO
- 我做了什么（关键文件/入口）：读取 production_gate_report、daily_summary、pump_fade_stability_matrix、pump_fade_canary、decision_bundle、healthcheck、execute_plan_result
- 我没做什么（刻意不碰的范围）：未修改任何代码/配置；未执行 ops_pause/plan apply
- 验证（跑了什么/看了哪些产物路径）：/var/lib/quant-sosofl/phase_e_current/acceptance_runs/20260208_003908_9cecbb46/production_gate_report.json；/var/lib/quant-sosofl/phase_e_current/daily_reports/daily_summary_20260208.json；/var/lib/quant-sosofl/phase_e_current/pump_fade_stability_matrix.json；/var/lib/quant-sosofl/phase_e_current/pump_fade_canary.csv；/var/lib/quant-sosofl/phase_e_current/decision_bundle.json；/var/lib/quant-sosofl/phase_e_current/healthcheck.json；/var/lib/quant-sosofl/phase_e_current/execute_plan_result.json
- 结论（READY/HOLD/GO/NO-GO 等）：NO-GO（先修 Pump-Fade 与 M9 apply 过期问题）
- 证据三元组（路径 + ts_ms + gate report）：/var/lib/quant-sosofl/phase_e_current/daily_reports/m16_phase_e_upgrade_report_20260208.json / 1770511025290 / /var/lib/quant-sosofl/phase_e_current/acceptance_runs/20260208_003908_9cecbb46/production_gate_report.json
- 风险与回滚（撤销步骤与影响范围）：未做变更，无需回滚；保持 pause_entries 直到 gate GO
- 下一步（按优先级 1-3 条）：刷新 M9 apply 以满足 max_age_sec；重新跑 pump_fade 评分与稳定性矩阵并提升 eligible>=3；在 gate GO 后恢复开仓并补 exec_samples>=20

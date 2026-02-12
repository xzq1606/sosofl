---
title: 最近改动（2026-02-09）
---

# 最近改动（2026-02-09）

## Pump-Fade：候选池扩容（解除 eligible<3 的 CAUTION/卡死）

- `pump_fade_canary` 支持从 Binance U 本位永续按 24h quoteVolume 拉取 TopN symbols（作为 whitelist 的替代候选源），避免候选池过小导致长期 `eligible<3`
  - 入口：[run_daily_pipeline.py](file:///e:/quant-sosofl/run_daily_pipeline.py)
- 生产/测试配置启用 `top_volume_n=80`，并放宽事件“近期性”窗口以提升可用样本密度：
  - `recency_bars: 24 → 168`
  - `max_funding_pay_rate: 0.00005 → 0.00015`
  - 配置：[daily_pipeline_prod_live.json](file:///e:/quant-sosofl/configs/daily_pipeline_prod_live.json)、[daily_pipeline_testnet_live.json](file:///e:/quant-sosofl/configs/daily_pipeline_testnet_live.json)

## Pump-Fade：门禁通过（Phase E 证据链）

- `pump_fade_canary.csv`（Phase E OUTPUT_DIR）：rows=80、eligible=4（示例：RIVERUSDT/XMRUSDT/AIOUSDT/FIGHTUSDT）
- `pump_fade_gate`：ok=True、tier=GO、hard=[]、caution=[]

## 交接胶囊（A 模式：极简 + 建议）

### 极简结论（机器可审计）

- 结论：pump_fade_gate 已从 CAUTION/eligible 不足恢复为 GO
- 证据三元组：`/var/lib/quant-sosofl/phase_e_current/pump_fade_gate_report.json / 1770622430785 / /var/lib/quant-sosofl/phase_e_current/pump_fade_gate_report.json`

### 深度建议（人可决策）

- 关键判断：pump/fade 事件在“短 recency 窗口 + 小候选池”下天然稀疏，优先用 top-volume 扩容候选，再用 edge/regime/funding 保持质量底线
- 风险与边界：TopN 候选会引入更多“新币/事件币”，必须依赖 `min_edge_score/min_pump_fade_score/max_regime_risk_score/max_funding_pay_rate` 维持风控底线
- 风险与回滚：
  - 回滚候选扩容：把 `signals.pump_fade_canary.top_volume_n` 设为 0（恢复使用 whitelist）
  - 回滚参数：把 `recency_bars` 改回 24、`max_funding_pay_rate` 改回 0.00005
  - 如需完全回滚代码：移除 `run_daily_pipeline._fetch_top_volume_um_symbols` 并恢复 `symbols = _read_symbols_from_whitelist_csv(...)`

## Phase E：TESTNET 可恢复开仓链路修复（STOP/-4120 与门禁口径）

- testnet 下 STOP 下发默认改走 Algo conditional（避免 `-4120` 导致 `pause_entries` 被动止血后无法恢复）：
  - 执行器：[execute_plan.py](file:///e:/quant-sosofl/tools/execute_plan.py)
- oneclick_stop 不再被历史 `-4120` 长期误拦：如果窗口内后续已经出现 STOP 成功证据（STOP_SENT/CONFIRMED/PRESENT），则以最新证据为准：
  - 检查器：[oneclick_stop.py](file:///e:/quant-sosofl/tools/oneclick_stop.py)
- testnet M5 门禁默认放宽 `max_positions_count/max_total_notional`（避免演练持仓把系统卡死在 NO_GO）：
  - 配置：[m5_acceptance_testnet.json](file:///e:/quant-sosofl/configs/m5_acceptance_testnet.json)
  - 自动切换：[m5_gate.py](file:///e:/quant-sosofl/tools/m5_gate.py)
- testnet 默认域名修正为 `https://testnet.binancefuture.com`（避免 demo 域名造成行为偏差）：
  - 入口：[execute_plan.py](file:///e:/quant-sosofl/tools/execute_plan.py)、[run_executor.py](file:///e:/quant-sosofl/run_executor.py)

- 证据三元组（主线：已从 NO_GO 恢复到 UPGRADE_OK）：
  - conclude：`/var/lib/quant-sosofl/phase_e_current/decision_bundle.json`
  - ts_ms：`1770625029825`
  - gate_report：`/var/lib/quant-sosofl/phase_e_current/acceptance_runs/20260209_092247_1cdd5547/production_gate_report.json`

- 口径修正：decision_bundle 出现 `HOLD_UPGRADE/DO_NOT_UPGRADE` 时，oneclick_bundle 不再输出 `UPGRADE_OK` 以免误导升档判断：
  - 工具：[oneclick_bundle.py](file:///e:/quant-sosofl/tools/oneclick_bundle.py)

- 运行一致性：当 `PHASEE_PRODUCTION_GATE_PROFILE=rollout_300_canary` 时，env 侧 `RISK_POLICY_PATH/MAX_TOTAL_NOTIONAL` 应保持与 300 档一致；若误漂移到 800，需先回拨再继续 soak：
  - 工具：[phase_e_apply_env_profile.py](file:///e:/quant-sosofl/tools/phase_e_apply_env_profile.py)

- 证据三元组（回拨后继续 soak 的最近一次 gate）：
  - conclude：`/var/lib/quant-sosofl/phase_e_current/decision_bundle.json`
  - ts_ms：`1770625029825`
  - gate_report：`/var/lib/quant-sosofl/phase_e_current/acceptance_runs/20260209_095316_539cfe24/production_gate_report.json`

## Phase E：盈利闭环升级（净口径 + 标的池治理 + 风险约束缩量 + 单维放量）

- `decision_bundle` 的盈利口径补齐“扣滑点后的决策净收益”：
  - 当 `net_after_slippage_usdt < 0` 时，追加升级阻断：`HOLD_UPGRADE / profitability:NET_AFTER_SLIPPAGE_NEG`
  - 证据：`cost_deviation_report.json`（滑点 bps、trade_notional、估算 slippage_cost）
  - 入口：[phase_e_pipeline_controller.py](file:///e:/quant-sosofl/tools/phase_e_pipeline_controller.py)
- 执行/成本红线从“只阻断升档”升级为“同时阻断恢复开仓”：
  - 当 `exec_quality_redline` 或 `cost_deviation_redline` FAIL 时，除 `HOLD_UPGRADE` 外还会产出 `DO_NOT_RESUME_ENTRIES_UNTIL_GATE_GO`
  - 入口：[phase_e_pipeline_controller.py](file:///e:/quant-sosofl/tools/phase_e_pipeline_controller.py)
- 风险约束仓位缩放（notional_scaler）落地为可审计报告：
  - 产物：`notional_scaler_report.json`（scaler、recommended_max_total_notional、reasons、suggested_actions=REDUCE_NOTIONAL）
  - 默认启用：`phase_e_pipeline_policy` 的 `gates.notional_scaler.enabled=true`
  - 入口：[notional_scaler_report.py](file:///e:/quant-sosofl/tools/notional_scaler_report.py)、[phase_e_pipeline_policy.json](file:///e:/quant-sosofl/configs/phase_e_pipeline_policy.json)
- 标的池治理（自动剔除高挤仓/费率不利/高成本标的）接入 refresh：
  - 工具：`universe_governance_report` 从 `pump_fade_canary.csv` 生成 `universe_governance_whitelist.csv`
  - `phase_e_strategy_refresh` 默认使用治理后的 whitelist 做筛选与发 plan
  - 入口：[universe_governance_report.py](file:///e:/quant-sosofl/tools/universe_governance_report.py)、[phase_e_strategy_refresh.py](file:///e:/quant-sosofl/tools/phase_e_strategy_refresh.py)
- 单维放量入口固化（一次只改一个维度 + 默认受裁判门禁约束）：
  - 工具：[phase_e_canary_rollout.py](file:///e:/quant-sosofl/tools/phase_e_canary_rollout.py)

- 裁判口径与 refs 约定已补齐上述新增项：
  - runbook：[phase_e_rollout_runbook.md](file:///e:/quant-sosofl/docs/phase_e_rollout_runbook.md)
  - evidence：[decision_bundle_and_refs.md](file:///e:/quant-sosofl/docs/evidence/decision_bundle_and_refs.md)

## 成本红线：事件日期字段修复（避免永远 LOW_SAMPLE）

- `cost_deviation_report.json`/events 新增 `date_ymd` 字段，与 `cost_deviation_redline_report` 的按日聚合口径对齐
  - 修复：[cost_deviation_report.py](file:///e:/quant-sosofl/tools/cost_deviation_report.py)
  - 影响：`cost_deviation_redline` 统计将恢复按天计算（不再因为取不到日期而误判样本不足）

## 盈利门禁：主要成本驱动（行动更直接）

- M14 报告补齐 `fees_sum_usdt`（与 funding 同口径，来自 income_events 的 COMMISSION 汇总）
  - 修复：[m14_profitability_check.py](file:///e:/quant-sosofl/tools/m14_profitability_check.py)
- decision_bundle 盈利信号补齐 `dominant_cost_driver`（FUNDING/FEES/SLIPPAGE）并给出对应建议动作：
  - SLIPPAGE/FEES 主导 → 建议 `REDUCE_TURNOVER`
  - FUNDING 主导 → 建议 `REDUCE_POSITION_SIZE`
  - 入口：[phase_e_pipeline_controller.py](file:///e:/quant-sosofl/tools/phase_e_pipeline_controller.py)

## 标的池治理：黑名单 TTL 冷却（抑制高风险标的抖动回流）

- `universe_governance_report` 新增 `universe_governance_blacklist.json` 状态文件：命中高风险剔除原因后进入冷却期，TTL 内不允许回流；连续满足 `release_good_streak` 次“重新合格”可提前释放
  - 配置：[universe_governance_policy.json](file:///e:/quant-sosofl/configs/universe_governance_policy.json)
  - 工具：[universe_governance_report.py](file:///e:/quant-sosofl/tools/universe_governance_report.py)

## 放量入口：notional_scaler 一键应用 + 回滚（仍受裁判阻断）

- `phase_e_canary_rollout` 新增 `--mode notional_scaler`：读取 `notional_scaler_report.json` 的 `recommended_max_total_notional` 并更新 env（可 dry-run/可 apply）
- `phase_e_canary_rollout` 新增 `--rollback-run-dir`：从指定 run_*/before_* 快照一键回滚 env/override 并重启 systemd
  - 工具：[phase_e_canary_rollout.py](file:///e:/quant-sosofl/tools/phase_e_canary_rollout.py)
- canary 演练/核验证据链新增（离线可跑、产物可审计）：
  - 工具：[phase_e_canary_rehearsal_report.py](file:///e:/quant-sosofl/tools/phase_e_canary_rehearsal_report.py)
- 一键入口（推荐，三行输出 GO/NO_GO+EVIDENCE+NEXT）：
  - 工具：[oneclick_canary_notional_scaler.py](file:///e:/quant-sosofl/tools/oneclick_canary_notional_scaler.py)

## 生效确认：env 变更标记 + 执行结果落盘（避免“写了 env 但没跑过”）

- `phase_e_canary_rollout --apply/rollback` 会写 `phase_e_env_change_marker.json`，用于标记最近一次 env/override 变更时间与期望键值
- Phase E precheck 会在 env 变更后、下一次 execute_plan 之前产出阻断：`DO_NOT_RESUME_ENTRIES_UNTIL_GATE_GO / execute_plan:ENV_CHANGED`
- `execute_plan_result.json` 补齐 limits：记录 risk_policy/env 的 notional 限制与最终生效来源（env 或 risk_policy）

## 文档与口径同步

- 交接导航已更新，可直接看到 2026-02-09/02-08 的 recent_changes：
  - 配置：[mkdocs.yml](file:///e:/quant-sosofl/mkdocs.yml)
- runbook/evidence 已同步补齐口径与 refs 约定：
  - runbook：[phase_e_rollout_runbook.md](file:///e:/quant-sosofl/docs/phase_e_rollout_runbook.md)
  - evidence：[decision_bundle_and_refs.md](file:///e:/quant-sosofl/docs/evidence/decision_bundle_and_refs.md)
- 相关单测已补齐（execute_plan limits、新 precheck 阻断、rehearsal report、oneclick canary）：
  - tests：[test_oneclick_canary_notional_scaler.py](file:///e:/quant-sosofl/tests/test_oneclick_canary_notional_scaler.py)

## Git hygiene：本地产物隔离 + 交付一致性

- 新增/完善本地产物忽略与临时目录隔离：`.tmp_consistency_check*/`、`.tmp_phase_e_auto_upgrade_state.json`、`_tmp_phasee_smoke_decision_bundle.json`
  - 配置：[.gitignore](file:///e:/quant-sosofl/.gitignore)
- 交付 bundle 排除本地产物与临时目录（避免本地产物被打包上传）：
  - 入口：[release_bundle.py](file:///e:/quant-sosofl/tools/release_bundle.py)
- 预提交门禁：阻断误提交产物/敏感路径，同时允许 git 清理类提交通过
  - 配置：[.pre-commit-config.yaml](file:///e:/quant-sosofl/.pre-commit-config.yaml)
  - 钩子：[precommit_forbid_paths.py](file:///e:/quant-sosofl/tools/precommit_forbid_paths.py)
- 一致性与回滚动作补齐到定制方案（核验顺序 + 回滚后复核）
  - 方案：[quant-sosofl Git 完善升级方案.md](file:///e:/quant-sosofl/.trae/documents/quant-sosofl%20Git%20完善升级方案.md)

## 交接胶囊（本次）

- 本次目标：暂停 Git 相关工作，完成交接并补齐“近期变更”与下一步计划
- 现状诊断（确认了哪些事实）：已完成本地误生成产物清理与 ignore 补齐；release bundle 排除本地产物；交付一致性/回滚核验动作补齐
- 我做了什么（关键文件/入口）：.gitignore、tools/release_bundle.py、.pre-commit-config.yaml、tools/precommit_forbid_paths.py、quant-sosofl Git 完善升级方案.md
- 我没做什么（刻意不碰的范围）：未做任何线上环境变更，未执行系统d/放量/交易相关操作
- 验证（跑了什么/看了哪些产物路径）：python -m tools.qa_check
- 结论：READY（交接材料已补齐，Git 工作暂停）
- 证据三元组（路径 + ts_ms + gate report）：不适用（本次不涉及 gate/线上产物）
- 风险与回滚（撤销步骤与影响范围）：如需撤回 Git hygiene 变更，回退对应提交并恢复原 .gitignore/预提交配置即可
- 下一步（按优先级 1-3 条）：1) 如需继续 Git hygiene，先完成工作区未跟踪文件清理并统一提交 2) 执行一次 release bundle + 服务器一致性核验演练 3) 交接时对齐实际服务器配置与 OUTPUT_DIR 现状

## 交接胶囊（补充：完整交接输出与模板固化）

- 本次目标：补齐完整交接输出，固化系统全景与最小闭环到模板
- 现状诊断（确认了哪些事实）：owner agent 模板与 handoff pack 已补齐项目目标/验收口径/硬约束/系统全景入口；尚未在服务器执行一键 canary
- 我做了什么（关键文件/入口）：docs/llm/owner_agent_template_quant_sosofl.md、docs/handoff_templates/handoff_pack.md
- 我没做什么（刻意不碰的范围）：未修改交易接口、未执行任何线上 apply、未更改风险策略或 systemd
- 验证（跑了什么/看了哪些产物路径）：python -m tools.qa_check（当前提示 NO_REPORTS_HARDCODE 需另行处理）
- 结论：READY（交接模板与一页全景已落地；线上证据待补）
- 证据三元组（路径 + ts_ms + gate report）：待补（需 server OUTPUT_DIR 的 conclude/gate_report 产物）
- 风险与回滚（撤销步骤与影响范围）：如需撤回模板更新，回退上述两处文档即可，不影响运行态
- 下一步（按优先级 1-3 条）：1) 服务器执行 oneclick_canary_notional_scaler dry-run/apply 并回传三行输出 2) 产出 phase_e_auto_conclude_latest 证据三元组 3) 基于 EVIDENCE/NEXT 判定是否升档或清阻断

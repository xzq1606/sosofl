# Recent Changes (2026-02-11)

## Phase E：TESTNET 依赖预算/内部预算分层（解锁持续产样本）

- capital_readiness：引入 TESTNET stage overrides，并将 ONLY_REDUCE 事件分层为 `dependency_only_reduce_events` 与 `internal_only_reduce_events`；TESTNET 采用 internal cap=5，依赖类原因只做统计与告警，不再作为资本就绪的硬阻断。
- capital_readiness：报告输出新增 `top_dependency_reasons`，便于定位“外部抖动”与“内部执行缺陷”的治理优先级。
- capital_readiness：报告输出新增 `top_reasons_bucketed/top_dependency_reasons_bucketed`（归一化聚类），避免把带大段 HTTP 头/异常字符串的 reason 当成不同原因导致高基数，便于做治理优先级与趋势统计。
- oneclick_status：输出新增 capital_readiness 证据与“解锁倒计时”（基于 `risk.internal_only_reduce_last_ts_ms + window_hours`），便于值守判断“等窗口滚动”还是“立刻修复”。
- oneclick_status：production_gate 证据选择增强（current_run 报告缺失/ts_ms 为空时回退到最近一次有效 gate），并输出 `gate_run_id` 以便对齐证据链。
- oneclick_bundle：将 `capital_readiness:BLOCK` 与 `unlock_in_min` 纳入 blockers/建议输出，值守可直接判断“等窗口滚动”还是“必须修复”。
- oneclick_bundle：当 `ops_pause_reason=connectivity_failed` 时，从 `executor_events.jsonl` 的最新 `BINANCE_CONNECTIVITY/BINANCE_PRIVATE_PROBE` 提取失败 probe 与错误分类，纳入 blockers（例如 `connectivity:fail:time:NETWORK`），便于快速定位网络/时间戳/限频/权限问题。
- oneclick_bundle：JSON 输出增加 `internal_only_reduce_24h`（基于 `risk_events.jsonl` 汇总近 24h internal only-reduce 计数与 latest_ts），用于快速确认 internal 是否继续增长。
- oneclick_snapshot：新增只读快照工具，将 `oneclick_status/oneclick_bundle/capital_readiness_report` 固化到 `$OUTPUT_DIR/snapshots/<ts_ms>/` 便于值守留痕与对比。
- execute_plan：TESTNET 下对 `stop_qty_too_small` 的尾部场景做降噪处理，优先尝试扁平或记录为可审计事件，避免因极小仓位止损下发失败反复触发 internal only-reduce；并增强 stop 链路兜底：`-4116 duplicated` 与 confirm_failed 场景都会尝试通过 open_algo_orders 按 side/triggerPrice 匹配“已存在且有效”的止损单，减少误触发 missing_stop / confirm_failed only-reduce。
- execute_plan：对止损价格增加下限与 `stop_bps` 护栏（极端 bps 导致 stopPrice<=0 时自动修正，并写入 `STOP_BPS_CLAMPED` 事件），减少 `-4006 Stop price less than zero` 触发 missing_stop only-reduce。
- execute_plan：引入 serverTime 偏移修正（必要时 patch binance.api.get_timestamp，并写入 `BINANCE_TIME_OFFSET`），降低 TIME_SKEW 导致的止血与误触发。
- run_executor：risk_events.jsonl 增加结构化字段 `reason_code/reason_detail`（并附带 `prev_mode/prev_reason`），对 execute_plan_missing_stop* 等 ops_pause reason 做可解析归因，便于门禁与 oneclick 统计减少对子串的依赖。
- run_executor：当 ops_pause_reason 为 `connectivity_failed/api_failed/time_skew` 且探针连续稳定恢复时，自动清除 `ops_state.pause_entries` 并写入 `ops_pause_auto_cleared`（防止外部抖动后“卡死在 pause_entries=true”）。
- phase_e_pipeline_controller：hard_gate_only_reduce 支持依赖类 only-reduce 的自动恢复识别（结合 ops_state 的 auto_clear 与 alerts 证据）；并修复 `enforce=false` 时仍把 pipeline 判为 NO_GO 的口径错误（只做观测不阻断）。
- phase_e_status_snapshot：jsonl tail 改为按字节读取尾部，避免 executor_events 体量增长后 status_snapshot timer 被 OOM killer 杀死。
- phase_e_artifact_contracts：将 weekly_profit_review 与 pump_fade 产物标为 optional（并延长 max_age），避免非核心周报/长周期产物缺失导致 decision_bundle 被硬阻断。
- testnet m17：`configs/m17_a_to_b_acceptance_rolling48_testnet.json` 增加依赖类 only-reduce 子串忽略项，避免把 connectivity/probe 抖动长期计入 A->B 失败口径。

## 文档：长期治理口径固化

- 新增 `docs/phase_e_dependency_budget.md`：固化 Internal/Dependency 双预算、事实源产物字段与值守判定顺序。
- 更新 `docs/phase_e_testnet_runbook.md`：补充 capital_readiness 分层口径与证据产物引用。

## 回归与验收

- 本地回归：新增单测覆盖“TESTNET 依赖类 only-reduce 不计入 internal 计数”，并完成 `python -m pytest` 全绿。
- 服务器验收：`capital_readiness_report.json` 显示 `stage=TESTNET`，并输出两类计数与 reason 分布；当前仍会因 internal 计数超 cap 而 BLOCK（属于预期：暴露真实内部缺陷而非外部噪声）。

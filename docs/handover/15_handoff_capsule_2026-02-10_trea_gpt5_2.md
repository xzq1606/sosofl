# 交接胶囊（给下一个 Trae GPT-5.2 会话）

## GPT-5.2 快速上手（先跑这 3 条）
- 1) 只读结论（text）：`python -m tools.oneclick_bundle --output-dir "$OUTPUT_DIR" --format text --timeout-sec 60`
- 2) 只读全量（json）：`python -m tools.oneclick_bundle --output-dir "$OUTPUT_DIR" --format json --timeout-sec 60 > oneclick_bundle.json`
- 3) 连续性体检（只读）：`python -m tools.phase_e_continuity_check --output-dir "$OUTPUT_DIR" --window-minutes 180 --max-gate-age-sec 3600 --max-events-age-sec 900`

优先读这几个字段（避免被日志噪音淹没）：
- `oneclick_bundle.json`: `.verdict .action .blockers .evidence .continuity .decision_bundle.signals`

## 本次目标
- 将 Phase E testnet 从“反复止血/门禁误判”推进到“可稳定运行、证据链完整、下一步可继续放量/补研究”的状态，并把关键隐患固化为工具链与文档。

## 现状诊断（确认了哪些事实）
- 服务器 OUTPUT_DIR：`/var/lib/quant-sosofl/phase_e_current`
- 最新 oneclick_bundle（ts_ms=1770676673212）：`verdict=NO_GO action=HOLD_BY_OPS_HEARTBEAT`，blocker 为 `ops_heartbeat:auto_remediate_state_stale_or_missing`（属于无人值守心跳类阻断，不是交易链路失败）。
- 运行面关键事实（同 bundle）：
  - `pause_entries=false`（允许开仓）
  - `reconciliation_ok=true`（对账 OK）
  - `stop=STOP_READY`（止损覆盖 OK）
  - `production_gate ok=true`
  - `conclude_status=READY_TO_UPGRADE`（但升级仍应被 research/capital_readiness 阻断项约束）
- 当前执行计划（服务器）：`execution_plan_latest.csv` 为 3 币等权：
  - ETH/USDT 50, BNB/USDT 50, LTC/USDT 50（见证据路径）。

## 我做了什么（关键文件/入口）
- 服务器侧（止血根因治理 + 稳态恢复）：
  - 把 150 档位 execution plan 调整为 `ETH/BNB/LTC`，避开 BTC/SOL/DOGE 在小资金档位的 minQty/stop 可行性问题。
  - 跑通 stop 链路与恢复开仓（现在 `pause_entries=false` 且 stop ready）。
- 工具链增强（防复发）：
  1) 新增 plan 可行性报告：`tools/plan_feasibility_report.py` + `configs/plan_feasibility_policy.json`
     - 覆盖：minQty/stepSize/minNotional、集中度（≥3 币+单币≤0.35）、估算 algo 订单上限（MAX_NUM_ALGO_ORDERS 相关）。
     - 产物：`plan_feasibility_report.json` + `plan_feasibility_summary.md`
  2) 将 plan 可行性写入 Phase E pipeline 证据链：
     - 改动：`tools/phase_e_pipeline_controller.py` + `configs/phase_e_pipeline_policy.json`
     - 效果：`pipeline_report.json.refs` 新增 `plan_feasibility_report/summary` 指针，并记录 `steps`。
  3) 修复 m9 dry-run 污染门禁：
     - 改动：`tools/m9_execution_check.py`
     - 口径：优先读 `execute_plan_result.json`（live apply），仅在缺失时回退 `execute_plan_result_dry_run.json`，避免“dry-run 更新更近导致跳过 require_stops”。
- 文档固化：
  - `docs/phase_e_rollout_runbook.md`：新增 dry-run 污染场景与手工执行注意事项（必须 source `/etc/quant-sosofl/env.phase_e`）。
  - `docs/phase_e_artifacts_matrix.md`：把 plan_feasibility 产物加入矩阵（生产者/消费者/定时器写盘项）。
  - `docs/ops_oneclick_tools.md`：补充手工 execute_plan 的 env 加载规范。
  - `docs/handover/14_recent_changes_2026-02-10.md`：追加上述变更摘要。

## 我没做什么（刻意不碰的范围）
- 没有推动升档/放量到 300+（因为 research_stat_gate/capital_readiness 等升级资格仍未补齐，并且 ops_heartbeat 当前阻断 oneclick_bundle）。
- 没有调整策略逻辑/alpha 生成，仅做“执行计划与可行性/门禁/证据链”治理。
- 没有修改服务器 systemd unit 文件（只在 repo 与 OUTPUT_DIR 层面补齐工具与产物；systemd 状态需下一位按权限排查）。

## 验证（跑了什么/看了哪些产物路径）
- 服务器端验证：
  - `oneclick_bundle` / `oneclick_status` / `oneclick_stop`：确认 `pause_entries=false`、stop ready、gate ok、recon ok。
  - `plan_feasibility_report.json`：确认 status=PASS，且三币均满足 filters（minQty/stepSize/minNotional）。
  - `m9_execution_check`：服务器侧输出 `dry_run=false` 且 `stop_evidence_count=3`（证明不再被 dry-run 污染）。
- 本地验证：
  - `python -m tools.qa_check`：通过（包含对 Phase E pipeline / gates 的回归）。

## 结论（READY/HOLD/GO/NO-GO）
- 当前状态：运行面 READY（可开仓、对账 OK、止损覆盖 OK），升档面 HOLD（研究统计与资本 readiness 未满足）。
- oneclick 结论：`NO_GO action=HOLD_BY_OPS_HEARTBEAT`（仅因无人值守心跳：auto_remediate_state 过期/缺失）。

## 证据三元组（路径 + ts_ms + gate report）
- 结论文件：`/var/lib/quant-sosofl/phase_e_current/daily_reports/phase_e_auto_conclude_latest.json`
- ts_ms：`/var/lib/quant-sosofl/phase_e_current/healthcheck.json`（latest ts_ms=1770676662271）
- gate report：`/var/lib/quant-sosofl/phase_e_current/acceptance_runs/20260209_223419_9e39feb7/production_gate_report.json`

补充证据：
- 当前计划：`/var/lib/quant-sosofl/phase_e_current/execution_plan_latest.csv`
- plan 可行性：`/var/lib/quant-sosofl/phase_e_current/plan_feasibility_report.json`
- pipeline refs：`/var/lib/quant-sosofl/phase_e_current/pipeline_report.json`（含 plan_feasibility refs）

## 风险与回滚（撤销步骤与影响范围）
- 风险 1：ops_heartbeat blocker 会让 oneclick_bundle 持续 NO_GO（HOLD_BY_OPS_HEARTBEAT），影响无人值守裁决链路。
  - 回滚/止血：不影响交易链路本身，但会影响“自动恢复/升档”动作的准入；必要时保持 HOLD_UPGRADE，不做 apply。
- 风险 2：`BINANCE_CALL_FAILED -1022 Signature not valid`（order_read）可能导致 resume_check 被 `binance_call_failed_recent` 阻断。
  - 回滚/止血：不做任何需要私有接口的 apply；优先排查密钥/时间偏移/签名路径（见下一步）。
- 风险 3：小资金档位加入不合适标的会再次触发 `stop_qty_too_small` / `missing_stop`。
  - 回滚/止血：先跑 `plan_feasibility_report` 与 `oneclick_stop`，不通过则不要解封/不要升档。

## 下一步（按优先级 1-3 条）
1) 解决 `ops_heartbeat:auto_remediate_state_stale_or_missing`：排查 systemd 的 `quant-sosofl-phasee-auto-remediate` 是否在跑、是否写入 `/var/lib/quant-sosofl/phase_e_state/auto_remediate_state.json`（当前 MCP 对 state_dir 无权限，需更高权限或在 allowlist 增加只读路径）。
2) 解决 `-1022 Signature not valid`：核对 testnet 私钥/签名时间偏移；重点看 `executor_events.jsonl` 的 `TIME_SKEW_SAMPLE` 与私有 probe 结果，必要时重启带正确 env 的 executor-loop。
3) 补齐升档资格：让 `strategy_trials/strategy_trials_report.json` 产出有效 trials，使 `research_stat_gate_report ok=true`；同时积累 `production_gate_consecutive_ok` 到 required=8 与 `exec_samples>=20`。

---

## 追加（2026-02-10 增量）：strategy-refresh 语义收敛 + 硬门禁

说明：本段用于覆盖上文“未修改 systemd unit”的旧表述。后续已完成 strategy-refresh 的端到端修复、systemd 配置更新与服务器验证，并把误用/误发布风险固化为硬门禁。

- strategy-refresh 入口（systemd）：
  - `deploy/systemd/quant-sosofl-phasee-strategy-refresh.service` 已更新为 `--whitelist-csv AUTO` + `configs/strategy_screening_policy_phase_e.json`，并设置 `Wants/After=quant-sosofl-phasee-pipeline-controller.service`。
- whitelist 同源：
  - refresh 会从 `pump_fade_canary.csv` 导出 `pump_fade_gate_eligible_whitelist.csv`（避免误用与策略无关的 whitelist）。
- 硬门禁（阻断误发布）：
  - 默认要求 `pump_fade_gate_report.json tier>=GO` 且新鲜度<=6h，并校验 candidates 路径一致；不满足则写 `strategy_refresh_report.json` 并 `exit=2`，不会 publish。
- 文档入口：
  - `docs/phase_e_strategy_refresh_runbook.md`
  - `docs/phase_e_strategy_refresh_acceptance_checklist.md`

# Phase E 放量路径 Runbook（门禁驱动）

本文档将来自“咨询团队盈利性建议”的放量流程要求，转化为可复现的命令、门禁与证据链产物，用于落地与复盘。

## 0. 适用范围

- 适用：Phase E 执行服务（含 Testnet LIVE 与 Production 灰度/放量）
- 核心目标：每次升档都能留下“可审计”的证据链（门禁报告 + 关键产物）

## 1. 关键目录与证据链

- OUTPUT_DIR（服务器示例）：`/var/lib/quant-sosofl/phase_e_current`
- 必看产物：
  - `healthcheck.json`
  - `executor_events.jsonl`
  - `alerts.jsonl`
  - `acceptance_runs/<run_id>/acceptance_run.json`
  - `acceptance_runs/<run_id>/acceptance_events.jsonl`
- production_gate 标准化落盘：
  - `acceptance_runs/<run_id>/production_gate.log`
  - `acceptance_runs/<run_id>/production_gate_report.json`
- Gate 报告（建议统一写入 OUTPUT_DIR）：
  - `testnet_live_gate_report_*.json`
  - `phase_gate_report_*.json`（若你把输出重定向/封装为文件）
  - `production_gate` 的 stdout 同步写入 `acceptance_runs/<run_id>/production_gate.log`
- 状态聚合（推荐固化为“每次决策的起点”）：
  - `status_snapshot.json`（当前状态快照，聚合 soak + gate + risk + pnl）
  - `decision_bundle.json`（最终裁判口径：decision/action/reasons/suggested_actions/refs/连续 GO 计数）
  - `artifact_contracts_report.json`（关键产物契约与新鲜度校验；缺失/过期会写入 `alerts.jsonl`）
  - `pipeline_report.json`（pipeline 决策汇总：ok/freeze_change/reasons/steps）
  - `shadow_cc_latest.json`（阶段 4：Shadow/Champion-Challenger 对比的最新指针：包含 report 路径与简报）
  - `phase_e_soft_gate_report.json`（软门禁“若硬化将阻断”的原因统计：不会改变决策，只用于挑选后续要硬化的门禁）
  - `soft_gate_events.jsonl`（软门禁事件流：用于计算触发率与稳定性）
  - `daily_reports/phase_e_auto_conclude_latest.json`（自动结论：升级资格 READY/HOLD + 原因）
  - `daily_reports/phase_e_auto_conclude_latest.md`（一页结论：可直接发群/留痕）
  - `error_budget_report.json`（错误预算：budget_ok/freeze_change + 燃烧窗口明细；freeze_change=true 时冻结变更/升档）
  - `capital_readiness_report.json`（是否允许加钱：ALLOW_TINY/ALLOW_SMALL/BLOCK + 原因）
  - `weekly_profit_review.json`（周复盘：收益/回撤/成本/执行质量/异常分布）
  - `options_expiry_overlay_calibration_report.json`（Expiry Overlay 回放校准：活跃天数/倍率/建议，供周复盘归因）
  - `exec_quality_redline_report.json`（执行质量红线：timeout/error/duplicate 等滚动统计 + ok/failed）
  - `cost_deviation_redline_report.json`（成本红线：fee+slippage 的滚动统计 + ok/failed）
  - `pump_fade_canary.json`（Pump-Fade 候选清单：含硬门槛 eligible/原因）
  - `pump_fade_stability_matrix.json`（Pump-Fade 稳定性矩阵：跨 interval/cost 的统计汇总）
  - `pump_fade_gate_report.json`（Pump-Fade 门禁：NO-GO 会进入统一止血链路）

> 变更冻结硬规则：`error_budget_report.json` 中 `freeze_change=true` 时，仅允许止血/回滚/降风险（例如降档、关闭增强、ONLY_REDUCE），禁止升档与任何放宽阈值/增强路径。

## 1.4 自动得出结论（升级资格）

目标：把“观测 24–48h”变成“自动持续出结论”，随时可收口，不再傻等。

推荐以 `production_gate` 连续 GO、`execute_plan_result.json` 执行确认、`healthcheck.json` 新鲜度/暂停状态、以及 `daily_summary_YYYYMMDD.json` 的 M16 摘要作为判定基础，统一落盘到一页结论文件。

```bash
export OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.phase_e_auto_conclude \
  --output-dir "$OUTPUT_DIR" \
  --write-latest \
  --write-alert
```

返回码约定：
- `0`：READY_TO_UPGRADE（满足升档资格）
- `2`：HOLD_UPGRADE / INSUFFICIENT_DATA（不满足或数据不足，查看 reasons）

### Testnet Day0（真实成交样本起点）

目标：在进入 mainnet 之前，先证明“真实成交 + 可对账样本”已经出现且链路稳定。

```bash
export OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.oneclick_day0 --output-dir "$OUTPUT_DIR"
```

### Stop/条件单链路验收（Binance -4120 防线）

目标：在放量/升档前证明 STOP 下发与覆盖校验稳定，避免 -4120 破坏止损链路。

```bash
export OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.oneclick_stop --output-dir "$OUTPUT_DIR"
```

### 自动升级 vs 自动结论

- `phase_e_auto_conclude`：只负责“自动得出结论 + 留痕”，不做任何有副作用的升级动作。
- 自动升级由 `phase_e_pipeline_controller` 的 upgrade 步骤驱动（内部调用 `phase_e_auto_upgrade`）。当满足升级条件时，若 policy 开启 `actions.apply_upgrade=true` 且 `actions.auto_apply_upgrade=true`，controller 会尝试执行升级动作；否则只写证据链与建议动作。
- 默认策略建议采用“半自动”：`actions.auto_apply_upgrade=false`，且 `phase_e_auto_upgrade` 还需要 `PHASEE_ALLOW_AUTO_UPGRADE=1` 才允许真实写盘升档（双重保险）。
- 紧急止血开关：设置 `PHASEE_DISABLE_AUTO_APPLY_UPGRADE=1` 可强制关闭 controller 的自动升级尝试（仅保留结论/证据链，不会升档）。

## 1.4.2 盈利导向推进（短仓专属）

目标：把“能不能升档/放量”从主观判断变成可审计清单：先确保可持续净盈利（扣费+资金费率+滑点）与短仓风险预算健康，再升档。

### 裁判口径（不要混用）

- 运行是否健康：`oneclick_status` 的 `pause_entries` + `gate_ok`
- 是否允许升档：`decision_bundle.json` 的 `suggested_actions`（出现 `HOLD_UPGRADE/DO_NOT_UPGRADE` 则禁止升档）
- 升档资格主裁判：`daily_reports/phase_e_auto_conclude_latest.json`（`status=READY_TO_UPGRADE` 才算“具备升档资格”；已包含 production_gate 连续 GO + execute_plan_confirm + healthcheck/pause 以及 error_budget/capital_readiness/pump_fade_gate 等关键硬门槛）
- 升档器的最终判定：`phase_e_auto_upgrade --dry-run`（会读取 decision_bundle 并阻断升级）

### 你真正要清的 blockers（按优先级）

- 硬阻断（DO_NOT_UPGRADE）：例如 `a_to_b_gate_ok=false`
- 执行与成本红线（HOLD_UPGRADE + DO_NOT_RESUME）：`exec_quality:*`、`cost_deviation:*`
- 挤仓/短仓极端风险（HOLD_UPGRADE/DO_NOT_UPGRADE）：`squeeze_risk:*`（来自 `pump_fade_gate_report.json`）
- 资金费率风险（HOLD_UPGRADE）：`profitability:FUNDING_RISK`（来自 `m14_profitability_report.json`）
- 净盈利被滑点吞噬（HOLD_UPGRADE）：`profitability:NET_AFTER_SLIPPAGE_NEG`（来自 `cost_deviation_report.json`）
- 盈利主要成本驱动（辅助决策动作）：`profitability_driver:*`
  - `profitability_driver:SLIPPAGE|FEES`：建议 `REDUCE_TURNOVER`
  - `profitability_driver:FUNDING`：建议 `REDUCE_POSITION_SIZE`
- 风险约束缩量建议（REDUCE_NOTIONAL）：`notional_scaler:*`（来自 `notional_scaler_report.json`）
- 风险预算/集中度（HOLD_UPGRADE）：`risk_budget_*`、`position_risk_*`、`concentration_budget_*`

### 群内留痕模板（结论 + 证据三元组 + 下一步）

建议每天只贴三行（机器可审计 + 人可决策）：

- 结论：`GO action=... blockers=...`（来自 `oneclick_bundle --run-conclude`）
- 证据三元组：`conclude=... ts_ms=... gate_report=...`
- 下一步：只写 1 条（清哪个 blocker / 继续 soak / 执行哪条 dry-run）

### 放量 canary（单维变更入口）

- 工具：`python -m tools.phase_e_canary_rollout`
- 原则：一次只改一个维度（profile 或 risk_policy 或 notional），每次变更都写 `OUTPUT_DIR/canary_rollouts/run_*/canary_rollout_report.json`
- notional_scaler 一键应用（仍受 decision_bundle 阻断）：`python -m tools.phase_e_canary_rollout --mode notional_scaler --apply`
- 一键回滚：指定 run_dir 恢复快照：`python -m tools.phase_e_canary_rollout --mode notional --rollback-run-dir "$OUTPUT_DIR/canary_rollouts/run_<ts>" --apply`
- 演练/核验（证据链）：`python -m tools.phase_e_canary_rehearsal_report --output-dir "$OUTPUT_DIR" --write-report`
- 一键入口（推荐）：`python -m tools.oneclick_canary_notional_scaler --output-dir "$OUTPUT_DIR"`（dry-run）与 `--apply`（执行）

### 标的池治理（把“高挤仓/费率不利/高成本”自动剔除）

- 工具：`python -m tools.universe_governance_report --output-dir "$OUTPUT_DIR" --write-report`
- refresh 默认会先生成 `universe_governance_whitelist.csv`，再基于该 whitelist 做筛选与发 plan
- 黑名单 TTL 冷却：当 symbol 因高风险原因被剔除后，会写入 `universe_governance_blacklist.json` 并在 TTL 内阻止其回流；若连续满足 `release_good_streak` 次“重新合格”，则提前解除冷却
- 策略刷新闭环与硬门禁：详见 `phase_e_strategy_refresh_runbook.md`（包含 `pump_fade_gate_report.json tier>=GO + 新鲜度<=6h + candidates 同源` 的 publish 阻断规则）

## 1.4.3 升级/回滚 SOP（证据化，做空专属）

目标：升级动作必须“先只读演练、再可审计 apply、再观察窗口”，且任何回滚都能用证据三元组复盘。

只读预检（不改变线上状态）：

```bash
export OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current
set -a
source /etc/quant-sosofl/env.phase_e
set +a
cd /opt/quant-sosofl

/opt/quant-sosofl/.venv/bin/python -m tools.oneclick_bundle --output-dir "$OUTPUT_DIR" --format text --timeout-sec 30
/opt/quant-sosofl/.venv/bin/python -m tools.jsonl_budget_report --output-dir "$OUTPUT_DIR" --write-report --write-md
/opt/quant-sosofl/.venv/bin/python -m tools.phase_e_auto_upgrade --output-dir "$OUTPUT_DIR" --dry-run
```

执行升级（有副作用，必须在 `oneclick_bundle` 显示 blockers=none 后执行）：

```bash
export OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current
set -a
source /etc/quant-sosofl/env.phase_e
set +a
cd /opt/quant-sosofl

/opt/quant-sosofl/.venv/bin/python -m tools.oneclick_snapshot --output-dir "$OUTPUT_DIR" --tag pre_upgrade
/opt/quant-sosofl/.venv/bin/python -m tools.phase_e_auto_upgrade --output-dir "$OUTPUT_DIR" --apply
/opt/quant-sosofl/.venv/bin/python -m tools.oneclick_snapshot --output-dir "$OUTPUT_DIR" --tag post_upgrade
```

回滚扳机（满足任一立即止血并回滚到上一档配置快照）：
- `INTERNAL24H` 增长且 reason 非依赖类（非 `ops_pause:*`）
- `reconciliation` 变为非 OK
- `ONLY_REDUCE/HALT` 触发且无法自动恢复
- `exec_quality_redline` 或 `cost_deviation_redline` 进入 FAIL

回滚最小动作：

```bash
export OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.ops_pause on --reason rollback_triggered
```

## 1.4.4 GO/NO-GO 清单（做空升级资格，>=10 项）

以 `decision_bundle.json` 为主裁判口径，以下条目都必须可在 OUTPUT_DIR 产物中自证：

- `decision_bundle.decision=GO` 且 `action=UPGRADE_OK/CONTINUE`，且 `suggested_actions` 不含 `DO_NOT_UPGRADE/HOLD_UPGRADE`
- `decision_bundle.cfg_evidence` 存在，且能追溯 `phase_e_pipeline_policy.json` 与当前 `RISK_POLICY_PATH` 的 sha256
- `healthcheck.json.pause_entries=false` 且新鲜度在 cap 内
- `INTERNAL24H total=0` 或仅出现依赖类原因并已 auto_clear
- `reconciliation_report.jsonl` 近窗口 severity=OK，且 diffs=0
- `exec_quality_redline_report.json ok=true`（或处于 LOW_SAMPLE 但明确不升级）
- `cost_deviation_redline_report.json ok=true`（或处于 LOW_SAMPLE 但明确不升级）
- `data_quality_report.json status!=FAIL`（observe 下 FAIL 会降级为 WARN，但必须有 reasons/warnings 可解释）
- `squeeze_risk_report.json status!=FAIL`（挤仓/跳空高风险时禁止升级）
- `funding_risk_report.json status!=FAIL`（funding 翻转尾部高风险时禁止升级）
- `liquidity_gate_report.json status!=FAIL`（滑点/费用显著恶化时禁止升级）
- `jsonl_budget_report.json status!=FAIL`（避免日志膨胀触发 OOM/慢读）

隐患对照表（异常→证据→动作）见：`docs/phase_e_short_hazards_matrix.md`。
启用自动升级（会修改生产 gate profile/风险策略等，需要严格受控）：

```bash
export OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.phase_e_pipeline_controller --output-dir "$OUTPUT_DIR" --apply
```

## 1.4.1 阶段 4：Shadow / Champion-Challenger（只读对比）

目标：先用“影子对比”验证 challenger 与 champion 的分歧（重合度/集中度），不 publish、不 apply、不影响实盘。

产物：
- `shadow_runs/run_<ts>/shadow_cc_report.json`
- `shadow_cc_latest.json`（指向最新 report，便于被 pipeline refs 引用）
- `shadow_cc_gate_report.json`（可选：基于 shadow_cc_latest 的门禁结论）

```bash
export OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.quantctl phasee report shadow-cc --output-dir "$OUTPUT_DIR"
```

可选：启用 Shadow 对比门禁（默认不 enforce，不会直接影响 GO/NO-GO，只产出建议动作；需要时可在 pipeline policy 打开 gates.shadow_cc.enabled=true）：

```bash
export OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.shadow_cc_gate --output-dir "$OUTPUT_DIR" --cfg configs/shadow_cc_gate_policy.json --write-report
```

可选：输出 Shadow 门禁阈值校准建议（只产出报告，不会自动改配置）：

```bash
export OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.quantctl phasee report shadow-cc-calibration --output-dir "$OUTPUT_DIR" --write-report
```

阶段 5（全自动策略切换，promote challenger）起步：

- `phase_e_auto_promote.py` 会基于 `shadow_cc_latest.json` + `shadow_cc_gate_report.json` 的连续 GO，写入 `champion_strategy_override.json`（供 pipeline refresh 读取），并落盘 `auto_promote_report.json` 与 promotions 备份目录。
- 默认不开启：需要在 `configs/phase_e_pipeline_policy.json` 打开 `promote.enabled=true`，并把 `actions.apply_promote=true` 且 `actions.auto_apply_promote=true`（或设置 `PHASEE_AUTO_APPLY_PROMOTE=1`）。
- 执行保护：真实写盘 promote 仍需要 `PHASEE_ALLOW_AUTO_PROMOTE=1`（双重保险）。

## 1.6 常见故障与恢复（止血）

### 场景 A：自动回滚后 pause_entries=true（系统不再开新仓）

识别信号：
- `healthcheck.json` 中 `pause_entries=true`
- `ops_state.json` 中 `pause_entries=true` 且 `reason` 常见为 `phase_e_pipeline_no_go`

最小动作（先证据、后解封）：

```bash
export OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.production_gate --profile "${PHASEE_PRODUCTION_GATE_PROFILE:-rollout_300}"
/opt/quant-sosofl/.venv/bin/python -m tools.ops_pause off --reason resume_after_gate_go
```

备注：解除 `pause_entries` 前必须保证 `production_gate` 为 GO；否则等价于带伤放量。

### 场景 B：m9_execution_check “apply too old”

识别信号：
- `production_gate` failed 包含 `m9_execution_check`
- 日志包含：`apply too old age_ms=... cap_ms=...`

最小动作：
- 确保 `/etc/quant-sosofl/env.phase_e` 中 `APPLY_EXECUTION_PLAN=1`、`CONFIRM_EXECUTE_PLAN=1`
- 重启 executor-loop，等待 `execute_plan_result.json` 的 `ts_ms` 推进

### 场景 C：订单报 -4120（Algo Order API only supports reduceOnly=true）

识别信号：
- `executor_events.jsonl` 出现 `ORDER_ERROR` 且报文包含 `-4120`

最小动作：
- 确保 `USE_ALGO_STOP=1`（STOP 走 algo conditional 下发，reduceOnly）
- 复跑 `production_gate`，确认 `m9_stop_coverage_check` 与 `m9_execution_check` 均为 PASS

### 场景 D：m16_exec_quality_redline_check “统计口径放大”

识别信号：
- `exec_quality_redline_report.json` 中 `order_error_rate.p90`/`duplicate_rate.p90` 异常偏大
- 但当天 `exec_quality_daily_YYYYMMDD.json` 的 `orders=0` 且 `order_error_count=0`

最小动作：

```bash
export OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.directional_exec_quality_daily --output-dir "$OUTPUT_DIR" --date "$(date +%Y%m%d)"
/opt/quant-sosofl/.venv/bin/python -m tools.exec_quality_redline_report --output-dir "$OUTPUT_DIR" --cfg configs/exec_quality_redline_policy_live.json --write-report
```

建议：
- Testnet/Canary 阶段建议用 `configs/exec_quality_redline_policy_canary.json`（避免低成交期被 `fill_rate` 卡死）
- redline 计算建议启用 `min_orders_for_rate`（避免低样本天分母过小导致比率失真）

### 场景 E：pause_entries 由 `execute_plan_stop_qty_too_small` 触发（小资金 + minQty）

识别信号：
- `oneclick_status`：`pause_entries=true`，且 `ops_pause_reason=execute_plan_stop_qty_too_small:<SYMBOL>`
- `executor_events.jsonl`：出现 stop/订单相关事件，但随后被 `qty too small` 或 “stop 覆盖不足”类逻辑触发止血

根因解释：
- 当单币目标仓位低于交易所 `minQty`（例如 BTCUSDT 的 `minQty=0.001`），系统无法为该仓位稳定下发可覆盖的 stop，从而主动止血，避免“无止损暴露”。

最小动作（按优先级）：
- 调整 execution plan：在小资金阶段避免把 `minQty` 较高的标的纳入（典型：150 档位下先不包含 BTC），或提高总预算到可满足最小下单量
- 复跑 stop 链路验收：`python -m tools.oneclick_stop --output-dir "$OUTPUT_DIR"`，确认 stop 相关检查转为 `STOP_READY`
- 满足 resume 准入后解封：`python -m tools.oneclick_resume --output-dir "$OUTPUT_DIR" --apply`

注意：
- 如果解封后很快又回到 `pause_entries=true`，通常说明 “执行计划仍无法满足最小 stop 覆盖”，此时不应反复解封，应先修正 plan 或资金档位。

### 场景 F：dry-run 产物“污染”导致 m9_execution_check 误判（跳过 stop 校验）

识别信号：
- `production_gate_report.json` 的 `m9_execution_check` 输出里出现 `dry_run=true`，但你明明希望验收的是 live apply
- `OUTPUT_DIR` 同时存在 `execute_plan_result.json` 与 `execute_plan_result_dry_run.json`，且 dry-run 文件更新时间更近

根因解释：
- m9 执行验收会读取执行结果产物。如果错误地“优先选择了最新的 dry-run 结果”，则会把 `dry_run=true` 带入验收逻辑，进而跳过 `require_stops` 等 live-only 校验，造成“看起来通过但其实 stop 未覆盖”的风险。

最小动作：
- 只把 dry-run 当作诊断：不要把 dry-run 当成 apply 的替代，更不要用 dry-run 结论决定升档
- 以 `execute_plan_result.json` 为准复核：确认 `dry_run=false` 且 `stop_evidence_count>0`
- 如需手工执行 `tools.execute_plan`：必须先加载 `/etc/quant-sosofl/env.phase_e`，否则 `EXECUTOR_MODE` 默认 `dry_run`，会产生“看似执行但实际没落地”的误解

推荐增强（已在工具链落地）：
- m9 执行验收优先使用 `execute_plan_result.json`，避免 dry-run 结果覆盖 live 验收口径
- 增加 `plan_feasibility_report.json`（minQty/minNotional/集中度）作为 plan 发布前的预检查，减少进入 `ops_pause` 的概率

## 1.5 Secrets（必须项）

Phase E 的 `production_gate` 默认会执行 `m5_gate`，其中包含演练（private probe / 止血切换验证），需要 Binance 私有接口权限。

必须通过以下任一方式提供密钥（避免 systemd/重启后丢失上下文）：

- `BINANCE_API_KEY` + `BINANCE_API_SECRET`
- 或 `BINANCE_SECRETS_FILE=/etc/quant-sosofl/binance.json`（推荐），并确保运行用户可读（例如 600 权限）

若缺失，`production_gate_report.json` 会以 `fatal_error=missing_or_invalid_secrets` 直接 NO-GO，用于快速定位“不是策略问题，而是运行上下文问题”。
## 2. 放量前置：白名单更新（可选但推荐）

用途：把“可交易标的集”的变更工程化并留痕，避免口头调整。

```bash
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.rolling_whitelist_gated_update \
  --python-bin /opt/quant-sosofl/.venv/bin/python \
  --output-dir "$OUTPUT_DIR" \
  --active-whitelist-csv configs/whitelists/universe_active.csv
```

产物（自动落盘）：
- `whitelist_updates/run_<ts>/manifest.json`
- `whitelist_updates/run_<ts>/gate_result.json`
- `whitelist_updates/run_<ts>/prev_universe_active.csv`（用于回滚）

回滚（恢复上一个 active universe）：
- 用 `prev_universe_active.csv` 覆盖回 `configs/whitelists/universe_active.csv`

## 3. Stage A（Testnet LIVE）验收（分钟级）

```bash
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.testnet_live_gate \
  --output-dir "$OUTPUT_DIR" \
  --window-minutes 30 \
  --min-loops 10 \
  --max-error-rate 0.05 \
  --require-live-mode \
  --write-report "$OUTPUT_DIR/testnet_live_gate_report_30m.json"
```

PASS 条件（机器判定）：`ok=true` 且 `reasons=[]`。

## 4. Production 灰度/放量：Scale Ladder（门禁一键验收）

原则：
- 升档只改 “profile/风控限额/名义规模”，其余保持不变
- 每一档都跑一次 `production_gate` 并留存输出（stdout 建议保存到文件）

### 4.1 Ladder 表（建议顺序）

| 档位 | profile | 典型目的 |
|---:|---|---|
| 0 | `rollout_dryrun` | 只验证链路，不落单或只做最小动作 |
| 100 | `rollout_100` | 小资金灰度起步 |
| 300 | `rollout_300` | 扩大样本，验证成本稳定 |
| 800 | `rollout_800` | 进入统计意义上的稳定性检查 |
| 1k | `rollout_1k` | 主路径小规模运行 |
| 5k | `rollout_5k` | 中规模放量（需明确回退条件） |
| 15k | `rollout_15k` | 放量前验证（建议配合更长 soak） |
| 25k | `rollout_25k` | 大规模放量（建议配合 prod/prod_24h） |

### 4.2 每档执行命令（示例）

```bash
export OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current
export EXECUTOR_MODE=LIVE
export REQUIRE_EXECUTION_CHECK=YES

cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.production_gate --profile rollout_100
```

说明：
- `production_gate` 在 `EXECUTOR_MODE=LIVE` 时会自动执行 `m9_stop_coverage_check`（止损覆盖必跑）
- `REQUIRE_EXECUTION_CHECK=YES` 时保留原有 `m9_execution_check`

### 4.4 升档到下一档（示例：Scale 300 → 800）

目标：先用“连续 gate 通过 + 执行确认”保证状态稳定，再切换限额与 profile。

#### 4.4.1 升档前验证（最近 4 次 gate 全部 GO）

```bash
export OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current
cd "$OUTPUT_DIR/acceptance_runs"

for d in $(ls -1dt 2026* | head -n 4); do
  echo "==== $d ===="
  /opt/quant-sosofl/.venv/bin/python -c "import json; o=json.load(open('$OUTPUT_DIR/acceptance_runs/$d/production_gate_report.json')); print('ok=',o.get('ok'),'profile=',o.get('profile'),'failed=',o.get('failed'))"
done
```

#### 4.4.1b 升档前错误预算检查（freeze_change 必须为 false）

```bash
export OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current
/opt/quant-sosofl/.venv/bin/python -m tools.error_budget_report --output-dir "$OUTPUT_DIR" --cfg configs/phase_e_error_budget_policy.json
/opt/quant-sosofl/.venv/bin/python -c "import json; o=json.load(open('$OUTPUT_DIR/error_budget_report.json')); print('budget_ok=',o.get('budget_ok'),'freeze_change=',o.get('freeze_change'),'reasons=',o.get('freeze_reasons'))"
```

#### 4.4.2 切档前执行确认（必须 dry_run=false）

```bash
export OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current
/opt/quant-sosofl/.venv/bin/python -c "import json; o=json.load(open('$OUTPUT_DIR/execute_plan_result.json')); print('dry_run=',o.get('dry_run'),'mode=',o.get('mode'),'actions=',o.get('actions'),'order_error_count=',o.get('order_error_count'))"
```

说明：`--dry-run` 的执行结果默认会写到 `execute_plan_result_dry_run.json`（避免覆盖真实执行的 `execute_plan_result.json`）。如确需覆盖，显式设置 `ALLOW_DRY_RUN_OVERWRITE=YES`。

如准备进行强制 apply，建议额外确认：

```bash
grep '"pause_entries"' "$OUTPUT_DIR/healthcheck.json" | head -n 1
```

#### 4.4.2c 升档前执行质量/成本红线（建议固化为硬门槛）

```bash
export OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current
/opt/quant-sosofl/.venv/bin/python -m tools.exec_quality_redline_report --output-dir "$OUTPUT_DIR" --cfg configs/exec_quality_redline_policy_live.json --write-report
/opt/quant-sosofl/.venv/bin/python -m tools.cost_deviation_redline_report --output-dir "$OUTPUT_DIR" --cfg configs/cost_deviation_redline_policy_live.json --write-report
```

PASS 条件（机器判定）：两个 report 都满足 `ok=true`。

#### 4.4.2d 升档前关键产物契约（避免“缺产物/过期”误判）

```bash
export OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current
/opt/quant-sosofl/.venv/bin/python -m tools.artifact_contracts_check --output-dir "$OUTPUT_DIR" --cfg configs/phase_e_artifact_contracts.json
```

PASS 条件（机器判定）：`artifact_contracts_report.json` 中 `ok=true`，否则会在 `alerts.jsonl` 写入 CRITICAL。

#### 4.4.2e 升档前 Pump-Fade 门禁（建议固化为硬门槛）

```bash
export OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current
/opt/quant-sosofl/.venv/bin/python -m tools.pump_fade_gate --output-dir "$OUTPUT_DIR" --cfg configs/pump_fade_gate_policy.json --write-report
/opt/quant-sosofl/.venv/bin/python -c "import json; o=json.load(open('$OUTPUT_DIR/pump_fade_gate_report.json')); print('ok=',o.get('ok'),'reasons=',o.get('reasons'),'wmult=',o.get('decision_weight_mult'))"
```

PASS 条件（机器判定）：`pump_fade_gate_report.json` 中 `ok=true`。

## 6. 策略变更（影子/金丝雀）SOP（盈利落地）

原则：先把“策略→execution_plan”跑通并留痕，再进入小资金金丝雀，最后才考虑在高档位替换。

### 6.0 自动发布计划（推荐无人值守）

使用 `phase_e_plan_publish` 生成并原子发布当日 `execution_plan_YYYYMMDD.csv` 到 `OUTPUT_DIR`。当 `error_budget_report.json` 的 `freeze_change=true` 时会自动回退到 baseline 计划，冻结变更。

```bash
export OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.phase_e_plan_publish \
  --output-dir "$OUTPUT_DIR" \
  --strategy auto \
  --alpha-cfg configs/trendshort_expiry_overlay_plan_gen.json \
  --whitelist-csv configs/whitelists/universe_active.csv \
  --max-positions 10 \
  --publish
```

产物：
- `plan_publish_report.json`（最新一次发布决策与证据）
- `plan_publish_events.jsonl`（历史轨迹）

### 6.1 生成 TrendShort+ExpiryOverlay 的 execution_plan（示例）

```bash
export OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.generate_trendshort_expiry_overlay_plan \
  --output-dir "$OUTPUT_DIR/plan_gen/alpha" \
  --cfg configs/trendshort_expiry_overlay_plan_gen.json \
  --whitelist-csv configs/whitelists/universe_active.csv
```

### 6.2 A/B 对比（baseline vs alpha，计划层差异留痕）

```bash
export OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.ab_trendshort_expiry_overlay_plan \
  --output-dir "$OUTPUT_DIR" \
  --cfg configs/trendshort_expiry_overlay_plan_gen.json \
  --whitelist-csv configs/whitelists/universe_active.csv \
  --baseline-max-positions 10 \
  --alpha-max-positions 10
```

产物：`$OUTPUT_DIR/ab_runs/<run_id>/ab_report.json`（含两套 execution_plan 路径与权重集中度/overlap 指标）。

### 6.3 Expiry Overlay 回放校准（建议每 6 小时或每日跑一次）

```bash
export OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current
/opt/quant-sosofl/.venv/bin/python -m tools.options_expiry_overlay_calibration --output-dir "$OUTPUT_DIR" --lookback-days 30
```

产物：`options_expiry_overlay_calibration_report.json`（周报会自动纳入摘要）。

## 7. 推荐定时任务（systemd timers）

建议启用（与现有 pipeline/capital_readiness 同目录）：
- `quant-sosofl-phasee-artifact-contracts.timer`（关键产物契约检查，15m）
- `quant-sosofl-phasee-overlay-calibration.timer`（Expiry Overlay 回放校准，6h）

## 8. 执行参数自适应（降低高成本/高超时环境的“无效小动作”）

`run_executor.py` 在调用 `tools.execute_plan` 时可按成本/执行质量自动调整 `--min-notional-change/--max-actions`：

- 开关：`ADAPT_EXECUTE_PLAN=1`
- 基准：`EXECUTE_PLAN_MIN_NOTIONAL_CHANGE`（默认 10）/ `EXECUTE_PLAN_MAX_ACTIONS`（默认 20）
- 证据链：`executor_events.jsonl` 中 `kind=PLAN_EXECUTOR_ADAPTIVE_PARAMS`

#### 4.4.2b 升档前多 symbol 演练（用于验证 m9 的多 symbol 解析路径）

触发条件（建议写入升档评审口径）：
- 目标档位 `max_positions_count >= 2`
- 且当前 Soak 窗口内未出现多 symbol 的实际持仓/执行证据（不依赖“自然触发”）

执行（产出可审计 report）：

```bash
export OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.m9_multi_symbol_rehearsal --output-dir "$OUTPUT_DIR" --min-symbols 3
```

PASS 条件（机器判定）：
- stdout JSON：`status="DONE"` 且 `ok=true`
- report 落盘：`$OUTPUT_DIR/rehearsals/m9_multi_symbol/<run_id>/m9_multi_symbol_rehearsal_report.json`

说明：
- 该演练通过“构造多 symbol 的 plan + 注入 STOP_PRESENT 证据事件”来验证 m9 的解析/过滤/时间窗逻辑可工作。
- 该演练不等价于“真实多持仓止损覆盖已验证”，真实覆盖仍以 `production_gate` 的 m9/m9_execution_check 为准。
- 若 `execute_plan_result.json` 缺少 `plan_path` / `run_id` / `plan_hash` 等字段，演练仍可运行，但会在 report 的 `warnings` 中标记。

#### 4.4.3 切档（更新限额 + 重启）

```bash
sudo sed -i 's|^RISK_POLICY_PATH=.*|RISK_POLICY_PATH=configs/risk_policies/risk_policy_rollout_800.json|' /etc/quant-sosofl/env.phase_e
sudo sed -i 's|^MAX_TOTAL_NOTIONAL=.*|MAX_TOTAL_NOTIONAL=800|' /etc/quant-sosofl/env.phase_e
sudo systemctl restart quant-sosofl-phasee-executor-loop.service
```

#### 4.4.4 出 plan（避免 plan 旧/产物缺失）

```bash
export OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current
cd /opt/quant-sosofl
set -a; . /etc/quant-sosofl/env.phase_e; set +a

export PIPELINE_CONFIG=configs/daily_pipeline_testnet_live_universe8.json
export SKIP_EXECUTOR_ON_PIPELINE=1
/opt/quant-sosofl/.venv/bin/python /opt/quant-sosofl/run_daily_pipeline.py
```

#### 4.4.5 强制 apply（绕过 cooldown）

```bash
export OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current
cd /opt/quant-sosofl
set -a; . /etc/quant-sosofl/env.phase_e; set +a

export APPLY_PLAN_MIN_INTERVAL_SEC=0
/opt/quant-sosofl/.venv/bin/python -m tools.ops_pause off
/opt/quant-sosofl/.venv/bin/python /opt/quant-sosofl/run_executor.py >/dev/null
```

#### 4.4.6 运行 gate（Scale 800）并验证 report

```bash
export OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current
cd /opt/quant-sosofl
set -a; . /etc/quant-sosofl/env.phase_e; set +a

export EXECUTOR_MODE=LIVE
/opt/quant-sosofl/.venv/bin/python -m tools.production_gate --profile rollout_800
```

随后校验最新一次 report：

```bash
export OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current
rid=$(/opt/quant-sosofl/.venv/bin/python -c "import json; print(json.load(open('$OUTPUT_DIR/acceptance_state.json')).get('current_run_id',''))")
/opt/quant-sosofl/.venv/bin/python -c "import json; o=json.load(open('$OUTPUT_DIR/acceptance_runs/$rid/production_gate_report.json')); print('ok=',o.get('ok'),'failed=',o.get('failed'))"
```

## 4.3 持续监控（推荐：升档后至少 1–2 小时）

目的：用“重复 gate + 自动归档”替代人工盯盘，确保每次 gate 都有 report/log 证据链。

- 手动运行（一次）：

```bash
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.production_gate --profile rollout_300
```

- 自动运行（systemd timer，每 15min 一次）：
  - unit：`deploy/systemd/quant-sosofl-phasee-production-gate.{service,timer}`
  - 可选：通过 `PHASEE_PRODUCTION_GATE_PROFILE` 指定监控的 profile（默认 `rollout_300`）
  - 若需要在服务器上“固化某个 profile”（例如 800 档 Soak），建议用 systemd drop-in 覆盖变量：

```bash
sudo mkdir -p /etc/systemd/system/quant-sosofl-phasee-production-gate.service.d
sudo tee /etc/systemd/system/quant-sosofl-phasee-production-gate.service.d/override.conf >/dev/null <<'EOF'
[Service]
Environment=PHASEE_PRODUCTION_GATE_PROFILE=rollout_800
EOF
sudo systemctl daemon-reload
sudo systemctl restart quant-sosofl-phasee-production-gate.timer
```
  - 启用/禁用：

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now quant-sosofl-phasee-production-gate.timer
# 停止：
sudo systemctl disable --now quant-sosofl-phasee-production-gate.timer
```

### 4.3.1 `daily_gate` 与自动升档的关系

- `production_gate`：分钟级，偏“系统稳定性/执行质量/止损覆盖”等，输出在 `acceptance_runs/<run_id>/production_gate_report.json`；自动升档以它为主证据。
- `daily_gate`：日级（或更长窗口），偏“日报口径/累计指标/更长窗口一致性”，失败时会在 `alerts.jsonl` 出现 `kind=phase_e_daily_gate status=FAIL note=NO-GO`。
- 当前默认策略：`daily_gate` 的 NO-GO **不直接阻断自动升档**（避免长窗口口径把分钟级稳定性 soak 卡死），但属于“必须复盘”的信号。
- 建议操作口径：
  - 若 `daily_gate` NO-GO 原因指向“资金安全/止损失效/风控失效”，立刻 `ONLY_REDUCE` 并暂停自动升档 timer。
  - 若原因是“窗口不足/统计意义不足/报表字段缺失”，优先补证据链，不要频繁切档。

## 5. 统一止血与回滚（任意档位通用）

目标：出现不确定性时先停扩张、再复盘证据链。

### 5.1 一键止血（ONLY_REDUCE）

Windows 运维机：
- `scripts/emergency_only_reduce.ps1`

恢复开仓：
- `scripts/emergency_resume_entries.ps1`

### 5.2 快速验证（止血是否生效）

检查 `healthcheck.json`：
- `pause_entries=true`（或风险模式进入 ONLY_REDUCE）

### 5.3 回滚档位（profile/限额）

回滚策略：把 profile 回退到上一档（例如 `rollout_800` → `rollout_300`），并重新跑一次 `production_gate` 留痕。

若你曾用 systemd drop-in 固化过 gate 的 profile（例如监控 `rollout_800`），回滚时也要同步恢复 gate timer 的 profile，避免“执行已回到 300，但 timer 仍按 800 跑 gate”：

```bash
sudo rm -f /etc/systemd/system/quant-sosofl-phasee-production-gate.service.d/override.conf
sudo systemctl daemon-reload
sudo systemctl restart quant-sosofl-phasee-production-gate.timer
```

Soak 期间可用脚本快速核验最近 N 次 gate 的关键字段：

```bash
/opt/quant-sosofl/tools/check_soak_status.sh 4
```

## 6. NO-GO 常见原因（按证据链定位）

- 止损覆盖缺失 / `STOP_CONFIRM_FAILED`：看 `executor_events.jsonl` 中 `STOP_*` 事件与 `m9_stop_coverage_check` 输出
- 出现 `-4120 / STOP_ORDER_SWITCH_ALGO`：看 `executor_events.jsonl` 的 `*_ERROR` 事件与 error 字段
- 长跑类门禁不通过：通常是窗口不够（先跑够时间再验收）

### 6.1 15k 档位常见“卡住”形态：`pause_entries=true` 且 `dry_run=true`

现象（常见组合）：
- `healthcheck.json`: `mode=LIVE` 且 `pause_entries=true`（止血中）
- `/etc/quant-sosofl/env.phase_e`: `APPLY_EXECUTION_PLAN=1` 但 `CONFIRM_EXECUTE_PLAN=0`
- `execute_plan_result_dry_run.json`: `dry_run=true` 且 `actions=0`（不会增仓到 15k）
- `live_pnl_snapshot.jsonl`: 仍可能显示有持仓（例如 ~5k notional）

原因解释：
- `CONFIRM_EXECUTE_PLAN=0` 时，执行器会把 `tools.execute_plan` 强制以 `--dry-run` 方式运行；因此 `execute_plan_result_dry_run.json` 不代表真实交易动作。
- `pause_entries=true` 会把执行模式压到 ONLY_REDUCE：允许减仓/撤单，但不允许增仓。
- `execute_plan_result_dry_run.json` 与真实持仓不一致是预期的：dry-run 不会进入拉取真实持仓/落单分支；真实持仓请以 `live_pnl_snapshot.jsonl` 或 `healthcheck.json` 的 probe 为准。

建议口径（开闸判据，避免反复开合导致 ONLY_REDUCE 次数增加）：
- 连续 30 分钟：`BINANCE_PRIVATE_PROBE ok=true` 且 `BINANCE_CONNECTIVITY ok=true`
- 最近 60 分钟：无新增 `ONLY_REDUCE`（`risk_events.jsonl` 的 reason 不再抖动）
- `production_gate` 连续 2 次通过；若唯一失败为 `m14_profitability_check` 且原因是 `days_covered` 不足，则等待日报自然补齐，不建议硬改阈值。

ONLY_REDUCE 的 24h 计数口径（用于自动回滚）：
- 统计是“滚动 24 小时窗口”，不是自然日固定窗口。
- 演练产生的 `connectivity_failed:FORCED` 不应影响自动回滚判断（避免演练污染计数）。

#### 6.1.1 Windows 一键脚本（等待 m14 → 跑 gate → 开闸/回滚）

脚本：`scripts/phasee_wait_m14_then_open.ps1`

常用动作：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\phasee_wait_m14_then_open.ps1 -Action status -KeyPath auto -RemoteHost quant-sosofl-server
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\phasee_wait_m14_then_open.ps1 -Action wait -KeyPath auto -RemoteHost quant-sosofl-server
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\phasee_wait_m14_then_open.ps1 -Action gate -KeyPath auto -RemoteHost quant-sosofl-server
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\phasee_wait_m14_then_open.ps1 -Action open -KeyPath auto -RemoteHost quant-sosofl-server
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\phasee_wait_m14_then_open.ps1 -Action rollback -KeyPath auto -RemoteHost quant-sosofl-server
```

说明：
- `status` 同时输出 `live_pnl_daily.csv` 的 `days_covered` 与“当前 production_gate run 的 profile/failed”，用于识别“env 档位”和“门禁档位”是否一致。

审计落盘：
- 开闸会追加 `alerts.jsonl`：`kind=phase_e_open`
- 回滚会追加 `alerts.jsonl`：`kind=phase_e_rollback`
- 自动升档（若启用）会追加 `alerts.jsonl`：`kind=phase_e_auto_upgrade`（包含 blocked_min_soak / blocked_profitability 等原因）

## 7. 相关文档（更详细）

- 投产盈利完整步骤：`docs/prod_profit_rollout.md`
- 主网放量梯度：`docs/mainnet_rollout_ladder.md`
- Phase E Testnet Runbook：`docs/phase_e_testnet_runbook.md`
- 运维手册：`docs/ops_runbook.md`

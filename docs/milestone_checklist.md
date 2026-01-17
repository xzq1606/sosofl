# 里程碑验收门（Go / Conditional Go / No-Go）

## 目的

每个里程碑结束必须执行一次验收门，用“证据 + 指标 + 演练 + 复盘”决定：继续打磨本里程碑，或进入下一里程碑。

## 三态决策

- Go：全部硬指标达标，演练通过，可进入下一里程碑。
- Conditional Go：核心达标但存在非致命缺陷；允许进入下一里程碑，但必须启用降级策略（限额/低频/only-reduce）并记录技术债。
- No-Go：触及红线或关键指标不达标；禁止进入下一里程碑。

## 通用验收材料（每个里程碑必须具备）

1) 产物证据
- 对应文件持续产出（至少跨 2 个 loop 周期）。
- 文件可被第三方复用（schema 稳定、字段含义明确）。

2) 硬指标
- 定义明确的阈值（数值化、可回归）。
- 指标来自系统产物，不依赖人工截图或主观描述。

3) 故障演练
- 至少 3 类：重启/断网或API失败/交易所拒单或精度问题。
- 结果：自动恢复或进入 only-reduce/halt，并记录原因。

4) 复盘样例
- 随机抽 1 笔订单或 1 次异常，从事件流串起因果链路：为什么下单、交易所如何响应、系统如何更新状态、PnL/风险如何变化。

## 红线（触发即 No-Go）

- 重复下单（同一 clientOrderId 产生多笔真实订单）
- 漏止损（持仓存在但保护止损缺失且未进入 only-reduce/halt）
- 内部仓位与交易所仓位差异不可解释且无法收敛
- PnL 口径不可追溯（无法指向 fills/fees/funding/仓位快照）
- 需要频繁人工重启才能恢复

## 里程碑验收清单

### M0：事件/ID 规范冻结

**产物证据**
- `docs/event_schema.md` 存在且字段含义明确
- `reports/runs/<run_id>/manifest.json` 存在并可定位 output_dir

**硬指标**
- 任意抽样订单：能串起 run_id/output_dir/clientOrderId

**演练**
- 仅重启：不产生重复下单（幂等）

**复盘**
- 从 `executor_events.jsonl` 中抽一条 `clientOrderId`，能解释订单生命周期与状态更新来源

**Go 标准**
- 抽样链路可贯通；clientOrderId 幂等成立

### M1：Live PnL 真相层

**产物证据**
- `reports/live_pnl_snapshot.jsonl` 持续追加
- `reports/live_pnl_daily.csv` 可生成并更新

**硬指标**
- 快照刷新频率：<= 2 分钟（默认 1 分钟）
- 快照包含：未实现PnL、名义敞口、收入分项（realized/funding/commission）

**演练**
- API 临时失败：快照不中断整个 executor 主流程（允许本轮缺失，下一轮恢复）

**复盘**
- 抽样一个 symbol：能解释 `position_amt/mark_price/unrealized_pnl` 来源于 positionRisk

**Go 标准**
- 快照与日表持续产出；字段稳定；不会影响执行主流程

### M2：Reconciliation 对账器（下一步）

**产物证据**
- `reports/reconciliation_report.jsonl` 持续追加

**硬指标**
- `positions` 差异在容忍度内（或被分类解释）
- `open_orders` 差异可被解释（外部单/延迟/撤单在途）

**演练**
- kill/restart 100 次仍能收敛到一致状态

**Go 标准**
- 差异分类完整；可收敛；红线不触发

### M3：风控闸门与降级策略

**产物证据**
- `configs/risk_policy.json` 存在且被执行器读取
- `reports/risk_events.jsonl` 持续追加（模式变更/原因可解释）
- `reports/healthcheck.json` 持续更新且包含 `policy_hash`

**硬指标**
- 对账 `ERROR` 必须进入 `HALT` 或 `ONLY_REDUCE`（取决于策略配置）
- `POSITION_NOT_IN_PLAN` 默认进入 `ONLY_REDUCE`（允许 allowlist）

**演练**
- pause_entries on/off：风险模式跟随切换并有事件证据

### M4：可复现与可审计

**产物证据**
- `reports/runs/<run_id>/manifest.json` 能定位 rank/whitelist/plan/instructions/execution_plan
- `healthcheck.json` 的 `policy_hash` 能对齐当前策略配置

**硬指标**
- 任意一条异常都能从 `risk_events/reconciliation_report/healthcheck` 串起原因

### M5：策略有效性与演练闭环

**产物证据**
- `reports/m5_strategy_report.json`：策略效果报告（含 90d/30d + overlap 指标）
- `reports/m5_drill_results.json`：故障演练结果（PASS/FAIL）

**硬指标（建议由 configs/m5_acceptance.json 配置）**
- 90d whitelist 非空，30d whitelist 非空（或 TopK overlap 达标）
- TopK(30d) 与 TopK(90d) 重叠达到下限（稳定性门槛）
- 预检门槛全部通过：`python tools/milestone_check.py`

**演练（至少三类）**
- pause_entries：进入 ONLY_REDUCE，恢复后回 NORMAL
- OPEN_ORDERS_FETCH_FAILED：进入 ONLY_REDUCE（不需要人工重启）
- POSITIONS_FETCH_FAILED：进入 ONLY_REDUCE（不需要人工重启）

**执行入口**
- 生成策略报告：`python tools/m5_strategy_report.py`
- 运行演练：`python tools/m5_drill_runner.py`
- 统一验收门：`python tools/milestone_check.py`
- 一键执行（推荐）：`python tools/m5_gate.py`

### M6：实盘稳定性/收敛（Soak）

**目标**
- 连续运行足够长时间，事件/对账/风控均保持稳定，且无人工干预。

**硬指标（configs/m6_acceptance.json）**
- 快照连续覆盖 >= min_hours
- 快照最大断档 <= max_snapshot_gap_sec
- 窗口内对账 severity 满足要求（默认 OK）
- 窗口内不出现 HALT，ONLY_REDUCE 事件不超过上限

**执行入口**
- `python tools/m6_soak_check.py`
- 快速版（5分钟左右，适合频繁迭代）：`python tools/fast_gate.py`

### M7：生产级风控与资金管理

**目标**
- 风险限额具备“硬约束”，能自动止血，配置可审计、可复现。

**硬指标（configs/m7_acceptance.json + configs/risk_policy_prod.json）**
- 关键降级开关必须开启（recon_error、positions/open_orders fetch failed）
- 计划外持仓默认 ONLY_REDUCE/HALT
- notional/positions/unrealized loss 上限不允许为 0

**执行入口**
- `python tools/m7_risk_policy_check.py`

### M8：生产运维与一键准入

**目标**
- 运维可交接：有 runbook、有一键 gate、有明确的应急入口。

**执行入口**
- `python tools/m8_ops_check.py`
- 一键投产准入（推荐）：`python tools/production_gate.py`

### M9：执行闭环确定性（Execution Correctness）

**目标**
- 下单→终态→仓位→止损→对账，全链路可解释且可回归；漏止损/重复下单等红线可被硬门拦住。

**产物证据**
- `reports/executor_events.jsonl`：含 `ORDER_FINAL_STATE/STOP_SENT/STOP_CONFIRMED/PLAN_ACHIEVEMENT_SUMMARY`
- `reports/oms_state.json`：含 `execution_plan_apply`（含达成度摘要）

**硬指标（configs/m9_acceptance.json）**
- 计划被 apply（非 cooldown skip）
- 订单无 `ORDER_ERROR`
- 每个持仓都有 reduce-only STOP（且被二次确认）
- 达成度门（可选）：`max_achievement_bps`（建议先 300bps，再灰度收紧）

**执行入口**
- `python tools/m9_execution_check.py --output-dir reports --require-apply --require-no-order-errors --require-stops --max-age-sec 900`
- `production_gate` 可选启用：`REQUIRE_EXECUTION_CHECK=1`

### M10：外部不确定性分级（网络/时间）与健康闸门

**目标**
- 网络/交易所异常与时间漂移不再是“模糊异常”，而是可分类、可降级、可审计。

**产物证据**
- `reports/healthcheck.json`：包含 `connectivity` 与 `time.exchange_skew_ms`

**硬指标（configs/m10_acceptance.json）**
- 健康检查字段齐全（connectivity/time/policy_hash/pause_entries）
- LIVE 模式下连通性失败应触发 ONLY_REDUCE 或 HALT（取决于 risk_policy）

**执行入口**
- `python tools/m10_healthcheck_check.py --output-dir reports --require-connectivity --require-time-skew-field`
- `production_gate` 可选启用：`REQUIRE_M10=1`

### M11：韧性演练（断网/异常/时间漂移）

**目标**
- 断网/交易所拒绝/时间漂移等外部不确定性发生时：系统要么自动降级（ONLY_REDUCE），要么明确 HALT，并留下证据。

**产物证据**
- `reports/m11_resilience_drill_report.json`

**执行入口**
- `python tools/m11_resilience_drill_runner.py --output-dir reports --testnet --expect-time-skew-halt`
- `production_gate` 可选启用：`REQUIRE_M11=1`

### M12：执行质量统计门（把信心变成分布）

**目标**
- 用滑点/成交率/撤单率等统计口径把“执行好不好”量化，并可持续收紧阈值。

**产物证据**
- `reports/m5_exec_quality_report.json`

**硬指标（configs/m12_acceptance.json）**
- `cancel_rate_cap`
- `mean_slippage_bps_cap`
- `p90_slippage_bps_cap`
- `require_fills`（可选，进入真实投产前建议打开）

**执行入口**
- `python tools/m12_exec_quality_check.py --output-dir reports --cfg configs/m12_acceptance.json`
- `production_gate` 可选启用：`REQUIRE_M12=1`

### M13：投产交接与一键应急（Runbook + 开关）

**目标**
- 交接可用：任何人按 runbook 能完成降级/恢复/停机；应急入口一键可用。

**产物证据**
- `docs/ops_runbook.md`
- `scripts/emergency_only_reduce.ps1`
- `scripts/emergency_resume_entries.ps1`

**执行入口**
- `python tools/m13_ops_handoff_check.py --cfg configs/m13_acceptance.json`
- `production_gate` 可选启用：`REQUIRE_M13=1`

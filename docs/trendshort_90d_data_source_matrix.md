# TrendShort 90 天亏损：数据来源判别表与归因清单

目标：在开始改策略/回测逻辑之前，先确定“你看到的 90 天亏损数据”到底来自哪条链路，否则会在错误链路上修复。

## 1. 三条链路的本质区别

- 回测链路（Backtest）：策略输出 `TargetPosition(spot_qty, perp_qty)`，引擎会同时对 SPOT 与 PERP 两腿 rebalance（见 [backtest_engine.py](file:///e:/quant-sosofl/src/core/backtest_engine.py#L115-L118)）。
- 实盘主链路（Execution Plan）：执行器是 perp-only，按 `execution_plan_YYYYMMDD.csv` 调整合约仓位（见 [execute_plan.py](file:///e:/quant-sosofl/tools/execute_plan.py)），不会执行 spot 腿。
- Carry 实盘链路（Spot+Perp）：专用工具里会先下 spot 腿再下 perp 腿（见 [execute_carry.py](file:///e:/quant-sosofl/tools/execute_carry.py#L311-L405)）。

## 2. 判别表（看哪些文件/字段就能一眼确认）

| 你看到的主要产物/线索 | 基本可判定链路 | 关键理由 |
|---|---|---|
| `reports/backtest_result_trades.csv`、`reports/backtest_result_funding.csv`、`reports/backtest_result_snapshots.csv` | 回测链路（Backtest） | 这是回测导出的 trades/funding/snapshots 汇总格式 |
| `OUTPUT_DIR/execution_plan_YYYYMMDD.csv` + `OUTPUT_DIR/execute_plan_result.json` | 实盘主链路（Execution Plan） | 这套产物由计划执行器写出，且 executor 以此为事实源 |
| `OUTPUT_DIR/live_pnl_snapshot.jsonl` + `OUTPUT_DIR/healthcheck.json`（持续更新） | 实盘主链路（Execution Plan 或 DryRun） | 这是 executor loop 持续运行时的标准快照与健康检查产物 |
| 日志/产物中明确出现 `tools/execute_carry.py` 或 spot 下单记录 | Carry 实盘链路（Spot+Perp） | 只有 carry 工具会同时下 spot/perp 两腿 |

## 3. 归因清单（每条链路应该看什么来解释“为什么亏”）

### 3.1 回测链路（Backtest）

关注点与文件：
- 交易次数与手续费：`reports/backtest_result_trades.csv`（trade count、fee 汇总）
- funding：`reports/backtest_result_funding.csv`
- 净值曲线/回撤：`reports/backtest_result_snapshots.csv`

最常见的“90天全亏”机制（在本仓库现有实现下）：
- 即便 EMA 信号不变，只要价格微动导致目标 qty 变化，回测引擎就会立刻 rebalance，两腿都可能不断产生小额交易，从而 fees/slippage 吞噬 funding。

### 3.2 实盘主链路（Execution Plan，perp-only）

关注点与文件：
- 执行是否反复小额交易：`OUTPUT_DIR/execute_plan_result.json`（每次执行结果、错误、missing_stop）
- 是否频繁 apply 同一 plan：`OUTPUT_DIR/executor_events.jsonl`（例如 cooldown_same_plan_hash）
- 风控与时间偏差：`OUTPUT_DIR/healthcheck.json`（包含 `policy_hash` 与 `time.exchange_skew_ms`）
- PnL 快照：`OUTPUT_DIR/live_pnl_snapshot.jsonl`

典型亏损来源：
- 高频小单导致手续费/滑点累积
- plan 频繁变化或频繁 apply
- funding 为负导致空头付费（取决于你持仓方向与费率符号）

### 3.3 Carry 实盘链路（Spot+Perp）

关注点与文件/日志：
- spot leg 与 perp leg 的执行细节与顺序：carry 工具运行日志、下单回执
- basis 风险：spot 与 perp 价格偏离导致对冲不完美
- funding 反转：短期内从收取变成支付

## 4. 推荐结论格式（用于后续修复评审）

在每次分析/复盘里，先固定三行：

- 数据来源链路：Backtest / Execution Plan / Carry
- 证据文件：列出 2–3 个最关键产物文件名
- 本次亏损的前三大驱动：fees / slippage / funding / basis / plan_apply 之一


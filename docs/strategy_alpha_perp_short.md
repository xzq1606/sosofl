# Alpha：Perp 趋势做空（含 Expiry Overlay 与净 Alpha）

本文描述当前 Phase E 默认的 alpha 路径：通过计划生成器把“信号 → 过滤 → 风险覆盖 → 权重/名义”落成 `execution_plan_YYYYMMDD.csv`，由执行器真实下单（testnet/mainnet）。

## 入口与产物

- 计划发布入口：[phase_e_plan_publish.py](file:///e:/quant-sosofl/tools/phase_e_plan_publish.py)
- Alpha 生成器：[generate_directional_short_perp_plan.py](file:///e:/quant-sosofl/tools/generate_directional_short_perp_plan.py)
- Alpha 配置：[directional_short_perp_plan_gen.json](file:///e:/quant-sosofl/configs/directional_short_perp_plan_gen.json)
- 执行计划生成（落 CSV）：[run_execution_plan.py](file:///e:/quant-sosofl/run_execution_plan.py)
- 执行器消费 CSV：[run_executor.py](file:///e:/quant-sosofl/run_executor.py) → [execute_plan.py](file:///e:/quant-sosofl/tools/execute_plan.py)

## 这个策略“赚钱”靠什么（直白版）

- 方向：顺势做空
  - 用两条 EMA 判断下行趋势：`EMA(24) < EMA(72)` 才考虑做空。
  - 强度：`spread_bps = (EMA慢 - EMA快) / price`，越大代表下行趋势越“明显”，越值得给更高权重。
  - 代码位置：[generate_directional_short_perp_plan.py](file:///e:/quant-sosofl/tools/generate_directional_short_perp_plan.py#L201-L219)

- 过滤：避免“做空还倒贴资金费率”
  - 若 funding rate 太负（阈值默认 `-0.00005`），该币跳过，不进计划。
  - 配置位置：[directional_short_perp_plan_gen.json](file:///e:/quant-sosofl/configs/directional_short_perp_plan_gen.json#L9-L14)

- 净 Alpha：把“理论边际”换算成“扣完成本的边际”
  - 不只看趋势强度，还会把执行质量与成本偏差纳入惩罚项，避免“信号能赚但交易成本把收益吃光”。
  - 配置位置：[directional_short_perp_plan_gen.json](file:///e:/quant-sosofl/configs/directional_short_perp_plan_gen.json#L39-L53)

## 风险覆盖（为什么不会只靠止损）

- Expiry Overlay：临近期权到期窗口自动降风险
  - 在“到期日前后的一段窗口”里，名义/杠杆会乘折扣，止损也会更保守。
  - 目的：对冲到期波动/插针/流动性变差造成的异常滑点与爆仓风险。
  - 配置位置：[directional_short_perp_plan_gen.json](file:///e:/quant-sosofl/configs/directional_short_perp_plan_gen.json#L15-L28)

## 输出到 execution_plan 之前发生了什么

生成器大致做四步：

1) 读取 universe（可交易币池）与市场数据（价格、funding、到期日等）
2) 对每个币算信号与 score（趋势 + 过滤 + overlay + net_alpha 调整）
3) 选 TopN（默认 10）并把 score 归一化成权重
4) 产出 trade_plan / daily_instructions，最后写到 `execution_plan_YYYYMMDD.csv`

核心位置：[generate_directional_short_perp_plan.py](file:///e:/quant-sosofl/tools/generate_directional_short_perp_plan.py#L241-L307)

## 执行计划里你能看到什么（验收/排障看这些）

执行器实际是按 CSV 逐行“目标名义”执行的，所以验收时关注：

- `Symbol`：具体交易对
- `Weight / Capital / Leverage`：目标仓位规模（最终会转成 target notional）
- `Direction`：做空方向（short）
- `Stop/Only-Reduce` 等控制字段（如果策略/风控层写入）

执行器查找与消费计划：[run_executor.py](file:///e:/quant-sosofl/run_executor.py#L296-L312)

## baseline 的角色（为什么它不是“主要盈利策略”）

baseline 更像是“对照组/通路验证”：

- 用于确认 pipeline→execution_plan→executor→gate 的闭环无误
- 用最简单的规则（例如等权 TopN）避免把问题误归因到复杂策略

入口生成器：[generate_directional_short_plan.py](file:///e:/quant-sosofl/tools/generate_directional_short_plan.py)

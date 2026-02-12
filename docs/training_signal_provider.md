# 培训材料：如何新增一个核心信号（SignalProvider）

## 1. 目标

让新成员能在不破坏现有执行链路的前提下，新增一个信号、跑出可复现实验、并按验收闸门给出 GO/NO-GO。

## 2. 你需要修改/新增哪些文件

最小改动路径（推荐）：

- 新增特征计算（如需要）：`src/features/<your_feature>.py`
- 新增信号实现：`src/signals/<your_signal>.py`
  - 实现 `SignalProvider.update(ts_ms, symbol, features) -> SignalDecision`
- 复用策略映射：`src/strategies/signal_carry.py`（或新增一个映射策略）
- 用实验入口跑批：`python -m tools.signal_experiment ...`

## 3. 实现约束（必须遵守）

- 禁止未来函数：只能使用当前及历史 bar 信息\n
- 输出必须稳定：避免每根 bar 频繁翻转（建议 hysteresis/min_hold）\n
- 不引入动态调仓爆炸：尽量减少“连续 rebalance”，优先用入场固定 qty 或强 deadband\n

## 4. 复现实验与交付

你需要提交的产物（落盘）：

- `manifest.json`（包含参数、阈值、币种集合与数据窗口）
- `bundle_*.json`（包含 aggregate 与 per-symbol summaries）
- `diagnosis.json`（包含门槛检查与结论）

你需要写清楚的结论：

- PricePnL 是否达到 “>= -0.1%”\n
- TC 是否满足 “<= base*1.2”\n
- 成本扰动（fee+1bps/slippage+1bps）下是否仍稳定\n

## 5. 常见问题排查

- funding_rate 大量为 0：属于正常（只有 fundingTime 有值），需要使用 hold_last_nonzero/EMA\n
- TC 过高：检查是否按 notional 每 bar 追踪导致 rebalance；优先改为入场固定 qty\n
- 结果不可复现：检查是否缺少 manifest 或随机种子未记录\n

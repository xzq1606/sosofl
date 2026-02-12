# 策略净收益对比（可复现）

本文档提供一个“净收益优先”的最小可复现对比流程：在相同的数据、成本与执行假设下，对比核心层（对冲趋势）与卫星层（Pump-Fade）两类策略的净收益与风险画像，并给出 GO/NO-GO 的初筛结论。

## 关键口径

- 净收益：交易 PnL + Funding − Fees − Slippage（见 `Accountant.generate_report()` 的 `Net ReturnPct/Total Funding/Total Fees/Avg Slippage (bps)` 汇总）。
- 风险：最大回撤 `Max Drawdown`，风险调整收益 `PnL_to_DD`。
- 评审分两档成本：\n  - base：低摩擦假设（用于判断“有没有边”）\n  - stress：高摩擦假设（用于判断“边是否能覆盖成本偏差”）

## 一键生成报告

运行（默认 BTC/USDT, ETH/USDT；你也可以用 `--symbols-csv` 指定 universe）：

```bash
python -m tools.strategy_profitability_compare_report --days 90 --interval 1h --dynamic-execution --base-fee-bps-add 0 --base-slippage-bps-add 0 --stress-fee-bps-add 10 --stress-slippage-bps-add 10
```

输出：

- `reports/reports/strategy_profitability_compare/strategy_profitability_compare_<ts>.md`
- `reports/reports/strategy_profitability_compare/strategy_profitability_compare_<ts>.json`

## 如何解读与淘汰

- 初筛以 stress 场景为主：\n  - `p50净收益(%) > 0` 且 `p10净收益(%) > -2` → 暂定 GO\n  - 否则 NO-GO（仅允许做有限轮次的小范围参数扰动；仍不达标则淘汰或降级为过滤器/风控件）
- 若 Pump-Fade 交易数极低但净收益为正：优先按“机会策略”对待，谨慎放大资金与杠杆。

## 为什么报告只覆盖两条策略

- `trend_short` 与 `pump_fade_short` 已在仓库内具备完整实现与回测支撑，适合作为“最短闭环”的净收益验证起点。\n- Funding Carry / 下行突破 / 动量拐点：需要先补齐统一的策略实现与回测脚本，才能以同一口径纳入排名。\n- 拥挤度/清算狩猎：需要 OI/LSR/盘口/成交等数据链路与产物契约稳定后再进入策略验证。

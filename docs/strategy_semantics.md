# 策略语义说明（避免“对冲 vs 趋势”误读）

本仓库的策略输出统一使用 `TargetPosition(symbol, target_spot_qty, target_perp_qty)`（见 [models.py](file:///e:/quant-sosofl/src/core/models.py)）。同一套字段可以表达两种不同意图，团队讨论时必须先对齐语义。

## 1) 两类策略意图

### A. 单腿方向策略（Directional, perp-only）

- 典型输出：`target_spot_qty = 0`，`target_perp_qty = +qty`（做多）或 `-qty`（做空）
- 收益来源：价格趋势 PnL 为主
- 核心风控：止损止盈、仓位 sizing、趋势过滤、执行成本

### B. 对冲结构策略（Hedged, spot+perp）

- 典型输出：`target_spot_qty = +qty` 且 `target_perp_qty = -qty`（或反向）
- 收益来源：资金费率、基差、对冲结构的成本与收益为主；净方向暴露通常接近 0
- 核心风控：资金费率极端、保证金占用、流动性/执行质量、异常降级（ONLY_REDUCE/HALT）

## 2) TrendShort 的当前真实语义（纠正版）

当前仓库的 [trend_short.py](file:///e:/quant-sosofl/src/strategies/trend_short.py) 实现，在信号触发时返回的是对冲结构，而不是“单腿趋势做空”：

```python
if want_short:
    return TargetPosition(symbol=data.symbol, target_spot_qty=qty, target_perp_qty=-qty)
```

因此，围绕“只做空/牛市必亏”的讨论不适用于当前实现；更准确的定位是：

- **TrendShort = EMA gating 的对冲腿开关**（是否启用一组 spot+perp 对冲仓位）

## 3) 命名与沟通约定（建议）

- 讨论策略前先说清楚：本次讨论的目标是 **Directional** 还是 **Hedged**
- 若策略是对冲结构，避免使用“Long/Short/趋势做空”等单腿术语，优先使用：
  - “对冲腿/现货腿/合约腿”
  - “开关/启停/降级/只减仓”
- 若要新增真正的趋势策略，建议文件与类名明确为 `trend_perp_only_*` 或 `trend_directional_*`，并在文档与配置中声明：`spot=0, perp!=0`


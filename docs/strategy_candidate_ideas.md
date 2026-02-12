# 候选策略思路清单（供后续讨论）

本文档用于把近期讨论中“可能适配 quant-sosofl 的候选策略思路”沉淀到本仓库，避免依赖外部工作区内容。这里只整理思路与落地要点，不代表已引入或已上线。

## 适用范围与约束

- 主线目标：选择性做空（不盲空），强调可验证与风控可解释。
- 输出接口：策略以 `TargetPosition(symbol, target_spot_qty, target_perp_qty)` 表达目标仓位（见 [models.py](file:///e:/quant-sosofl/src/core/models.py)）。
- 输入数据：目前策略可用字段以 `MarketData` 为准（`perp_price/perp_high/perp_low/perp_close/funding_rate` 等，见 [models.py](file:///e:/quant-sosofl/src/core/models.py#L17-L27)）。
- 数据缺口：若思路依赖 OI、LSR、订单簿、成交/主动买卖等，需要先扩展数据采集与事件/产物契约，不能“拍脑袋”直接写策略逻辑。

## 候选思路（按实现成本从低到高）

### 1) Pump → Fade 事件型反转做空（已存在）

- 代码入口：[pump_fade_short.py](file:///e:/quant-sosofl/src/strategies/pump_fade_short.py)
- 相关文档：[pump_fade_edge_stack.md](file:///e:/quant-sosofl/docs/pump_fade_edge_stack.md)
- 核心假设：短期内出现“快速拉升 + 随后明显回撤”，更容易出现趋势反转或回落延续，适合作空触发器。
- 落地要点（现有实现已覆盖）
  - 触发：基于 `close/high` 序列计算 pump+fade 分数，分数过阈值才开仓。
  - 风控：`hold_bars` 固定持有 + `cooldown_bars` 冷却，避免过度交易。
  - 规模：`max_capital` + `leverage` 映射到目标 `perp_qty`。

### 2) 趋势过滤 / 对冲式做空（已存在）

- 代码入口：[trend_short.py](file:///e:/quant-sosofl/src/strategies/trend_short.py)
- 核心假设：先判断“结构是否支持做空/对冲”，再决定是否进入；用迟滞与最小持有减少来回打脸。
- 落地要点（现有实现已覆盖）
  - 信号：EMA fast/slow 交叉 + `hysteresis_bps` 迟滞。
  - 资金费率约束：当费率对持仓不利时优先退出（`max_funding_pay_rate`）。
  - 执行形态：spot + perp 对冲（`target_spot_qty=qty, target_perp_qty=-qty`），天然降低方向暴露。

### 3) 均值回归作为“过滤器/减仓器”（建议补充为组件，不建议做主策略）

目标不是“全程靠均值回归吃小波动”，而是把它当做：

- 入场过滤：只在偏离足够极端时允许追空/反转空。
- 风控减仓：当价格已显著低于均值（强超跌）时，抑制继续加空或触发减仓，降低反弹挤压风险。

建议定义（以 `perp_close` 或 `perp_price` 为 `px`）：

- `sma = mean(px[-window:])`
- `std = stdev(px[-window:])`
- `z = (px - sma) / std`（需 `std > 0` 且窗口 warm-up 完成）

可讨论的策略化用法：

- 空头入场确认：`z > z_entry`（偏离过高）才允许开空（常与 Pump-Fade / 趋势信号叠加）。
- 空头减仓/禁止加仓：`z < -z_oversold` 视为“超跌”，限制追空。
- 出场：`z` 回归到 0 附近或回到 `z_exit` 区间触发平仓/降杠杆。

实现成本：

- 低（只需维护 `closes` 滑窗；不需要引入 pandas）。
- 适配点：以 `TargetPosition` 表达“允许/不允许/减仓”的结果，或实现成可组合的信号过滤器。

### 4) 动量反转（反身性拐点触发）

核心思路：在一段强上涨后，短周期动量开始衰减并出现转折，做空风险收益比更好。

可选定义：

- `ret_k = px / px[-k] - 1`
- `mom = mean(ret_1 over last m bars)` 或 `slope(px over last m bars)`

触发示例（只讨论，不作为最终定案）：

- 当 `ret_long` 较大（先有一段强上涨），且 `mom_short` 从正转负或快速下滑时触发做空。

实现成本：

- 低到中（仅需滑窗与一些统计量）。
- 风险：容易在趋势延续阶段过早做空；通常要和趋势过滤/事件信号叠加。

### 5) 下行波动突破（破位追空）

核心思路：价格跌破“波动下轨”后，短期内存在延续下跌动量，适合作空跟随。

可选定义（择一）：

- ATR 通道：`lower = sma - k * atr`
- 标准差通道：`lower = sma - k * std`

触发示例：

- `px < lower` 开空；`px` 回到通道内或触发止损/时间止损则退出。

实现成本：

- 中（需要 ATR 或 std 通道；但仍可用滑窗实现）。
- 风险：震荡市容易假突破；需要冷却、最小持有或二次确认。

### 6) Funding Carry 做空（费率驱动的“中频低换手”）

核心思路：当资金费率长期为正且可持续时，偏好做空 perp（或做对冲 carry）获取费率收益，同时控制方向风险。

可讨论的落地方向：

- 对冲式：spot 多 + perp 空，尽量中性暴露，主要赚费率（与 [trend_short.py](file:///e:/quant-sosofl/src/strategies/trend_short.py) 的执行形态一致）。
- 纯做空式：仅 perp 空（实现更简单，但方向风险更大）。

实现成本与数据要求：

- 低到中（`funding_rate` 已在 `MarketData` 中）。
- 难点：费率变号/突变时的风控规则与退出机制要先定义清楚。

### 7) 拥挤度/清算狩猎做空（高潜力，但当前数据缺口大）

核心思路：当多头拥挤（例如 LSR 极端、OI 急增、费率偏正且加速）时，更可能发生“多头踩踏/清算”，做空胜率提高。

落地依赖（当前 `MarketData` 未包含）：

- Open Interest、Long/Short Ratio
- 主动买卖占比/大单流、订单簿不平衡
- 更细粒度的成交与盘口特征

实现成本：

- 高（先补数据源与产物契约，再谈策略逻辑）。

### 8) 黑天鹅/极端波动风控闸门（适合作为 Gate/Policy，而非 alpha）

核心思路：当波动异常或短期尾部风险显著抬升时，主动减仓/暂停开仓，防止系统在极端行情中被“统一击穿”。

落地建议：

- 以风险政策或门禁形式存在，而不是独立 alpha 策略。
- 触发指标优先使用已具备的数据（例如基于 `perp_price` 的波动/跳变度量），避免依赖缺失字段。

## 建议的讨论顺序（可快速闭环）

- 第一优先：Pump-Fade 与 Trend-Short 的组合与分工（触发/过滤/风控）。
- 第二优先：补一个“均值回归过滤器（zscore/bollinger）”，用于抑制追空与做空择时确认。
- 第三优先：Funding Carry（对冲式优先）与下行突破（破位追空）的对比与适用行情边界。
- 第四优先：拥挤度/清算狩猎——先评估数据链路与产物契约改动范围，再决定是否推进。


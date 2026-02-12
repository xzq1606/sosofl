# 核心信号更换流程（signals/features）技术方案

## 1. 背景与目标

本仓库现有生产主线以 `execution_plan_YYYYMMDD.csv` 为中心，核心目标是保证“可验证与可放量”。当核心信号需要更换时，痛点往往不在执行侧，而在信号研发侧的可复现性、对比成本与回滚风险。

本方案将“找新信号”和“让换信号变容易”解耦：

- **Phase 0（证据优先）**：用最小原型验证候选信号的 PricePnL 是否达到门槛。
- **Phase 1（骨架并行）**：引入 `features/` 与 `signals/` 的最小契约与产物化，降低后续迭代成本，但不侵入现有执行链路。

## 2. 现有链路边界（不改的部分）

- 策略接口：`BaseStrategy.on_market_data(MarketData, current_positions) -> Optional[TargetPosition]`
- 执行契约：`execution_plan_*.csv` 由 `run_execution_plan.py` 生成，`tools/execute_plan.py` 执行
- 生产安全开关：维持现有 gate 与 live 保护策略不变

## 3. 新增模块与职责划分（只增不改）

### 3.1 features 层

路径：`src/features/*`

职责：

- 将原始输入（如 funding_rate）变为可复用的特征状态（含平滑、缺失处理）
- 纯逻辑、可单测、可复用

Funding 特征：

- `FundingFeatureComputer`：维护 EMA 与滚动均值；支持 “hold_last_nonzero” 以适配 funding 只在 fundingTime 产生的稀疏序列

### 3.2 signals 层（核心）

路径：`src/signals/*`

职责：

- 输出“是否应持仓/强度”等决策，不直接关心如何映射为仓位与执行
- 强调稳定性与可解释元数据（meta）

契约：

- `SignalDecision(want_position: bool, strength: float, meta: dict|None)`
- `SignalProvider.update(ts_ms, symbol, features) -> SignalDecision`

Funding Carry 信号：

- `FundingCarrySignal`：基于 funding_rate（可选 EMA）做入场/出场（带 hysteresis 与 min_hold_hours）

### 3.3 strategy 映射层

路径：`src/strategies/signal_carry.py`

职责：

- 将 signal 输出映射为 `TargetPosition`
- 控制执行侧交易频率（例如 `use_entry_qty=True` 用入场时固定 qty，避免每根 K 线按 notional 追踪导致的反复 rebalance）

## 4. 产物契约（manifest / bundle / diagnosis）

Phase 0/实验工具会落盘三类产物，用于复现与验收：

- `manifest.json`：记录数据窗口、抽样规则、参数、验收阈值与产物路径
- `bundle_*.json`：每个层/变体的汇总（aggregate + per-symbol summaries + means）
- `diagnosis.json`：门槛检查（PricePnL/TC/鲁棒性）与最终 GO/NO-GO 结论

## 5. 质量与安全原则

- 不修改 `execution_plan` schema，不改变 executor 行为
- 新能力默认不被生产入口调用，不影响线上
- 所有实验都以 `OUTPUT_DIR`/自定义 output-dir 落盘，便于留痕与回滚

# 多策略组合（最小实现）与 execution_plan 衔接

本仓库的生产执行主线以 `execution_plan_YYYYMMDD.csv` 为中心（生成见 [run_execution_plan.py](file:///e:/quant-sosofl/run_execution_plan.py)，执行见 [execute_plan.py](file:///e:/quant-sosofl/tools/execute_plan.py)）。为了在不引入“大重构”的前提下支持 Phase B 的“多策略共存”，这里提供一个最小可用的组合层实现：

- **组合层只做一件事**：把“多个策略的资金/名义预算”分摊到同一份 execution_plan 上
- **执行层不变**：仍由 `tools/execute_plan.py` 读取 plan 并执行/挂 STOP
- **归因有证据**：每次生成 plan 会额外写入 `strategy_allocation_YYYYMMDD.json`，记录每个 symbol 的“策略贡献名义”

## 1) 启用方式

设置环境变量：

- `STRATEGY_ALLOCATION_PATH=configs/strategy_allocation.example.json`

然后正常运行生成 execution plan 的入口（例如 pipeline 或直接运行 `python run_execution_plan.py`）。

产物：

- `execution_plan_YYYYMMDD.csv`
- `strategy_allocation_YYYYMMDD.json`

## 2) 配置文件 schema（最小字段）

示例见：[strategy_allocation.example.json](file:///e:/quant-sosofl/configs/strategy_allocation.example.json)

- `strategies`：策略权重（会做归一化；<=0 的项会被忽略）
- `risk_budget.max_total_notional`：组合总名义上限（可选）
- `risk_budget.max_per_symbol_notional`：单标的名义上限（可选）
- `max_per_strategy_notional`：每个策略的名义上限（可选）

## 3) 当前实现的边界（刻意保持“最小”）

- 本实现只做“预算分摊 + 上限裁剪”，不会引入新的信号/择时/市场状态判断。
- plan 的执行参数（maker 阈值、offset、stop 等）仍来自 daily_instructions 或默认值。
- 若未来需要“真正的策略组合器”（不同策略对不同 symbol、不同 leverage、不同 stop），应在 Phase B 继续扩展到更完整的组合层与归因口径。


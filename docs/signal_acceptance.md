# 信号更换测试计划与验收标准

## 1. 验收目标

在不破坏现有执行契约（execution_plan/executor）的前提下，验证候选信号是否具备继续投入的业务价值，并确保工程侧可复现、可回滚。

## 2. Phase 0 验收闸门（默认值）

以 `manifest.json` 为准，默认阈值建议：

- PricePnL：`>= -0.1%`（定义为“接近 0”）
- 交易次数：`TC <= base * 1.2`
- 成本鲁棒性：`fee +1bps / slippage +1bps` 扰动下，mean_return_pct 不恶化超过 `0.5%`

判定输出在 `diagnosis.json`：

- `overall_ok=true` 表示通过 Phase 0

## 3. 测试类型

### 3.1 单元测试（纯逻辑）

覆盖范围：

- feature 计算的缺失处理与平滑（如 funding 稀疏序列的 hold_last_nonzero）
- signal 的 hysteresis 与 min_hold（避免抖动）
- strategy 映射规则（use_entry_qty 降低 rebalance）

### 3.2 集成测试（端到端 dry-run）

覆盖范围：

- `python -m tools.signal_experiment phase0-funding-carry` 能生成 manifest/bundle/diagnosis
- 产物字段齐全、JSON 可解析、路径可追溯

### 3.3 压力/性能测试（基准）

指标：

- Top30×90D 实验的 wall-clock、内存峰值
- 每币种输出 CSV 的大小与数量上限

目标：

- 单机研发环境可在可接受时间内完成（以实际基准记录为准）

## 4. 回滚与风控要求

- 新能力默认不进入生产主线\n
- 任何接入 pipeline 的改动必须提供开关（默认关闭）\n
- 生产环境只读验证，live 仍受现有 `ALLOW_MAINNET_LIVE` 等保护\n

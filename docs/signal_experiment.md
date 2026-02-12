# 信号实验与复现（tools/signal_experiment）

## 1. Phase 0：Funding Carry 快验

入口：

```bash
python -m tools.signal_experiment phase0-funding-carry --output-dir temp_debug
```

常用参数：

- `--layer-a-csv`：Layer A（主流基准）币种列表 CSV（需含 `Symbol` 列）
- `--candidates-csv`：Layer B 候选池 CSV
- `--extra-candidates`：补充候选（逗号分隔），用于覆盖高 funding 标的
- `--selection-days`：按近 N 天 funding 统计选 TopK
- `--enter-funding-rate / --exit-funding-rate`：入场/出场阈值（hysteresis）
- `--min-hold-hours`：最小持仓时间（降低抖动）
- `--use-entry-qty`：入场固定 qty（降低 rebalance 交易）
- `--price-pnl-near0-pct`：PricePnL 接近 0 的阈值（默认 -0.1%）
- `--tc-mult-cap`：交易次数上限（相对 base 倍数）
- `--robust-fee-bps-add / --robust-slippage-bps-add`：成本扰动测试

输出：

- `OUTPUT_DIR/experiments/phase0_funding_carry_<ts>/manifest.json`
- `.../diagnosis.json`
- `.../<layer>/(base|candidate|robust)/bundle_*.json`
- `.../<symbol>_<ts>_<label>_{trades,snapshots,funding}.csv`

## 2. 如何解读 diagnosis

`diagnosis.json` 结构：

- `overall_ok`：所有层均通过则为 true
- `layers.layer_a.gate.checks.price_pnl_pct`：PricePnL 占比与阈值判定
- `layers.layer_a.gate.checks.trade_count`：平均交易次数与 cap 判定
- `layers.layer_a.gate.checks.robust_mean_return_pct`：成本扰动下的 mean_return_pct 不崩判定

建议流程：

1) 先看 `overall_ok` 决定是否进入下一阶段\n
2) 再看每层的 `candidate.means` 与 per-symbol summaries，定位贡献最大的标的\n
3) 若 Layer B 通过、Layer A 不通过：说明信号更偏“特定市场结构”，需进一步筛选适用标的或调整逻辑\n

## 3. 可复现性约定

- `manifest.json` 中记录了：抽样规则、币种集合、参数、验收阈值、产物路径\n
- 复现实验应使用同一：`days/interval/selection_days/topk` 与同一候选池\n

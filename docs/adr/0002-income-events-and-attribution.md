# ADR 0002: Income 明细落盘与日归因/成本偏差

## 背景

盈利门禁只看聚合 `live_pnl_daily.csv` 时，可判定“赚/亏”，但很难快速回答：

- 收益来源（funding/fees/realized）分别是多少
- 哪些交易/哪些标的贡献了收益
- 实盘成本是否偏离回测/假设（费用、滑点）

## 决策

- 从 Binance Futures Income History 增量拉取收益明细并落盘为 `income_events.jsonl`\n
- 使用游标文件 `income_cursor.json` 记录增量位置（`last_time_ms` + `last_tran_ids`），避免重复写入\n
- 由 `daily_status` 生成 `daily_attribution.json`，输出按 symbol 的日净收益拆分与覆盖率\n
- 同时生成 `cost_assumptions.json` 与 `cost_deviation_report.json`，用于对齐费用/滑点偏差，并可接入门禁阈值

## 影响

- 从“只知道净收益”升级为“可解释的净收益”，提升迭代速度\n
- 为后续将执行质量门禁与盈利门禁强绑定提供数据基础\n
- 归因覆盖率可用于发现“收益明细缺失/口径漂移/数据断档”等问题


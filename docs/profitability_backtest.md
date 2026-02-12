# 盈利性可行性回测（Phase E）

本回测用于回答：在成本/滑点/止损等约束下，当前方向性策略是否具备正期望（先得出结论，再进入 testnet 小步验证）。

## 标的池唯一入口

使用 daily_pipeline 产出的 whitelist（如 `symbols_whitelist_YYYYMMDD.csv`），避免“回测用一套标的、线上跑另一套标的”的伪结论。

## 一键跑最小实验矩阵（含成本敏感性）

```bash
python -m tools.profitability_backtest_runner \
  --symbols-csv /path/to/symbols_whitelist_YYYYMMDD.csv \
  --max-symbols 10 \
  --output-dir reports \
  --stop-bps-sim 350 \
  --interval 1h \
  --min-hold-hours 4
```

产物会写入：`reports/backtests/profitability_feasibility_report_*.md` 与 `*.json`。

说明：回测底层指标名为 `Net ReturnPct`，但它的单位是小数（例如 0.10 = 10%）。报告表格按百分比展示。

## 离线回测（推荐）

如果本机网络无法拉取长周期数据，可先准备缓存文件，再加 `--binance-offline` 走离线回测：

```bash
python -m tools.binance_cache_trim --symbol BTC/USDT --interval 1h --src-days 545 --dst-days 365
python -m tools.binance_cache_trim --symbol ETH/USDT --interval 1h --src-days 545 --dst-days 365

python -m tools.profitability_backtest_runner \
  --symbols-csv /path/to/symbols_whitelist_YYYYMMDD.csv \
  --max-symbols 10 \
  --output-dir reports \
  --stop-bps-sim 350 \
  --interval 1h \
  --min-hold-hours 4 \
  --binance-offline
```

## 判定口径（Go/No-Go）

- GO：核心场景（base）p50 回报% > 0，且成本压力（fee/slippage +10bps）不会从明显正变明显负。
- NO-GO：仅允许在有限范围内调参（STOP_BPS 300/350/400、fast/slow 两组、趋势过滤开/关一组）。两轮仍 NO-GO 则建议调整方向或更换策略族。

## 90d 分段稳健性（推荐）

如果你明确“365d 不作为决策依据”，建议补一个更可解释的稳健性证据：把 90d 切成 3×30d 连续窗口，要求 base 与 stress 在每个窗口的 p50 回报% 仍为正（避免“某一段行情刚好吃到”的偶然）。

```bash
python -m tools.profitability_backtest_runner \
  --symbols-csv /path/to/symbols_whitelist_YYYYMMDD.csv \
  --max-symbols 20 \
  --output-dir reports \
  --stop-bps-sim 350 \
  --interval 1h \
  --min-hold-hours 4 \
  --segmented-90d
```

## 程序化 GO/NO-GO（推荐）

回测 runner 会尝试读取 `configs/profitability_backtest_acceptance.json`，并在报告中输出结构化的 `acceptance_eval`（包含失败原因与每个场景的 PASS/FAIL）。

也可以用独立工具对“最新一份回测报告”做 GO/NO-GO 判定（适合写进 runbook/CI）：

```bash
python -m tools.profitability_backtest_acceptance --output-dir reports
```

# Event Schema

## Conventions

- All timestamps use `ts_ms` (UTC epoch milliseconds).
- `output_dir` points to a concrete run directory under `reports/runs/<run_id>`.
- All events are newline-delimited JSON (`.jsonl`) unless noted.

## reports/healthcheck.json

```json
{
  "ts_ms": 0,
  "mode": "NORMAL",
  "output_dir": "reports/runs/<run_id>",
  "pause_entries": false,
  "policy_hash": "<sha256 hex>",
  "api": {
    "open_orders_error": "",
    "positions_error": ""
  }
}
```

## reports/live_pnl_snapshot.jsonl (per-line)

```json
{
  "ts_ms": 0,
  "mode": "NORMAL",
  "output_dir": "reports/runs/<run_id>",
  "account": {
    "positions_count": 0,
    "total_notional": 0.0,
    "total_unrealized_pnl": 0.0
  },
  "income_24h": {
    "net_income": 0.0,
    "funding": 0.0,
    "fees": 0.0
  },
  "income_since_start": {
    "net_income": 0.0
  },
  "today_income": {
    "net_income": 0.0
  }
}
```

## reports/income_events.jsonl (per-line)

来自 Binance Income History 的明细事件（逐条落盘，增量写入）；核心字段沿用 API 返回，并补充 `kind/fetched_ts_ms`。

```json
{
  "kind": "INCOME_EVENT",
  "incomeType": "FUNDING_FEE",
  "symbol": "BTCUSDT",
  "asset": "USDT",
  "income": "-0.50013100",
  "time": 0,
  "tranId": 0,
  "tradeId": 0,
  "fetched_ts_ms": 0
}
```

## reports/daily_attribution.json

基于 `income_events.jsonl` 的日归因报告（UTC 日），包含按收入类型与按 symbol 的拆解，以及覆盖率估计。

```json
{
  "ts_ms": 0,
  "date": "YYYY-MM-DD",
  "totals": {
    "net_income": 0.0,
    "funding": 0.0,
    "fees": 0.0,
    "realized_pnl": 0.0,
    "rows": 0
  },
  "coverage": {
    "rows_symbol_ratio": 0.0,
    "abs_income_symbol_ratio": 0.0
  }
}
```

## reports/cost_deviation_report.json

成本偏差报告：将当日费用（来自归因）与交易名义（来自 `execute_plan_result.json`）换算为费用 bps，并与预期值对比；滑点统计来自 `m5_exec_quality_report.json`。

```json
{
  "ts_ms": 0,
  "date": "YYYY-MM-DD",
  "observed": {
    "fee_bps": 0.0,
    "adverse_slippage_bps_mean": 0.0,
    "adverse_slippage_bps_p90": 0.0
  },
  "deviation": {
    "fee_bps": 0.0,
    "adverse_slippage_bps_mean": 0.0
  }
}
```

## reports/reconciliation_report.jsonl (per-line)

```json
{
  "ts_ms": 0,
  "mode": "NORMAL",
  "output_dir": "reports/runs/<run_id>",
  "severity": "OK",
  "counts": {
    "open_orders": 0,
    "positions": 0
  },
  "diffs": []
}
```

## reports/risk_events.jsonl (per-line)

```json
{
  "ts_ms": 0,
  "mode": "NORMAL",
  "output_dir": "reports/runs/<run_id>",
  "new_mode": "NORMAL",
  "reason": "ok"
}
```

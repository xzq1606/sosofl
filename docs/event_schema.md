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


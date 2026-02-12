from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path


def _read_json(path: Path) -> dict:
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _to_float(x, default: float = 0.0) -> float:
    try:
        return float(x)
    except Exception:
        return float(default)


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _write_csv(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    keys = list(row.keys())
    with path.open("w", encoding="utf-8", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=keys)
        wr.writeheader()
        wr.writerow(row)


def _scan_executor_events(path: Path, *, start_ts_ms: int | None, end_ts_ms: int | None) -> dict:
    if not path.exists():
        return {
            "executor_events_present": False,
            "order_final_state_n": 0,
            "order_final_state_timeout_n": 0,
            "order_error_n": 0,
            "order_cancel_timeout_n": 0,
            "order_dedup_query_n": 0,
            "stop_duplicate_found_n": 0,
            "stop_duplicate_unconfirmed_n": 0,
        }
    order_final = 0
    timed_out = 0
    order_error = 0
    cancel_timeout = 0
    dedup = 0
    stop_dup_found = 0
    stop_dup_unconf = 0
    with path.open("r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            s = (line or "").strip()
            if not s:
                continue
            try:
                obj = json.loads(s)
            except Exception:
                continue
            if not isinstance(obj, dict):
                continue
            if start_ts_ms is not None and end_ts_ms is not None:
                ts_ms = obj.get("ts_ms", None)
                if ts_ms is None:
                    continue
                try:
                    ts_i = int(ts_ms)
                except Exception:
                    continue
                if ts_i < int(start_ts_ms) or ts_i >= int(end_ts_ms):
                    continue
            k = str(obj.get("kind", "") or "").strip()
            if k == "ORDER_FINAL_STATE":
                order_final += 1
                if bool(obj.get("timed_out", False)):
                    timed_out += 1
            elif k == "ORDER_ERROR":
                order_error += 1
            elif k == "ORDER_CANCEL_TIMEOUT":
                cancel_timeout += 1
            elif k == "ORDER_DEDUP_QUERY":
                dedup += 1
            elif k == "STOP_DUPLICATE_FOUND":
                stop_dup_found += 1
            elif k == "STOP_DUPLICATE_UNCONFIRMED":
                stop_dup_unconf += 1
    return {
        "executor_events_present": True,
        "order_final_state_n": int(order_final),
        "order_final_state_timeout_n": int(timed_out),
        "order_error_n": int(order_error),
        "order_cancel_timeout_n": int(cancel_timeout),
        "order_dedup_query_n": int(dedup),
        "stop_duplicate_found_n": int(stop_dup_found),
        "stop_duplicate_unconfirmed_n": int(stop_dup_unconf),
    }


def _pick_report_date(output_dir: Path) -> str:
    p = output_dir / "execution_plan_latest.txt"
    if p.exists():
        m = re.search(r"(\d{8})", p.read_text(encoding="utf-8", errors="ignore"))
        if m:
            return m.group(1)
    return datetime.utcnow().strftime("%Y%m%d")


def _utc_day_window_ms(yyyymmdd: str) -> tuple[int, int]:
    dt = datetime.strptime(yyyymmdd, "%Y%m%d").replace(tzinfo=timezone.utc)
    start = int(dt.timestamp() * 1000)
    end = int((dt.timestamp() + 24 * 3600) * 1000)
    return start, end


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--date", default="")
    ap.add_argument("--out-json", default="")
    ap.add_argument("--out-csv", default="")
    args = ap.parse_args()

    output_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    out_root = Path(output_dir)
    date = str(args.date or "").strip() or _pick_report_date(out_root)
    day_start_ms, day_end_ms = _utc_day_window_ms(date)

    m5 = _read_json(out_root / "m5_exec_quality_report.json")
    adverse = (m5.get("adverse_slippage_bps", {}) or {}) if isinstance(m5, dict) else {}
    rates = (m5.get("rates", {}) or {}) if isinstance(m5, dict) else {}
    counts = (m5.get("counts", {}) or {}) if isinstance(m5, dict) else {}

    exec_ev = _scan_executor_events(out_root / "executor_events.jsonl", start_ts_ms=day_start_ms, end_ts_ms=day_end_ms)

    fills = int(counts.get("fills", m5.get("fills_count", 0)) or 0)
    orders = int(counts.get("orders", 0) or 0)
    fill_rate = _to_float(rates.get("fill_rate", 0.0), 0.0)
    cancel_rate = _to_float(rates.get("cancel_rate", m5.get("cancel_rate", 0.0)), 0.0)
    slip_mean = _to_float(adverse.get("mean", m5.get("slippage_bps_mean", 0.0)), 0.0)
    slip_p90 = _to_float(adverse.get("p90", m5.get("slippage_bps_p90", 0.0)), 0.0)

    total_final = int(exec_ev.get("order_final_state_n", 0) or 0)
    total_timeout = int(exec_ev.get("order_final_state_timeout_n", 0) or 0)
    timeout_rate = (float(total_timeout) / float(total_final)) if total_final > 0 else 0.0

    row = {
        "date": date,
        "fills": int(fills),
        "orders": int(orders),
        "fill_rate": float(fill_rate),
        "cancel_rate": float(cancel_rate),
        "avg_slippage_bps": float(slip_mean),
        "p90_slippage_bps": float(slip_p90),
        "timeout_order_count": int(total_timeout),
        "timeout_order_rate": float(timeout_rate),
        "duplicate_order_count": int(exec_ev.get("order_dedup_query_n", 0) or 0) + int(exec_ev.get("stop_duplicate_found_n", 0) or 0),
        "stop_duplicate_unconfirmed_count": int(exec_ev.get("stop_duplicate_unconfirmed_n", 0) or 0),
        "order_error_count": int(exec_ev.get("order_error_n", 0) or 0),
        "order_cancel_timeout_count": int(exec_ev.get("order_cancel_timeout_n", 0) or 0),
    }

    out_json = Path(str(args.out_json)).resolve() if str(args.out_json or "").strip() else (out_root / f"exec_quality_daily_{date}.json")
    out_csv = Path(str(args.out_csv)).resolve() if str(args.out_csv or "").strip() else (out_root / f"exec_quality_daily_{date}.csv")
    _write_json(out_json, {"date": date, "output_dir": str(out_root).replace("\\", "/"), "metrics": row, "sources": {"m5_exec_quality_report": bool(m5), **exec_ev}})
    _write_csv(out_csv, row)
    print(json.dumps({"ok": True, "json": out_json.as_posix(), "csv": out_csv.as_posix()}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

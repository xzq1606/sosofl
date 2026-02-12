import argparse
import json
import os
import time
import calendar
from collections import defaultdict
from pathlib import Path


def _output_root(output_dir: str | None = None) -> Path:
    out = str(output_dir or os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    return Path(out)


def _utc_day_bounds_ms(date_ymd: str) -> tuple[int, int]:
    y, m, d = [int(x) for x in str(date_ymd).split("-")]
    start_ms = int(calendar.timegm((y, m, d, 0, 0, 0))) * 1000
    end_ms = start_ms + 24 * 3600 * 1000
    return start_ms, end_ms


def _today_utc_date() -> str:
    t = time.gmtime()
    return time.strftime("%Y-%m-%d", t)


def _to_float(x, default: float = 0.0) -> float:
    try:
        return float(x)
    except Exception:
        return default


def _to_int(x, default: int = 0) -> int:
    try:
        return int(x)
    except Exception:
        return default


def _iter_income_events(path: Path):
    if not path.exists():
        return
    with path.open("r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            ln = line.strip()
            if not ln:
                continue
            try:
                obj = json.loads(ln)
            except Exception:
                continue
            if isinstance(obj, dict):
                yield obj


def build_daily_attribution(output_dir: str, date_ymd: str) -> dict:
    out_root = _output_root(output_dir)
    start_ms, end_ms = _utc_day_bounds_ms(date_ymd)
    inc_path = out_root / "income_events.jsonl"

    by_symbol = defaultdict(lambda: {"net_income": 0.0, "funding": 0.0, "fees": 0.0, "realized_pnl": 0.0, "rows": 0})
    totals = {"net_income": 0.0, "funding": 0.0, "fees": 0.0, "realized_pnl": 0.0, "rows": 0}
    by_type = defaultdict(lambda: {"net_income": 0.0, "rows": 0})

    rows_all = 0
    rows_symbol = 0
    abs_total = 0.0
    abs_symbol = 0.0

    for r in _iter_income_events(inc_path):
        t = _to_int(r.get("time", 0), 0)
        if t < start_ms or t >= end_ms:
            continue
        income_type = str(r.get("incomeType", "") or "").strip().upper()
        sym = str(r.get("symbol", "") or "").strip().upper()
        inc = _to_float(r.get("income", 0.0), 0.0)

        rows_all += 1
        abs_total += abs(inc)
        if sym:
            rows_symbol += 1
            abs_symbol += abs(inc)

        totals["rows"] += 1
        totals["net_income"] += inc

        if income_type == "FUNDING_FEE":
            totals["funding"] += inc
        elif income_type == "COMMISSION":
            totals["fees"] += inc
        elif income_type == "REALIZED_PNL":
            totals["realized_pnl"] += inc

        by_type[income_type]["net_income"] += inc
        by_type[income_type]["rows"] += 1

        if sym:
            s = by_symbol[sym]
            s["rows"] += 1
            s["net_income"] += inc
            if income_type == "FUNDING_FEE":
                s["funding"] += inc
            elif income_type == "COMMISSION":
                s["fees"] += inc
            elif income_type == "REALIZED_PNL":
                s["realized_pnl"] += inc

    coverage_rows = (rows_symbol / rows_all) if rows_all else None
    coverage_abs = (abs_symbol / abs_total) if abs_total > 0 else None

    sym_rows = []
    for sym, v in by_symbol.items():
        sym_rows.append({"symbol": sym, **v})
    sym_rows.sort(key=lambda x: float(x.get("net_income", 0.0) or 0.0), reverse=True)

    top = sym_rows[:20]

    report = {
        "ok": True,
        "ts_ms": int(time.time() * 1000),
        "output_dir": str(output_dir).replace("\\", "/"),
        "date": str(date_ymd),
        "window_utc": {"start_ms": start_ms, "end_ms": end_ms},
        "totals": {k: (round(v, 10) if isinstance(v, float) else v) for k, v in totals.items()},
        "by_income_type": {k: {"net_income": round(v["net_income"], 10), "rows": int(v["rows"])} for k, v in by_type.items()},
        "top_symbols": top,
        "coverage": {"rows_symbol_ratio": coverage_rows, "abs_income_symbol_ratio": coverage_abs},
    }
    return report


def write_daily_attribution(output_dir: str, date_ymd: str) -> dict:
    out_root = _output_root(output_dir)
    report = build_daily_attribution(output_dir, date_ymd)
    (out_root / "daily_attribution.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def get_attribution_summary(output_dir: str, date_ymd: str) -> dict | None:
    out_root = _output_root(output_dir)
    p = out_root / "daily_attribution.json"
    if not p.exists():
        return None
    try:
        obj = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(obj, dict):
        return None
    if str(obj.get("date", "") or "") != str(date_ymd):
        return None
    totals = obj.get("totals", {}) if isinstance(obj.get("totals", {}), dict) else {}
    top = obj.get("top_symbols", []) if isinstance(obj.get("top_symbols", []), list) else []
    cov = obj.get("coverage", {}) if isinstance(obj.get("coverage", {}), dict) else {}
    return {
        "date": str(date_ymd),
        "net_income": totals.get("net_income", None),
        "funding": totals.get("funding", None),
        "fees": totals.get("fees", None),
        "realized_pnl": totals.get("realized_pnl", None),
        "coverage": cov,
        "top_symbols": [{"symbol": x.get("symbol"), "net_income": x.get("net_income")} for x in top[:5] if isinstance(x, dict)],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--date", default="today")
    args = ap.parse_args()

    output_dir = args.output_dir or os.environ.get("OUTPUT_DIR", "reports")
    date_ymd = _today_utc_date() if str(args.date).strip().lower() in {"today", "utc_today"} else str(args.date).strip()
    report = write_daily_attribution(output_dir, date_ymd)
    print(json.dumps({"ok": True, "path": str((_output_root(output_dir) / 'daily_attribution.json')).replace("\\", "/"), "date": date_ymd, "net_income": report.get("totals", {}).get("net_income")}, ensure_ascii=False))


if __name__ == "__main__":
    main()

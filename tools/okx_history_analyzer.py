from __future__ import annotations

import argparse
import csv
import json
import time
from pathlib import Path

from tools.runtime_env import get_output_dir

def _now_ms() -> int:
    return int(time.time() * 1000)


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        try:
            return path.read_text(encoding="utf-8-sig", errors="ignore")
        except Exception:
            return ""


def _to_f(x: object) -> float:
    try:
        return float(x)
    except Exception:
        return 0.0


def _quantile(xs: list[float], q: float) -> float | None:
    if not xs:
        return None
    ys = sorted([float(x) for x in xs])
    if q <= 0:
        return float(ys[0])
    if q >= 1:
        return float(ys[-1])
    idx = int(round(q * (len(ys) - 1)))
    idx = max(0, min(len(ys) - 1, idx))
    return float(ys[idx])


def _direction_bucket(s: str) -> str:
    s = str(s or "").strip()
    if not s:
        return "UNKNOWN"
    if "开空" in s:
        return "SHORT_OPEN"
    if "平空" in s:
        return "SHORT_CLOSE"
    if "开多" in s:
        return "LONG_OPEN"
    if "平多" in s:
        return "LONG_CLOSE"
    if s in {"卖", "卖出"}:
        return "SELL"
    if s in {"买", "买入"}:
        return "BUY"
    return s


def parse_okx_order_history(csv_path: Path) -> list[dict]:
    text = _read_text(csv_path)
    if not text.strip():
        return []
    lines = [ln for ln in text.splitlines() if ln.strip()]
    header_idx = None
    for i, ln in enumerate(lines[:200]):
        if "委托ID" in ln and "委托时间" in ln and "交易品种" in ln and "方向" in ln:
            header_idx = i
            break
    if header_idx is None:
        return []
    reader = csv.DictReader(lines[header_idx:])
    out: list[dict] = []
    for r in reader:
        if not isinstance(r, dict):
            continue
        sym = str(r.get("交易品种", "") or "").strip()
        direction = str(r.get("方向", "") or "").strip()
        if not sym or not direction:
            continue
        out.append(r)
    return out


def build_short_priors(rows: list[dict], *, max_symbols: int = 30) -> dict:
    short_open_lev: list[float] = []
    per_bucket: dict[str, dict] = {}
    per_symbol_close: dict[str, dict] = {}
    short_open_lev_by_symbol: dict[str, list[float]] = {}

    for r in rows:
        sym = str(r.get("交易品种", "") or "").strip()
        bucket = _direction_bucket(str(r.get("方向", "") or ""))
        lev = _to_f(str(r.get("杠杆倍数", "") or "").strip())
        pnl = _to_f(str(r.get("收益", "") or "").strip())
        fee = _to_f(str(r.get("手续费", "") or "").strip())
        fee_unit = str(r.get("手续费单位", "") or "").strip().upper()
        fee_usdt = fee if fee_unit == "USDT" else 0.0

        b = per_bucket.get(bucket) or {"count": 0, "pnl_sum": 0.0, "fee_usdt_sum": 0.0, "win_count": 0}
        b["count"] = int(b["count"]) + 1
        b["pnl_sum"] = float(b["pnl_sum"]) + float(pnl)
        b["fee_usdt_sum"] = float(b["fee_usdt_sum"]) + float(fee_usdt)
        if bucket in {"SHORT_CLOSE", "LONG_CLOSE"} and float(pnl) > 0:
            b["win_count"] = int(b["win_count"]) + 1
        per_bucket[bucket] = b

        if bucket == "SHORT_OPEN" and lev > 0:
            short_open_lev.append(float(lev))
            short_open_lev_by_symbol.setdefault(sym, []).append(float(lev))

        if bucket == "SHORT_CLOSE":
            s = per_symbol_close.get(sym) or {"count": 0, "pnl_sum": 0.0, "fee_usdt_sum": 0.0, "win_count": 0}
            s["count"] = int(s["count"]) + 1
            s["pnl_sum"] = float(s["pnl_sum"]) + float(pnl)
            s["fee_usdt_sum"] = float(s["fee_usdt_sum"]) + float(fee_usdt)
            if float(pnl) > 0:
                s["win_count"] = int(s["win_count"]) + 1
            per_symbol_close[sym] = s

    bucket_summary = {}
    for k, v in per_bucket.items():
        cnt = int(v.get("count", 0) or 0)
        win = int(v.get("win_count", 0) or 0)
        bucket_summary[k] = {
            "count": cnt,
            "pnl_sum": float(v.get("pnl_sum", 0.0) or 0.0),
            "fee_usdt_sum": float(v.get("fee_usdt_sum", 0.0) or 0.0),
            "win_rate": (float(win) / float(cnt)) if (k in {"SHORT_CLOSE", "LONG_CLOSE"} and cnt > 0) else None,
        }

    sym_rows = []
    for sym, v in per_symbol_close.items():
        cnt = int(v.get("count", 0) or 0)
        win = int(v.get("win_count", 0) or 0)
        levs = short_open_lev_by_symbol.get(sym, [])
        sym_rows.append(
            {
                "symbol": sym,
                "short_close_count": cnt,
                "short_close_pnl_sum": float(v.get("pnl_sum", 0.0) or 0.0),
                "short_close_fee_usdt_sum": float(v.get("fee_usdt_sum", 0.0) or 0.0),
                "short_close_win_rate": (float(win) / float(cnt)) if cnt > 0 else None,
                "short_open_leverage_p50": _quantile(levs, 0.5) if levs else None,
                "short_open_leverage_p90": _quantile(levs, 0.9) if levs else None,
            }
        )
    sym_rows.sort(key=lambda x: (-(float(x.get("short_close_pnl_sum", 0.0) or 0.0)), -(int(x.get("short_close_count", 0) or 0))))
    sym_rows = sym_rows[: max(1, int(max_symbols))]

    return {
        "ts_ms": _now_ms(),
        "schema": "okx_short_priors_v1",
        "short_open_leverage": {
            "count": len(short_open_lev),
            "p50": _quantile(short_open_lev, 0.5),
            "p90": _quantile(short_open_lev, 0.9),
            "p95": _quantile(short_open_lev, 0.95),
            "max": max(short_open_lev) if short_open_lev else None,
        },
        "buckets": bucket_summary,
        "top_symbols_by_short_close_pnl": sym_rows,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--orders-csv", required=True)
    ap.add_argument("--out-json", default="")
    ap.add_argument("--max-symbols", type=int, default=30)
    args = ap.parse_args()

    src = Path(str(args.orders_csv)).resolve()
    rows = parse_okx_order_history(src)
    priors = build_short_priors(rows, max_symbols=int(args.max_symbols))
    priors["source"] = {"orders_csv": src.as_posix(), "rows": len(rows)}

    out_json = str(args.out_json or "").strip()
    if not out_json:
        out_json = str(Path(get_output_dir()) / "okx_priors" / "okx_short_priors.json")
    out_path = Path(out_json).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(priors, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(out_path.as_posix())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

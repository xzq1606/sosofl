from __future__ import annotations

import argparse
import json
import math
import time
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from pathlib import Path

from src.core.data_feed import BinanceDataFeed, _to_um_symbol


def _now_ms() -> int:
    return int(time.time() * 1000)


def _as_dict(x: object) -> dict:
    if is_dataclass(x):
        return asdict(x)
    if isinstance(x, dict):
        return x
    return {}


def _to_f(x: object) -> float | None:
    try:
        return float(x)
    except Exception:
        return None


def _estimate_tick(values: list[float], scale: int = 100000000) -> float | None:
    xs = []
    for v in values:
        if not isinstance(v, (int, float)):
            continue
        if not math.isfinite(float(v)):
            continue
        xs.append(int(round(float(v) * int(scale))))
    xs = sorted(set(xs))
    if len(xs) < 2:
        return None
    diffs = []
    prev = xs[0]
    for cur in xs[1:]:
        d = int(cur - prev)
        prev = cur
        if d > 0:
            diffs.append(d)
    if not diffs:
        return None
    tick_int = int(min(diffs))
    return float(tick_int) / float(scale)


def _local_tops(ts: list[int], highs: list[float], k: int = 1) -> list[int]:
    idxs = []
    n = min(len(ts), len(highs))
    for i in range(k, n - k):
        h = float(highs[i])
        ok = True
        for j in range(1, k + 1):
            if h < float(highs[i - j]) or h < float(highs[i + j]):
                ok = False
                break
        if ok:
            idxs.append(i)
    return idxs


def _fmt_dt(ts_ms: int) -> str:
    try:
        return datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    except Exception:
        return str(ts_ms)


def analyze_symbol(symbol: str, days: int, interval: str, levels: list[float], *, swing_k: int = 1, max_local_tops: int = 20) -> dict:
    feed = BinanceDataFeed()
    um_symbol = _to_um_symbol(symbol)
    bars = feed.fetch_history_sdk(symbol, days=int(days), interval=str(interval))
    rows = []
    for b in bars:
        d = _as_dict(b)
        ts = int(d.get("timestamp", 0) or 0)
        high = _to_f(d.get("perp_high", None))
        close = _to_f(d.get("perp_close", None))
        if ts > 0 and high is not None:
            rows.append({"ts_ms": ts, "high": float(high), "close": float(close) if close is not None else None})
    rows.sort(key=lambda x: int(x["ts_ms"]))
    highs = [float(r["high"]) for r in rows]
    tss = [int(r["ts_ms"]) for r in rows]
    tick = _estimate_tick(highs)

    max_row = None
    if rows:
        max_row = max(rows, key=lambda r: float(r["high"]))
    top_idxs = _local_tops(tss, highs, k=max(1, int(swing_k)))
    tops = []
    for i in top_idxs[-200:]:
        tops.append({"ts_ms": int(rows[i]["ts_ms"]), "high": float(rows[i]["high"]), "dt": _fmt_dt(int(rows[i]["ts_ms"]))})
    tops.sort(key=lambda x: float(x["high"]), reverse=True)
    tops = tops[: max(1, int(max_local_tops))]

    high_by_ts = {int(r["ts_ms"]): float(r["high"]) for r in rows}

    def _best_match(level: float, candidates: list[dict]) -> dict | None:
        best = None
        best_d = None
        for c in candidates:
            try:
                v = float(c.get("high"))
            except Exception:
                continue
            d = abs(v - float(level))
            if best is None or best_d is None or d < best_d:
                best = c
                best_d = d
        if best is None or best_d is None:
            return None
        out = dict(best)
        out["abs_diff"] = float(best_d)
        return out

    level_hits = []
    for lv in levels:
        if max_row is None:
            continue
        dist_max = abs(float(max_row["high"]) - float(lv))
        within_2ticks_max = None
        if tick is not None and tick > 0:
            within_2ticks_max = dist_max <= (2.0 * float(tick))

        all_highs = [{"ts_ms": int(ts), "high": float(h), "dt": _fmt_dt(int(ts))} for ts, h in list(high_by_ts.items())]
        best_any = _best_match(float(lv), all_highs)
        best_top = _best_match(float(lv), tops)
        within_2ticks_any = None
        within_2ticks_top = None
        if tick is not None and tick > 0:
            if best_any is not None:
                within_2ticks_any = float(best_any["abs_diff"]) <= (2.0 * float(tick))
            if best_top is not None:
                within_2ticks_top = float(best_top["abs_diff"]) <= (2.0 * float(tick))

        level_hits.append(
            {
                "level": float(lv),
                "tick": tick,
                "vs_max_high": {"max_high": float(max_row["high"]), "abs_diff": dist_max, "within_2ticks": within_2ticks_max},
                "nearest_any_high": best_any,
                "nearest_local_top": best_top,
                "within_2ticks_any_high": within_2ticks_any,
                "within_2ticks_local_top": within_2ticks_top,
            }
        )

    return {
        "symbol": symbol,
        "um_symbol": um_symbol,
        "interval": interval,
        "days": int(days),
        "bars": int(len(rows)),
        "tick_estimate": tick,
        "max_high": {"ts_ms": int(max_row["ts_ms"]), "dt": _fmt_dt(int(max_row["ts_ms"])), "high": float(max_row["high"])} if max_row else None,
        "top_local_highs": tops,
        "levels_check": level_hits,
        "meta": {"swing_k": int(max(1, int(swing_k)))},
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", required=True, help="e.g. DASHUSDT,BONKUSDT")
    ap.add_argument("--days", type=int, default=4)
    ap.add_argument("--interval", default="1h")
    ap.add_argument("--swing-k", type=int, default=1, help="local top window size; for 4h/1d recommend 2-3")
    ap.add_argument("--max-local-tops", type=int, default=20)
    ap.add_argument("--levels", default="", help="comma-separated levels, e.g. 96.79,0.12891")
    ap.add_argument("--out-json", default="")
    args = ap.parse_args()

    symbols = [s.strip() for s in str(args.symbols).split(",") if s.strip()]
    levels = []
    for part in str(args.levels or "").split(","):
        v = _to_f(part.strip())
        if v is not None:
            levels.append(float(v))

    rep = {
        "ts_ms": _now_ms(),
        "schema": "top_digit_preference_v1",
        "inputs": {
            "symbols": symbols,
            "days": int(args.days),
            "interval": str(args.interval),
            "swing_k": int(args.swing_k),
            "max_local_tops": int(args.max_local_tops),
            "levels": levels,
        },
        "results": [
            analyze_symbol(
                s,
                int(args.days),
                str(args.interval),
                levels,
                swing_k=int(args.swing_k),
                max_local_tops=int(args.max_local_tops),
            )
            for s in symbols
        ],
    }

    out_json = str(args.out_json or "").strip()
    if out_json:
        out_path = Path(out_json).resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps(rep, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

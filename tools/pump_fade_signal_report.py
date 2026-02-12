from __future__ import annotations

import argparse
import csv
import json
import math
import os
import time
from dataclasses import asdict, is_dataclass
from pathlib import Path

from src.core.data_feed import BinanceDataFeed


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


def _median(xs: list[float]) -> float | None:
    if not xs:
        return None
    ys = sorted(float(x) for x in xs)
    n = len(ys)
    if n % 2 == 1:
        return float(ys[n // 2])
    return float((ys[n // 2 - 1] + ys[n // 2]) / 2.0)


def _mean(xs: list[float]) -> float | None:
    if not xs:
        return None
    return float(sum(xs) / float(len(xs)))


def _std(xs: list[float]) -> float | None:
    if not xs or len(xs) < 2:
        return None
    m = _mean(xs)
    if m is None:
        return None
    v = sum((float(x) - float(m)) ** 2 for x in xs) / float(len(xs) - 1)
    return float(math.sqrt(max(0.0, v)))


def _sharpe(xs: list[float]) -> float | None:
    m = _mean(xs)
    s = _std(xs)
    if m is None or s is None or s <= 0:
        return None
    return float(m / s)


def _read_symbols_csv(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8", errors="ignore")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return []
    if lines[0].strip().lower() == "symbol":
        lines = lines[1:]
    out = []
    for ln in lines:
        out.append(ln.strip())
    return out


def _normalize_symbol(s: str) -> str:
    s = str(s or "").strip()
    if not s:
        return ""
    return s


def detect_pump_fade_events(
    closes: list[float],
    highs: list[float],
    lows: list[float],
    *,
    pump_lookback: int,
    pump_return_threshold: float,
    fade_lookahead: int,
    fade_drawdown_threshold: float,
    min_spacing: int,
) -> list[dict]:
    n = min(len(closes), len(highs), len(lows))
    events: list[dict] = []
    last_i = -10_000_000
    for i in range(max(1, int(pump_lookback)), n - 1):
        if i - last_i < int(min_spacing):
            continue
        c0 = float(closes[i - int(pump_lookback)])
        c1 = float(closes[i])
        if c0 <= 0:
            continue
        pump_ret = (c1 / c0) - 1.0
        if pump_ret < float(pump_return_threshold):
            continue
        hi = float(highs[i])
        j_end = min(n - 1, i + int(fade_lookahead))
        if j_end <= i:
            continue
        lo_min = min(float(lows[j]) for j in range(i + 1, j_end + 1))
        if hi <= 0:
            continue
        dd = (hi - lo_min) / hi
        if dd < float(fade_drawdown_threshold):
            continue
        events.append(
            {
                "i": int(i),
                "pump_return": float(pump_ret),
                "pump_high": float(hi),
                "fade_min_low": float(lo_min),
                "fade_drawdown": float(dd),
                "fade_lookahead": int(fade_lookahead),
            }
        )
        last_i = int(i)
    return events


def _short_forward_return(closes: list[float], entry_i: int, horizon: int) -> float | None:
    n = len(closes)
    if entry_i < 0 or entry_i >= n:
        return None
    exit_i = int(entry_i + int(horizon))
    if exit_i <= entry_i or exit_i >= n:
        return None
    entry = float(closes[entry_i])
    exitp = float(closes[exit_i])
    if entry <= 0:
        return None
    return float((entry - exitp) / entry)


def analyze_symbol(
    symbol: str,
    *,
    days: int,
    interval: str,
    pump_lookback: int,
    pump_return_threshold: float,
    fade_lookahead: int,
    fade_drawdown_threshold: float,
    min_spacing: int,
    forward_horizon: int,
) -> dict:
    feed = BinanceDataFeed()
    bars = feed.fetch_history_sdk(symbol, days=int(days), interval=str(interval))

    ts: list[int] = []
    closes: list[float] = []
    highs: list[float] = []
    lows: list[float] = []
    for b in bars:
        d = _as_dict(b)
        t = int(d.get("timestamp", 0) or 0)
        c = _to_f(d.get("perp_close", None))
        h = _to_f(d.get("perp_high", None))
        l = _to_f(d.get("perp_low", None))
        if t <= 0 or c is None or h is None or l is None:
            continue
        ts.append(t)
        closes.append(float(c))
        highs.append(float(h))
        lows.append(float(l))

    events = detect_pump_fade_events(
        closes,
        highs,
        lows,
        pump_lookback=int(pump_lookback),
        pump_return_threshold=float(pump_return_threshold),
        fade_lookahead=int(fade_lookahead),
        fade_drawdown_threshold=float(fade_drawdown_threshold),
        min_spacing=int(min_spacing),
    )

    rets: list[float] = []
    for e in events:
        r = _short_forward_return(closes, int(e["i"]), int(forward_horizon))
        if r is not None and math.isfinite(float(r)):
            rets.append(float(r))

    win_rate = None
    if rets:
        win_rate = float(sum(1 for x in rets if float(x) > 0.0)) / float(len(rets))

    sample_events = []
    for e in events[-10:]:
        i = int(e["i"])
        sample_events.append(
            {
                **e,
                "ts_ms": int(ts[i]) if i < len(ts) else None,
                "close": float(closes[i]) if i < len(closes) else None,
            }
        )

    return {
        "symbol": symbol,
        "interval": interval,
        "days": int(days),
        "bars": int(len(closes)),
        "params": {
            "pump_lookback": int(pump_lookback),
            "pump_return_threshold": float(pump_return_threshold),
            "fade_lookahead": int(fade_lookahead),
            "fade_drawdown_threshold": float(fade_drawdown_threshold),
            "min_spacing": int(min_spacing),
            "forward_horizon": int(forward_horizon),
        },
        "events": {
            "count": int(len(events)),
            "short_forward_return_mean": _mean(rets),
            "short_forward_return_median": _median(rets),
            "short_forward_return_sharpe": _sharpe(rets),
            "short_forward_return_win_rate": win_rate,
        },
        "sample_events_tail": sample_events,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default="", help="comma-separated symbols; accepts ADA/USDT or ADAUSDT")
    ap.add_argument("--symbols-csv", default="", help="CSV with header Symbol; accepts ADA/USDT format")
    ap.add_argument("--days", type=int, default=180)
    ap.add_argument("--interval", default="4h")
    ap.add_argument("--pump-lookback", type=int, default=6)
    ap.add_argument("--pump-return-threshold", type=float, default=0.25)
    ap.add_argument("--fade-lookahead", type=int, default=6)
    ap.add_argument("--fade-drawdown-threshold", type=float, default=0.10)
    ap.add_argument("--min-spacing", type=int, default=6)
    ap.add_argument("--forward-horizon", type=int, default=6)
    ap.add_argument("--out-json", default="")
    ap.add_argument("--out-csv", default="")
    args = ap.parse_args()

    symbols: list[str] = []
    if str(args.symbols_csv or "").strip():
        symbols.extend(_read_symbols_csv(Path(str(args.symbols_csv)).resolve()))
    if str(args.symbols or "").strip():
        symbols.extend([s.strip() for s in str(args.symbols).split(",") if s.strip()])
    symbols = [_normalize_symbol(s) for s in symbols if _normalize_symbol(s)]
    symbols = list(dict.fromkeys(symbols))
    if not symbols:
        raise SystemExit("missing symbols")

    rep = {
        "ts_ms": _now_ms(),
        "schema": "pump_fade_signal_report_v1",
        "env": {
            "http_proxy": str(os.environ.get("HTTP_PROXY", "") or ""),
            "https_proxy": str(os.environ.get("HTTPS_PROXY", "") or ""),
            "binance_trust_env": str(os.environ.get("BINANCE_TRUST_ENV", "") or ""),
        },
        "inputs": {
            "symbols": symbols,
            "days": int(args.days),
            "interval": str(args.interval),
            "pump_lookback": int(args.pump_lookback),
            "pump_return_threshold": float(args.pump_return_threshold),
            "fade_lookahead": int(args.fade_lookahead),
            "fade_drawdown_threshold": float(args.fade_drawdown_threshold),
            "min_spacing": int(args.min_spacing),
            "forward_horizon": int(args.forward_horizon),
        },
        "results": [],
    }

    for s in symbols:
        rep["results"].append(
            analyze_symbol(
                s,
                days=int(args.days),
                interval=str(args.interval),
                pump_lookback=int(args.pump_lookback),
                pump_return_threshold=float(args.pump_return_threshold),
                fade_lookahead=int(args.fade_lookahead),
                fade_drawdown_threshold=float(args.fade_drawdown_threshold),
                min_spacing=int(args.min_spacing),
                forward_horizon=int(args.forward_horizon),
            )
        )

    rep["results"].sort(
        key=lambda r: float(((r.get("events", {}) or {}).get("short_forward_return_mean", -1e9) or -1e9)),
        reverse=True,
    )

    out_json = str(args.out_json or "").strip()
    if out_json:
        p = Path(out_json).resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    out_csv = str(args.out_csv or "").strip()
    if out_csv:
        p = Path(out_csv).resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(
                f,
                fieldnames=[
                    "symbol",
                    "interval",
                    "days",
                    "bars",
                    "events_count",
                    "short_forward_return_mean",
                    "short_forward_return_median",
                    "short_forward_return_sharpe",
                    "short_forward_return_win_rate",
                ],
            )
            w.writeheader()
            for r in rep["results"]:
                ev = r.get("events", {}) if isinstance(r.get("events", {}), dict) else {}
                w.writerow(
                    {
                        "symbol": r.get("symbol"),
                        "interval": r.get("interval"),
                        "days": r.get("days"),
                        "bars": r.get("bars"),
                        "events_count": (r.get("events", {}) or {}).get("count"),
                        "short_forward_return_mean": ev.get("short_forward_return_mean"),
                        "short_forward_return_median": ev.get("short_forward_return_median"),
                        "short_forward_return_sharpe": ev.get("short_forward_return_sharpe"),
                        "short_forward_return_win_rate": ev.get("short_forward_return_win_rate"),
                    }
                )

    print(json.dumps(rep, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


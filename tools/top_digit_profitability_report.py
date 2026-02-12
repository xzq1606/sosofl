from __future__ import annotations

import argparse
import csv
import json
import math
import time
from dataclasses import asdict, is_dataclass
from pathlib import Path

from binance.um_futures import UMFutures

from src.core.data_feed import BinanceDataFeed
from tools.top_digit_preference_analyzer import _estimate_tick, _local_tops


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
        v = float(x)
        return v if math.isfinite(v) else None
    except Exception:
        return None


def _split_ints(s: str) -> list[int]:
    out: list[int] = []
    for part in str(s or "").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            out.append(int(float(part)))
        except Exception:
            continue
    return out


def _read_symbols_csv(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8", errors="ignore")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return []
    if lines[0].strip().lower() == "symbol":
        lines = lines[1:]
    return [ln.strip() for ln in lines if ln.strip()]


def _get_um_top_by_quote_volume(limit: int) -> list[str]:
    cli = UMFutures()
    info = cli.exchange_info()
    allowed = set()
    for s in info.get("symbols", []):
        if s.get("status") != "TRADING":
            continue
        if s.get("contractType") != "PERPETUAL":
            continue
        if s.get("quoteAsset") != "USDT":
            continue
        allowed.add(s.get("symbol"))
    tickers = cli.ticker_24hr_price_change()
    rows = []
    for t in tickers or []:
        sym = t.get("symbol")
        if sym not in allowed:
            continue
        try:
            qv = float(t.get("quoteVolume", 0.0))
        except Exception:
            qv = 0.0
        rows.append((sym, qv))
    rows.sort(key=lambda x: x[1], reverse=True)
    out = []
    for s, _ in rows[: max(1, int(limit))]:
        if str(s or "").endswith("USDT"):
            out.append(f"{s[:-4]}/USDT")
        else:
            out.append(str(s))
    return out


def _digit_bucket(price: float, tick: float, mod: int) -> int | None:
    if tick is None or tick <= 0:
        return None
    if mod <= 0:
        return None
    try:
        units = int(round(float(price) / float(tick)))
    except Exception:
        return None
    return int(units % int(mod))


def _short_forward_return(closes: list[float], entry_i: int, horizon: int) -> float | None:
    n = len(closes)
    entry_i = int(entry_i)
    exit_i = int(entry_i + int(horizon))
    if entry_i < 0 or exit_i >= n or exit_i <= entry_i:
        return None
    entry = float(closes[entry_i])
    exitp = float(closes[exit_i])
    if entry <= 0:
        return None
    return float((entry - exitp) / entry)


def _zscore(p_top: float, p_all: float, n_top: int) -> float:
    p_all = float(p_all)
    if n_top <= 1 or p_all <= 0 or p_all >= 1:
        return 0.0
    se = math.sqrt(p_all * (1.0 - p_all) / float(n_top))
    if se <= 0:
        return 0.0
    return float((float(p_top) - p_all) / se)


def _select_favored_digits(highs: list[float], closes: list[float], ts: list[int], *, k: int, digit_mod: int, top_n: int) -> dict:
    tick = _estimate_tick(highs)
    if tick is None or tick <= 0:
        return {"tick": None, "favored_digits": []}

    n = min(len(highs), len(closes), len(ts))
    top_idxs = _local_tops(ts[:n], highs[:n], k=max(1, int(k)))
    if not top_idxs:
        return {"tick": float(tick), "favored_digits": []}

    cnt_all = {i: 0 for i in range(int(digit_mod))}
    for i in range(n):
        b = _digit_bucket(float(highs[i]), float(tick), int(digit_mod))
        if b is not None:
            cnt_all[int(b)] += 1
    total_all = sum(cnt_all.values())
    if total_all <= 0:
        return {"tick": float(tick), "favored_digits": []}

    cnt_top = {i: 0 for i in range(int(digit_mod))}
    for i in top_idxs:
        if i < 0 or i >= n:
            continue
        b = _digit_bucket(float(highs[i]), float(tick), int(digit_mod))
        if b is not None:
            cnt_top[int(b)] += 1
    total_top = sum(cnt_top.values())
    if total_top <= 0:
        return {"tick": float(tick), "favored_digits": []}

    scored = []
    for d in range(int(digit_mod)):
        p_all = float(cnt_all[d]) / float(total_all)
        p_top = float(cnt_top[d]) / float(total_top)
        z = _zscore(p_top, p_all, int(total_top))
        scored.append((z, d, p_top, p_all, int(cnt_top[d]), int(cnt_all[d])))
    scored.sort(key=lambda x: x[0], reverse=True)

    keep = []
    for z, d, p_top, p_all, c_top, c_all in scored:
        if len(keep) >= max(1, int(top_n)):
            break
        if c_top <= 0:
            continue
        keep.append(int(d))

    return {
        "tick": float(tick),
        "favored_digits": keep,
        "top_count": int(total_top),
        "all_count": int(total_all),
        "top_digit_stats": [{"digit": int(d), "z": float(z), "p_top": float(p_top), "p_all": float(p_all), "top_hits": int(c_top), "all_hits": int(c_all)} for z, d, p_top, p_all, c_top, c_all in scored[: min(30, len(scored))]],
    }


def _eval_on_test(
    highs: list[float],
    closes: list[float],
    ts: list[int],
    *,
    tick: float,
    favored_digits: list[int],
    digit_mod: int,
    horizon: int,
    min_bar_return: float,
    cost_bps_roundtrip: float,
) -> dict:
    n = min(len(highs), len(closes), len(ts))
    if n <= int(horizon) + 2:
        return {"events": 0, "mean_net": None, "mean_gross": None}
    fav = set(int(x) for x in favored_digits)
    if not fav:
        return {"events": 0, "mean_net": None, "mean_gross": None}

    cost = float(cost_bps_roundtrip) / 10000.0
    rets = []
    nets = []
    for i in range(1, n - int(horizon) - 1):
        if float(closes[i - 1]) <= 0:
            continue
        bar_ret = (float(closes[i]) / float(closes[i - 1])) - 1.0
        if float(bar_ret) < float(min_bar_return):
            continue
        d = _digit_bucket(float(highs[i]), float(tick), int(digit_mod))
        if d is None or int(d) not in fav:
            continue
        r = _short_forward_return(closes, int(i), int(horizon))
        if r is None:
            continue
        rets.append(float(r))
        nets.append(float(r - cost))
    if not rets:
        return {"events": 0, "mean_net": None, "mean_gross": None}
    return {"events": int(len(rets)), "mean_gross": float(sum(rets) / len(rets)), "mean_net": float(sum(nets) / len(nets))}


def analyze_symbol(
    symbol: str,
    *,
    days: int,
    interval: str,
    folds: int,
    train_ratio: float,
    local_top_k: int,
    digit_mod: int,
    top_digits: int,
    horizon: int,
    min_bar_return: float,
    cost_bps_roundtrip: float,
) -> dict:
    feed = BinanceDataFeed()
    bars = feed.fetch_history_sdk(symbol, days=int(days), interval=str(interval))
    ts: list[int] = []
    highs: list[float] = []
    closes: list[float] = []
    for b in bars or []:
        d = _as_dict(b)
        t = int(d.get("timestamp", 0) or 0)
        h = _to_f(d.get("perp_high", None))
        c = _to_f(d.get("perp_close", None))
        if t <= 0 or h is None or c is None:
            continue
        ts.append(int(t))
        highs.append(float(h))
        closes.append(float(c))

    n = len(closes)
    if n < 200:
        return {"symbol": symbol, "bars": int(n), "fold_rows": [], "summary": {}}

    folds = max(3, int(folds))
    fold_size = max(30, n // folds)
    fold_rows = []
    test_means = []
    test_nets = []
    test_events = []
    for k in range(folds - 1):
        end_train = int((k + 1) * fold_size)
        end_test = int((k + 2) * fold_size)
        if end_test > n:
            break
        tr_ts = ts[:end_train]
        tr_hi = highs[:end_train]
        tr_cl = closes[:end_train]
        te_ts = ts[end_train:end_test]
        te_hi = highs[end_train:end_test]
        te_cl = closes[end_train:end_test]
        learned = _select_favored_digits(tr_hi, tr_cl, tr_ts, k=int(local_top_k), digit_mod=int(digit_mod), top_n=int(top_digits))
        tick = learned.get("tick")
        fav = learned.get("favored_digits") or []
        if tick is None or not fav:
            fold_rows.append({"fold": k, "tick": tick, "favored_digits": fav, "test": {"events": 0, "mean_gross": None, "mean_net": None}})
            continue
        ev = _eval_on_test(
            te_hi,
            te_cl,
            te_ts,
            tick=float(tick),
            favored_digits=list(fav),
            digit_mod=int(digit_mod),
            horizon=int(horizon),
            min_bar_return=float(min_bar_return),
            cost_bps_roundtrip=float(cost_bps_roundtrip),
        )
        fold_rows.append({"fold": k, "tick": float(tick), "favored_digits": list(fav), "test": ev})
        if ev.get("mean_gross") is not None:
            test_means.append(float(ev["mean_gross"]))
        if ev.get("mean_net") is not None:
            test_nets.append(float(ev["mean_net"]))
        test_events.append(int(ev.get("events") or 0))

    summary = {}
    if test_means:
        summary["test_mean_gross"] = float(sum(test_means) / float(len(test_means)))
    if test_nets:
        summary["test_mean_net"] = float(sum(test_nets) / float(len(test_nets)))
    if test_events:
        summary["test_events_total"] = int(sum(test_events))
    return {"symbol": symbol, "interval": interval, "days": int(days), "bars": int(n), "params": {"local_top_k": int(local_top_k), "digit_mod": int(digit_mod), "top_digits": int(top_digits), "horizon": int(horizon), "min_bar_return": float(min_bar_return), "cost_bps_roundtrip": float(cost_bps_roundtrip)}, "fold_rows": fold_rows, "summary": summary}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default="")
    ap.add_argument("--symbols-csv", default="")
    ap.add_argument("--topn", type=int, default=0, help="use Binance UM top by 24h quote volume")
    ap.add_argument("--days", type=int, default=365)
    ap.add_argument("--interval", default="4h")
    ap.add_argument("--folds", type=int, default=6)
    ap.add_argument("--train-ratio", type=float, default=0.7)
    ap.add_argument("--local-top-k", type=int, default=2)
    ap.add_argument("--digit-mod", type=int, default=100)
    ap.add_argument("--top-digits", type=int, default=5)
    ap.add_argument("--horizon", type=int, default=12)
    ap.add_argument("--min-bar-return", type=float, default=0.01)
    ap.add_argument("--cost-bps-roundtrip", type=float, default=8.0)
    ap.add_argument("--out-json", default="")
    ap.add_argument("--out-csv", default="")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    symbols: list[str] = []
    if str(args.symbols_csv or "").strip():
        symbols.extend(_read_symbols_csv(Path(str(args.symbols_csv)).resolve()))
    if str(args.symbols or "").strip():
        symbols.extend([s.strip() for s in str(args.symbols).split(",") if s.strip()])
    if int(args.topn) > 0:
        symbols.extend(_get_um_top_by_quote_volume(int(args.topn)))
    symbols = list(dict.fromkeys([s for s in symbols if str(s or "").strip()]))
    if not symbols:
        raise SystemExit("missing symbols")

    rep = {
        "ts_ms": _now_ms(),
        "schema": "top_digit_profitability_report_v1",
        "inputs": {
            "symbols": symbols,
            "days": int(args.days),
            "interval": str(args.interval),
            "folds": int(args.folds),
            "train_ratio": float(args.train_ratio),
            "local_top_k": int(args.local_top_k),
            "digit_mod": int(args.digit_mod),
            "top_digits": int(args.top_digits),
            "horizon": int(args.horizon),
            "min_bar_return": float(args.min_bar_return),
            "cost_bps_roundtrip": float(args.cost_bps_roundtrip),
        },
        "results": [],
    }

    for s in symbols:
        rep["results"].append(
            analyze_symbol(
                s,
                days=int(args.days),
                interval=str(args.interval),
                folds=int(args.folds),
                train_ratio=float(args.train_ratio),
                local_top_k=int(args.local_top_k),
                digit_mod=int(args.digit_mod),
                top_digits=int(args.top_digits),
                horizon=int(args.horizon),
                min_bar_return=float(args.min_bar_return),
                cost_bps_roundtrip=float(args.cost_bps_roundtrip),
            )
        )

    rep["results"].sort(key=lambda r: float(((r.get("summary", {}) or {}).get("test_mean_net", -1e18) or -1e18)), reverse=True)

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
            w = csv.DictWriter(f, fieldnames=["symbol", "bars", "test_mean_gross", "test_mean_net", "test_events_total"])
            w.writeheader()
            for r in rep["results"]:
                s = r.get("summary", {}) if isinstance(r.get("summary", {}), dict) else {}
                w.writerow(
                    {
                        "symbol": r.get("symbol"),
                        "bars": r.get("bars"),
                        "test_mean_gross": s.get("test_mean_gross"),
                        "test_mean_net": s.get("test_mean_net"),
                        "test_events_total": s.get("test_events_total"),
                    }
                )

    if bool(args.quiet):
        print(
            json.dumps(
                {
                    "ts_ms": rep["ts_ms"],
                    "schema": rep["schema"],
                    "symbols": len(rep["inputs"]["symbols"]),
                    "out_csv": out_csv,
                    "out_json": out_json,
                },
                ensure_ascii=False,
            )
        )
    else:
        print(json.dumps(rep, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

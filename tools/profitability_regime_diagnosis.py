import argparse
import csv
import json
import math
import os
import statistics
import time
from dataclasses import dataclass
from pathlib import Path


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _load_json(path: Path) -> dict:
    obj = json.loads(path.read_text(encoding="utf-8", errors="ignore") or "{}")
    return obj if isinstance(obj, dict) else {}


def _latest_matrix_csv(report_dir: Path) -> Path | None:
    if not report_dir.exists():
        return None
    xs = sorted(report_dir.glob("profitability_symbol_matrix_*.csv"), key=lambda p: p.stat().st_mtime, reverse=True)
    return xs[0] if xs else None


def _interval_ms(interval: str) -> int:
    s = str(interval or "").strip().lower()
    if not s:
        return 60 * 60 * 1000
    try:
        if s.endswith("m"):
            return int(float(s[:-1]) * 60 * 1000)
        if s.endswith("h"):
            return int(float(s[:-1]) * 60 * 60 * 1000)
        if s.endswith("d"):
            return int(float(s[:-1]) * 24 * 60 * 60 * 1000)
    except Exception:
        return 60 * 60 * 1000
    return 60 * 60 * 1000


@dataclass(frozen=True)
class Row:
    scenario: str
    kind: str
    symbol: str
    window: str
    ret_pct: float


def _parse_window_days(window: str) -> tuple[int, int] | None:
    s = str(window or "").strip()
    if not (s.startswith("[") and s.endswith("]") and "_ago" in s):
        return None
    inner = s[1:-1]
    parts = [p.strip() for p in inner.split(",")]
    if len(parts) != 2:
        return None
    left_raw, right_raw = parts
    if not left_raw.endswith("d_ago") or not right_raw.endswith("d_ago"):
        return None
    try:
        left = int(left_raw[:-5])
        right = int(right_raw[:-5])
    except Exception:
        return None
    if left <= right:
        return None
    return left, right


def _read_matrix_csv(path: Path) -> tuple[list[Row], list[str]]:
    with path.open("r", encoding="utf-8", errors="ignore", newline="") as f:
        rd = csv.DictReader(f)
        fields = [str(x or "").strip() for x in (rd.fieldnames or [])]
        windows = [c for c in fields if c not in {"scenario", "kind", "symbol"}]
        out: list[Row] = []
        for r in rd:
            scenario = str(r.get("scenario") or "").strip()
            kind = str(r.get("kind") or "").strip()
            sym = str(r.get("symbol") or "").strip()
            if not scenario or not sym:
                continue
            for w in windows:
                raw = str(r.get(w) or "").strip()
                if raw == "":
                    continue
                try:
                    v = float(raw)
                except Exception:
                    continue
                out.append(Row(scenario=scenario, kind=kind, symbol=sym, window=w, ret_pct=v))
        return out, windows


def _safe_stdev(xs: list[float]) -> float:
    if len(xs) < 2:
        return 0.0
    try:
        return float(statistics.stdev(xs))
    except Exception:
        return 0.0


def _safe_mean(xs: list[float]) -> float:
    if not xs:
        return 0.0
    try:
        return float(statistics.mean(xs))
    except Exception:
        return 0.0


def _safe_median(xs: list[float]) -> float:
    if not xs:
        return 0.0
    try:
        return float(statistics.median(xs))
    except Exception:
        return 0.0


def _pct(x: float) -> float:
    return float(x) * 100.0


def _features_from_prices(prices: list[float]) -> dict:
    px = [float(x) for x in prices if x is not None and float(x) > 0]
    if len(px) < 5:
        return {"n": len(px), "win_ret_pct": 0.0, "vol_pct": 0.0, "trend_z": 0.0, "chop": 0.0}
    logp = [math.log(x) for x in px]
    rets = [logp[i] - logp[i - 1] for i in range(1, len(logp))]
    win_ret = (px[-1] / px[0] - 1.0) if px[0] != 0 else 0.0
    vol = _safe_stdev(rets) * math.sqrt(max(1.0, float(len(rets))))
    t = list(range(len(logp)))
    mt = _safe_mean(t)
    mp = _safe_mean(logp)
    cov = sum((ti - mt) * (pi - mp) for ti, pi in zip(t, logp))
    var = sum((ti - mt) ** 2 for ti in t)
    slope = (cov / var) if var != 0 else 0.0
    trend_z = (slope / (_safe_stdev(rets) + 1e-12)) if rets else 0.0
    sign_changes = 0
    prev = 0
    for r in rets:
        s = 1 if r > 0 else (-1 if r < 0 else 0)
        if prev != 0 and s != 0 and s != prev:
            sign_changes += 1
        if s != 0:
            prev = s
    chop = sign_changes / max(1, len(rets))
    return {"n": len(px), "win_ret_pct": _pct(win_ret), "vol_pct": _pct(vol), "trend_z": float(trend_z), "chop": float(chop)}


def _load_prices_offline(symbol: str, interval: str, total_days: int) -> list[tuple[int, float]]:
    os.environ["BINANCE_OFFLINE"] = "1"
    from src.core.data_feed import BinanceDataFeed

    feed = BinanceDataFeed()
    data = feed.fetch_history_sdk(symbol, days=int(total_days), interval=str(interval))
    out = []
    for md in data or []:
        try:
            out.append((int(md.timestamp), float(md.perp_close)))
        except Exception:
            continue
    out.sort(key=lambda x: x[0])
    return out


def _slice_by_window(ts_px: list[tuple[int, float]], end_offset_days: int, window_days: int) -> list[float]:
    if not ts_px:
        return []
    end_ts = max(ts for ts, _ in ts_px) - int(end_offset_days) * 24 * 3600 * 1000
    start_ts = int(end_ts - int(window_days) * 24 * 3600 * 1000)
    out = [px for ts, px in ts_px if int(ts) >= int(start_ts) and int(ts) <= int(end_ts)]
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--matrix-csv", default="")
    ap.add_argument("--output-dir", default="reports")
    ap.add_argument("--interval", default="1h")
    ap.add_argument("--write-prefix", default="")
    ap.add_argument("--focus-window", default="[60d_ago,30d_ago]")
    ap.add_argument("--min-bars", type=int, default=200)
    args = ap.parse_args(argv)

    out_root = Path(str(args.output_dir or "reports")).resolve()
    report_dir = out_root / "backtests"
    matrix_csv = str(args.matrix_csv or "").strip()
    if matrix_csv:
        matrix_path = Path(matrix_csv).resolve()
    else:
        matrix_path = _latest_matrix_csv(report_dir)
        if matrix_path is None:
            raise SystemExit(f"no matrix csv found under: {report_dir.as_posix()}")

    rows, windows = _read_matrix_csv(matrix_path)
    if not rows:
        raise SystemExit("empty matrix")

    focus_window = str(args.focus_window or "").strip()
    focus_lr = _parse_window_days(focus_window)
    if focus_lr is None:
        raise SystemExit(f"invalid focus-window: {focus_window}")
    focus_left, focus_right = focus_lr
    window_days = int(focus_left - focus_right)

    symbols = sorted(set(r.symbol for r in rows))
    max_left = 0
    for w in windows:
        lr = _parse_window_days(w)
        if lr is None:
            continue
        max_left = max(max_left, int(lr[0]))
    total_days = max(max_left, 30)

    price_cache: dict[str, list[tuple[int, float]]] = {}
    for sym in symbols:
        price_cache[sym] = _load_prices_offline(sym, interval=str(args.interval), total_days=int(total_days))

    enriched: list[dict] = []
    for r in rows:
        lr = _parse_window_days(r.window)
        if lr is None:
            continue
        left, right = lr
        window_days_i = int(left - right)
        prices = _slice_by_window(price_cache.get(r.symbol, []), end_offset_days=int(right), window_days=int(window_days_i))
        feat = _features_from_prices(prices)
        if int(feat.get("n", 0) or 0) < int(args.min_bars or 0):
            continue
        enriched.append(
            {
                "scenario": r.scenario,
                "kind": r.kind,
                "symbol": r.symbol,
                "window": r.window,
                "ret_pct": float(r.ret_pct),
                "mkt_ret_pct": float(feat.get("win_ret_pct", 0.0) or 0.0),
                "vol_pct": float(feat.get("vol_pct", 0.0) or 0.0),
                "trend_z": float(feat.get("trend_z", 0.0) or 0.0),
                "chop": float(feat.get("chop", 0.0) or 0.0),
            }
        )

    tag = int(_utc_ms())
    prefix = str(args.write_prefix or "").strip()
    if not prefix:
        prefix = str(report_dir / f"profitability_regime_diagnosis_{tag}")
    out_json = Path(prefix).with_suffix(".json").resolve()

    by_focus: dict[str, dict[str, list[dict]]] = {}
    for e in enriched:
        if e.get("window") != focus_window:
            continue
        by_focus.setdefault(str(e.get("scenario")), {}).setdefault(str(e.get("kind")), []).append(e)

    report: dict = {
        "matrix_csv": str(matrix_path).replace("\\", "/"),
        "generated_at_utc_ms": tag,
        "interval": str(args.interval),
        "focus_window": focus_window,
        "focus_window_days": int(window_days),
        "min_bars": int(args.min_bars),
        "by_scenario": [],
        "output_json": out_json.as_posix(),
    }

    def _agg(xs: list[dict]) -> dict:
        rets = [float(x.get("ret_pct", 0.0) or 0.0) for x in xs]
        mkt = [float(x.get("mkt_ret_pct", 0.0) or 0.0) for x in xs]
        vol = [float(x.get("vol_pct", 0.0) or 0.0) for x in xs]
        tz = [float(x.get("trend_z", 0.0) or 0.0) for x in xs]
        chop = [float(x.get("chop", 0.0) or 0.0) for x in xs]
        return {
            "n": len(xs),
            "ret_pct_median": _safe_median(rets),
            "mkt_ret_pct_median": _safe_median(mkt),
            "vol_pct_median": _safe_median(vol),
            "trend_z_median": _safe_median(tz),
            "chop_median": _safe_median(chop),
        }

    for scenario in sorted(by_focus.keys()):
        kinds = by_focus.get(scenario, {})
        for kind in sorted(kinds.keys()):
            xs = kinds.get(kind, [])
            pos = [x for x in xs if float(x.get("ret_pct", 0.0) or 0.0) > 0.0]
            neg = [x for x in xs if float(x.get("ret_pct", 0.0) or 0.0) <= 0.0]
            worst = sorted(xs, key=lambda x: float(x.get("ret_pct", 0.0) or 0.0))[:10]
            report["by_scenario"].append(
                {
                    "scenario": scenario,
                    "kind": kind,
                    "all": _agg(xs),
                    "pos": _agg(pos),
                    "neg": _agg(neg),
                    "worst_10": [
                        {
                            "symbol": w.get("symbol"),
                            "ret_pct": w.get("ret_pct"),
                            "mkt_ret_pct": w.get("mkt_ret_pct"),
                            "vol_pct": w.get("vol_pct"),
                            "trend_z": w.get("trend_z"),
                            "chop": w.get("chop"),
                        }
                        for w in worst
                    ],
                }
            )

    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "out_json": out_json.as_posix()}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

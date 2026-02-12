from __future__ import annotations

import argparse
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path

from src.core.data_feed import BinanceDataFeed


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _read_json(path: Path) -> dict:
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _safe_float(x, default: float = 0.0) -> float:
    try:
        return float(x)
    except Exception:
        return float(default)


def _product_type_from_symbol(symbol: str) -> str:
    s = str(symbol or "").upper()
    if "/" in s:
        base = s.split("/", 1)[0]
    else:
        base = s.replace("USDT", "").replace("USD", "")
    if "BTC" in base:
        return "BTC"
    if "ETH" in base:
        return "ETH"
    return "OTHER"


@dataclass(frozen=True)
class ExpiryEvent:
    ts_ms: int
    label: str
    products: list[str]


def _load_calendar(path: Path) -> list[ExpiryEvent]:
    cfg = _read_json(path)
    events = cfg.get("events", []) if isinstance(cfg.get("events", []), list) else []
    out = []
    for it in events:
        if not isinstance(it, dict):
            continue
        ts = int(it.get("ts_ms", 0) or 0)
        if ts <= 0:
            continue
        label = str(it.get("label", "") or "").strip() or str(ts)
        prods = it.get("products", [])
        if not isinstance(prods, list):
            prods = []
        prods2 = [str(p).upper().strip() for p in prods if str(p).strip()]
        out.append(ExpiryEvent(ts_ms=ts, label=label, products=prods2))
    out.sort(key=lambda x: int(x.ts_ms))
    return out


def _hourly_returns(prices: list[float]) -> list[float]:
    out = []
    prev = None
    for p in prices:
        if prev is None or prev <= 0 or p <= 0:
            prev = p
            continue
        out.append((p / prev) - 1.0)
        prev = p
    return out


def _window_mask(ts: list[int], event_ts: int, window_ms: int) -> list[bool]:
    lo = int(event_ts) - int(window_ms)
    hi = int(event_ts) + int(window_ms)
    return [bool(lo <= int(x) <= hi) for x in ts]


def _mean(xs: list[float]) -> float:
    return (sum(xs) / float(len(xs))) if xs else 0.0


def _std(xs: list[float]) -> float:
    if len(xs) < 2:
        return 0.0
    m = _mean(xs)
    v = sum((x - m) ** 2 for x in xs) / float(len(xs) - 1)
    return v**0.5


def _effect(event_mean: float, base_mean: float, base_std: float) -> dict:
    ratio = (float(event_mean) / float(base_mean)) if abs(float(base_mean)) > 1e-12 else None
    z = ((float(event_mean) - float(base_mean)) / float(base_std)) if abs(float(base_std)) > 1e-12 else None
    return {"event_mean": float(event_mean), "base_mean": float(base_mean), "base_std": float(base_std), "ratio": ratio, "z": z}


def _median(xs: list[float]) -> float:
    if not xs:
        return 0.0
    ys = sorted(xs)
    n = len(ys)
    mid = n // 2
    if n % 2 == 1:
        return float(ys[mid])
    return 0.5 * (float(ys[mid - 1]) + float(ys[mid]))


def _aggregate_go_no_go(by_symbol: list[dict], *, ratio_go: float, z_go: float) -> dict:
    metrics = ["abs_return", "range", "abs_funding_rate"]
    agg = {}
    go_any = False
    for m in metrics:
        ratios = []
        zs = []
        n = 0
        for s in by_symbol or []:
            if not (isinstance(s, dict) and bool(s.get("ok", False))):
                continue
            for ev in s.get("events", []) if isinstance(s.get("events", []), list) else []:
                mm = (ev.get("metrics", {}) if isinstance(ev, dict) else {}) or {}
                eff = mm.get(m, {}) if isinstance(mm.get(m, {}), dict) else {}
                r = eff.get("ratio", None)
                z = eff.get("z", None)
                if r is None or z is None:
                    continue
                try:
                    ratios.append(float(r))
                    zs.append(float(z))
                    n += 1
                except Exception:
                    continue
        med_ratio = _median(ratios)
        med_z = _median(zs)
        ok = bool(n > 0 and float(med_ratio) >= float(ratio_go) and float(med_z) >= float(z_go))
        agg[m] = {"n": int(n), "median_ratio": float(med_ratio), "median_z": float(med_z), "go": ok}
        if m in {"abs_return", "range"} and ok:
            go_any = True
    return {"thresholds": {"ratio_go": float(ratio_go), "z_go": float(z_go)}, "aggregate": agg, "go": bool(go_any)}


def run_event_study(
    *,
    output_dir: str,
    symbols: list[str],
    calendar_path: str,
    days: int,
    interval: str,
    window_hours: float,
    exclude_hours: float,
    ratio_go: float = 1.05,
    z_go: float = 0.5,
) -> dict:
    out_root = Path(str(output_dir)).resolve()
    events = _load_calendar(Path(str(calendar_path)).resolve())
    if not events:
        raise SystemExit("calendar has no events")

    window_ms = int(float(window_hours) * 3600.0 * 1000.0)
    exclude_ms = int(float(exclude_hours) * 3600.0 * 1000.0)

    feed = BinanceDataFeed()

    report_events = []
    by_symbol = []
    for sym in symbols:
        data = feed.fetch_history_sdk(sym, days=int(days), interval=str(interval))
        if not data:
            by_symbol.append({"symbol": sym, "ok": False, "error": "no_data"})
            continue
        ts = [int(md.timestamp) for md in data]
        px = [float(md.perp_close or md.perp_price or 0.0) for md in data]
        rng = []
        fund = []
        for md in data:
            close = float(md.perp_close or md.perp_price or 0.0)
            hi = float(md.perp_high or 0.0)
            lo = float(md.perp_low or 0.0)
            r = ((hi - lo) / close) if close > 0 and hi > 0 and lo > 0 else 0.0
            rng.append(float(r))
            fund.append(abs(float(getattr(md, "funding_rate", 0.0) or 0.0)))
        rets = _hourly_returns(px)
        absret = [abs(x) for x in rets]

        prod = _product_type_from_symbol(sym)
        usable_events = [e for e in events if (not e.products) or (prod in e.products) or ("ALL" in e.products)]
        if not usable_events:
            by_symbol.append({"symbol": sym, "ok": False, "error": "no_matching_events", "product_type": prod})
            continue

        excluded = [False] * len(ts)
        for e in usable_events:
            lo = int(e.ts_ms) - int(exclude_ms)
            hi = int(e.ts_ms) + int(exclude_ms)
            for i, t in enumerate(ts):
                if lo <= int(t) <= hi:
                    excluded[i] = True

        base_absret = [absret[i - 1] for i in range(1, len(ts)) if not excluded[i]]
        base_rng = [rng[i] for i in range(len(ts)) if not excluded[i]]
        base_fund = [fund[i] for i in range(len(ts)) if not excluded[i]]
        base = {
            "abs_return": {"mean": _mean(base_absret), "std": _std(base_absret)},
            "range": {"mean": _mean(base_rng), "std": _std(base_rng)},
            "abs_funding_rate": {"mean": _mean(base_fund), "std": _std(base_fund)},
        }

        per_event = []
        for e in usable_events:
            m = _window_mask(ts, e.ts_ms, window_ms)
            event_absret = [absret[i - 1] for i in range(1, len(ts)) if m[i]]
            event_rng = [rng[i] for i in range(len(ts)) if m[i]]
            event_fund = [fund[i] for i in range(len(ts)) if m[i]]
            per_event.append(
                {
                    "label": e.label,
                    "ts_ms": int(e.ts_ms),
                    "window_hours": float(window_hours),
                    "metrics": {
                        "abs_return": _effect(_mean(event_absret), base["abs_return"]["mean"], base["abs_return"]["std"]),
                        "range": _effect(_mean(event_rng), base["range"]["mean"], base["range"]["std"]),
                        "abs_funding_rate": _effect(_mean(event_fund), base["abs_funding_rate"]["mean"], base["abs_funding_rate"]["std"]),
                    },
                }
            )

        by_symbol.append(
            {
                "symbol": sym,
                "ok": True,
                "product_type": prod,
                "baseline": base,
                "events": per_event,
            }
        )
        report_events.extend([{"symbol": sym, "label": x["label"], "ts_ms": x["ts_ms"]} for x in per_event])

    out = {
        "ts_ms": _utc_ms(),
        "kind": "OPTIONS_EXPIRY_EVENT_STUDY",
        "output_dir": out_root.as_posix(),
        "inputs": {
            "calendar_path": str(Path(calendar_path).resolve()).replace("\\", "/"),
            "symbols": symbols,
            "days": int(days),
            "interval": str(interval),
            "window_hours": float(window_hours),
            "exclude_hours": float(exclude_hours),
            "ratio_go": float(ratio_go),
            "z_go": float(z_go),
        },
        "events_covered": report_events,
        "by_symbol": by_symbol,
        "go_no_go": _aggregate_go_no_go(by_symbol, ratio_go=float(ratio_go), z_go=float(z_go)),
    }
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--calendar", default="configs/options_expiry_calendar.json")
    ap.add_argument("--symbols", default="BTC/USDT,ETH/USDT")
    ap.add_argument("--days", type=int, default=180)
    ap.add_argument("--interval", default="1h")
    ap.add_argument("--window-hours", type=float, default=48.0)
    ap.add_argument("--exclude-hours", type=float, default=96.0)
    ap.add_argument("--ratio-go", type=float, default=1.05)
    ap.add_argument("--z-go", type=float, default=0.5)
    ap.add_argument("--out-json", default="")
    args = ap.parse_args()

    output_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    syms = [s.strip() for s in str(args.symbols or "").split(",") if s.strip()]
    run_id = time.strftime("%Y%m%d_%H%M%S", time.gmtime())
    rep = run_event_study(
        output_dir=output_dir,
        symbols=syms,
        calendar_path=str(args.calendar),
        days=int(args.days),
        interval=str(args.interval),
        window_hours=float(args.window_hours),
        exclude_hours=float(args.exclude_hours),
        ratio_go=float(args.ratio_go),
        z_go=float(args.z_go),
    )
    out_root = Path(output_dir).resolve()
    out_dir = out_root / "research_runs" / run_id / "options_expiry_event_study"
    out_path = Path(str(args.out_json)).resolve() if str(args.out_json).strip() else (out_dir / "options_expiry_event_study_report.json")
    _write_json(out_path, rep)
    print(json.dumps({"ok": True, "report": out_path.as_posix()}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

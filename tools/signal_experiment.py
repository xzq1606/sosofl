from __future__ import annotations

import argparse
import csv
import json
import os
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

from src.core.backtest_engine import BacktestEngine
from src.core.data_feed import BinanceDataFeed
from src.signals.funding_carry import FundingCarrySignal, FundingCarrySignalConfig
from src.strategies.signal_carry import SignalCarryConfig, SignalCarryStrategy


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _write_json(path: Path, obj: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _read_symbols_csv(path: Path) -> list[str]:
    with path.open("r", encoding="utf-8", errors="ignore", newline="") as f:
        rd = csv.DictReader(f)
        headers = [str(h or "").strip() for h in (rd.fieldnames or [])]
        sym_col = ""
        for k in headers:
            if k.lower() == "symbol":
                sym_col = k
                break
        if not sym_col:
            sym_col = headers[0] if headers else "Symbol"
        out: list[str] = []
        for r in rd:
            s = str((r or {}).get(sym_col, "") or "").strip()
            if s:
                out.append(s)
        return out


def _percentile(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    xs = sorted(vals)
    if len(xs) == 1:
        return float(xs[0])
    p = min(100.0, max(0.0, float(p)))
    k = (len(xs) - 1) * (p / 100.0)
    f = int(k)
    c = min(len(xs) - 1, f + 1)
    if f == c:
        return float(xs[f])
    d0 = xs[f] * (c - k)
    d1 = xs[c] * (k - f)
    return float(d0 + d1)


def _summaries_aggregate(summaries: list[dict[str, Any]]) -> dict[str, Any]:
    rets = [float(s.get("Net ReturnPct", 0.0) or 0.0) for s in summaries]
    out = {
        "symbols": len(summaries),
        "mean_return_pct": sum(rets) / len(rets) if rets else 0.0,
        "p10_return_pct": _percentile(rets, 10.0),
        "p50_return_pct": _percentile(rets, 50.0),
        "p90_return_pct": _percentile(rets, 90.0),
        "min_return_pct": min(rets) if rets else 0.0,
        "max_return_pct": max(rets) if rets else 0.0,
    }
    return out


def _mean_float(summaries: list[dict[str, Any]], key: str) -> float:
    xs = [float(s.get(key, 0.0) or 0.0) for s in summaries]
    return sum(xs) / len(xs) if xs else 0.0


def _mean_int(summaries: list[dict[str, Any]], key: str) -> float:
    xs = [int(s.get(key, 0) or 0) for s in summaries]
    return sum(xs) / len(xs) if xs else 0.0


def _select_high_funding_symbols(feed: BinanceDataFeed, candidates: list[str], days: int, interval: str, topk: int) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for sym in candidates:
        data = feed.fetch_history_sdk(sym, days=int(days), interval=str(interval))
        if not data:
            continue
        frs = [float(d.funding_rate or 0.0) for d in data if float(d.funding_rate or 0.0) != 0.0]
        if not frs:
            continue
        mean_fr = sum(frs) / len(frs)
        pos_ratio = sum(1 for x in frs if x > 0) / len(frs) if frs else 0.0
        rows.append({"symbol": sym, "mean_funding_rate": float(mean_fr), "positive_ratio": float(pos_ratio), "n": int(len(frs))})
    rows.sort(key=lambda r: float(r.get("mean_funding_rate", 0.0) or 0.0), reverse=True)
    return rows[: max(0, int(topk))]


def _run_funding_carry_bundle(
    *,
    feed: BinanceDataFeed,
    symbols: list[str],
    days: int,
    interval: str,
    out_dir: Path,
    label: str,
    target_notional: float,
    use_entry_qty: bool,
    enter_funding_rate: float,
    exit_funding_rate: float,
    use_ema: bool,
    min_hold_hours: int,
    fee_bps_add: float,
    slippage_bps_add: float,
) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    summaries: list[dict[str, Any]] = []
    for sym in symbols:
        data = feed.fetch_history_sdk(sym, days=int(days), interval=str(interval))
        if not data:
            continue
        sig = FundingCarrySignal(
            FundingCarrySignalConfig(
                enter_funding_rate=float(enter_funding_rate),
                exit_funding_rate=float(exit_funding_rate),
                use_ema=bool(use_ema),
                min_hold_hours=int(min_hold_hours),
            )
        )
        strat = SignalCarryStrategy(
            SignalCarryConfig(symbol=sym, target_notional=float(target_notional), use_entry_qty=bool(use_entry_qty)),
            sig,
        )
        engine = BacktestEngine(
            strat,
            initial_cash=float(target_notional),
            dynamic_execution=True,
            base_maker_fill_ratio=0.8,
            vol_ema_alpha=0.05,
            vol_to_maker_k=50.0,
            maker_slippage_bps=0.5,
            taker_slippage_bps=2.0,
            maker_slippage_vol_mult=0.1,
            taker_slippage_vol_mult=0.3,
            maker_slippage_bps_cap=1.0,
            taker_slippage_bps_cap=3.0,
            fee_bps_add=float(fee_bps_add),
            slippage_bps_add=float(slippage_bps_add),
            execution_seed=f"signal_experiment_funding_carry_{sym}_{days}d_{label}",
            rebalance_deadband_bps=30.0,
            min_notional_diff=5.0,
        )
        engine.run(data)
        rep = engine.accountant.generate_report()
        prefix = out_dir / f"{sym.replace('/', '_')}_{int(_utc_ms())}_{label}"
        engine.accountant.to_csv(str(prefix))
        summary = rep.to_dict(orient="records")[0] if (rep is not None and not rep.empty) else {}
        summary.update(
            {
                "ts_ms": _utc_ms(),
                "symbol": sym,
                "days": int(days),
                "interval": str(interval),
                "label": str(label),
                "target_notional": float(target_notional),
                "use_entry_qty": bool(use_entry_qty),
                "enter_funding_rate": float(enter_funding_rate),
                "exit_funding_rate": float(exit_funding_rate),
                "use_ema": bool(use_ema),
                "min_hold_hours": int(min_hold_hours),
                "fee_bps_add": float(fee_bps_add),
                "slippage_bps_add": float(slippage_bps_add),
                "csv_prefix": prefix.as_posix().replace("\\", "/"),
            }
        )
        summaries.append(summary)
    bundle = {
        "ts_ms": _utc_ms(),
        "signal": "funding_carry",
        "label": str(label),
        "aggregate": _summaries_aggregate(summaries),
        "summaries": summaries,
        "means": {
            "mean_price_pnl": _mean_float(summaries, "Price PnL"),
            "mean_total_fees": _mean_float(summaries, "Total Fees"),
            "mean_total_funding": _mean_float(summaries, "Total Funding"),
            "mean_trade_count": _mean_int(summaries, "Trade Count"),
        },
    }
    bundle_path = out_dir / f"bundle_{int(bundle['ts_ms'])}_{label}.json"
    _write_json(bundle_path, bundle)
    bundle["bundle_path"] = bundle_path.as_posix().replace("\\", "/")
    return bundle


def _gate_eval(
    *,
    base_bundle: dict[str, Any],
    cand_bundle: dict[str, Any],
    robust_bundle: dict[str, Any],
    price_pnl_near0_pct: float,
    tc_mult_cap: float,
    robust_max_mean_drawdown_pct: float,
) -> dict[str, Any]:
    base_tc = float((base_bundle.get("means") or {}).get("mean_trade_count", 0.0) or 0.0)
    cand_tc = float((cand_bundle.get("means") or {}).get("mean_trade_count", 0.0) or 0.0)
    base_price = float((base_bundle.get("means") or {}).get("mean_price_pnl", 0.0) or 0.0)
    cand_price = float((cand_bundle.get("means") or {}).get("mean_price_pnl", 0.0) or 0.0)
    robust_mean_ret = float(((robust_bundle.get("aggregate") or {}).get("mean_return_pct", 0.0)) or 0.0)
    cand_mean_ret = float(((cand_bundle.get("aggregate") or {}).get("mean_return_pct", 0.0)) or 0.0)

    start_equity = 10000.0
    base_price_pct = (base_price / start_equity) if start_equity > 0 else 0.0
    cand_price_pct = (cand_price / start_equity) if start_equity > 0 else 0.0

    ok_price = cand_price_pct >= float(price_pnl_near0_pct) / 100.0
    ok_tc = cand_tc <= base_tc * float(tc_mult_cap) if base_tc > 0 else True
    ok_robust = robust_mean_ret >= cand_mean_ret - abs(float(robust_max_mean_drawdown_pct)) / 100.0

    return {
        "ok": bool(ok_price and ok_tc and ok_robust),
        "checks": {
            "price_pnl_pct": {"value": cand_price_pct, "threshold": float(price_pnl_near0_pct) / 100.0, "ok": bool(ok_price)},
            "trade_count": {"value": cand_tc, "cap": base_tc * float(tc_mult_cap) if base_tc > 0 else None, "ok": bool(ok_tc)},
            "robust_mean_return_pct": {
                "value": robust_mean_ret,
                "min": cand_mean_ret - abs(float(robust_max_mean_drawdown_pct)) / 100.0,
                "ok": bool(ok_robust),
            },
        },
        "base": {"mean_trade_count": base_tc, "mean_price_pnl": base_price, "mean_price_pnl_pct": base_price_pct},
        "candidate": {"mean_trade_count": cand_tc, "mean_price_pnl": cand_price, "mean_price_pnl_pct": cand_price_pct},
    }


def phase0_funding_carry(args: argparse.Namespace) -> int:
    out_root = Path(str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports")).resolve()
    out_dir = out_root / "experiments" / f"phase0_funding_carry_{int(_utc_ms())}"
    out_dir.mkdir(parents=True, exist_ok=True)

    feed = BinanceDataFeed()
    layer_a_syms = _read_symbols_csv(Path(args.layer_a_csv).resolve())

    cand_syms: list[str] = []
    if str(args.candidates_csv or "").strip():
        cand_syms += _read_symbols_csv(Path(args.candidates_csv).resolve())
    extra = [s.strip() for s in str(args.extra_candidates or "").split(",") if s.strip()]
    cand_syms += extra
    cand_syms = sorted(set(cand_syms))

    selected_rows = _select_high_funding_symbols(feed, cand_syms, int(args.selection_days), str(args.interval), int(args.topk))
    layer_b_syms = [str(r.get("symbol")) for r in selected_rows if float(r.get("mean_funding_rate", 0.0) or 0.0) > 0]
    layer_b_syms = layer_b_syms[: int(args.topk)]

    manifest = {
        "ts_ms": _utc_ms(),
        "kind": "phase0_funding_carry",
        "interval": str(args.interval),
        "days": int(args.days),
        "selection_days": int(args.selection_days),
        "selection_topk": int(args.topk),
        "layer_a_symbols": list(layer_a_syms),
        "candidate_pool_size": len(cand_syms),
        "layer_b_selection": selected_rows,
        "layer_b_symbols": list(layer_b_syms),
        "signal_cfg": asdict(
            FundingCarrySignalConfig(
                enter_funding_rate=float(args.enter_funding_rate),
                exit_funding_rate=float(args.exit_funding_rate),
                use_ema=bool(args.use_ema),
                min_hold_hours=int(args.min_hold_hours),
            )
        ),
        "carry_cfg": asdict(
            SignalCarryConfig(
                symbol="",
                target_notional=float(args.target_notional),
                use_entry_qty=bool(args.use_entry_qty),
            )
        ),
        "acceptance": {
            "price_pnl_near0_pct": float(args.price_pnl_near0_pct),
            "tc_mult_cap": float(args.tc_mult_cap),
            "robust_max_mean_drawdown_pct": float(args.robust_max_mean_drawdown_pct),
            "robust_fee_bps_add": float(args.robust_fee_bps_add),
            "robust_slippage_bps_add": float(args.robust_slippage_bps_add),
        },
    }
    _write_json(out_dir / "manifest.json", manifest)

    layers = [("layer_a", layer_a_syms), ("layer_b", layer_b_syms)]
    diagnosis: dict[str, Any] = {"ts_ms": _utc_ms(), "out_dir": out_dir.as_posix().replace("\\", "/"), "layers": {}}

    for label, syms in layers:
        layer_dir = out_dir / label
        base_bundle = _run_funding_carry_bundle(
            feed=feed,
            symbols=syms,
            days=int(args.days),
            interval=str(args.interval),
            out_dir=layer_dir / "base",
            label="base",
            target_notional=float(args.target_notional),
            use_entry_qty=bool(args.use_entry_qty),
            enter_funding_rate=-1.0,
            exit_funding_rate=-1.0,
            use_ema=bool(args.use_ema),
            min_hold_hours=0,
            fee_bps_add=float(args.fee_bps_add),
            slippage_bps_add=float(args.slippage_bps_add),
        )
        cand_bundle = _run_funding_carry_bundle(
            feed=feed,
            symbols=syms,
            days=int(args.days),
            interval=str(args.interval),
            out_dir=layer_dir / "candidate",
            label="candidate",
            target_notional=float(args.target_notional),
            use_entry_qty=bool(args.use_entry_qty),
            enter_funding_rate=float(args.enter_funding_rate),
            exit_funding_rate=float(args.exit_funding_rate),
            use_ema=bool(args.use_ema),
            min_hold_hours=int(args.min_hold_hours),
            fee_bps_add=float(args.fee_bps_add),
            slippage_bps_add=float(args.slippage_bps_add),
        )
        robust_bundle = _run_funding_carry_bundle(
            feed=feed,
            symbols=syms,
            days=int(args.days),
            interval=str(args.interval),
            out_dir=layer_dir / "robust",
            label="robust_fee_slip",
            target_notional=float(args.target_notional),
            use_entry_qty=bool(args.use_entry_qty),
            enter_funding_rate=float(args.enter_funding_rate),
            exit_funding_rate=float(args.exit_funding_rate),
            use_ema=bool(args.use_ema),
            min_hold_hours=int(args.min_hold_hours),
            fee_bps_add=float(args.fee_bps_add) + float(args.robust_fee_bps_add),
            slippage_bps_add=float(args.slippage_bps_add) + float(args.robust_slippage_bps_add),
        )
        gate = _gate_eval(
            base_bundle=base_bundle,
            cand_bundle=cand_bundle,
            robust_bundle=robust_bundle,
            price_pnl_near0_pct=float(args.price_pnl_near0_pct),
            tc_mult_cap=float(args.tc_mult_cap),
            robust_max_mean_drawdown_pct=float(args.robust_max_mean_drawdown_pct),
        )
        diagnosis["layers"][label] = {"symbols": syms, "base": base_bundle, "candidate": cand_bundle, "robust": robust_bundle, "gate": gate}

    overall_ok = all(bool((diagnosis["layers"][k].get("gate") or {}).get("ok")) for k in diagnosis["layers"].keys())
    diagnosis["overall_ok"] = bool(overall_ok)
    _write_json(out_dir / "diagnosis.json", diagnosis)
    print(json.dumps({"out_dir": out_dir.as_posix().replace("\\", "/"), "overall_ok": bool(overall_ok)}, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    p0 = sub.add_parser("phase0-funding-carry")
    p0.add_argument("--output-dir", default="")
    p0.add_argument("--layer-a-csv", default="temp_debug/universe_mainstream_top5.csv")
    p0.add_argument("--candidates-csv", default="temp_debug/universe_mainstream_top30.csv")
    p0.add_argument("--extra-candidates", default="DOGE/USDT,SHIB/USDT,PEPE/USDT,FLOKI/USDT,BONK/USDT,WIF/USDT")
    p0.add_argument("--topk", type=int, default=5)
    p0.add_argument("--selection-days", type=int, default=30)
    p0.add_argument("--days", type=int, default=90)
    p0.add_argument("--interval", default="1h")
    p0.add_argument("--target-notional", type=float, default=10000.0)
    p0.add_argument("--use-entry-qty", action="store_true")
    p0.add_argument("--no-use-entry-qty", action="store_true")
    p0.add_argument("--enter-funding-rate", type=float, default=0.0)
    p0.add_argument("--exit-funding-rate", type=float, default=0.0)
    p0.add_argument("--use-ema", action="store_true")
    p0.add_argument("--no-use-ema", action="store_true")
    p0.add_argument("--min-hold-hours", type=int, default=24)
    p0.add_argument("--fee-bps-add", type=float, default=0.0)
    p0.add_argument("--slippage-bps-add", type=float, default=0.0)
    p0.add_argument("--robust-fee-bps-add", type=float, default=1.0)
    p0.add_argument("--robust-slippage-bps-add", type=float, default=1.0)
    p0.add_argument("--price-pnl-near0-pct", type=float, default=-0.1)
    p0.add_argument("--tc-mult-cap", type=float, default=1.2)
    p0.add_argument("--robust-max-mean-drawdown-pct", type=float, default=0.5)

    args = ap.parse_args()

    use_entry_qty = None
    if bool(getattr(args, "use_entry_qty", False)) and bool(getattr(args, "no_use_entry_qty", False)):
        raise SystemExit("invalid args: set only one of --use-entry-qty / --no-use-entry-qty")
    if bool(getattr(args, "use_entry_qty", False)):
        use_entry_qty = True
    if bool(getattr(args, "no_use_entry_qty", False)):
        use_entry_qty = False
    if use_entry_qty is None:
        args.use_entry_qty = True
    else:
        args.use_entry_qty = bool(use_entry_qty)

    use_ema = None
    if bool(getattr(args, "use_ema", False)) and bool(getattr(args, "no_use_ema", False)):
        raise SystemExit("invalid args: set only one of --use-ema / --no-use-ema")
    if bool(getattr(args, "use_ema", False)):
        use_ema = True
    if bool(getattr(args, "no_use_ema", False)):
        use_ema = False
    if use_ema is None:
        args.use_ema = True
    else:
        args.use_ema = bool(use_ema)

    if str(args.cmd) == "phase0-funding-carry":
        return phase0_funding_carry(args)
    raise SystemExit(f"unknown cmd: {args.cmd}")


if __name__ == "__main__":
    raise SystemExit(main())

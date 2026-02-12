from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys
import time
from dataclasses import asdict, is_dataclass
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from src.core.backtest_engine import BacktestEngine
from src.core.data_feed import BinanceDataFeed
from src.strategies.pump_fade_short import PumpFadeShortConfig, PumpFadeShortStrategy
from src.strategies.trend_short import TrendShortConfig, TrendShortStrategy


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(str(text or "").rstrip() + "\n", encoding="utf-8")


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
    return sorted(set(out))


def _as_dict(x: object) -> dict:
    if is_dataclass(x):
        return asdict(x)
    if isinstance(x, dict):
        return x
    return {}


def _to_f(x: object, default: float = 0.0) -> float:
    try:
        v = float(x)
        return float(v) if math.isfinite(v) else float(default)
    except Exception:
        return float(default)


def _percentile(vals: list[float], p: float) -> float:
    xs = sorted([float(x) for x in vals if math.isfinite(float(x))])
    if not xs:
        return 0.0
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


def _report_to_dict(df) -> dict:
    try:
        if df is None or getattr(df, "empty", False):
            return {}
        row = df.iloc[0].to_dict()
        return {str(k): row[k] for k in row}
    except Exception:
        return {}


def _summarize_rows(rows: list[dict]) -> dict:
    net_returns = [_to_f(r.get("Net ReturnPct", 0.0), 0.0) for r in rows]
    pnl_to_dd = [_to_f(r.get("PnL_to_DD", 0.0), 0.0) for r in rows]
    mdd = [_to_f(r.get("Max Drawdown", 0.0), 0.0) for r in rows]
    trades = [_to_f(r.get("Trade Count", 0.0), 0.0) for r in rows]
    fees = [_to_f(r.get("Total Fees", 0.0), 0.0) for r in rows]
    funding = [_to_f(r.get("Total Funding", 0.0), 0.0) for r in rows]
    slip = [_to_f(r.get("Avg Slippage (bps)", 0.0), 0.0) for r in rows]
    return {
        "symbols": int(len(rows)),
        "net_return_pct": {
            "p10": _percentile(net_returns, 10.0),
            "p50": _percentile(net_returns, 50.0),
            "p90": _percentile(net_returns, 90.0),
            "mean": (sum(net_returns) / len(net_returns)) if net_returns else 0.0,
        },
        "pnl_to_dd": {
            "p50": _percentile(pnl_to_dd, 50.0),
            "mean": (sum(pnl_to_dd) / len(pnl_to_dd)) if pnl_to_dd else 0.0,
        },
        "max_drawdown": {
            "p50": _percentile(mdd, 50.0),
            "mean": (sum(mdd) / len(mdd)) if mdd else 0.0,
        },
        "trade_count": {
            "p50": _percentile(trades, 50.0),
            "mean": (sum(trades) / len(trades)) if trades else 0.0,
        },
        "total_fees": {"mean": (sum(fees) / len(fees)) if fees else 0.0},
        "total_funding": {"mean": (sum(funding) / len(funding)) if funding else 0.0},
        "avg_slippage_bps": {"mean": (sum(slip) / len(slip)) if slip else 0.0},
    }


def _run_one(
    symbol: str,
    data: list,
    *,
    strategy_name: str,
    cfg: dict,
    dynamic: bool,
    fee_bps_add: float,
    slippage_bps_add: float,
    stop_bps_sim: float,
) -> dict:
    if strategy_name == "trend_short":
        scfg = TrendShortConfig(**cfg)
        strat = TrendShortStrategy(scfg)
        engine = BacktestEngine(
            strat,
            initial_cash=float(scfg.max_capital),
            dynamic_execution=bool(dynamic),
            fee_bps_add=float(fee_bps_add),
            slippage_bps_add=float(slippage_bps_add),
            execution_seed=f"cmp_trendshort_{symbol}",
            stop_bps_sim=float(stop_bps_sim or 0.0),
        )
        engine.run(data)
        rep = _report_to_dict(engine.accountant.generate_report())
        rep.update({"symbol": str(symbol), "strategy": "trend_short"})
        return rep
    if strategy_name == "pump_fade_short":
        pcfg = PumpFadeShortConfig(**cfg)
        strat = PumpFadeShortStrategy(pcfg)
        engine = BacktestEngine(
            strat,
            initial_cash=float(pcfg.max_capital),
            dynamic_execution=bool(dynamic),
            fee_bps_add=float(fee_bps_add),
            slippage_bps_add=float(slippage_bps_add),
            execution_seed=f"cmp_pumpfade_{symbol}",
            stop_bps_sim=float(stop_bps_sim or 0.0),
        )
        engine.run(data)
        rep = _report_to_dict(engine.accountant.generate_report())
        rep["StopEvents"] = len(getattr(engine, "stop_events", []) or [])
        rep.update({"symbol": str(symbol), "strategy": "pump_fade_short"})
        return rep
    return {"symbol": str(symbol), "strategy": str(strategy_name), "error": "unknown_strategy"}


def _render_md(report: dict) -> str:
    cfg = report.get("config", {}) if isinstance(report.get("config", {}), dict) else {}
    lines: list[str] = []
    lines.append("# 策略净收益对比报告（可复现）")
    lines.append("")
    lines.append("## 配置")
    lines.append("")
    for k in [
        "symbols_used",
        "days",
        "interval",
        "dynamic_execution",
        "stop_bps_sim",
        "base_fee_bps_add",
        "base_slippage_bps_add",
        "stress_fee_bps_add",
        "stress_slippage_bps_add",
        "generated_at_utc_ms",
    ]:
        lines.append(f"- {k}: {cfg.get(k)}")
    lines.append("")
    lines.append("## 汇总（按策略 × 场景）")
    lines.append("")
    lines.append("| 策略 | 场景 | symbols | p50净收益(%) | p10净收益(%) | p50(PnL/DD) | p50最大回撤(%) | p50交易数 |")
    lines.append("|---|---|---:|---:|---:|---:|---:|---:|")
    for strat in ["trend_short", "pump_fade_short"]:
        for scen in ["base", "stress"]:
            s = (((report.get("results") or {}).get(strat) or {}).get(scen) or {}).get("summary") or {}
            if not isinstance(s, dict) or not s:
                continue
            nr = s.get("net_return_pct", {}) if isinstance(s.get("net_return_pct", {}), dict) else {}
            p2d = s.get("pnl_to_dd", {}) if isinstance(s.get("pnl_to_dd", {}), dict) else {}
            mdd = s.get("max_drawdown", {}) if isinstance(s.get("max_drawdown", {}), dict) else {}
            tc = s.get("trade_count", {}) if isinstance(s.get("trade_count", {}), dict) else {}
            lines.append(
                "| "
                + " | ".join(
                    [
                        strat,
                        scen,
                        str(int(s.get("symbols", 0) or 0)),
                        f"{float(nr.get('p50', 0.0) or 0.0) * 100.0:.2f}",
                        f"{float(nr.get('p10', 0.0) or 0.0) * 100.0:.2f}",
                        f"{float(p2d.get('p50', 0.0) or 0.0):.3f}",
                        f"{abs(float(mdd.get('p50', 0.0) or 0.0)) * 100.0:.2f}",
                        f"{float(tc.get('p50', 0.0) or 0.0):.0f}",
                    ]
                )
                + " |"
            )
    lines.append("")
    lines.append("## 排序与淘汰建议（基于 stress 场景）")
    lines.append("")
    ranking = report.get("ranking", []) if isinstance(report.get("ranking", []), list) else []
    if ranking:
        lines.append("| 排名 | 策略 | p50净收益(%) | p10净收益(%) | p50(PnL/DD) | 结论 |")
        lines.append("|---:|---|---:|---:|---:|---|")
        for i, r in enumerate(ranking, start=1):
            lines.append(
                f"| {i} | {r.get('strategy')} | {float(r.get('p50_net_pct', 0.0) or 0.0):.2f} | {float(r.get('p10_net_pct', 0.0) or 0.0):.2f} | {float(r.get('p50_pnl_to_dd', 0.0) or 0.0):.3f} | {r.get('decision', '')} |"
            )
    else:
        lines.append("- 无排名（回测样本不足或缺少数据）。")
    lines.append("")
    lines.append("## 未纳入对比（原因）")
    lines.append("")
    lines.append("- Funding Carry / 下行突破 / 动量拐点：当前仓库未形成统一可复现的策略实现与回测脚本，本报告先不把它们计入排名。")
    lines.append("- 拥挤度/清算狩猎：缺少 OI/LSR/盘口/成交等关键数据链路，无法在当前 `MarketData` 契约下可靠复现。")
    return "\n".join(lines).rstrip() + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default="BTC/USDT,ETH/USDT")
    ap.add_argument("--symbols-csv", default="")
    ap.add_argument("--days", type=int, default=90)
    ap.add_argument("--interval", default="1h")
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--dynamic-execution", action="store_true")
    ap.add_argument("--stop-bps-sim", type=float, default=0.0)
    ap.add_argument("--base-fee-bps-add", type=float, default=0.0)
    ap.add_argument("--base-slippage-bps-add", type=float, default=0.0)
    ap.add_argument("--stress-fee-bps-add", type=float, default=10.0)
    ap.add_argument("--stress-slippage-bps-add", type=float, default=10.0)
    ap.add_argument("--capital", type=float, default=10000.0)
    ap.add_argument("--leverage", type=float, default=1.0)
    ap.add_argument("--trend-fast", type=int, default=24)
    ap.add_argument("--trend-slow", type=int, default=72)
    ap.add_argument("--trend-min-hold-hours", type=int, default=8)
    ap.add_argument("--trend-max-funding-pay-rate", type=float, default=0.00005)
    ap.add_argument("--trend-hysteresis-bps", type=float, default=0.0)
    ap.add_argument("--pump-lookback", type=int, default=12)
    ap.add_argument("--pump-return-threshold", type=float, default=0.12)
    ap.add_argument("--fade-drawdown-threshold", type=float, default=0.12)
    ap.add_argument("--pump-score-threshold", type=float, default=60.0)
    ap.add_argument("--pump-hold-bars", type=int, default=12)
    ap.add_argument("--pump-cooldown-bars", type=int, default=12)
    args = ap.parse_args()

    output_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    out_root = Path(output_dir)
    out_dir = out_root / "reports" / "strategy_profitability_compare"

    symbols_csv = str(args.symbols_csv or "").strip()
    if symbols_csv:
        symbols = _read_symbols_csv(Path(symbols_csv).resolve())
    else:
        symbols = [s.strip() for s in str(args.symbols or "").split(",") if s.strip()]
    symbols = sorted(set([s for s in symbols if s]))
    if not symbols:
        raise SystemExit("No symbols")

    feed = BinanceDataFeed()
    all_data: dict[str, list] = {}
    for sym in symbols:
        all_data[sym] = feed.fetch_history_sdk(sym, days=int(args.days), interval=str(args.interval))

    strategies = {
        "trend_short": {
            "cfg": {
                "symbol": None,
                "fast_window": int(args.trend_fast),
                "slow_window": int(args.trend_slow),
                "max_capital": float(args.capital),
                "leverage": float(args.leverage),
                "min_hold_hours": int(args.trend_min_hold_hours),
                "max_funding_pay_rate": float(args.trend_max_funding_pay_rate),
                "hysteresis_bps": float(args.trend_hysteresis_bps),
            }
        },
        "pump_fade_short": {
            "cfg": {
                "symbol": None,
                "pump_lookback": int(args.pump_lookback),
                "pump_return_threshold": float(args.pump_return_threshold),
                "fade_drawdown_threshold": float(args.fade_drawdown_threshold),
                "recency_bars": 24,
                "score_threshold": float(args.pump_score_threshold),
                "hold_bars": int(args.pump_hold_bars),
                "cooldown_bars": int(args.pump_cooldown_bars),
                "max_capital": float(args.capital),
                "leverage": float(args.leverage),
            }
        },
    }

    scenarios = {
        "base": {"fee_bps_add": float(args.base_fee_bps_add), "slippage_bps_add": float(args.base_slippage_bps_add)},
        "stress": {"fee_bps_add": float(args.stress_fee_bps_add), "slippage_bps_add": float(args.stress_slippage_bps_add)},
    }

    results: dict = {"trend_short": {}, "pump_fade_short": {}}
    for strat_name, meta in strategies.items():
        for scen_name, sc in scenarios.items():
            rows: list[dict] = []
            for sym in symbols:
                data = all_data.get(sym) or []
                if len(data) < 200:
                    continue
                cfg = dict((meta.get("cfg") or {}))
                cfg["symbol"] = str(sym)
                rep_row = _run_one(
                    sym,
                    data,
                    strategy_name=strat_name,
                    cfg=cfg,
                    dynamic=bool(args.dynamic_execution),
                    fee_bps_add=float(sc.get("fee_bps_add", 0.0)),
                    slippage_bps_add=float(sc.get("slippage_bps_add", 0.0)),
                    stop_bps_sim=float(args.stop_bps_sim or 0.0),
                )
                rows.append(rep_row)
            results[strat_name][scen_name] = {"rows": rows, "summary": _summarize_rows(rows)}

    ranking_rows = []
    for strat in ["trend_short", "pump_fade_short"]:
        summ = (((results.get(strat) or {}).get("stress") or {}).get("summary") or {})
        nr = summ.get("net_return_pct", {}) if isinstance(summ.get("net_return_pct", {}), dict) else {}
        p2d = summ.get("pnl_to_dd", {}) if isinstance(summ.get("pnl_to_dd", {}), dict) else {}
        p50_net = float(nr.get("p50", 0.0) or 0.0) * 100.0
        p10_net = float(nr.get("p10", 0.0) or 0.0) * 100.0
        p50_p2d = float(p2d.get("p50", 0.0) or 0.0)
        decision = "GO" if (p50_net > 0.0 and p10_net > -2.0) else "NO-GO"
        ranking_rows.append({"strategy": strat, "p50_net_pct": p50_net, "p10_net_pct": p10_net, "p50_pnl_to_dd": p50_p2d, "decision": decision})
    ranking_rows.sort(key=lambda r: (float(r.get("decision") == "GO"), float(r.get("p50_pnl_to_dd", 0.0))), reverse=True)

    rep = {
        "schema": "strategy_profitability_compare_v1",
        "ts_ms": _utc_ms(),
        "config": {
            "symbols_used": symbols,
            "days": int(args.days),
            "interval": str(args.interval),
            "dynamic_execution": bool(args.dynamic_execution),
            "stop_bps_sim": float(args.stop_bps_sim or 0.0),
            "base_fee_bps_add": float(args.base_fee_bps_add),
            "base_slippage_bps_add": float(args.base_slippage_bps_add),
            "stress_fee_bps_add": float(args.stress_fee_bps_add),
            "stress_slippage_bps_add": float(args.stress_slippage_bps_add),
            "generated_at_utc_ms": _utc_ms(),
        },
        "results": results,
        "ranking": ranking_rows,
    }

    ts = int(rep.get("ts_ms") or _utc_ms())
    out_json = out_dir / f"strategy_profitability_compare_{ts}.json"
    out_md = out_dir / f"strategy_profitability_compare_{ts}.md"
    _write_json(out_json, rep)
    _write_text(out_md, _render_md(rep))
    print(json.dumps({"ok": True, "json": str(out_json).replace("\\", "/"), "md": str(out_md).replace("\\", "/")}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

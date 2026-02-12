from __future__ import annotations

import argparse
import json
import math
import os
import time
from pathlib import Path

import pandas as pd
from binance.um_futures import UMFutures


TESTNET_BASE_URL = str(os.environ.get("BINANCE_TESTNET_BASE_URL", "https://testnet.binancefuture.com") or "").strip() or "https://testnet.binancefuture.com"


def _now_ms() -> int:
    return int(time.time() * 1000)


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""


def _read_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        obj = json.loads(_read_text(path))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _to_float(x: object, default: float | None = None) -> float | None:
    if x is None:
        return default
    try:
        return float(x)
    except Exception:
        return default


def _is_yes(s: str | None) -> bool:
    return str(s or "").strip().upper() in {"1", "TRUE", "YES", "Y"}


def _public_client(testnet: bool) -> UMFutures:
    return UMFutures(base_url=TESTNET_BASE_URL) if testnet else UMFutures()


def _resolve_plan_path(out_root: Path, inputs_cfg: dict, plan_path_override: str | None) -> str | None:
    if str(plan_path_override or "").strip():
        p0 = Path(str(plan_path_override)).resolve()
        if p0.exists():
            return str(p0)
    p = str(os.environ.get("EXECUTION_PLAN", "") or "").strip()
    if p and Path(p).exists():
        return str(Path(p).resolve())
    latest_json = out_root / str(inputs_cfg.get("execution_plan_latest_json", "execution_plan_latest.json") or "execution_plan_latest.json")
    if latest_json.exists():
        meta = _read_json(latest_json)
        daily = str(meta.get("daily_path", "") or "").strip()
        if daily and Path(daily).exists():
            return str(Path(daily).resolve())
        latest = str(meta.get("latest_path", "") or "").strip()
        if latest and Path(latest).exists():
            return str(Path(latest).resolve())
    latest_csv = out_root / str(inputs_cfg.get("execution_plan_latest_csv", "execution_plan_latest.csv") or "execution_plan_latest.csv")
    if latest_csv.exists():
        return str(latest_csv.resolve())
    cands = sorted(out_root.glob("execution_plan_*.csv"), key=lambda x: x.stat().st_mtime if x.exists() else 0.0, reverse=True)
    if cands:
        return str(cands[0].resolve())
    return None


def _normalize_symbol(sym: str) -> tuple[str, str]:
    s = str(sym or "").strip().upper()
    if "/" in s:
        base, quote = s.split("/", 1)
        return f"{base.strip()}{quote.strip()}", f"{base.strip()}/{quote.strip()}"
    if s.endswith("USDT") and len(s) > 4:
        base = s[:-4]
        return s, f"{base}/USDT"
    return s, s


def _filter_map(sym_info: dict) -> dict:
    fs = sym_info.get("filters", []) if isinstance(sym_info.get("filters", []), list) else []
    out: dict = {}
    for f in fs:
        if not isinstance(f, dict):
            continue
        ft = str(f.get("filterType", "") or "").strip().upper()
        if ft:
            out[ft] = f
    return out


def _floor_to_step(x: float, step: float) -> float:
    if step <= 0:
        return x
    n = math.floor(x / step + 1e-12)
    return float(n) * float(step)


def build_report(output_dir: str, cfg_path: str, plan_path_override: str | None = None) -> dict:
    out_root = Path(str(output_dir)).resolve()
    cfg = _read_json(Path(str(cfg_path)).resolve())
    mode = str(cfg.get("mode", "observe") or "observe").strip().lower() or "observe"
    inputs_cfg = cfg.get("inputs", {}) if isinstance(cfg.get("inputs", {}), dict) else {}
    limits_cfg = cfg.get("limits", {}) if isinstance(cfg.get("limits", {}), dict) else {}
    actions_cfg = cfg.get("actions", {}) if isinstance(cfg.get("actions", {}), dict) else {}

    plan_path = _resolve_plan_path(out_root, inputs_cfg, plan_path_override)
    if not plan_path:
        return {
            "schema": "plan_feasibility_report_v1",
            "ts_ms": _now_ms(),
            "output_dir": out_root.as_posix(),
            "cfg_path": str(Path(str(cfg_path)).resolve()).replace("\\", "/"),
            "mode": mode,
            "ok_data": False,
            "status": "WARN",
            "reasons": [],
            "warnings": ["missing_execution_plan"],
            "suggested_actions": [{"action": str(actions_cfg.get("warn_action", "HOLD_UPGRADE") or "HOLD_UPGRADE").strip().upper(), "reason": "missing_execution_plan"}],
            "inputs": {"execution_plan": None},
            "limits": {},
            "metrics": {},
            "by_symbol": [],
            "ok": True,
        }

    try:
        df = pd.read_csv(plan_path)
    except Exception:
        df = pd.DataFrame()
    if df is None or df.empty:
        return {
            "schema": "plan_feasibility_report_v1",
            "ts_ms": _now_ms(),
            "output_dir": out_root.as_posix(),
            "cfg_path": str(Path(str(cfg_path)).resolve()).replace("\\", "/"),
            "mode": mode,
            "ok_data": False,
            "status": "WARN",
            "reasons": [],
            "warnings": ["empty_execution_plan"],
            "suggested_actions": [{"action": str(actions_cfg.get("warn_action", "HOLD_UPGRADE") or "HOLD_UPGRADE").strip().upper(), "reason": "empty_execution_plan"}],
            "inputs": {"execution_plan": plan_path},
            "limits": {},
            "metrics": {},
            "by_symbol": [],
            "ok": True,
        }

    for c in ["Symbol", "Capital", "Leverage"]:
        if c not in df.columns:
            df[c] = 0.0 if c != "Symbol" else ""
    df["Symbol"] = df["Symbol"].astype(str).str.strip()
    df["Capital"] = pd.to_numeric(df["Capital"], errors="coerce").fillna(0.0).astype(float)
    df["Leverage"] = pd.to_numeric(df["Leverage"], errors="coerce").fillna(0.0).astype(float)
    df["TargetNotional"] = (df["Capital"] * df["Leverage"]).astype(float)

    symbols = []
    for s in df["Symbol"].tolist():
        b, pretty = _normalize_symbol(str(s))
        if b and b != "USDT":
            symbols.append((b, pretty))
    symbols = list(dict.fromkeys(symbols))

    total_target_notional = float(df["TargetNotional"].sum()) if "TargetNotional" in df.columns else 0.0
    min_symbols = int(limits_cfg.get("min_symbols", 3) or 3)
    max_share_cap = float(limits_cfg.get("max_single_symbol_share", 0.35) or 0.35)
    est_algo_per_symbol = int(limits_cfg.get("estimated_algo_orders_per_symbol", 1) or 1)

    reasons: list[str] = []
    warnings: list[str] = []

    if len(symbols) < min_symbols:
        reasons.append(f"symbols_count={len(symbols)} need>={min_symbols}")

    shares: dict[str, float] = {}
    try:
        g = df.copy()
        g["SymbolBinance"] = g["Symbol"].astype(str).apply(lambda x: _normalize_symbol(str(x))[0])
        gg = g.groupby("SymbolBinance", as_index=False)["TargetNotional"].sum()
        tot = float(gg["TargetNotional"].sum()) if not gg.empty else 0.0
        if tot > 0:
            for r in gg.to_dict("records"):
                if isinstance(r, dict):
                    shares[str(r.get("SymbolBinance", ""))] = float(r.get("TargetNotional", 0.0)) / tot
    except Exception:
        shares = {}

    top_symbol = ""
    max_share = 0.0
    if shares:
        top_symbol = max(shares.items(), key=lambda kv: kv[1])[0]
        max_share = float(shares.get(top_symbol, 0.0))
        if max_share > max_share_cap:
            reasons.append(f"max_single_symbol_share={max_share:.4f} cap={max_share_cap:.4f} top_symbol={top_symbol}")

    testnet = bool(_is_yes(os.environ.get("BINANCE_TESTNET")) or _is_yes(os.environ.get("BINANCE_USE_TESTNET")) or _is_yes(os.environ.get("TESTNET")))
    if not testnet:
        phase_cfg = _read_json(out_root / "phase_e_config.json")
        if isinstance(phase_cfg, dict) and phase_cfg.get("testnet") is not None:
            testnet = bool(phase_cfg.get("testnet"))
    cli = _public_client(testnet)

    exchange_info = {}
    try:
        exchange_info = cli.exchange_info() or {}
    except Exception as e:
        exchange_info = {"_error": str(e)}
        reasons.append("exchange_info_fetch_failed")

    symbol_info_map: dict[str, dict] = {}
    if isinstance(exchange_info, dict):
        for s in exchange_info.get("symbols", []) if isinstance(exchange_info.get("symbols", []), list) else []:
            if isinstance(s, dict):
                symbol_info_map[str(s.get("symbol", "") or "").upper()] = s

    max_algo_limit_global: int | None = None
    for b_sym, _pretty in symbols:
        info = symbol_info_map.get(b_sym, {})
        fmap = _filter_map(info) if isinstance(info, dict) else {}
        lim = None
        if isinstance(fmap.get("MAX_NUM_ALGO_ORDERS"), dict):
            lim = _to_float(fmap["MAX_NUM_ALGO_ORDERS"].get("limit"), None)
        if lim is not None:
            try:
                lim_int = int(lim)
                max_algo_limit_global = lim_int if max_algo_limit_global is None else min(max_algo_limit_global, lim_int)
            except Exception:
                pass

    est_algo_total = int(len(symbols) * est_algo_per_symbol)
    if max_algo_limit_global is not None and est_algo_total > max_algo_limit_global:
        reasons.append(f"max_num_algo_orders_exceeded est={est_algo_total} limit={max_algo_limit_global}")

    by_symbol = []
    infeasible_count = 0
    for b_sym, pretty in symbols:
        s_reasons: list[str] = []
        s_warn: list[str] = []
        info = symbol_info_map.get(b_sym, {})
        fmap = _filter_map(info) if isinstance(info, dict) else {}

        lot = fmap.get("MARKET_LOT_SIZE") if isinstance(fmap.get("MARKET_LOT_SIZE"), dict) else fmap.get("LOT_SIZE")
        lot = lot if isinstance(lot, dict) else {}
        min_qty = float(_to_float(lot.get("minQty", 0.0), 0.0) or 0.0)
        step = float(_to_float(lot.get("stepSize", 0.0), 0.0) or 0.0)

        min_notional = None
        if isinstance(fmap.get("MIN_NOTIONAL"), dict):
            min_notional = _to_float(fmap["MIN_NOTIONAL"].get("notional"), None)
            if min_notional is None:
                min_notional = _to_float(fmap["MIN_NOTIONAL"].get("minNotional"), None)

        mark = None
        try:
            mp = cli.mark_price(symbol=b_sym)
            if isinstance(mp, dict):
                mark = _to_float(mp.get("markPrice"), None)
        except Exception as e:
            s_reasons.append(f"mark_price_fetch_failed:{str(e)[:120]}")
        if mark is None or mark <= 0:
            s_reasons.append("mark_price_missing_or_non_positive")
            mark = None

        target_notional = float(df[df["Symbol"].astype(str).apply(lambda x: _normalize_symbol(str(x))[0]) == b_sym]["TargetNotional"].sum())
        raw_qty = (target_notional / mark) if (mark is not None and mark > 0) else None

        qty_step = None
        qty_ok = False
        if raw_qty is not None:
            q = float(raw_qty)
            if q < min_qty:
                s_reasons.append(f"minQty_violation qty={q:.10f} minQty={min_qty}")
            q2 = _floor_to_step(q, step) if step > 0 else q
            if q2 < min_qty:
                if min_qty > 0 and q >= min_qty:
                    q2 = min_qty
            qty_step = float(q2)
            if qty_step <= 0:
                s_reasons.append("qty_step_non_positive")
            else:
                qty_ok = (min_qty <= 0) or (qty_step >= min_qty - 1e-12)

        notional_ok = True
        if min_notional is not None and mark is not None and qty_step is not None:
            notional = float(mark) * float(qty_step)
            if notional < float(min_notional):
                notional_ok = False
                s_reasons.append(f"minNotional_violation notional={notional:.6f} minNotional={float(min_notional):.6f}")

        feasible = (not s_reasons) and bool(qty_ok) and bool(notional_ok)
        if not feasible:
            infeasible_count += 1

        by_symbol.append(
            {
                "symbol": b_sym,
                "symbol_pretty": pretty,
                "target_notional": target_notional,
                "share": float(shares.get(b_sym, 0.0)),
                "mark_price": mark,
                "qty_raw": raw_qty,
                "qty_step": qty_step,
                "filters": {
                    "minQty": min_qty,
                    "stepSize": step,
                    "minNotional": min_notional,
                    "max_num_algo_orders": (_to_float((fmap.get("MAX_NUM_ALGO_ORDERS") or {}).get("limit"), None) if isinstance(fmap.get("MAX_NUM_ALGO_ORDERS"), dict) else None),
                },
                "feasible": feasible,
                "reasons": s_reasons,
                "warnings": s_warn,
            }
        )

    if infeasible_count > 0:
        reasons.append(f"infeasible_symbols={infeasible_count}")

    status = "PASS"
    if reasons:
        status = "FAIL"
    elif warnings:
        status = "WARN"

    if mode == "observe" and status == "FAIL":
        status = "WARN"

    suggested_actions: list[dict] = []
    warn_action = str(actions_cfg.get("warn_action", "HOLD_UPGRADE") or "HOLD_UPGRADE").strip().upper()
    fail_action = str(actions_cfg.get("fail_action", "HOLD_UPGRADE") or "HOLD_UPGRADE").strip().upper()
    if status == "FAIL":
        suggested_actions.append({"action": fail_action, "reason": "plan_feasibility_fail"})
        suggested_actions.append({"action": "ADJUST_EXECUTION_PLAN", "reason": "plan_feasibility_fail"})
    if status == "WARN":
        suggested_actions.append({"action": warn_action, "reason": "plan_feasibility_warn"})

    return {
        "schema": "plan_feasibility_report_v1",
        "ts_ms": _now_ms(),
        "output_dir": out_root.as_posix(),
        "cfg_path": str(Path(str(cfg_path)).resolve()).replace("\\", "/"),
        "mode": mode,
        "ok_data": True,
        "status": status,
        "reasons": reasons,
        "warnings": warnings,
        "suggested_actions": suggested_actions,
        "inputs": {"execution_plan": plan_path, "testnet": bool(testnet)},
        "limits": {
            "min_symbols": min_symbols,
            "max_single_symbol_share": max_share_cap,
            "estimated_algo_orders_per_symbol": est_algo_per_symbol,
        },
        "metrics": {
            "symbols_count": len(symbols),
            "infeasible_count": infeasible_count,
            "total_target_notional": total_target_notional,
            "max_single_symbol_share": max_share,
            "top_symbol": top_symbol,
            "estimated_algo_orders_total": est_algo_total,
            "max_num_algo_orders_limit_min": max_algo_limit_global,
        },
        "by_symbol": by_symbol,
        "ok": status in {"PASS", "WARN"},
    }


def _render_md(rep: dict) -> str:
    metrics = rep.get("metrics", {}) if isinstance(rep.get("metrics", {}), dict) else {}
    lines = [
        "# Plan Feasibility Summary",
        "",
        f"- ts_ms: {rep.get('ts_ms')}",
        f"- status: {rep.get('status')}",
        f"- symbols_count: {metrics.get('symbols_count')}",
        f"- infeasible_count: {metrics.get('infeasible_count')}",
        f"- max_single_symbol_share: {metrics.get('max_single_symbol_share')}",
        "",
        "## Reasons",
        *([f"- {x}" for x in (rep.get('reasons') or [])] or ["- (none)"]),
        "",
        "## Suggested Actions",
        *([f"- {a.get('action')}: {a.get('reason')}" for a in (rep.get("suggested_actions") or []) if isinstance(a, dict)] or ["- (none)"]),
        "",
        "## By Symbol",
    ]
    for r in rep.get("by_symbol", []) if isinstance(rep.get("by_symbol", []), list) else []:
        if not isinstance(r, dict):
            continue
        lines += [
            f"- {r.get('symbol')} share={r.get('share')} target_notional={r.get('target_notional')} feasible={r.get('feasible')}",
        ]
        for x in r.get("reasons", []) if isinstance(r.get("reasons", []), list) else []:
            lines.append(f"  - reason: {x}")
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default=str(os.environ.get("OUTPUT_DIR", "reports") or "reports"))
    ap.add_argument("--cfg", default="configs/plan_feasibility_policy.json")
    ap.add_argument("--plan", default="")
    ap.add_argument("--write-report", action="store_true")
    args = ap.parse_args()

    rep = build_report(str(args.output_dir), str(args.cfg), plan_path_override=str(args.plan or "").strip() or None)
    if args.write_report:
        out_root = Path(str(args.output_dir)).resolve()
        p_json = out_root / "plan_feasibility_report.json"
        _write_json(p_json, rep)
        p_md = out_root / "plan_feasibility_summary.md"
        p_md.write_text(_render_md(rep), encoding="utf-8")
    print(json.dumps(rep, ensure_ascii=False))
    return 0 if rep.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())

import json
import os
import hashlib
import sys
from datetime import datetime, timezone
from pathlib import Path


root = Path(__file__).resolve().parent
if str(root) not in sys.path:
    sys.path.insert(0, str(root))
if "src" in sys.modules:
    m = sys.modules.get("src")
    p = getattr(m, "__file__", "") or ""
    if "quant-system" in p.replace("\\", "/"):
        del sys.modules["src"]


def _load_config() -> dict:
    cfg_path = os.environ.get("PIPELINE_CONFIG", "configs/daily_pipeline.json")
    p = Path(cfg_path)
    if not p.exists():
        return {}
    return json.loads(p.read_text(encoding="utf-8"))


def _set_env_if_present(name: str, value):
    if value is None:
        return
    os.environ[name] = str(value)


def _truthy(v) -> bool:
    return str(v or "").strip().lower() in {"1", "true", "yes", "y", "on"}


def _read_symbols_from_whitelist_csv(path: str) -> list[str]:
    p = Path(path)
    if not p.exists():
        return []
    text = p.read_text(encoding="utf-8", errors="ignore")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return []
    header = [h.strip() for h in lines[0].split(",")]
    sym_idx = None
    for i, h in enumerate(header):
        if h.lower() == "symbol":
            sym_idx = i
            break
    if sym_idx is None:
        sym_idx = 0
    out = []
    for ln in lines[1:]:
        parts = [x.strip() for x in ln.split(",")]
        if sym_idx < len(parts):
            s = parts[sym_idx]
            if s:
                out.append(s)
    return list(dict.fromkeys(out))


def _fetch_top_volume_um_symbols(topn: int) -> list[str]:
    try:
        topn = int(topn)
    except Exception:
        topn = 0
    if topn <= 0:
        return []
    try:
        from binance.um_futures import UMFutures
    except Exception:
        return []
    try:
        client = UMFutures()
        info = client.exchange_info()
        tickers = client.ticker_24hr_price_change()
    except Exception:
        return []
    allowed = set()
    for s in (info.get("symbols", []) if isinstance(info, dict) else []) or []:
        if not isinstance(s, dict):
            continue
        if s.get("status") != "TRADING":
            continue
        if s.get("contractType") != "PERPETUAL":
            continue
        if s.get("quoteAsset") != "USDT":
            continue
        sym = str(s.get("symbol", "") or "").strip().upper()
        if (not sym) or (not sym.isascii()) or (not sym.isalnum()):
            continue
        if not sym.endswith("USDT") or "_" in sym:
            continue
        allowed.add(sym)
    out: list[tuple[str, float]] = []
    for t in tickers or []:
        if not isinstance(t, dict):
            continue
        sym = str(t.get("symbol", "") or "").strip().upper()
        if (not sym) or (not sym.isascii()) or (not sym.isalnum()):
            continue
        if sym not in allowed:
            continue
        try:
            qv = float(t.get("quoteVolume", 0.0) or 0.0)
        except Exception:
            qv = 0.0
        out.append((sym, qv))
    out.sort(key=lambda x: float(x[1]), reverse=True)
    return [s for s, _ in out[:topn]]


def _maybe_write_pump_fade_canary_report(output_dir: str, whitelist_csv: str, cfg: dict) -> dict:
    signals = cfg.get("signals", {}) if isinstance(cfg.get("signals", {}), dict) else {}
    canary = signals.get("pump_fade_canary", {}) if isinstance(signals.get("pump_fade_canary", {}), dict) else {}
    enabled = _truthy(os.environ.get("PUMP_FADE_CANARY", "")) or _truthy(canary.get("enabled", False))
    if not enabled:
        return {}
    try:
        from tools.pump_fade_edge_report import analyze_symbol
    except Exception:
        return {}

    try:
        days = int(canary.get("days", 60) or 60)
    except Exception:
        days = 60
    interval = str(canary.get("interval", "4h") or "4h").strip() or "4h"
    pump_lookback = int(canary.get("pump_lookback", 12) or 12)
    pump_thr = float(canary.get("pump_threshold", 0.12) or 0.12)
    fade_thr = float(canary.get("fade_threshold", 0.12) or 0.12)
    recency_bars = int(canary.get("recency_bars", 24) or 24)
    cost_bps = float(canary.get("cost_bps_roundtrip", 8.0) or 8.0)
    min_edge_score = float(canary.get("min_edge_score", 30.0) or 30.0)
    min_pump_fade_score = float(canary.get("min_pump_fade_score", 0.0) or 0.0)
    max_regime_risk_score = float(canary.get("max_regime_risk_score", 100.0) or 100.0)
    max_funding_pay_rate = float(canary.get("max_funding_pay_rate", 1e18) or 1e18)

    top_volume_n = int(canary.get("top_volume_n", 0) or 0)
    symbols = _fetch_top_volume_um_symbols(top_volume_n) if top_volume_n > 0 else _read_symbols_from_whitelist_csv(whitelist_csv)
    if not symbols:
        return {}

    results = []
    for s in symbols:
        r = analyze_symbol(
            s,
            days=int(days),
            interval=str(interval),
            pump_lookback=int(pump_lookback),
            pump_thr=float(pump_thr),
            fade_thr=float(fade_thr),
            recency_bars=int(recency_bars),
            cost_bps_roundtrip=float(cost_bps),
        )
        pf = r.get("pump_fade", {}) if isinstance(r.get("pump_fade", {}), dict) else {}
        rg = r.get("regime", {}) if isinstance(r.get("regime", {}), dict) else {}
        cs = r.get("cost", {}) if isinstance(r.get("cost", {}), dict) else {}
        ed = r.get("edge", {}) if isinstance(r.get("edge", {}), dict) else {}
        reasons = []
        if float(ed.get("edge_score", 0.0) or 0.0) < float(min_edge_score):
            reasons.append("min_edge_score")
        if float(pf.get("score", 0.0) or 0.0) < float(min_pump_fade_score):
            reasons.append("min_pump_fade_score")
        if float(rg.get("risk_score", 0.0) or 0.0) > float(max_regime_risk_score):
            reasons.append("max_regime_risk_score")
        if float(cs.get("expected_short_funding_pay_rate", 0.0) or 0.0) > float(max_funding_pay_rate):
            reasons.append("max_funding_pay_rate")
        r["eligibility"] = {
            "eligible": bool(len(reasons) == 0),
            "reasons": reasons,
            "thresholds": {
                "min_edge_score": float(min_edge_score),
                "min_pump_fade_score": float(min_pump_fade_score),
                "max_regime_risk_score": float(max_regime_risk_score),
                "max_funding_pay_rate": float(max_funding_pay_rate),
            },
        }
        results.append(r)

    results.sort(key=lambda r: float(((r.get("edge", {}) or {}).get("edge_score", 0.0) or 0.0)), reverse=True)

    out_json = Path(output_dir) / "pump_fade_canary.json"
    out_csv = Path(output_dir) / "pump_fade_canary.csv"
    ts_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    out_json.write_text(
        json.dumps(
            {
                "ts_ms": ts_ms,
                "schema": "pump_fade_canary_v1",
                "output_dir": str(output_dir).replace("\\", "/"),
                "inputs": {
                    "days": int(days),
                    "interval": str(interval),
                    "pump_lookback": int(pump_lookback),
                    "pump_threshold": float(pump_thr),
                    "fade_threshold": float(fade_thr),
                    "recency_bars": int(recency_bars),
                    "cost_bps_roundtrip": float(cost_bps),
                    "min_edge_score": float(min_edge_score),
                    "min_pump_fade_score": float(min_pump_fade_score),
                    "max_regime_risk_score": float(max_regime_risk_score),
                    "max_funding_pay_rate": float(max_funding_pay_rate),
                },
                "results": results,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    with out_csv.open("w", encoding="utf-8", newline="") as f:
        import csv

        w = csv.DictWriter(
            f,
            fieldnames=[
                "symbol",
                "edge_score",
                "pump_fade_score",
                "regime_risk_score",
                "pump_ret",
                "drawdown",
                "funding_pay_rate",
                "cost_bps_roundtrip",
                "pump_fade_eligible",
                "pump_fade_no_go_reason",
            ],
        )
        w.writeheader()
        for r in results:
            pf = r.get("pump_fade", {}) if isinstance(r.get("pump_fade", {}), dict) else {}
            rg = r.get("regime", {}) if isinstance(r.get("regime", {}), dict) else {}
            cs = r.get("cost", {}) if isinstance(r.get("cost", {}), dict) else {}
            ed = r.get("edge", {}) if isinstance(r.get("edge", {}), dict) else {}
            el = r.get("eligibility", {}) if isinstance(r.get("eligibility", {}), dict) else {}
            rs = el.get("reasons", []) if isinstance(el.get("reasons", []), list) else []
            w.writerow(
                {
                    "symbol": r.get("symbol"),
                    "edge_score": ed.get("edge_score"),
                    "pump_fade_score": pf.get("score"),
                    "regime_risk_score": rg.get("risk_score"),
                    "pump_ret": pf.get("pump_ret"),
                    "drawdown": pf.get("drawdown_from_peak_high"),
                    "funding_pay_rate": cs.get("expected_short_funding_pay_rate"),
                    "cost_bps_roundtrip": cs.get("cost_bps_roundtrip"),
                    "pump_fade_eligible": 1 if bool(el.get("eligible", False)) else 0,
                    "pump_fade_no_go_reason": ";".join([str(x) for x in rs if str(x).strip()]),
                }
            )

    return {"pump_fade_canary_csv": str(out_csv).replace("\\", "/"), "pump_fade_canary_json": str(out_json).replace("\\", "/")}


def _maybe_write_pump_fade_stability_matrix_report(output_dir: str, cfg: dict) -> dict:
    signals = cfg.get("signals", {}) if isinstance(cfg.get("signals", {}), dict) else {}
    mat = signals.get("pump_fade_stability_matrix", {}) if isinstance(signals.get("pump_fade_stability_matrix", {}), dict) else {}
    enabled = _truthy(os.environ.get("PUMP_FADE_STABILITY_MATRIX", "")) or _truthy(mat.get("enabled", False))
    if not enabled:
        return {}

    try:
        from tools.pump_fade_stability_matrix_report import build_report
    except Exception:
        return {}

    topn = int(mat.get("topn", 30) or 30)
    high_vol_n = int(mat.get("high_vol_n", 20) or 20)
    high_vol_source_mult = int(mat.get("high_vol_source_mult", 4) or 4)
    days = int(mat.get("days", 365) or 365)
    intervals = mat.get("intervals", ["4h", "1d"])
    if isinstance(intervals, str):
        intervals = [s.strip() for s in str(intervals).split(",") if s.strip()]
    if not isinstance(intervals, list) or not intervals:
        intervals = ["4h", "1d"]
    folds = int(mat.get("folds", 6) or 6)
    dynamic_execution = bool(mat.get("dynamic_execution", False))
    stop_bps_sim = float(mat.get("stop_bps_sim", 0.0) or 0.0)
    pump_lookback = int(mat.get("pump_lookback", 12) or 12)
    pump_threshold = float(mat.get("pump_threshold", 0.12) or 0.12)
    fade_threshold = float(mat.get("fade_threshold", 0.12) or 0.12)
    score_threshold = float(mat.get("score_threshold", 60.0) or 60.0)
    hold_bars = int(mat.get("hold_bars", 12) or 12)
    recency_bars = int(mat.get("recency_bars", 24) or 24)
    leverage = float(mat.get("leverage", 1.0) or 1.0)
    cost_levels = mat.get("cost_levels", [8, 12, 20])
    if isinstance(cost_levels, str):
        cost_levels = [float(x.strip()) for x in str(cost_levels).split(",") if str(x).strip()]
    if not isinstance(cost_levels, list) or not cost_levels:
        cost_levels = [8, 12, 20]

    rep = build_report(
        topn=int(topn),
        high_vol_n=int(high_vol_n),
        high_vol_source_mult=int(high_vol_source_mult),
        days=int(days),
        intervals=[str(x) for x in intervals],
        folds=int(folds),
        dynamic_execution=bool(dynamic_execution),
        stop_bps_sim=float(stop_bps_sim),
        pump_lookback=int(pump_lookback),
        pump_threshold=float(pump_threshold),
        fade_threshold=float(fade_threshold),
        score_threshold=float(score_threshold),
        hold_bars=int(hold_bars),
        recency_bars=int(recency_bars),
        leverage=float(leverage),
        cost_levels=[float(x) for x in cost_levels],
    )
    out_json = Path(output_dir) / "pump_fade_stability_matrix.json"
    out_csv = Path(output_dir) / "pump_fade_stability_matrix.csv"
    out_json.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    rows = rep.get("matrix", []) if isinstance(rep.get("matrix", []), list) else []
    with out_csv.open("w", encoding="utf-8", newline="") as f:
        import csv

        w = csv.DictWriter(
            f,
            fieldnames=[
                "interval",
                "universe",
                "cost_bps_roundtrip",
                "symbols",
                "symbols_with_samples",
                "test_mean_return_mean",
                "test_mean_return_median",
                "test_mean_abs_dd_mean",
                "test_mean_abs_dd_median",
                "test_mean_pnl_to_dd_mean",
                "test_mean_pnl_to_dd_median",
            ],
        )
        w.writeheader()
        for row in rows:
            agg = row.get("aggregate", {}) if isinstance(row.get("aggregate", {}), dict) else {}
            r0 = agg.get("test_mean_return", {}) if isinstance(agg.get("test_mean_return", {}), dict) else {}
            d0 = agg.get("test_mean_abs_dd", {}) if isinstance(agg.get("test_mean_abs_dd", {}), dict) else {}
            p0 = agg.get("test_mean_pnl_to_dd", {}) if isinstance(agg.get("test_mean_pnl_to_dd", {}), dict) else {}
            w.writerow(
                {
                    "interval": row.get("interval"),
                    "universe": row.get("universe"),
                    "cost_bps_roundtrip": row.get("cost_bps_roundtrip"),
                    "symbols": row.get("symbols"),
                    "symbols_with_samples": agg.get("symbols_with_samples"),
                    "test_mean_return_mean": r0.get("mean"),
                    "test_mean_return_median": r0.get("median"),
                    "test_mean_abs_dd_mean": d0.get("mean"),
                    "test_mean_abs_dd_median": d0.get("median"),
                    "test_mean_pnl_to_dd_mean": p0.get("mean"),
                    "test_mean_pnl_to_dd_median": p0.get("median"),
                }
            )

    return {
        "pump_fade_stability_matrix_csv": str(out_csv).replace("\\", "/"),
        "pump_fade_stability_matrix_json": str(out_json).replace("\\", "/"),
    }


def main():
    cfg = _load_config()

    rank = cfg.get("rank", {})
    plan = cfg.get("plan", {})
    portfolio = cfg.get("portfolio", {}) if isinstance(cfg.get("portfolio", {}), dict) else {}
    ins = cfg.get("instructions", {})
    exe = cfg.get("execution", {})
    executor = cfg.get("executor", {})
    cost = cfg.get("cost", {}) if isinstance(cfg.get("cost", {}), dict) else {}

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    run_id = f"{stamp}_{hashlib.md5(json.dumps(cfg, sort_keys=True).encode('utf-8')).hexdigest()[:8]}"
    try:
        from tools.runtime_env import get_output_dir

        base_output_dir = get_output_dir()
    except Exception:
        base_output_dir = str(os.environ.get("OUTPUT_DIR", "reports") or "reports").replace("\\", "/").strip() or "reports"
    output_dir = f"{base_output_dir.rstrip('/')}/runs/{run_id}"
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    Path(f"{output_dir}/config.json").write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    _set_env_if_present("OUTPUT_DIR", output_dir)

    _set_env_if_present("TOPN", rank.get("topn"))
    _set_env_if_present("DAYS", rank.get("days"))
    _set_env_if_present("EXECUTION_MODE", rank.get("execution_mode"))
    _set_env_if_present("MIN_TRADES", rank.get("min_trades"))
    _set_env_if_present("MAX_DD_ABS", rank.get("max_dd_abs"))
    _set_env_if_present("MIN_RETURN", rank.get("min_return"))
    _set_env_if_present("MIN_PNL_TO_DD", rank.get("min_pnl_to_dd"))
    _set_env_if_present("BASIS_BPS", rank.get("basis_bps"))
    cost_stress = rank.get("cost_stress", {}) if isinstance(rank.get("cost_stress", {}), dict) else {}
    _set_env_if_present("COST_STRESS_FEE_BPS", cost_stress.get("fee_bps"))
    _set_env_if_present("COST_STRESS_SLIPPAGE_BPS", cost_stress.get("slippage_bps"))
    _set_env_if_present("MIN_COST_ADJ_RETURN", cost_stress.get("min_cost_adj_return"))

    days_rank = int(rank.get("days", 90) or 90)
    fixed_whitelist_csv = str(rank.get("fixed_whitelist_csv", "") or "").strip()
    rank_outputs = {}
    if fixed_whitelist_csv:
        fp = Path(fixed_whitelist_csv)
        if not fp.is_absolute():
            fp = Path(__file__).resolve().parent / fp
        whitelist = str(fp.resolve()).replace("\\", "/")
    else:
        import run_universe_rank

        days_list = rank.get("days_list")
        if isinstance(days_list, list) and days_list:
            rank_days_list = [int(x) for x in days_list if str(x).strip().isdigit()]
        else:
            rank_days_list = [int(rank.get("days", 90) or 90)]
        rank_days_list = [d for d in rank_days_list if d > 0]
        if not rank_days_list:
            rank_days_list = [90]

        days_overrides = rank.get("days_overrides", {}) if isinstance(rank.get("days_overrides", {}), dict) else {}
        for d in rank_days_list:
            ov = days_overrides.get(str(d), {}) or days_overrides.get(int(d), {}) or {}
            if isinstance(ov, dict):
                _set_env_if_present("MIN_TRADES", ov.get("min_trades"))
                _set_env_if_present("MAX_DD_ABS", ov.get("max_dd_abs"))
                _set_env_if_present("MIN_RETURN", ov.get("min_return"))
                _set_env_if_present("MIN_PNL_TO_DD", ov.get("min_pnl_to_dd"))
                _set_env_if_present("MIN_COST_ADJ_RETURN", ov.get("min_cost_adj_return"))
            os.environ["DAYS"] = str(d)
            out_rank, out_wl = run_universe_rank.main()
            rank_outputs[int(d)] = {"rank_csv": out_rank, "whitelist_csv": out_wl}

        mode = os.environ.get("EXECUTION_MODE", "dynamic").lower()
        days_rank = int(rank.get("days", rank_days_list[0]) or rank_days_list[0])
        whitelist = (rank_outputs.get(days_rank) or {}).get("whitelist_csv") or (rank_outputs[rank_days_list[0]]["whitelist_csv"])

    _set_env_if_present("WHITELIST", whitelist)
    canary_paths = _maybe_write_pump_fade_canary_report(output_dir, whitelist, cfg)
    if canary_paths:
        _set_env_if_present("PUMP_FADE_CANDIDATES_CSV", canary_paths.get("pump_fade_canary_csv"))
        _set_env_if_present("PUMP_FADE_CANDIDATES_JSON", canary_paths.get("pump_fade_canary_json"))
    matrix_paths = _maybe_write_pump_fade_stability_matrix_report(output_dir, cfg)
    if matrix_paths:
        _set_env_if_present("PUMP_FADE_STABILITY_MATRIX_CSV", matrix_paths.get("pump_fade_stability_matrix_csv"))
        _set_env_if_present("PUMP_FADE_STABILITY_MATRIX_JSON", matrix_paths.get("pump_fade_stability_matrix_json"))
    _set_env_if_present("DAYS", plan.get("days"))
    _set_env_if_present("BASE_CAPITAL", plan.get("base_capital"))
    _set_env_if_present("MIN_CAPITAL", plan.get("min_capital"))
    _set_env_if_present("MAX_CAPITAL", plan.get("max_capital"))

    import run_trade_plan

    out_trade_plan = run_trade_plan.main()

    trade_plan = out_trade_plan

    _set_env_if_present("TRADE_PLAN", trade_plan)
    _set_env_if_present("LOOKBACK_DAYS", ins.get("lookback_days"))
    _set_env_if_present("ATR_WINDOW", ins.get("atr_window"))
    _set_env_if_present("ATR_STOP_MULT", ins.get("atr_stop_mult"))
    _set_env_if_present("LEVERAGE", ins.get("leverage"))
    _set_env_if_present("MAX_POSITIONS", ins.get("max_positions"))
    deny_symbols = ins.get("deny_symbols")
    if isinstance(deny_symbols, list) and deny_symbols:
        _set_env_if_present("DENY_SYMBOLS", ",".join([str(x).strip() for x in deny_symbols if str(x).strip()]))
    _set_env_if_present("TOTAL_CAPITAL_BUDGET", ins.get("total_capital_budget"))
    _set_env_if_present("ALLOCATION_MODE", ins.get("allocation_mode"))
    _set_env_if_present("MAKER_PROB_THRESHOLD", ins.get("maker_prob_threshold"))
    _set_env_if_present("ENTRY_OFFSET_BPS", ins.get("entry_offset_bps"))
    _set_env_if_present("FALLBACK_OFFSET_BPS", ins.get("fallback_offset_bps"))
    _set_env_if_present("POST_ONLY_TIMEOUT_HOURS", ins.get("post_only_timeout_hours"))

    import run_daily_instructions

    daily_path = run_daily_instructions.main()

    _set_env_if_present("DAILY_INSTRUCTIONS", daily_path)
    _set_env_if_present("MAX_REQUOTES", exe.get("max_requotes"))
    _set_env_if_present("REQUOTE_STEP_BPS", exe.get("requote_step_bps"))
    _set_env_if_present("MAX_SLIPPAGE_BPS", exe.get("max_slippage_bps"))
    _set_env_if_present("FALLBACK_MODE", exe.get("fallback_mode"))
    _set_env_if_present("STRATEGY_ALLOCATION_PATH", portfolio.get("strategy_allocation_path"))
    _set_env_if_present("EXPECTED_TAKER_FEE_BPS", cost.get("expected_taker_fee_bps"))
    _set_env_if_present("EXPECTED_ADVERSE_SLIPPAGE_BPS_MEAN", cost.get("expected_adverse_slippage_bps_mean"))

    import run_execution_plan
    import shutil

    exec_path = run_execution_plan.main()

    try:
        default_exec_path = f"{base_output_dir.rstrip('/')}/{Path(exec_path).name}"
        shutil.copy(exec_path, default_exec_path)
        print(f"Published execution plan to {default_exec_path}")
        run_exec_dir = Path(exec_path).parent
        run_latest_csv = run_exec_dir / "execution_plan_latest.csv"
        run_latest_json = run_exec_dir / "execution_plan_latest.json"
        if run_latest_csv.exists():
            base_latest_csv = Path(f"{base_output_dir.rstrip('/')}/execution_plan_latest.csv")
            shutil.copy(str(run_latest_csv), str(base_latest_csv))
            meta = {
                "ts_ms": int(datetime.now(tz=timezone.utc).timestamp() * 1000),
                "run_id": run_id,
                "source": run_latest_csv.as_posix(),
                "latest_path": base_latest_csv.as_posix(),
                "sha256": hashlib.sha256(base_latest_csv.read_bytes()).hexdigest(),
                "bytes": int(base_latest_csv.stat().st_size),
            }
            Path(f"{base_output_dir.rstrip('/')}/execution_plan_latest.json").write_text(
                json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            print(f"Published execution plan latest to {base_latest_csv.as_posix()}")
        if run_latest_json.exists():
            dst = f"{base_output_dir.rstrip('/')}/execution_plan_latest_run.json"
            shutil.copy(str(run_latest_json), dst)
            print(f"Published execution plan latest run meta to {dst}")
        publish = []
        if canary_paths:
            publish.extend([canary_paths.get("pump_fade_canary_csv"), canary_paths.get("pump_fade_canary_json")])
        if matrix_paths:
            publish.extend([matrix_paths.get("pump_fade_stability_matrix_csv"), matrix_paths.get("pump_fade_stability_matrix_json")])
        for src in publish:
            sp = str(src or "").strip()
            if not sp:
                continue
            p = Path(sp)
            if not p.exists():
                continue
            dst = f"{base_output_dir.rstrip('/')}/{p.name}"
            shutil.copy(str(p), dst)
            print(f"Published {p.name} to {dst}")
    except Exception as e:
        print(f"Warning: Could not publish execution plan: {e}")

    manifest = {
        "run_id": run_id,
        "output_dir": output_dir,
        "rank_outputs": rank_outputs,
        "rank_csv": (rank_outputs.get(days_rank) or {}).get("rank_csv"),
        "whitelist_csv": whitelist,
        "trade_plan_csv": out_trade_plan,
        "daily_instructions_csv": daily_path,
        "execution_plan_csv": exec_path,
    }
    Path(f"{output_dir}/manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    if canary_paths:
        manifest.update(canary_paths)
        Path(f"{output_dir}/manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    if matrix_paths:
        manifest.update(matrix_paths)
        Path(f"{output_dir}/manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"RunId: {run_id}")
    print(f"OutputDir: {output_dir}")

    mode = str(executor.get("mode", "dry_run")).lower()
    skip_executor = os.environ.get("SKIP_EXECUTOR_ON_PIPELINE", "0").strip() in {"1", "true", "True", "YES", "yes"}
    if mode != "off" and (not skip_executor):
        _set_env_if_present("EXECUTOR_MODE", mode)
        _set_env_if_present("BINANCE_TESTNET", "1" if bool(executor.get("testnet", True)) else "0")
        _set_env_if_present("CONFIRM_LIVE", executor.get("confirm_live", "NO"))
        _set_env_if_present("EXECUTION_PLAN", exec_path)
        _set_env_if_present("USE_USER_DATA_WS", "1" if bool(executor.get("use_user_data_ws", True)) else "0")
        _set_env_if_present("MAX_ACTIONS_PER_RUN", executor.get("max_actions_per_run", 20))
        _set_env_if_present("ACTION_COOLDOWN_SECONDS", executor.get("action_cooldown_seconds", 3))
        _set_env_if_present("ALLOW_EXTERNAL_ORDERS", "1" if bool(executor.get("allow_external_orders", False)) else "0")
        _set_env_if_present("MAX_TOTAL_NOTIONAL", executor.get("max_total_notional", 0))
        _set_env_if_present("MAX_NOTIONAL_PER_SYMBOL", executor.get("max_notional_per_symbol", 0))
        _set_env_if_present("REQUIRE_STOP_FOR_POSITION", "1" if bool(executor.get("require_stop_for_position", True)) else "0")
        _set_env_if_present("AUTO_ATTACH_STOP", "1" if bool(executor.get("auto_attach_stop", True)) else "0")
        _set_env_if_present("CANCEL_ON_PLAN_CHANGE", "1" if bool(executor.get("cancel_on_plan_change", True)) else "0")
        _set_env_if_present("DRY_RUN_ADVANCE", "1" if bool(executor.get("dry_run_advance", True)) else "0")
        _set_env_if_present("LOOP_SECONDS", executor.get("loop_seconds", 15))
        _set_env_if_present("TARGET_FILL_RATIO", executor.get("target_fill_ratio", 0.98))
        import run_executor
        try:
            run_executor.main()
        except Exception as e:
            print(f"ExecutorError: {e}")


if __name__ == "__main__":
    main()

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


def main():
    cfg = _load_config()

    rank = cfg.get("rank", {})
    plan = cfg.get("plan", {})
    ins = cfg.get("instructions", {})
    exe = cfg.get("execution", {})
    executor = cfg.get("executor", {})

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    run_id = f"{stamp}_{hashlib.md5(json.dumps(cfg, sort_keys=True).encode('utf-8')).hexdigest()[:8]}"
    output_dir = f"reports/runs/{run_id}"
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
    rank_outputs = {}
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

    import run_execution_plan
    import shutil

    exec_path = run_execution_plan.main()

    try:
        default_exec_path = f"reports/{Path(exec_path).name}"
        shutil.copy(exec_path, default_exec_path)
        print(f"Published execution plan to {default_exec_path}")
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

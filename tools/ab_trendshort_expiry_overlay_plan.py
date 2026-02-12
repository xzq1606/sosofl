from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

import pandas as pd

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))


def _read_json(path: Path) -> dict:
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _load_symbols_from_csv(path: Path) -> list[str]:
    import csv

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


def _plan_metrics(df: pd.DataFrame) -> dict:
    if df is None or df.empty:
        return {"symbols": 0, "sum_weight": 0.0, "max_weight": 0.0, "hhi": 0.0, "top5": []}
    ws = [float(x) for x in pd.to_numeric(df.get("Weight", 0.0), errors="coerce").fillna(0.0).tolist()]
    syms = [str(x) for x in (df.get("Symbol", []) if "Symbol" in df.columns else [])]
    pairs = [(syms[i], ws[i]) for i in range(min(len(ws), len(syms)))]
    pairs.sort(key=lambda x: float(x[1]), reverse=True)
    s = float(sum(ws))
    hhi = float(sum(float(w) ** 2 for w in ws))
    return {
        "symbols": int(len(ws)),
        "sum_weight": float(s),
        "max_weight": float(max(ws) if ws else 0.0),
        "hhi": float(hhi),
        "top5": [{"symbol": a, "weight": float(b)} for a, b in pairs[:5]],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--cfg", default="configs/trendshort_expiry_overlay_plan_gen.json")
    ap.add_argument("--whitelist-csv", default="")
    ap.add_argument("--symbols", default="BTC/USDT,ETH/USDT")
    ap.add_argument("--baseline-max-positions", type=int, default=10)
    ap.add_argument("--alpha-max-positions", type=int, default=-1)
    ap.add_argument("--run-id", default="")
    args = ap.parse_args()

    out_root = Path(str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports").resolve()
    run_id = str(args.run_id or "").strip() or datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    run_dir = out_root / "ab_runs" / run_id
    base_dir = run_dir / "baseline"
    alpha_dir = run_dir / "alpha"
    base_dir.mkdir(parents=True, exist_ok=True)
    alpha_dir.mkdir(parents=True, exist_ok=True)

    wl = str(args.whitelist_csv or "").strip()
    if wl:
        symbols = _load_symbols_from_csv(Path(wl).resolve())
    else:
        symbols = [s.strip() for s in str(args.symbols or "").split(",") if s.strip()]
    symbols = [s for s in symbols if s]
    if not symbols:
        raise SystemExit("No symbols")

    cfg = _read_json(Path(str(args.cfg)).resolve())
    plan_cfg = cfg.get("plan", {}) if isinstance(cfg.get("plan", {}), dict) else {}
    max_base = int(args.baseline_max_positions)
    max_alpha = int(args.alpha_max_positions)
    if max_base > 0:
        base_symbols = symbols[:max_base]
    else:
        base_symbols = symbols[:]

    total_capital_budget = float(plan_cfg.get("total_capital_budget", 10000.0) or 10000.0)
    leverage = float(plan_cfg.get("leverage", 1.0) or 1.0)
    maker_prob_threshold = float(plan_cfg.get("maker_prob_threshold", 0.6) or 0.6)
    entry_offset_bps = float(plan_cfg.get("entry_offset_bps", 1.0) or 1.0)
    fallback_offset_bps = float(plan_cfg.get("fallback_offset_bps", 2.0) or 2.0)
    atr_stop_mult = float(plan_cfg.get("atr_stop_mult", 3.0) or 3.0)
    executor_mode = str(plan_cfg.get("executor_mode", "dry_run") or "dry_run")

    w = (1.0 / float(len(base_symbols))) if base_symbols else 0.0
    date = datetime.utcnow().strftime("%Y%m%d")
    trade_plan_path = base_dir / f"trade_plan_baseline_{date}.csv"
    daily_instructions_path = base_dir / f"daily_instructions_baseline_{date}.csv"
    df_plan = pd.DataFrame([{"Symbol": s, "Weight": float(w), "BaseCapital": float(total_capital_budget)} for s in base_symbols])
    df_plan.to_csv(trade_plan_path, index=False)
    df_ins = pd.DataFrame(
        {
            "Symbol": base_symbols,
            "MakerProbThreshold": float(maker_prob_threshold),
            "EntryOffsetBps": float(entry_offset_bps),
            "FallbackOffsetBps": float(fallback_offset_bps),
            "AtrStopMult": float(atr_stop_mult),
        }
    )
    df_ins.to_csv(daily_instructions_path, index=False)

    os.environ["OUTPUT_DIR"] = str(base_dir)
    os.environ["TRADE_PLAN"] = str(trade_plan_path)
    os.environ["DAILY_INSTRUCTIONS"] = str(daily_instructions_path)
    os.environ["TOTAL_CAPITAL_BUDGET"] = str(float(total_capital_budget))
    os.environ["LEVERAGE"] = str(float(leverage))
    os.environ["EXECUTOR_MODE"] = str(executor_mode)
    from run_execution_plan import main as run_execution_plan

    baseline_plan = str(run_execution_plan())

    try:
        from tools.generate_trendshort_expiry_overlay_plan import build_plan
    except Exception:
        from generate_trendshort_expiry_overlay_plan import build_plan
    if max_alpha > 0:
        cfg_alpha = {**cfg, "plan": {**plan_cfg, "max_positions": int(max_alpha)}}
    else:
        cfg_alpha = cfg
    alpha_res = build_plan(str(alpha_dir), cfg_alpha, symbols)
    alpha_plan = str(alpha_res.get("execution_plan", "") or "")

    df_base = pd.read_csv(baseline_plan) if baseline_plan and Path(baseline_plan).exists() else pd.DataFrame()
    df_alpha = pd.read_csv(alpha_plan) if alpha_plan and Path(alpha_plan).exists() else pd.DataFrame()
    base_syms = set([str(x) for x in df_base.get("Symbol", []).tolist()]) if not df_base.empty else set()
    alpha_syms = set([str(x) for x in df_alpha.get("Symbol", []).tolist()]) if not df_alpha.empty else set()
    overlap = sorted(list(base_syms.intersection(alpha_syms)))
    union = sorted(list(base_syms.union(alpha_syms)))

    rep = {
        "ts_ms": int(time.time() * 1000),
        "run_id": run_id,
        "output_dir": str(run_dir).replace("\\", "/"),
        "baseline": {"output_dir": str(base_dir).replace("\\", "/"), "execution_plan": str(baseline_plan), "metrics": _plan_metrics(df_base)},
        "alpha": {"output_dir": str(alpha_dir).replace("\\", "/"), "execution_plan": str(alpha_plan), "metrics": _plan_metrics(df_alpha), "detail": alpha_res.get("detail", None)},
        "universe": {"symbols": len(symbols)},
        "compare": {"overlap_symbols": overlap, "overlap_count": len(overlap), "union_count": len(union)},
    }

    out_json = run_dir / "ab_report.json"
    out_json.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "report": out_json.as_posix(), "baseline_plan": baseline_plan, "alpha_plan": alpha_plan}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


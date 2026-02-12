from __future__ import annotations

import argparse
import json
import os
import time
from datetime import datetime
from pathlib import Path


def _now_ms() -> int:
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


def _pick_global_best(screening: dict) -> dict | None:
    xs = screening.get("global_top", None)
    if not isinstance(xs, list) or not xs:
        return None
    it = xs[0]
    return it if isinstance(it, dict) else None


def _pick_fallback_best_from_per_symbol(screening: dict) -> dict | None:
    per = screening.get("per_symbol", [])
    if not isinstance(per, list) or not per:
        return None
    best_row = None
    best_key = None
    for it in per:
        if not isinstance(it, dict):
            continue
        best = it.get("best")
        if not isinstance(best, dict):
            continue
        score = best.get("score", None)
        sharpe = best.get("sharpe", None)
        total_return = best.get("total_return", None)
        key = (
            float(score) if score is not None else float("-inf"),
            float(sharpe) if sharpe is not None else float("-inf"),
            float(total_return) if total_return is not None else float("-inf"),
        )
        if best_row is None or key > best_key:
            best_row = best
            best_key = key
    if best_row is None:
        return None
    out = {
        "fast": int(best_row.get("fast") or 0),
        "slow": int(best_row.get("slow") or 0),
        "min_spread_bps": float(best_row.get("min_spread_bps") or 0.0),
        "symbols": 1,
        "sharpe_avg": float(best_row.get("sharpe") or 0.0),
        "total_return_avg": float(best_row.get("total_return") or 0.0),
        "score": float(best_row.get("score") or 0.0),
        "ann_log_return": float(best_row.get("ann_log_return") or 0.0),
        "ann_log_return_std": float(best_row.get("ann_log_return_std") or 0.0),
        "max_drawdown": float(best_row.get("max_drawdown") or 0.0),
        "turnover_per_year": float(best_row.get("turnover_per_year") or 0.0),
        "trades_per_year": float(best_row.get("trades_per_year") or 0.0),
    }
    if out["fast"] <= 0 or out["slow"] <= 0:
        return None
    return out


def _merge_locked_cfg(base_cfg: dict, best: dict) -> dict:
    cfg = dict(base_cfg or {})
    sig = cfg.get("signal", {}) if isinstance(cfg.get("signal", {}), dict) else {}
    if "fast" in best:
        sig["fast_window"] = int(best.get("fast") or sig.get("fast_window", 24))
    if "slow" in best:
        sig["slow_window"] = int(best.get("slow") or sig.get("slow_window", 72))
    if "min_spread_bps" in best:
        sig["min_spread_bps_for_entry"] = float(best.get("min_spread_bps") or sig.get("min_spread_bps_for_entry", 0.0))
    cfg["signal"] = sig
    cfg["locked_params"] = {
        "ts_ms": _now_ms(),
        "source": "strategy_screening_report.json",
        "method": "global_top[0]",
        "fast": int(sig.get("fast_window", 24) or 24),
        "slow": int(sig.get("slow_window", 72) or 72),
        "min_spread_bps_for_entry": float(sig.get("min_spread_bps_for_entry", 0.0) or 0.0),
        "evidence": {
            "symbols": int(best.get("symbols", 0) or 0),
            "sharpe_avg": float(best.get("sharpe_avg", 0.0) or 0.0),
            "total_return_avg": float(best.get("total_return_avg", 0.0) or 0.0),
            "score": float(best.get("score", 0.0) or 0.0),
            "ann_log_return": float(best.get("ann_log_return", 0.0) or 0.0),
            "ann_log_return_std": float(best.get("ann_log_return_std", 0.0) or 0.0),
            "max_drawdown": float(best.get("max_drawdown", 0.0) or 0.0),
            "turnover_per_year": float(best.get("turnover_per_year", 0.0) or 0.0),
            "trades_per_year": float(best.get("trades_per_year", 0.0) or 0.0),
        },
    }
    return cfg


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--screening-report", default="")
    ap.add_argument("--priors-json", default="")
    ap.add_argument("--base-cfg", default="configs/directional_short_perp_plan_gen.json")
    ap.add_argument("--out-cfg", default="")
    args = ap.parse_args()

    out_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    out_root = Path(out_dir).resolve()

    rep_path = str(args.screening_report or "").strip()
    if not rep_path:
        rep_path = str(out_root / "strategy_screening_report.json")
    screening = _read_json(Path(rep_path).resolve())
    if not screening:
        raise SystemExit("missing_strategy_screening_report")
    best = _pick_global_best(screening)
    if best is None:
        best = _pick_fallback_best_from_per_symbol(screening)
    if best is None:
        raise SystemExit("missing_global_top")

    base_cfg = _read_json(Path(str(args.base_cfg)).resolve())
    if not base_cfg:
        raise SystemExit("missing_base_cfg")

    locked = _merge_locked_cfg(base_cfg, best)
    priors_path = str(args.priors_json or "").strip()
    if priors_path:
        pri = _read_json(Path(priors_path).resolve())
        if pri:
            lp = locked.get("locked_params", {}) if isinstance(locked.get("locked_params", {}), dict) else {}
            short_open = pri.get("short_open_leverage", {}) if isinstance(pri.get("short_open_leverage", {}), dict) else {}
            top_syms = pri.get("top_symbols_by_short_close_pnl", []) if isinstance(pri.get("top_symbols_by_short_close_pnl", []), list) else []
            lp["priors_ref"] = str(Path(priors_path).resolve()).replace("\\", "/")
            lp["priors"] = {
                "short_open_leverage_p90": float(short_open.get("p90", 0.0) or 0.0) if short_open.get("p90", None) is not None else None,
                "short_open_leverage_p95": float(short_open.get("p95", 0.0) or 0.0) if short_open.get("p95", None) is not None else None,
                "top_symbols_short_close_pnl": [str(x.get("symbol", "") or "") for x in top_syms[:10] if isinstance(x, dict)],
            }
            locked["locked_params"] = lp
    date = datetime.utcnow().strftime("%Y%m%d")
    default_out = out_root / "plan_gen" / "locked_cfgs" / f"directional_short_perp_plan_gen_locked_{date}.json"
    out_cfg = Path(str(args.out_cfg or "").strip() or str(default_out)).resolve()
    _write_json(out_cfg, locked)

    manifest = {
        "ts_ms": _now_ms(),
        "output_dir": out_root.as_posix(),
        "screening_report": str(Path(rep_path).resolve()).replace("\\", "/"),
        "priors_json": str(Path(priors_path).resolve()).replace("\\", "/") if priors_path else "",
        "base_cfg": str(Path(str(args.base_cfg)).resolve()).replace("\\", "/"),
        "out_cfg": out_cfg.as_posix(),
        "locked_params": locked.get("locked_params"),
    }
    _write_json(out_root / "plan_gen" / "locked_cfgs" / "lock_manifest_latest.json", manifest)
    try:
        jl = out_root / "plan_gen" / "locked_cfgs" / "lock_events.jsonl"
        jl.parent.mkdir(parents=True, exist_ok=True)
        with jl.open("a", encoding="utf-8") as f:
            f.write(json.dumps(manifest, ensure_ascii=False) + "\n")
    except Exception:
        pass

    print(out_cfg.as_posix())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

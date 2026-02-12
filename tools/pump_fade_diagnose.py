from __future__ import annotations

import argparse
import csv
import json
import math
import os
import time
from collections import Counter, defaultdict
from pathlib import Path


def _now_ms() -> int:
    return int(time.time() * 1000)


def _read_json(path: Path) -> dict:
    if not path.exists() or not path.is_file():
        return {}
    try:
        obj = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return {}
    return obj if isinstance(obj, dict) else {}


def _to_f(x: object, default: float | None = None) -> float | None:
    if x is None:
        return default
    try:
        v = float(x)
    except Exception:
        return default
    if not math.isfinite(v):
        return default
    return float(v)


def _to_i(x: object, default: int = 0) -> int:
    try:
        return int(float(x))
    except Exception:
        return int(default)


def _load_csv(path: Path) -> list[dict]:
    if not path.exists() or not path.is_file():
        return []
    try:
        with path.open("r", encoding="utf-8", errors="ignore", newline="") as f:
            return list(csv.DictReader(f))
    except Exception:
        return []


def _find_matrix_row(matrix: list[dict], *, interval: str, universe: str, cost_bps_roundtrip: float) -> dict | None:
    for r in matrix or []:
        if not isinstance(r, dict):
            continue
        if str(r.get("interval", "") or "").strip() != str(interval).strip():
            continue
        if str(r.get("universe", "") or "").strip() != str(universe).strip():
            continue
        if abs((_to_f(r.get("cost_bps_roundtrip", 0.0), 0.0) or 0.0) - float(cost_bps_roundtrip)) > 1e-9:
            continue
        return r
    return None


def _fold_buckets(per_symbol: list[dict]) -> dict:
    fold_ret = defaultdict(list)
    for ps in per_symbol or []:
        if not isinstance(ps, dict):
            continue
        for fr in ps.get("folds", []) or []:
            if not isinstance(fr, dict):
                continue
            k = _to_i(fr.get("fold", None), -1)
            te = fr.get("test", {}) if isinstance(fr.get("test", {}), dict) else {}
            r = _to_f(te.get("Net ReturnPct", None), None)
            if k >= 0 and r is not None:
                fold_ret[k].append(float(r))
    out = []
    for k in sorted(fold_ret.keys()):
        xs = fold_ret[k]
        if not xs:
            continue
        out.append({"fold": int(k), "mean_return": float(sum(xs) / float(len(xs))), "n": int(len(xs))})
    return {"folds": out}


def _offenders(per_symbol: list[dict], *, topk: int = 12) -> dict:
    rows = []
    for ps in per_symbol or []:
        if not isinstance(ps, dict):
            continue
        sym = str(ps.get("symbol", "") or "").strip()
        summ = ps.get("summary", {}) if isinstance(ps.get("summary", {}), dict) else {}
        mr = (summ.get("test_mean_return", {}) or {}).get("mean", None)
        mpdd = summ.get("test_mean_pnl_to_dd", None)
        samples = _to_i(summ.get("test_samples", 0), 0)
        bars = _to_i(ps.get("bars", 0), 0)
        if not sym:
            continue
        rows.append(
            {
                "symbol": sym,
                "bars": int(bars),
                "test_samples": int(samples),
                "mean_return": _to_f(mr, None),
                "mean_pnl_to_dd": _to_f(mpdd, None),
            }
        )
    with_samples = [r for r in rows if int(r.get("test_samples", 0) or 0) > 0]
    low_ret = sorted(with_samples, key=lambda x: (x["mean_return"] is None, x.get("mean_return", 0.0)))[: int(topk)]
    low_pdd = sorted(with_samples, key=lambda x: (x["mean_pnl_to_dd"] is None, x.get("mean_pnl_to_dd", 0.0)))[: int(topk)]
    return {"lowest_mean_return": low_ret, "lowest_mean_pnl_to_dd": low_pdd, "symbols_with_samples": int(len(with_samples))}


def build_report(
    *,
    output_dir: str,
    cfg_path: str = "configs/pump_fade_gate_policy.json",
    report_interval: str = "4h",
    report_universe: str = "top_volume",
    report_cost_bps: float = 20.0,
) -> dict:
    out_root = Path(str(output_dir)).resolve()
    cfg = _read_json(Path(str(cfg_path)).resolve())

    candidates_csv = str(cfg.get("candidates_csv", "pump_fade_canary.csv") or "pump_fade_canary.csv")
    stability_matrix_json = str(cfg.get("stability_matrix_json", "pump_fade_stability_matrix.json") or "pump_fade_stability_matrix.json")
    stability_requirements = cfg.get("stability_requirements", [])
    stability_requirements = stability_requirements if isinstance(stability_requirements, list) else []

    cand_path = out_root / candidates_csv
    cand_rows = _load_csv(cand_path)
    eligible = []
    no_go_reason_counts = Counter()
    for r in cand_rows:
        if not isinstance(r, dict):
            continue
        sym = str(r.get("symbol", "") or "").strip()
        if not sym:
            continue
        is_el = _to_i(r.get("pump_fade_eligible", 0), 0) == 1
        if is_el:
            eligible.append(
                {
                    "symbol": sym,
                    "edge_score": _to_f(r.get("edge_score", None), None),
                    "pump_fade_score": _to_f(r.get("pump_fade_score", None), None),
                    "regime_risk_score": _to_f(r.get("regime_risk_score", None), None),
                    "funding_pay_rate": _to_f(r.get("funding_pay_rate", None), None),
                }
            )
        else:
            rs = str(r.get("pump_fade_no_go_reason", "") or "").strip()
            if rs:
                no_go_reason_counts[rs] += 1
    eligible.sort(key=lambda x: (x.get("edge_score") is None, -(x.get("edge_score") or 0.0)))

    matrix_path = out_root / stability_matrix_json
    matrix_rep = _read_json(matrix_path)
    matrix = matrix_rep.get("matrix", []) if isinstance(matrix_rep.get("matrix", []), list) else []

    missing_rows = []
    req_eval = []
    for req in stability_requirements:
        if not isinstance(req, dict):
            continue
        interval = str(req.get("interval", "") or "").strip()
        universe = str(req.get("universe", "") or "").strip()
        cost_bps = float(req.get("cost_bps_roundtrip", 0.0) or 0.0)
        row = _find_matrix_row(matrix, interval=interval, universe=universe, cost_bps_roundtrip=cost_bps)
        if row is None:
            missing_rows.append({"interval": interval, "universe": universe, "cost_bps_roundtrip": float(cost_bps)})
            continue
        agg = row.get("aggregate", {}) if isinstance(row.get("aggregate", {}), dict) else {}
        mean_ret = (agg.get("test_mean_return", {}) or {}).get("mean", None)
        mean_pdd = (agg.get("test_mean_pnl_to_dd", {}) or {}).get("mean", None)
        sym_ok = _to_i(agg.get("symbols_with_samples", 0), 0)
        req_eval.append(
            {
                "interval": interval,
                "universe": universe,
                "cost_bps_roundtrip": float(cost_bps),
                "symbols_with_samples": int(sym_ok),
                "mean_return": _to_f(mean_ret, None),
                "mean_pnl_to_dd": _to_f(mean_pdd, None),
                "thresholds": {
                    "min_symbols_with_samples": _to_i(req.get("min_symbols_with_samples", 0), 0),
                    "min_mean_return": _to_f(req.get("min_mean_return", 0.0), 0.0),
                    "min_mean_pnl_to_dd": _to_f(req.get("min_mean_pnl_to_dd", 0.0), 0.0),
                },
            }
        )

    focus_row = _find_matrix_row(
        matrix, interval=str(report_interval), universe=str(report_universe), cost_bps_roundtrip=float(report_cost_bps)
    )
    focus_agg = focus_row.get("aggregate", {}) if isinstance(focus_row, dict) else {}
    focus_per_symbol = focus_row.get("per_symbol", []) if isinstance(focus_row, dict) and isinstance(focus_row.get("per_symbol", []), list) else []
    symbol_samples = []
    for ps in focus_per_symbol[: min(10, len(focus_per_symbol))]:
        if not isinstance(ps, dict):
            continue
        summ = ps.get("summary", {}) if isinstance(ps.get("summary", {}), dict) else {}
        symbol_samples.append(
            {
                "symbol": str(ps.get("symbol", "") or "").strip(),
                "bars": _to_i(ps.get("bars", 0), 0),
                "test_samples": _to_i(summ.get("test_samples", 0), 0),
                "fold_rows": _to_i(len(ps.get("folds", []) or []), 0),
            }
        )

    cost_sensitivity = []
    focus_cost_levels = matrix_rep.get("inputs", {}) if isinstance(matrix_rep.get("inputs", {}), dict) else {}
    cost_levels = focus_cost_levels.get("cost_levels", []) if isinstance(focus_cost_levels.get("cost_levels", []), list) else []
    for c in cost_levels:
        c0 = _to_f(c, None)
        if c0 is None:
            continue
        row = _find_matrix_row(matrix, interval=str(report_interval), universe=str(report_universe), cost_bps_roundtrip=float(c0))
        if row is None:
            continue
        agg = row.get("aggregate", {}) if isinstance(row.get("aggregate", {}), dict) else {}
        cost_sensitivity.append(
            {
                "cost_bps_roundtrip": float(c0),
                "symbols_with_samples": _to_i(agg.get("symbols_with_samples", 0), 0),
                "mean_return": _to_f((agg.get("test_mean_return", {}) or {}).get("mean", None), None),
                "mean_abs_dd": _to_f((agg.get("test_mean_abs_dd", {}) or {}).get("mean", None), None),
                "mean_pnl_to_dd": _to_f((agg.get("test_mean_pnl_to_dd", {}) or {}).get("mean", None), None),
            }
        )

    return {
        "ts_ms": _now_ms(),
        "schema": "pump_fade_diagnose_v1",
        "output_dir": out_root.as_posix(),
        "inputs": {
            "cfg_path": str(Path(str(cfg_path)).resolve()).replace("\\", "/"),
            "candidates_csv": cand_path.as_posix(),
            "stability_matrix_json": matrix_path.as_posix(),
            "focus": {"interval": str(report_interval), "universe": str(report_universe), "cost_bps_roundtrip": float(report_cost_bps)},
        },
        "alignment_checks": {
            "stability_matrix_present": bool(matrix_path.exists()),
            "candidates_present": bool(cand_path.exists()),
            "missing_matrix_rows": missing_rows,
            "focus_row_present": bool(isinstance(focus_row, dict) and bool(focus_row)),
            "matrix_schema": str(matrix_rep.get("schema", "") or "") if isinstance(matrix_rep, dict) else "",
            "matrix_inputs": (matrix_rep.get("inputs", {}) if isinstance(matrix_rep.get("inputs", {}), dict) else {}),
            "symbol_samples": symbol_samples,
        },
        "requirements_eval": req_eval,
        "cost_sensitivity": cost_sensitivity,
        "focus": {
            "aggregate": focus_agg if isinstance(focus_agg, dict) else {},
            "fold_buckets": _fold_buckets(focus_per_symbol),
            "offenders": _offenders(focus_per_symbol),
        },
        "candidates": {
            "eligible_count": int(len(eligible)),
            "eligible_top": eligible[:20],
            "no_go_reason_counts_top": [{"reason": k, "count": int(v)} for k, v in no_go_reason_counts.most_common(15)],
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--cfg", default="configs/pump_fade_gate_policy.json")
    ap.add_argument("--interval", default="4h")
    ap.add_argument("--universe", default="top_volume")
    ap.add_argument("--cost-bps", type=float, default=20.0)
    ap.add_argument("--write-report", action="store_true")
    args = ap.parse_args()

    out = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    rep = build_report(
        output_dir=out,
        cfg_path=str(args.cfg),
        report_interval=str(args.interval),
        report_universe=str(args.universe),
        report_cost_bps=float(args.cost_bps),
    )
    if bool(args.write_report):
        p = Path(out).resolve() / "pump_fade_diagnose_report.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"WROTE {p.as_posix()}")
        return 0
    print(json.dumps(rep, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

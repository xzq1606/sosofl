from __future__ import annotations

import argparse
import csv
import json
import os
import time
from pathlib import Path


def _now_ms() -> int:
    return int(time.time() * 1000)


def _read_json(path: Path) -> dict:
    try:
        obj = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _load_cfg(path: str) -> dict:
    p = Path(str(path)).resolve()
    return _read_json(p) if p.exists() else {}


def _to_f(x: object, default: float = 0.0) -> float:
    try:
        return float(x)
    except Exception:
        return float(default)


def _to_i(x: object, default: int = 0) -> int:
    try:
        return int(float(x))
    except Exception:
        return int(default)


def _load_candidates_csv(path: Path) -> list[dict]:
    if not path.exists():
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
        if abs(_to_f(r.get("cost_bps_roundtrip", 0.0), 0.0) - float(cost_bps_roundtrip)) > 1e-9:
            continue
        return r
    return None


def build_report(output_dir: str, cfg_path: str = "configs/pump_fade_gate_policy.json") -> dict:
    out_root = Path(str(output_dir)).resolve()
    cfg = _load_cfg(cfg_path)

    require_candidates = bool(cfg.get("require_candidates", True))
    candidates_csv = str(cfg.get("candidates_csv", "pump_fade_canary.csv") or "pump_fade_canary.csv")
    min_eligible_symbols = int(cfg.get("min_eligible_symbols", 1) or 1)

    require_stability_matrix = bool(cfg.get("require_stability_matrix", False))
    stability_matrix_json = str(cfg.get("stability_matrix_json", "pump_fade_stability_matrix.json") or "pump_fade_stability_matrix.json")
    stability_requirements = cfg.get("stability_requirements", None)
    if not isinstance(stability_requirements, list):
        stability_requirements = []

    decision_weight_mult = cfg.get("decision_weight_mult", {}) if isinstance(cfg.get("decision_weight_mult", {}), dict) else {}
    go_weight_mult = float(decision_weight_mult.get("go", cfg.get("ok_weight_mult", 1.0)) or 1.0)
    caution_weight_mult = float(decision_weight_mult.get("caution", 0.5) or 0.5)
    no_go_weight_mult = float(decision_weight_mult.get("no_go", cfg.get("no_go_weight_mult", 0.0)) or 0.0)
    caution_min_eligible_symbols = cfg.get("caution_min_eligible_symbols", None)
    caution_min_eligible_symbols = int(caution_min_eligible_symbols) if caution_min_eligible_symbols is not None else None
    caution_funding_pay_rate_abs_gt = cfg.get("caution_funding_pay_rate_abs_gt", None)
    caution_funding_pay_rate_abs_gt = float(caution_funding_pay_rate_abs_gt) if caution_funding_pay_rate_abs_gt is not None else None

    reasons: list[str] = []
    caution_reasons: list[str] = []

    cand_path = out_root / candidates_csv
    cand_rows = _load_candidates_csv(cand_path)
    eligible = []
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
                    "edge_score": _to_f(r.get("edge_score", 0.0), 0.0),
                    "pump_fade_score": _to_f(r.get("pump_fade_score", 0.0), 0.0),
                    "regime_risk_score": _to_f(r.get("regime_risk_score", 0.0), 0.0),
                    "funding_pay_rate": _to_f(r.get("funding_pay_rate", 0.0), 0.0),
                    "no_go_reason": str(r.get("pump_fade_no_go_reason", "") or "").strip(),
                }
            )
    eligible.sort(key=lambda x: float(x.get("edge_score", 0.0) or 0.0), reverse=True)

    if require_candidates:
        if not cand_path.exists():
            reasons.append("missing_candidates_csv")
        if len(eligible) < max(0, int(min_eligible_symbols)):
            reasons.append(f"insufficient_eligible_symbols n={len(eligible)} need={int(min_eligible_symbols)}")
    if caution_min_eligible_symbols is not None and len(eligible) < int(caution_min_eligible_symbols):
        caution_reasons.append(f"caution_low_eligible_symbols n={len(eligible)} need={int(caution_min_eligible_symbols)}")
    if caution_funding_pay_rate_abs_gt is not None and eligible:
        m = max(abs(_to_f(x.get("funding_pay_rate", 0.0), 0.0)) for x in eligible[: min(20, len(eligible))])
        if float(m) > float(caution_funding_pay_rate_abs_gt):
            caution_reasons.append(f"caution_funding_pay_rate_abs_gt max={m:.8f} cap={float(caution_funding_pay_rate_abs_gt):.8f}")

    matrix_path = out_root / stability_matrix_json
    matrix_rep = _read_json(matrix_path) if matrix_path.exists() else {}
    matrix = matrix_rep.get("matrix", []) if isinstance(matrix_rep.get("matrix", []), list) else []
    matrix_checks = []

    if require_stability_matrix and not matrix_path.exists():
        reasons.append("missing_stability_matrix_json")

    if matrix_path.exists() and stability_requirements:
        for req in stability_requirements:
            if not isinstance(req, dict):
                continue
            interval = str(req.get("interval", "") or "").strip()
            universe = str(req.get("universe", "") or "").strip()
            cost_bps = float(req.get("cost_bps_roundtrip", 0.0) or 0.0)
            min_symbols_with_samples = int(req.get("min_symbols_with_samples", 1) or 1)
            min_mean_return = float(req.get("min_mean_return", 0.0) or 0.0)
            min_mean_pnl_to_dd = float(req.get("min_mean_pnl_to_dd", 0.0) or 0.0)
            caution_min_symbols_with_samples = req.get("caution_min_symbols_with_samples", None)
            caution_min_mean_return = req.get("caution_min_mean_return", None)
            caution_min_mean_pnl_to_dd = req.get("caution_min_mean_pnl_to_dd", None)
            caution_min_symbols_with_samples = int(caution_min_symbols_with_samples) if caution_min_symbols_with_samples is not None else None
            caution_min_mean_return = float(caution_min_mean_return) if caution_min_mean_return is not None else None
            caution_min_mean_pnl_to_dd = float(caution_min_mean_pnl_to_dd) if caution_min_mean_pnl_to_dd is not None else None

            row = _find_matrix_row(matrix, interval=interval, universe=universe, cost_bps_roundtrip=cost_bps)
            if row is None:
                reasons.append(f"missing_matrix_row interval={interval} universe={universe} cost={cost_bps}")
                matrix_checks.append({"interval": interval, "universe": universe, "cost_bps_roundtrip": cost_bps, "ok": False, "reason": "missing"})
                continue

            agg = row.get("aggregate", {}) if isinstance(row.get("aggregate", {}), dict) else {}
            sym_ok = _to_i(agg.get("symbols_with_samples", 0), 0)
            mean_ret = (agg.get("test_mean_return", {}) or {}).get("mean", None)
            mean_pdd = (agg.get("test_mean_pnl_to_dd", {}) or {}).get("mean", None)

            ok_row = True
            row_reasons = []
            if sym_ok < int(min_symbols_with_samples):
                ok_row = False
                row_reasons.append("min_symbols_with_samples")
            if mean_ret is None or float(mean_ret) < float(min_mean_return):
                ok_row = False
                row_reasons.append("min_mean_return")
            if mean_pdd is None or float(mean_pdd) < float(min_mean_pnl_to_dd):
                ok_row = False
                row_reasons.append("min_mean_pnl_to_dd")

            if not ok_row:
                reasons.append(f"stability_no_go interval={interval} universe={universe} cost={cost_bps} reason={';'.join(row_reasons)}")
            else:
                row_caution = []
                if caution_min_symbols_with_samples is not None and sym_ok < int(caution_min_symbols_with_samples):
                    row_caution.append("caution_min_symbols_with_samples")
                if caution_min_mean_return is not None and mean_ret is not None and float(mean_ret) < float(caution_min_mean_return):
                    row_caution.append("caution_min_mean_return")
                if caution_min_mean_pnl_to_dd is not None and mean_pdd is not None and float(mean_pdd) < float(caution_min_mean_pnl_to_dd):
                    row_caution.append("caution_min_mean_pnl_to_dd")
                if row_caution:
                    caution_reasons.append(f"caution_stability interval={interval} universe={universe} cost={cost_bps} reason={';'.join(row_caution)}")

            matrix_checks.append(
                {
                    "interval": interval,
                    "universe": universe,
                    "cost_bps_roundtrip": cost_bps,
                    "ok": bool(ok_row),
                    "symbols_with_samples": int(sym_ok),
                    "mean_return": mean_ret,
                    "mean_pnl_to_dd": mean_pdd,
                    "reasons": row_reasons,
                }
            )

    hard_ok = len(reasons) == 0
    tier = "NO_GO"
    weight_mult = float(no_go_weight_mult)
    if hard_ok:
        tier = "GO"
        weight_mult = float(go_weight_mult)
        if caution_reasons:
            tier = "CAUTION"
            weight_mult = float(caution_weight_mult)
    ok = tier != "NO_GO"
    all_reasons = list(reasons) + list(caution_reasons)

    return {
        "ts_ms": _now_ms(),
        "output_dir": out_root.as_posix(),
        "cfg_path": str(Path(str(cfg_path)).resolve()).replace("\\", "/"),
        "ok": bool(ok),
        "tier": tier,
        "reasons": all_reasons,
        "hard_reasons": reasons,
        "caution_reasons": caution_reasons,
        "decision_weight_mult": float(weight_mult),
        "inputs": {
            "require_candidates": bool(require_candidates),
            "candidates_csv": cand_path.as_posix(),
            "min_eligible_symbols": int(min_eligible_symbols),
            "require_stability_matrix": bool(require_stability_matrix),
            "stability_matrix_json": matrix_path.as_posix(),
            "stability_requirements": stability_requirements,
            "decision_weight_mult": {"go": float(go_weight_mult), "caution": float(caution_weight_mult), "no_go": float(no_go_weight_mult)},
            "no_go_weight_mult": float(no_go_weight_mult),
            "caution_min_eligible_symbols": caution_min_eligible_symbols,
            "caution_funding_pay_rate_abs_gt": caution_funding_pay_rate_abs_gt,
        },
        "candidates": {"present": bool(cand_path.exists()), "rows": int(len(cand_rows)), "eligible": int(len(eligible)), "eligible_top": eligible[:20]},
        "stability_matrix": {"present": bool(matrix_path.exists()), "checks": matrix_checks},
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--cfg", default="configs/pump_fade_gate_policy.json")
    ap.add_argument("--write-report", action="store_true")
    args = ap.parse_args()

    out = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    rep = build_report(out, str(args.cfg))
    if bool(args.write_report):
        p = Path(out) / "pump_fade_gate_report.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"WROTE {p.as_posix()}")
    else:
        print(json.dumps(rep, ensure_ascii=False))
    return 0 if bool(rep.get("ok", False)) else 2


if __name__ == "__main__":
    raise SystemExit(main())

from __future__ import annotations

import argparse
import csv
import json
import os
import time
from pathlib import Path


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
    except Exception:
        return {}
    return obj if isinstance(obj, dict) else {}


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


def _read_daily_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    try:
        rows = list(csv.DictReader(path.read_text(encoding="utf-8", errors="ignore").splitlines()))
    except Exception:
        return []
    out = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        date = str(r.get("date", "") or "").strip()
        if not date:
            continue
        net = _to_float(r.get("net_income", 0.0), 0.0) or 0.0
        out.append({"date": date, "net_income": float(net)})
    return out


def _max_drawdown_abs(pnls: list[float]) -> float:
    peak = 0.0
    equity = 0.0
    max_dd = 0.0
    for x in pnls:
        equity += float(x)
        peak = max(peak, equity)
        max_dd = max(max_dd, peak - equity)
    return float(max_dd)


def _compute_error_band_usdt(cost: dict) -> float | None:
    if not isinstance(cost, dict):
        return None
    trade_notional = None
    if isinstance(cost.get("inputs", {}), dict):
        trade_notional = _to_float((cost.get("inputs", {}) or {}).get("trade_notional_usdt", None), None)
    dev = cost.get("deviation", {}) if isinstance(cost.get("deviation", {}), dict) else {}
    fee_dev = _to_float(dev.get("fee_bps", None), None)
    slip_dev = _to_float(dev.get("adverse_slippage_bps_mean", None), None)
    if trade_notional is None or trade_notional <= 0:
        return None
    if fee_dev is None and slip_dev is None:
        return None
    fee_err = abs(float(fee_dev)) if fee_dev is not None else 0.0
    slip_err = abs(float(slip_dev)) if slip_dev is not None else 0.0
    return float(trade_notional) * (fee_err + slip_err) / 10000.0


def _suggest_attribution_threshold(abs_ratio: float | None) -> float | None:
    if abs_ratio is None:
        return None
    v = float(abs_ratio)
    if v <= 0:
        return None
    if v < 0.8:
        return None
    t = max(0.8, min(0.95, v - 0.05))
    return float(round(t, 3))


def _suggest_bps_threshold(x: float | None) -> float | None:
    if x is None:
        return None
    v = abs(float(x))
    if v <= 0:
        return None
    t = max(2.0, min(10.0, v * 1.5))
    return float(round(t, 3))


def build_report(
    output_dir: Path,
    *,
    window_days: int,
    min_days_covered: int,
    suggest_enable_explainability: bool,
) -> dict:
    out_root = Path(output_dir).resolve()
    now_ms = _now_ms()

    daily_path = out_root / "live_pnl_daily.csv"
    daily_rows = _read_daily_csv(daily_path)
    tail = daily_rows[-int(window_days) :] if int(window_days) > 0 else list(daily_rows)
    pnls = [float(r.get("net_income", 0.0) or 0.0) for r in tail]
    sum_net = float(sum(pnls))
    dd_abs = _max_drawdown_abs(pnls)
    latest_date = str(tail[-1].get("date", "") or "").strip() if tail else ""

    attr_path = out_root / "daily_attribution.json"
    attr = _read_json(attr_path)
    abs_ratio = None
    if isinstance(attr.get("coverage", {}), dict):
        abs_ratio = _to_float((attr.get("coverage", {}) or {}).get("abs_income_symbol_ratio", None), None)
    if str(attr.get("date", "") or "") != latest_date:
        abs_ratio = None

    cost_path = out_root / "cost_deviation_report.json"
    cost = _read_json(cost_path)
    cost_date = str(cost.get("date", "") or "").strip() or None if isinstance(cost.get("date", None), str) else None
    err_band = _compute_error_band_usdt(cost) if isinstance(cost, dict) else None
    dev = cost.get("deviation", {}) if isinstance(cost.get("deviation", {}), dict) else {}
    fee_bps_dev = _to_float(dev.get("fee_bps", None), None)
    slip_bps_dev = _to_float(dev.get("adverse_slippage_bps_mean", None), None)

    ok_data = True
    issues: list[str] = []
    if not tail:
        ok_data = False
        issues.append("missing_live_pnl_daily_csv")
    elif len(tail) < int(min_days_covered):
        ok_data = False
        issues.append(f"days_covered={len(tail)} need>={int(min_days_covered)}")

    recommend = {
        "version": 1,
        "window_days": int(window_days),
        "min_days_covered": int(min_days_covered),
        "min_sum_net_income": 0.0,
        "max_drawdown_abs": 999999999.0,
        "min_attribution_abs_income_symbol_ratio": None,
        "max_fee_bps_deviation": None,
        "max_slippage_bps_mean_deviation": None,
        "min_net_minus_error_band_usdt": None,
        "min_net_over_error_band_multiple": None,
        "require_cost_report_latest_date_match": True,
    }

    if bool(suggest_enable_explainability):
        recommend["min_attribution_abs_income_symbol_ratio"] = _suggest_attribution_threshold(abs_ratio)
        recommend["max_fee_bps_deviation"] = _suggest_bps_threshold(fee_bps_dev)
        recommend["max_slippage_bps_mean_deviation"] = _suggest_bps_threshold(slip_bps_dev)
        if err_band is not None and err_band > 0:
            recommend["min_net_minus_error_band_usdt"] = 0.0
            recommend["min_net_over_error_band_multiple"] = 1.0

    return {
        "schema": "m14_calibration_report_v1",
        "ts_ms": now_ms,
        "output_dir": out_root.as_posix(),
        "inputs": {
            "window_days": int(window_days),
            "min_days_covered": int(min_days_covered),
            "suggest_enable_explainability": bool(suggest_enable_explainability),
        },
        "facts": {
            "daily_path": daily_path.as_posix(),
            "days_covered": int(len(tail)),
            "latest_date": latest_date or None,
            "sum_net_income": float(sum_net),
            "max_drawdown_abs": float(dd_abs),
            "attribution": {"path": attr_path.as_posix(), "abs_income_symbol_ratio": abs_ratio},
            "cost_deviation": {
                "path": cost_path.as_posix(),
                "date": cost_date,
                "fee_bps_dev": fee_bps_dev,
                "slippage_bps_mean_dev": slip_bps_dev,
                "error_band_usdt": err_band,
            },
        },
        "ok_data": bool(ok_data),
        "issues": issues,
        "recommended_cfg": recommend,
    }


def _render_md(rep: dict) -> str:
    facts = rep.get("facts", {}) if isinstance(rep.get("facts", {}), dict) else {}
    attr = facts.get("attribution", {}) if isinstance(facts.get("attribution", {}), dict) else {}
    cost = facts.get("cost_deviation", {}) if isinstance(facts.get("cost_deviation", {}), dict) else {}
    cfg = rep.get("recommended_cfg", {}) if isinstance(rep.get("recommended_cfg", {}), dict) else {}

    lines = [
        "# M14 Calibration Evidence",
        "",
        f"- ts_ms: {rep.get('ts_ms')}",
        f"- output_dir: {rep.get('output_dir')}",
        f"- ok_data: {rep.get('ok_data')}",
        "",
        "## Facts",
        f"- daily_path: {facts.get('daily_path')}",
        f"- days_covered: {facts.get('days_covered')}",
        f"- latest_date: {facts.get('latest_date')}",
        f"- sum_net_income: {facts.get('sum_net_income')}",
        f"- max_drawdown_abs: {facts.get('max_drawdown_abs')}",
        "",
        "## Explainability Inputs",
        f"- attribution_abs_income_symbol_ratio: {attr.get('abs_income_symbol_ratio')} ({attr.get('path')})",
        f"- fee_bps_dev: {cost.get('fee_bps_dev')} / slippage_bps_mean_dev: {cost.get('slippage_bps_mean_dev')} ({cost.get('path')})",
        f"- error_band_usdt: {cost.get('error_band_usdt')} (cost_date={cost.get('date')})",
        "",
        "## Recommended m14_acceptance.json",
        "```json",
        json.dumps(cfg, ensure_ascii=False, indent=2),
        "```",
        "",
    ]
    issues = rep.get("issues", []) if isinstance(rep.get("issues", []), list) else []
    if issues:
        lines += ["## Issues", *[f"- {str(x)}" for x in issues], ""]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--window-days", type=int, default=7)
    ap.add_argument("--min-days-covered", type=int, default=3)
    ap.add_argument("--suggest-enable-explainability", action="store_true")
    ap.add_argument("--out-json", default="")
    ap.add_argument("--out-md", default="")
    ap.add_argument("--out-cfg", default="")
    args = ap.parse_args()

    output_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "") or "").strip() or "reports"
    out_root = Path(output_dir).resolve()

    rep = build_report(
        out_root,
        window_days=int(args.window_days),
        min_days_covered=int(args.min_days_covered),
        suggest_enable_explainability=bool(args.suggest_enable_explainability),
    )

    out_json = Path(str(args.out_json)).resolve() if str(args.out_json or "").strip() else (out_root / "m14_calibration_report.json")
    _write_json(out_json, rep)

    out_md = Path(str(args.out_md)).resolve() if str(args.out_md or "").strip() else (out_root / "m14_calibration_evidence.md")
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text(_render_md(rep), encoding="utf-8")

    if str(args.out_cfg or "").strip():
        p = Path(str(args.out_cfg)).resolve()
        _write_json(p, rep.get("recommended_cfg", {}) if isinstance(rep.get("recommended_cfg", {}), dict) else {})

    print(json.dumps({"ok": True, "report": out_json.as_posix(), "evidence": out_md.as_posix()}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


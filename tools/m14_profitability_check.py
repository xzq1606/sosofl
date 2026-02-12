import argparse
import csv
import json
import os
import time
from pathlib import Path


def _load_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _read_daily_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    try:
        text = path.read_text(encoding="utf-8").splitlines()
    except Exception:
        return []
    if not text:
        return []
    try:
        rows = list(csv.DictReader(text))
    except Exception:
        return []
    out = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        date = str(r.get("date", "") or "").strip()
        if not date:
            continue
        try:
            net = float(r.get("net_income", 0) or 0)
        except Exception:
            net = 0.0
        out.append({"date": date, "net_income": net})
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

def _to_float(x, default: float | None = None) -> float | None:
    if x is None:
        return default
    try:
        return float(x)
    except Exception:
        return default

def _iter_income_events(path: Path):
    if not path.exists():
        return
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                ln = (line or "").strip()
                if not ln:
                    continue
                try:
                    obj = json.loads(ln)
                except Exception:
                    continue
                if isinstance(obj, dict):
                    yield obj
    except Exception:
        return


def _utc_day_str_from_ms(ts_ms: int) -> str:
    try:
        t = time.gmtime(int(ts_ms) / 1000.0)
        return time.strftime("%Y-%m-%d", t)
    except Exception:
        return ""


def _sum_income_type_for_days(income_path: Path, *, days: set[str], income_type: str) -> tuple[float | None, int]:
    if not income_path.exists() or not days:
        return None, 0
    typ = str(income_type or "").strip().upper()
    if not typ:
        return None, 0
    s = 0.0
    n = 0
    for ev in _iter_income_events(income_path):
        if not isinstance(ev, dict):
            continue
        t = ev.get("time", None)
        try:
            ts_ms = int(float(t))
        except Exception:
            continue
        d = _utc_day_str_from_ms(ts_ms)
        if not d or d not in days:
            continue
        if str(ev.get("incomeType", "") or "").strip().upper() != typ:
            continue
        inc = _to_float(ev.get("income", None), None)
        if inc is None:
            continue
        s += float(inc)
        n += 1
    return float(s), int(n)


def main() -> int:

    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--cfg", default="")
    args = ap.parse_args()

    output_dir = args.output_dir or os.environ.get("OUTPUT_DIR", "reports")
    output_dir = str(output_dir or "reports").strip() or "reports"
    cfg_path = args.cfg or os.environ.get("M14_CFG", "").strip() or "configs/m14_acceptance.json"
    cfg = _load_json(Path(cfg_path))

    window_days = int(cfg.get("window_days", 7) or 7)
    min_days_covered = int(cfg.get("min_days_covered", max(1, window_days)) or max(1, window_days))
    min_sum_net_income = float(cfg.get("min_sum_net_income", 0.0) or 0.0)
    max_drawdown_abs = float(cfg.get("max_drawdown_abs", 1e18) or 1e18)
    min_attr_cov_abs = cfg.get("min_attribution_abs_income_symbol_ratio", None)
    min_attr_cov_abs = float(min_attr_cov_abs) if min_attr_cov_abs is not None else None
    max_fee_bps_dev = cfg.get("max_fee_bps_deviation", None)
    max_fee_bps_dev = float(max_fee_bps_dev) if max_fee_bps_dev is not None else None
    max_slip_bps_dev = cfg.get("max_slippage_bps_mean_deviation", None)
    max_slip_bps_dev = float(max_slip_bps_dev) if max_slip_bps_dev is not None else None
    min_net_minus_error_band = cfg.get("min_net_minus_error_band_usdt", None)
    min_net_minus_error_band = float(min_net_minus_error_band) if min_net_minus_error_band is not None else None
    min_net_over_error_band_mult = cfg.get("min_net_over_error_band_multiple", None)
    min_net_over_error_band_mult = float(min_net_over_error_band_mult) if min_net_over_error_band_mult is not None else None
    require_cost_date_match = bool(cfg.get("require_cost_report_latest_date_match", False))
    min_sum_funding_usdt = cfg.get("min_sum_funding_usdt", None)
    min_sum_funding_usdt = float(min_sum_funding_usdt) if min_sum_funding_usdt is not None else None
    require_income_events_present = bool(cfg.get("require_income_events_present", False))

    daily_path = Path(output_dir) / "live_pnl_daily.csv"
    rows = _read_daily_csv(daily_path)
    now_ms = int(time.time() * 1000)
    out_path = Path(output_dir) / "m14_profitability_report.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    reasons: list[str] = []
    ok = True
    status = "PASS"

    if not rows:
        ok = False
        status = "FAIL"
        reasons.append(f"missing_or_empty_daily_csv:{daily_path.as_posix()}")
        report = {
            "ok": bool(ok),
            "status": status,
            "ts_ms": now_ms,
            "output_dir": str(Path(output_dir).resolve()).replace("\\", "/"),
            "cfg_path": str(cfg_path).replace("\\", "/"),
            "window_days": window_days,
            "min_days_covered": min_days_covered,
            "reasons": reasons,
        }
        out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return 2

    tail = rows[-window_days:] if window_days > 0 else rows
    if len(tail) < min_days_covered:
        ok = False
        status = "FAIL"
        reasons.append(f"days_covered={len(tail)} need>={min_days_covered} window_days={window_days}")

    pnls = [float(r.get("net_income", 0.0) or 0.0) for r in tail]
    sum_net = float(sum(pnls))
    dd_abs = _max_drawdown_abs(pnls)

    latest_date = str(tail[-1].get("date", "") or "").strip()
    window_days_set = set(str(r.get("date", "") or "").strip() for r in tail if str(r.get("date", "") or "").strip())

    income_path = Path(output_dir) / "income_events.jsonl"
    funding_sum = None
    funding_rows = 0
    fees_sum = None
    fees_rows = 0
    if min_sum_funding_usdt is not None or require_income_events_present:
        funding_sum, funding_rows = _sum_income_type_for_days(income_path, days=window_days_set, income_type="FUNDING_FEE")
        fees_sum, fees_rows = _sum_income_type_for_days(income_path, days=window_days_set, income_type="COMMISSION")
        if require_income_events_present and (funding_sum is None):
            ok = False
            status = "FAIL"
            reasons.append(f"missing_income_events:{income_path.as_posix()}")
    attr_path = Path(output_dir) / "daily_attribution.json"
    attr = _load_json(attr_path)
    attr_cov_abs = None
    attr_cov_abs = None
    if isinstance(attr.get("coverage", {}), dict):
        attr_cov_abs = attr.get("coverage", {}).get("abs_income_symbol_ratio", None)
    if isinstance(attr.get("date", ""), str) and str(attr.get("date", "") or "") != latest_date:
        attr_cov_abs = None

    cost_path = Path(output_dir) / "cost_deviation_report.json"
    cost = _load_json(cost_path)
    fee_bps_dev = None
    slip_bps_dev = None
    cost_date = None
    error_band_usdt = None
    if isinstance(cost.get("deviation", {}), dict):
        fee_bps_dev = cost.get("deviation", {}).get("fee_bps", None)
        slip_bps_dev = cost.get("deviation", {}).get("adverse_slippage_bps_mean", None)
    if isinstance(cost.get("date", None), str):
        cost_date = str(cost.get("date", "") or "").strip() or None
    if (min_net_minus_error_band is not None) or (min_net_over_error_band_mult is not None) or require_cost_date_match:
        if require_cost_date_match and cost_date and latest_date and (cost_date != latest_date):
            ok = False
            status = "FAIL"
            reasons.append(f"cost_report_date_mismatch:{cost_date}!={latest_date}")
        trade_notional = None
        if isinstance(cost.get("inputs", {}), dict):
            trade_notional = _to_float((cost.get("inputs", {}) or {}).get("trade_notional_usdt", None), None)
        fee_dev = _to_float(fee_bps_dev, None)
        slip_dev = _to_float(slip_bps_dev, None)
        if trade_notional is not None and trade_notional > 0 and (fee_dev is not None or slip_dev is not None):
            fee_err = abs(float(fee_dev)) if fee_dev is not None else 0.0
            slip_err = abs(float(slip_dev)) if slip_dev is not None else 0.0
            error_band_usdt = float(trade_notional) * (fee_err + slip_err) / 10000.0

    report = {
        "ok": bool(ok),
        "status": status,
        "ts_ms": now_ms,
        "window_days": window_days,
        "days_covered": len(tail),
        "sum_net_income": sum_net,
        "max_drawdown_abs": dd_abs,
        "daily_path": daily_path.as_posix(),
        "latest_date": latest_date,
        "income": {
            "path": income_path.as_posix(),
            "funding_sum_usdt": funding_sum,
            "funding_rows": int(funding_rows),
            "fees_sum_usdt": fees_sum,
            "fees_rows": int(fees_rows),
            "min_sum_funding_usdt": min_sum_funding_usdt,
            "require_income_events_present": bool(require_income_events_present),
        },
        "attribution": {"path": attr_path.as_posix(), "abs_income_symbol_ratio": attr_cov_abs, "min_required": min_attr_cov_abs},
        "cost_deviation": {"path": cost_path.as_posix(), "fee_bps_dev": fee_bps_dev, "slippage_bps_mean_dev": slip_bps_dev, "max_fee_bps_dev": max_fee_bps_dev, "max_slip_bps_dev": max_slip_bps_dev},
        "profit_over_error_band": {"error_band_usdt": error_band_usdt, "min_net_minus_error_band_usdt": min_net_minus_error_band, "min_net_over_error_band_multiple": min_net_over_error_band_mult, "require_cost_report_latest_date_match": require_cost_date_match, "cost_report_date": cost_date},
        "cfg_path": str(cfg_path).replace("\\", "/"),
        "reasons": reasons,
    }
    if ok and sum_net < min_sum_net_income:
        ok = False
        status = "FAIL"
        reasons.append(f"sum_net_income={sum_net} need>={min_sum_net_income}")
    if ok and dd_abs > max_drawdown_abs:
        ok = False
        status = "FAIL"
        reasons.append(f"max_drawdown_abs={dd_abs} cap={max_drawdown_abs}")
    if ok and min_attr_cov_abs is not None:
        if attr_cov_abs is None:
            ok = False
            status = "FAIL"
            reasons.append(f"missing_attribution_coverage_for_latest_date={latest_date}")
        elif float(attr_cov_abs) < float(min_attr_cov_abs):
            ok = False
            status = "FAIL"
            reasons.append(f"attribution_abs_income_symbol_ratio={attr_cov_abs} need>={min_attr_cov_abs}")
    if ok and max_fee_bps_dev is not None and fee_bps_dev is not None:
        if abs(float(fee_bps_dev)) > float(max_fee_bps_dev):
            ok = False
            status = "FAIL"
            reasons.append(f"fee_bps_dev={fee_bps_dev} cap_abs={max_fee_bps_dev}")
    if ok and max_slip_bps_dev is not None and slip_bps_dev is not None:
        if abs(float(slip_bps_dev)) > float(max_slip_bps_dev):
            ok = False
            status = "FAIL"
            reasons.append(f"slippage_bps_mean_dev={slip_bps_dev} cap_abs={max_slip_bps_dev}")
    if ok and min_net_minus_error_band is not None:
        if error_band_usdt is None:
            ok = False
            status = "FAIL"
            reasons.append("missing_error_band_usdt")
        elif float(sum_net) - float(error_band_usdt) < float(min_net_minus_error_band):
            ok = False
            status = "FAIL"
            reasons.append(
                f"net_minus_error_band={(float(sum_net)-float(error_band_usdt))} need>={min_net_minus_error_band} (net={sum_net} error_band={error_band_usdt})"
            )
    if ok and min_net_over_error_band_mult is not None:
        if error_band_usdt is None:
            ok = False
            status = "FAIL"
            reasons.append("missing_error_band_usdt")
        elif float(error_band_usdt) <= 0:
            ok = False
            status = "FAIL"
            reasons.append(f"invalid_error_band_usdt={error_band_usdt}")
        elif float(sum_net) < float(min_net_over_error_band_mult) * float(error_band_usdt):
            ok = False
            status = "FAIL"
            reasons.append(
                f"sum_net_income={sum_net} need>={float(min_net_over_error_band_mult)*float(error_band_usdt)} (multiple={min_net_over_error_band_mult} error_band={error_band_usdt})"
            )

    if ok and min_sum_funding_usdt is not None:
        if funding_sum is None:
            ok = False
            status = "FAIL"
            reasons.append("missing_funding_sum")
        elif float(funding_sum) < float(min_sum_funding_usdt):
            ok = False
            status = "FAIL"
            reasons.append(f"funding_sum_usdt={float(funding_sum)} need>={float(min_sum_funding_usdt)}")

    report["ok"] = bool(ok)
    report["status"] = status
    report["reasons"] = reasons
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if not ok:
        return 2
    print("M14_PROFITABILITY PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

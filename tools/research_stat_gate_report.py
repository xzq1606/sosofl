from __future__ import annotations

import argparse
import json
import math
import os
import time
import itertools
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


def _safe_float(x: object, default: float | None = None) -> float | None:
    if x is None:
        return default
    try:
        return float(x)
    except Exception:
        return default


def _mean(xs: list[float]) -> float | None:
    ys = [float(x) for x in xs if x is not None and math.isfinite(float(x))]
    if not ys:
        return None
    return float(sum(ys)) / float(len(ys))


def _std(xs: list[float]) -> float | None:
    ys = [float(x) for x in xs if x is not None and math.isfinite(float(x))]
    if len(ys) < 2:
        return None
    mu = float(sum(ys)) / float(len(ys))
    var = float(sum((x - mu) ** 2 for x in ys)) / float(len(ys) - 1)
    return float(math.sqrt(max(0.0, var)))


def _quantile(xs: list[float], q: float) -> float | None:
    ys = sorted([float(x) for x in xs if x is not None and math.isfinite(float(x))])
    if not ys:
        return None
    q = max(0.0, min(1.0, float(q)))
    if len(ys) == 1:
        return float(ys[0])
    pos = (len(ys) - 1) * q
    lo = int(pos)
    hi = min(len(ys) - 1, lo + 1)
    if hi == lo:
        return float(ys[lo])
    w = float(pos - lo)
    return float(ys[lo] * (1.0 - w) + ys[hi] * w)


def _norm_cdf(z: float) -> float:
    return 0.5 * (1.0 + math.erf(float(z) / math.sqrt(2.0)))


def _inv_norm_cdf(p: float) -> float | None:
    pp = float(p)
    if not (0.0 < pp < 1.0):
        return None
    a = [
        -3.969683028665376e01,
        2.209460984245205e02,
        -2.759285104469687e02,
        1.383577518672690e02,
        -3.066479806614716e01,
        2.506628277459239e00,
    ]
    b = [
        -5.447609879822406e01,
        1.615858368580409e02,
        -1.556989798598866e02,
        6.680131188771972e01,
        -1.328068155288572e01,
    ]
    c = [
        -7.784894002430293e-03,
        -3.223964580411365e-01,
        -2.400758277161838e00,
        -2.549732539343734e00,
        4.374664141464968e00,
        2.938163982698783e00,
    ]
    d = [
        7.784695709041462e-03,
        3.224671290700398e-01,
        2.445134137142996e00,
        3.754408661907416e00,
    ]
    plow = 0.02425
    phigh = 1.0 - plow
    if pp < plow:
        q = math.sqrt(-2.0 * math.log(pp))
        num = (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5])
        den = ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)
        return float(num / den)
    if pp > phigh:
        q = math.sqrt(-2.0 * math.log(1.0 - pp))
        num = (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5])
        den = ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)
        return float(-(num / den))
    q = pp - 0.5
    r = q * q
    num = (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q
    den = (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1.0)
    return float(num / den)


def _estimate_n_obs(screening: dict) -> int | None:
    uni = screening.get("universe", {}) if isinstance(screening.get("universe", {}), dict) else {}
    days = int(uni.get("days", 0) or 0)
    interval = str(uni.get("interval", "") or "").strip().lower()
    if days <= 0:
        return None
    if interval.endswith("h"):
        return int(days * 24)
    return int(days)

def _effective_n(n: int, rho1: float | None) -> int | None:
    if n <= 0:
        return None
    if rho1 is None:
        return int(n)
    r = max(-0.99, min(0.99, float(rho1)))
    ne = float(n) * (1.0 - r) / (1.0 + r)
    return int(max(10.0, min(float(n), ne)))


def _psr_prob(sr: float, sr0: float, *, n: int, skew: float | None, kurtosis: float | None, rho1: float | None) -> float | None:
    ne = _effective_n(int(n), rho1)
    if ne is None or ne < 20:
        return None
    g3 = float(skew) if skew is not None and math.isfinite(float(skew)) else 0.0
    g4 = float(kurtosis) if kurtosis is not None and math.isfinite(float(kurtosis)) else 3.0
    denom = 1.0 - float(g3) * float(sr) + (float(g4) - 1.0) * (float(sr) ** 2) / 4.0
    denom = float(max(1e-12, denom))
    z = (float(sr) - float(sr0)) * math.sqrt(float(ne - 1)) / math.sqrt(float(denom))
    return float(_norm_cdf(float(z)))


def _sharpe_from_returns(returns: list[float], ann_factor: float) -> float:
    xs = [float(x) for x in returns if x is not None and math.isfinite(float(x))]
    if len(xs) < 20:
        return 0.0
    mu = float(sum(xs)) / float(len(xs))
    var = float(sum((x - mu) ** 2 for x in xs)) / float(max(1, len(xs) - 1))
    sd = float(math.sqrt(max(0.0, var)))
    if sd <= 1e-12:
        return 0.0
    return float(mu / sd) * float(math.sqrt(float(ann_factor)))


def _split_into_groups(xs: list[float], n_groups: int) -> list[list[float]]:
    ys = [float(x) for x in xs if x is not None and math.isfinite(float(x))]
    n = len(ys)
    g = int(max(2, n_groups))
    if n < g * 50:
        return []
    size = n // g
    out = []
    for i in range(g):
        a = i * size
        b = (i + 1) * size if i < g - 1 else n
        out.append(ys[a:b])
    return out


def _pbo_cscv(trials: list[dict], *, bars_per_year: float, n_groups: int = 8, k_is: int = 4, embargo_bars: int = 0) -> dict:
    g = int(max(2, n_groups))
    k = int(max(1, min(int(k_is), g - 1)))
    combos = list(itertools.combinations(range(g), k))
    below_med = 0
    total = 0
    for comb in combos:
        oos = [i for i in range(g) if i not in comb]
        is_scores = []
        oos_scores = []
        for tr in trials:
            rt = tr.get("returns_tail", None)
            if not isinstance(rt, list):
                is_scores.append(float("-inf"))
                oos_scores.append(float("-inf"))
                continue
            groups = _split_into_groups(rt, g)
            if not groups:
                is_scores.append(float("-inf"))
                oos_scores.append(float("-inf"))
                continue
            def _merge(idx: list[int]) -> list[float]:
                xs = []
                for j in idx:
                    seg = groups[j]
                    if embargo_bars > 0 and len(seg) > 2 * embargo_bars:
                        seg = seg[embargo_bars:-embargo_bars]
                    xs += seg
                return xs
            is_ret = _merge(list(comb))
            oos_ret = _merge(list(oos))
            is_scores.append(_sharpe_from_returns(is_ret, float(bars_per_year)))
            oos_scores.append(_sharpe_from_returns(oos_ret, float(bars_per_year)))
        best_idx = max(range(len(trials)), key=lambda i: float(is_scores[i]))
        selected_oos = float(oos_scores[best_idx])
        ranks = sorted(float(x) for x in oos_scores)
        med = ranks[len(ranks) // 2]
        total += 1
        if selected_oos < med:
            below_med += 1
    pbo = float(below_med) / float(max(1, total))
    return {"ok": True, "n_groups": g, "k_is": k, "combos": int(total), "embargo_bars": int(embargo_bars), "pbo": float(pbo)}


def build_report(
    output_dir: str,
    *,
    sr0: float = 0.0,
    min_psr_prob: float = 0.6,
    min_dsr_prob: float = 0.6,
    max_pbo: float = 0.6,
    n_groups: int = 8,
    k_is: int = 4,
    embargo_bars: int = 0,
) -> dict:
    out_root = Path(str(output_dir)).resolve()
    db = _read_json(out_root / "decision_bundle.json")
    stage = str(db.get("stage", "") or "").strip().upper() if isinstance(db, dict) else ""
    is_testnet = stage == "TESTNET" or str(os.environ.get("BINANCE_TESTNET", "") or "").strip() in {"1", "TRUE", "YES", "Y"}
    screening = _read_json(out_root / "strategy_screening_report.json")
    trials_rep = _read_json(out_root / "strategy_trials" / "strategy_trials_report.json")
    trials = trials_rep.get("trials", []) if isinstance(trials_rep.get("trials", []), list) else []
    trials = [t for t in trials if isinstance(t, dict)]
    bars_per_year = float(trials_rep.get("bars_per_year", 24.0 * 365.0) or 24.0 * 365.0) if isinstance(trials_rep, dict) else None

    global_top = screening.get("global_top", []) if isinstance(screening.get("global_top", []), list) else []
    rows = [x for x in global_top if isinstance(x, dict)]
    sharpe_series = []
    ann_series = []
    if trials:
        sharpe_series = [float(_safe_float(t.get("sharpe", None), 0.0) or 0.0) for t in trials]
    else:
        sharpe_series = [float(_safe_float(x.get("sharpe_avg", None), 0.0) or 0.0) for x in rows]
        ann_series = [float(_safe_float(x.get("ann_log_return", None), 0.0) or 0.0) for x in rows]

    n_trials = int(len(sharpe_series))
    n_obs_est = _estimate_n_obs(screening)

    best = trials[0] if trials else (rows[0] if rows else {})
    sr_best = _safe_float(best.get("sharpe", None) if trials else best.get("sharpe_avg", None), None)
    n_obs_best = int(best.get("bars", 0) or 0) if trials else (int(n_obs_est) if n_obs_est is not None else 0)
    moments = best.get("moments", {}) if trials and isinstance(best.get("moments", {}), dict) else {}
    psr_prob = _psr_prob(
        float(sr_best or 0.0),
        float(sr0),
        n=int(n_obs_best or 0),
        skew=_safe_float(moments.get("skew", None), None),
        kurtosis=_safe_float(moments.get("kurtosis", None), None),
        rho1=_safe_float(moments.get("autocorr1", None), None),
    )

    sharpe_med = _quantile(sharpe_series, 0.5) if sharpe_series else None
    sharpe_std = _std(sharpe_series) if sharpe_series else None

    sr_star = None
    dsr_prob = None
    if sr_best is not None and sharpe_med is not None and sharpe_std is not None and n_trials >= 2:
        z = _inv_norm_cdf(1.0 - (1.0 / float(max(2, n_trials))))
        if z is not None:
            sr_star = float(sharpe_med) + float(sharpe_std) * float(z)
            dsr_prob = _psr_prob(
                float(sr_best),
                float(sr_star),
                n=int(n_obs_best or 0),
                skew=_safe_float(moments.get("skew", None), None),
                kurtosis=_safe_float(moments.get("kurtosis", None), None),
                rho1=_safe_float(moments.get("autocorr1", None), None),
            )

    pbo = None
    pbo_detail = None
    if trials and bars_per_year is not None and any(isinstance(t.get("returns_tail", None), list) for t in trials):
        pbo_detail = _pbo_cscv(trials, bars_per_year=float(bars_per_year), n_groups=int(n_groups), k_is=int(k_is), embargo_bars=int(embargo_bars))
        if isinstance(pbo_detail, dict) and pbo_detail.get("ok"):
            pbo = float(pbo_detail.get("pbo", 0.0) or 0.0)
    elif ann_series:
        neg = sum(1 for x in ann_series if float(x) < 0.0)
        pbo = float(neg) / float(len(ann_series))

    reasons: list[str] = []
    warnings: list[str] = []
    if (not rows) and (not trials):
        if is_testnet:
            warnings.append("missing_strategy_screening_report_or_trials")
        else:
            reasons.append("missing_strategy_screening_report_or_trials")
    if psr_prob is None:
        warnings.append("psr_unavailable")
    elif float(psr_prob) < float(min_psr_prob):
        if is_testnet and n_trials < 2:
            warnings.append(f"psr_prob={float(psr_prob):.4f} need>={float(min_psr_prob):.4f}")
        else:
            reasons.append(f"psr_prob={float(psr_prob):.4f} need>={float(min_psr_prob):.4f}")
    if dsr_prob is None:
        warnings.append("dsr_unavailable")
    elif float(dsr_prob) < float(min_dsr_prob):
        if is_testnet and n_trials < 2:
            warnings.append(f"dsr_prob={float(dsr_prob):.4f} need>={float(min_dsr_prob):.4f}")
        else:
            reasons.append(f"dsr_prob={float(dsr_prob):.4f} need>={float(min_dsr_prob):.4f}")
    if pbo is None:
        warnings.append("pbo_unavailable")
    elif float(pbo) > float(max_pbo):
        warnings.append(f"pbo={float(pbo):.4f} cap={float(max_pbo):.4f}")

    status = "PASS"
    if reasons:
        status = "FAIL"
    elif warnings:
        status = "WARN"

    suggested_actions: list[dict] = []
    if status == "FAIL" and not is_testnet:
        suggested_actions.append({"action": "HOLD_UPGRADE", "reason": "research_stat_gate_fail"})
    elif status == "WARN" and not is_testnet:
        suggested_actions.append({"action": "HOLD_UPGRADE", "reason": "research_stat_gate_warn"})

    return {
        "schema": "research_stat_gate_report_v2",
        "ts_ms": _now_ms(),
        "output_dir": out_root.as_posix(),
        "inputs": {
            "sr0": float(sr0),
            "min_psr_prob": float(min_psr_prob),
            "min_dsr_prob": float(min_dsr_prob),
            "max_pbo": float(max_pbo),
            "n_groups": int(n_groups),
            "k_is": int(k_is),
            "embargo_bars": int(embargo_bars),
        },
        "status": status,
        "ok": status in {"PASS", "WARN"},
        "reasons": reasons,
        "warnings": warnings,
        "suggested_actions": suggested_actions,
        "metrics": {
            "n_trials": int(n_trials),
            "n_obs_est": int(n_obs_est) if n_obs_est is not None else None,
            "sharpe_best": sr_best,
            "sharpe_median": sharpe_med,
            "sharpe_std": sharpe_std,
            "sharpe_star": sr_star,
            "psr_prob": psr_prob,
            "dsr_prob": dsr_prob,
            "pbo": pbo,
            "pbo_detail": pbo_detail,
        },
        "limitations": [
            "PSR/DSR depends on trial return moments and effective sample size; low bars may make it unavailable.",
            "PBO is computed via CSCV on returns_tail when available; otherwise it falls back to a weak proxy.",
            "n_obs_est is inferred from (universe.days, interval); true sample size can differ by missing bars.",
        ],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--sr0", type=float, default=0.0)
    ap.add_argument("--min-psr-prob", type=float, default=0.6)
    ap.add_argument("--min-dsr-prob", type=float, default=0.6)
    ap.add_argument("--max-pbo", type=float, default=0.6)
    ap.add_argument("--n-groups", type=int, default=8)
    ap.add_argument("--k-is", type=int, default=4)
    ap.add_argument("--embargo-bars", type=int, default=0)
    ap.add_argument("--write-report", action="store_true")
    args = ap.parse_args()

    out_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    rep = build_report(
        out_dir,
        sr0=float(args.sr0),
        min_psr_prob=float(args.min_psr_prob),
        min_dsr_prob=float(args.min_dsr_prob),
        max_pbo=float(args.max_pbo),
        n_groups=int(args.n_groups),
        k_is=int(args.k_is),
        embargo_bars=int(args.embargo_bars),
    )
    if bool(args.write_report):
        _write_json(Path(out_dir).resolve() / "research_stat_gate_report.json", rep)
    print(json.dumps(rep, ensure_ascii=False))
    return 0 if bool(rep.get("ok", False)) else 2


if __name__ == "__main__":
    raise SystemExit(main())

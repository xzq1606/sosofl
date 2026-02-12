from __future__ import annotations

import argparse
import csv
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path


def _now_ms() -> int:
    return int(time.time() * 1000)


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""


def _read_json(path: Path) -> dict:
    try:
        obj = json.loads(_read_text(path))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _safe_float(x: object, default: float = 0.0) -> float:
    try:
        return float(x)
    except Exception:
        return float(default)


def _parse_date_from_filename(name: str) -> str:
    s = str(name or "")
    parts = s.split("_")
    for p in reversed(parts):
        p = "".join(ch for ch in p if ch.isdigit())
        if len(p) == 8:
            return p
    return ""


def _read_pnl_daily(root: Path) -> dict[str, float]:
    p = root / "live_pnl_daily.csv"
    if not p.exists():
        return {}
    try:
        with p.open("r", encoding="utf-8", newline="") as f:
            rd = csv.DictReader(f)
            out: dict[str, float] = {}
            for r in rd:
                if not isinstance(r, dict):
                    continue
                d = str(r.get("date", "") or "").strip().replace("-", "")
                if len(d) != 8:
                    continue
                out[d] = _safe_float(r.get("net_income", 0.0), 0.0)
            return out
    except Exception:
        return {}


@dataclass(frozen=True)
class _OneDay:
    date: str
    strategy: str
    selected: int
    overlay_in_window: int
    gating_pass: int
    enhance_count: int
    weighted_multiplier: float | None
    pnl_net_income: float | None


def _summarize_detail(path: Path, *, strategy: str, pnl_by_date: dict[str, float]) -> _OneDay | None:
    obj = _read_json(path)
    if not obj:
        return None
    date = str(obj.get("date", "") or "").strip()
    if not date:
        date = _parse_date_from_filename(path.name)
    date = date.replace("-", "")
    if len(date) != 8:
        return None

    weights = obj.get("weights", {}) if isinstance(obj.get("weights", {}), dict) else {}
    universe = obj.get("universe", []) if isinstance(obj.get("universe", []), list) else []
    selected_set = set(str(s or "").strip() for s in (obj.get("selected", []) if isinstance(obj.get("selected", []), list) else []))
    if not selected_set and isinstance(weights, dict):
        selected_set = set(str(k or "").strip() for k in weights.keys())

    selected = 0
    overlay_in_window = 0
    gating_pass = 0
    enhance_count = 0
    wsum = 0.0
    wmult = 0.0

    by_symbol: dict[str, dict] = {}
    for r in universe:
        if not isinstance(r, dict):
            continue
        sym = str(r.get("symbol", "") or "").strip()
        if sym:
            by_symbol[sym] = r

    for sym in selected_set:
        if not sym:
            continue
        selected += 1
        r = by_symbol.get(sym, {})
        ov = r.get("overlay", {}) if isinstance(r.get("overlay", {}), dict) else {}
        in_window = bool(ov.get("in_window", False))
        passed = bool(((ov.get("gating") or {}) if isinstance(ov.get("gating"), dict) else {}).get("passed", True))
        mult = _safe_float(ov.get("symbol_multiplier", r.get("multiplier", 1.0)), 1.0)
        w = _safe_float(weights.get(sym, 0.0), 0.0)
        if w > 0:
            wsum += float(w)
            wmult += float(w) * float(mult)
        if in_window:
            overlay_in_window += 1
        if passed:
            gating_pass += 1
        if float(mult) > 1.0 + 1e-12:
            enhance_count += 1

    weighted_multiplier = (float(wmult) / float(wsum)) if wsum > 0 else None
    pnl = pnl_by_date.get(date, None)
    return _OneDay(
        date=str(date),
        strategy=str(strategy),
        selected=int(selected),
        overlay_in_window=int(overlay_in_window),
        gating_pass=int(gating_pass),
        enhance_count=int(enhance_count),
        weighted_multiplier=float(weighted_multiplier) if weighted_multiplier is not None else None,
        pnl_net_income=float(pnl) if pnl is not None else None,
    )


def build_report(output_dir: str, *, lookback_days: int) -> dict:
    root = Path(str(output_dir)).resolve()
    pnl_by_date = _read_pnl_daily(root)

    cands = []
    cands += list(root.glob("trendshort_expiry_overlay_plan_detail_*.json"))
    cands += list(root.glob("directional_short_perp_plan_detail_*.json"))
    cands = sorted(cands, key=lambda p: p.name)

    rows: list[_OneDay] = []
    for p in cands[-max(1, int(lookback_days)) :]:
        strat = "trendshort_expiry_overlay" if "trendshort_expiry_overlay" in p.name else "directional_short_perp"
        it = _summarize_detail(p, strategy=strat, pnl_by_date=pnl_by_date)
        if it is not None:
            rows.append(it)

    def active_flag(r: _OneDay) -> bool:
        if r.weighted_multiplier is None:
            return False
        return (r.overlay_in_window > 0) or (float(r.weighted_multiplier) != 1.0)

    active = [r for r in rows if active_flag(r)]
    inactive = [r for r in rows if not active_flag(r)]

    def mean_pnl(xs: list[_OneDay]) -> float | None:
        vs = [float(r.pnl_net_income) for r in xs if r.pnl_net_income is not None]
        if not vs:
            return None
        return float(sum(vs) / float(len(vs)))

    recs: list[str] = []
    pass_rates = []
    for r in rows:
        if r.selected > 0:
            pass_rates.append(float(r.gating_pass) / float(r.selected))
    if pass_rates:
        avg_pass = float(sum(pass_rates) / float(len(pass_rates)))
        if avg_pass > 0.95:
            recs.append("gating过于宽松，建议提高触发阈值或改用all逻辑")
        elif avg_pass < 0.05:
            recs.append("gating过于严格，建议降低阈值或改用any逻辑")

    return {
        "ts_ms": _now_ms(),
        "output_dir": root.as_posix(),
        "lookback_days": int(lookback_days),
        "rows": [
            {
                "date": r.date,
                "strategy": r.strategy,
                "selected": r.selected,
                "overlay_in_window": r.overlay_in_window,
                "gating_pass": r.gating_pass,
                "enhance_count": r.enhance_count,
                "weighted_multiplier": r.weighted_multiplier,
                "pnl_net_income": r.pnl_net_income,
            }
            for r in rows
        ],
        "summary": {
            "days": int(len(rows)),
            "overlay_active_days": int(len(active)),
            "overlay_inactive_days": int(len(inactive)),
            "mean_pnl_active": mean_pnl(active),
            "mean_pnl_inactive": mean_pnl(inactive),
        },
        "recommendations": recs,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--lookback-days", type=int, default=30)
    ap.add_argument("--out-json", default="")
    args = ap.parse_args()

    out = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    rep = build_report(out, lookback_days=int(args.lookback_days))
    p = Path(str(args.out_json)).resolve() if str(args.out_json or "").strip() else (Path(out) / "options_expiry_overlay_calibration_report.json")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"WROTE {p.as_posix()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


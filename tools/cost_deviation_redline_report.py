from __future__ import annotations

import argparse
import json
import os
import time
from collections import deque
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


def _append_jsonl(path: Path, obj: dict) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(obj, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _safe_float(x: object, default: float = 0.0) -> float:
    try:
        return float(x)
    except Exception:
        return float(default)


def _quantile(xs: list[float], q: float) -> float | None:
    ys = sorted([float(x) for x in xs if x is not None and float(x) == float(x)])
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


def _median(xs: list[float]) -> float | None:
    return _quantile(xs, 0.5)


def _read_jsonl_tail(path: Path, limit: int) -> list[dict]:
    if int(limit) <= 0 or not path.exists():
        return []
    buf: deque[dict] = deque(maxlen=int(limit))
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                s = str(line).strip()
                if not s:
                    continue
                try:
                    obj = json.loads(s)
                except Exception:
                    continue
                if isinstance(obj, dict):
                    buf.append(obj)
    except Exception:
        return []
    return list(buf)


def build_report(output_dir: str, cfg_path: str) -> dict:
    out_root = Path(str(output_dir)).resolve()
    cfg = _read_json(Path(str(cfg_path)).resolve())
    lookback = int(cfg.get("lookback_days", 14) or 14)
    min_days = int(cfg.get("min_days", 5) or 5)

    tail_limit = max(2000, int(lookback) * 200)
    xs = _read_jsonl_tail(out_root / "cost_deviation_events.jsonl", tail_limit)
    by_date: dict[str, dict] = {}
    for ev in xs:
        d = str(ev.get("date_ymd", "") or "")
        if not d:
            continue
        prev = by_date.get(d, None)
        if prev is None:
            by_date[d] = ev
            continue
        if int(ev.get("ts_ms", 0) or 0) >= int(prev.get("ts_ms", 0) or 0):
            by_date[d] = ev
    dates = sorted(by_date.keys())
    if lookback > 0 and len(dates) > lookback:
        dates = dates[-int(lookback) :]
    xs = [by_date[d] for d in dates]
    fees: list[float] = []
    slips: list[float] = []
    totals: list[float] = []
    for ev in xs:
        obs = ev.get("observed", {}) if isinstance(ev.get("observed", {}), dict) else {}
        fee = obs.get("fee_bps", None)
        slip = obs.get("adverse_slippage_bps_mean", None)
        if fee is not None:
            fees.append(_safe_float(fee, 0.0))
        if slip is not None:
            slips.append(_safe_float(slip, 0.0))
        if fee is not None or slip is not None:
            totals.append(_safe_float(fee, 0.0) + _safe_float(slip, 0.0))

    stats = {
        "days": int(len(dates)),
        "lookback_days": int(lookback),
        "fee_bps": {"median": _median(fees), "p90": _quantile(fees, 0.9)},
        "adverse_slippage_bps_mean": {"median": _median(slips), "p90": _quantile(slips, 0.9)},
        "total_cost_bps": {"median": _median(totals), "p90": _quantile(totals, 0.9)},
    }

    limits = cfg.get("limits", {}) if isinstance(cfg.get("limits", {}), dict) else {}
    failed: list[str] = []
    if int(stats.get("days", 0) or 0) < int(min_days):
        failed.append("cost_deviation_missing_days")

    total_p90 = ((stats.get("total_cost_bps", {}) or {}).get("p90", None)) if isinstance(stats.get("total_cost_bps", {}), dict) else None
    max_total_p90 = limits.get("total_cost_bps_p90_max", None)
    if total_p90 is not None and max_total_p90 is not None and float(total_p90) > float(max_total_p90):
        failed.append("total_cost_bps.p90>total_cost_bps_p90_max")

    return {
        "ts_ms": _now_ms(),
        "output_dir": out_root.as_posix(),
        "cfg_path": str(Path(str(cfg_path)).resolve()).replace("\\", "/"),
        "ok": not failed,
        "failed": failed,
        "limits": limits,
        "stats": stats,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--cfg", default="configs/cost_deviation_redline_policy_live.json")
    ap.add_argument("--write-report", action="store_true")
    args = ap.parse_args()

    out_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    rep = build_report(out_dir, str(args.cfg))
    if args.write_report:
        out_root = Path(out_dir).resolve()
        _write_json(out_root / "cost_deviation_redline_report.json", rep)
        _append_jsonl(out_root / "cost_deviation_redline_events.jsonl", rep)
    print(json.dumps(rep, ensure_ascii=False))
    return 0 if bool(rep.get("ok", False)) else 2


if __name__ == "__main__":
    raise SystemExit(main())

from __future__ import annotations

import argparse
import json
import os
import time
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


def _safe_int(x: object, default: int = 0) -> int:
    try:
        return int(x)
    except Exception:
        return int(default)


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


def _list_execq_days(out_root: Path) -> list[Path]:
    ps = list(out_root.glob("exec_quality_daily_*.json"))
    ps.sort(key=lambda p: p.name)
    return ps


def _load_tail_metrics(out_root: Path, lookback: int) -> list[dict]:
    ps = _list_execq_days(out_root)
    if not ps:
        return []
    ps = ps[-max(1, int(lookback)) :]
    out = []
    for p in ps:
        obj = _read_json(p)
        if not isinstance(obj, dict) or not obj:
            continue
        m = obj.get("metrics", {}) if isinstance(obj.get("metrics", {}), dict) else {}
        m = dict(m)
        m["date"] = str(obj.get("date", "") or m.get("date", "") or "")
        out.append(m)
    return out


def build_report(output_dir: str, cfg_path: str) -> dict:
    out_root = Path(str(output_dir)).resolve()
    cfg = _read_json(Path(str(cfg_path)).resolve())
    lookback = _safe_int(cfg.get("lookback_days", 14), 14)
    min_days = _safe_int(cfg.get("min_days", 5), 5)
    min_orders_for_rate = _safe_int(cfg.get("min_orders_for_rate", 1), 1)

    rows = _load_tail_metrics(out_root, lookback=lookback)
    latest = rows[-1] if rows else {}

    def series_rate(key_count: str, key_den: str) -> list[float]:
        xs: list[float] = []
        for r in rows:
            den = max(1, _safe_int(r.get(key_den, 0), 0), int(min_orders_for_rate))
            num = _safe_int(r.get(key_count, 0), 0)
            xs.append(float(num) / float(den))
        return xs

    def series_float(key: str) -> list[float]:
        return [_safe_float(r.get(key, 0.0), 0.0) for r in rows]

    timeout_rate = series_float("timeout_order_rate")
    order_error_rate = series_rate("order_error_count", "orders")
    cancel_timeout_rate = series_rate("order_cancel_timeout_count", "orders")
    duplicate_rate = series_rate("duplicate_order_count", "orders")
    stop_dup_unconf_rate = series_rate("stop_duplicate_unconfirmed_count", "orders")
    fill_rate = series_float("fill_rate")

    stats = {
        "days": len(rows),
        "lookback_days": int(lookback),
        "latest_date": str(latest.get("date", "") or ""),
        "timeout_order_rate": {"median": _median(timeout_rate), "p90": _quantile(timeout_rate, 0.9), "latest": _safe_float(latest.get("timeout_order_rate", 0.0), 0.0)},
        "order_error_rate": {"median": _median(order_error_rate), "p90": _quantile(order_error_rate, 0.9), "latest": (_safe_int(latest.get("order_error_count", 0), 0) / max(1, _safe_int(latest.get("orders", 0), 0), int(min_orders_for_rate)))},
        "order_cancel_timeout_rate": {"median": _median(cancel_timeout_rate), "p90": _quantile(cancel_timeout_rate, 0.9), "latest": (_safe_int(latest.get("order_cancel_timeout_count", 0), 0) / max(1, _safe_int(latest.get("orders", 0), 0), int(min_orders_for_rate)))},
        "duplicate_order_rate": {"median": _median(duplicate_rate), "p90": _quantile(duplicate_rate, 0.9), "latest": (_safe_int(latest.get("duplicate_order_count", 0), 0) / max(1, _safe_int(latest.get("orders", 0), 0), int(min_orders_for_rate)))},
        "stop_duplicate_unconfirmed_rate": {"median": _median(stop_dup_unconf_rate), "p90": _quantile(stop_dup_unconf_rate, 0.9), "latest": (_safe_int(latest.get("stop_duplicate_unconfirmed_count", 0), 0) / max(1, _safe_int(latest.get("orders", 0), 0), int(min_orders_for_rate)))},
        "fill_rate": {"median": _median(fill_rate), "p10": _quantile(fill_rate, 0.1), "latest": _safe_float(latest.get("fill_rate", 0.0), 0.0)},
    }

    limits = cfg.get("limits", {}) if isinstance(cfg.get("limits", {}), dict) else {}
    failed: list[str] = []
    if int(stats.get("days", 0) or 0) < int(min_days):
        failed.append("execq_missing_days")

    def check_max(metric: str, field: str, lim_key: str) -> None:
        lim = limits.get(lim_key, None)
        if lim is None:
            return
        val = ((stats.get(metric, {}) or {}).get(field, None)) if isinstance(stats.get(metric, {}), dict) else None
        if val is None:
            return
        if float(val) > float(lim):
            failed.append(f"{metric}.{field}>{lim_key}")

    def check_min(metric: str, field: str, lim_key: str) -> None:
        lim = limits.get(lim_key, None)
        if lim is None:
            return
        val = ((stats.get(metric, {}) or {}).get(field, None)) if isinstance(stats.get(metric, {}), dict) else None
        if val is None:
            return
        if float(val) < float(lim):
            failed.append(f"{metric}.{field}<{lim_key}")

    check_max("timeout_order_rate", "p90", "timeout_rate_p90_max")
    check_max("order_error_rate", "p90", "order_error_rate_p90_max")
    check_max("order_cancel_timeout_rate", "p90", "cancel_timeout_rate_p90_max")
    check_max("duplicate_order_rate", "p90", "duplicate_rate_p90_max")
    check_max("stop_duplicate_unconfirmed_rate", "p90", "stop_dup_unconf_rate_p90_max")
    check_min("fill_rate", "p10", "fill_rate_p10_min")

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
    ap.add_argument("--cfg", default="configs/exec_quality_redline_policy_live.json")
    ap.add_argument("--write-report", action="store_true")
    args = ap.parse_args()

    out_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    rep = build_report(out_dir, str(args.cfg))
    if args.write_report:
        out_root = Path(out_dir).resolve()
        _write_json(out_root / "exec_quality_redline_report.json", rep)
        _append_jsonl(out_root / "exec_quality_redline_events.jsonl", rep)
    print(json.dumps(rep, ensure_ascii=False))
    return 0 if bool(rep.get("ok", False)) else 2


if __name__ == "__main__":
    raise SystemExit(main())

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path


def _read_json(path: Path) -> dict:
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _to_int(x, default: int = 0) -> int:
    try:
        return int(float(x))
    except Exception:
        return int(default)


def _to_float(x, default: float = 0.0) -> float:
    try:
        return float(x)
    except Exception:
        return float(default)


def _tail_jsonl(path: Path, max_lines: int = 200000) -> list:
    try:
        from tools.soak_summary import _tail_jsonl as _tail

        return _tail(path, max_lines=max_lines)
    except Exception:
        return []


def _utc_day_start_ms(date_yyyymmdd: str) -> int:
    d = datetime.strptime(date_yyyymmdd, "%Y%m%d").replace(tzinfo=timezone.utc)
    return int(d.replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)


def _iso_week_label(date_yyyymmdd: str) -> str:
    d = datetime.strptime(date_yyyymmdd, "%Y%m%d")
    y, w, _ = d.isocalendar()
    return f"{int(y):04d}-W{int(w):02d}"


def _list_daily_summaries(daily_reports: Path) -> list[tuple[str, Path]]:
    out: list[tuple[str, Path]] = []
    for p in daily_reports.glob("daily_summary_*.json"):
        s = p.stem.replace("daily_summary_", "")
        if len(s) == 8 and s.isdigit():
            out.append((s, p))
    out.sort(key=lambda x: x[0])
    return out


def _daily_gate_ok(d: dict) -> bool:
    return bool(
        d.get("apply_plan_ok", False)
        and d.get("gate_ok", False)
        and d.get("beta_scan_ok", False)
        and d.get("m5_exec_quality_report_ok", False)
        and d.get("exec_quality_ok", False)
    )


def _alert_is_critical(a: dict) -> bool:
    status = str(a.get("status", "") or "").upper()
    note = str(a.get("note", "") or "").upper()
    kind = str(a.get("kind", "") or "").lower()
    if status in {"FAIL", "ERROR"} or note.startswith(("FAIL", "ERROR")):
        return True
    if "watchdog_killed" in kind or "fail_fast" in kind:
        return True
    return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--end-date", default="")
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    output_dir = Path(str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip()).resolve()
    daily_reports = output_dir / "daily_reports"
    pairs = _list_daily_summaries(daily_reports)
    if not pairs:
        raise SystemExit(f"missing daily_summary_*.json under {daily_reports.as_posix()}")

    end_date = str(args.end_date or "").strip() or pairs[-1][0]
    n = max(1, int(args.days))
    try:
        end_dt = datetime.strptime(end_date, "%Y%m%d")
    except Exception:
        raise SystemExit("invalid --end-date, need YYYYMMDD")

    dates = [(end_dt - timedelta(days=i)).strftime("%Y%m%d") for i in range(n)]
    dates = list(reversed(dates))
    daily_objs = []
    for ds in dates:
        p = daily_reports / f"daily_summary_{ds}.json"
        obj = _read_json(p) if p.exists() else {}
        daily_objs.append({"date": ds, "present": p.exists(), "file": p.as_posix(), "summary": obj, "daily_gate_ok": _daily_gate_ok(obj) if obj else False})

    present = [x for x in daily_objs if bool(x.get("present", False))]
    ok_days = sum(1 for x in present if bool(x.get("daily_gate_ok", False)))
    gate_ok_rate = (float(ok_days) / float(len(present))) if present else 0.0

    start_ms = _utc_day_start_ms(dates[0])
    end_ms = _utc_day_start_ms((end_dt + timedelta(days=1)).strftime("%Y%m%d"))

    alerts = _tail_jsonl(output_dir / "alerts.jsonl", max_lines=200000)
    crit_alerts = 0
    for a in alerts:
        if not isinstance(a, dict):
            continue
        ts = _to_int(a.get("ts_ms", 0), 0)
        if not (start_ms <= ts < end_ms):
            continue
        if _alert_is_critical(a):
            crit_alerts += 1

    risks = _tail_jsonl(output_dir / "risk_events.jsonl", max_lines=200000)
    only_reduce_n = 0
    halt_n = 0
    for r in risks:
        if not isinstance(r, dict):
            continue
        ts = _to_int(r.get("ts_ms", 0), 0)
        if not (start_ms <= ts < end_ms):
            continue
        nm = str(r.get("new_mode", "") or "").upper()
        if nm == "ONLY_REDUCE":
            only_reduce_n += 1
        if nm == "HALT":
            halt_n += 1

    exec_rows = []
    for ds in dates:
        p = output_dir / f"exec_quality_daily_{ds}.json"
        obj = _read_json(p) if p.exists() else {}
        metrics = obj.get("metrics", {}) if isinstance(obj.get("metrics", {}), dict) else {}
        if not metrics:
            continue
        orders = _to_int(metrics.get("orders", 0), 0)
        err = _to_int(metrics.get("order_error_count", 0), 0)
        err_rate = (float(err) / float(orders)) if orders > 0 else 0.0
        exec_rows.append(
            {
                "date": ds,
                "orders": int(orders),
                "order_error_count": int(err),
                "error_rate": float(err_rate),
                "avg_slippage_bps": float(_to_float(metrics.get("avg_slippage_bps", 0.0), 0.0)),
            }
        )

    avg_err_rate = (sum(float(x.get("error_rate", 0.0) or 0.0) for x in exec_rows) / len(exec_rows)) if exec_rows else 0.0
    avg_slip = (sum(float(x.get("avg_slippage_bps", 0.0) or 0.0) for x in exec_rows) / len(exec_rows)) if exec_rows else 0.0

    m16_path = daily_reports / f"m16_phase_e_upgrade_report_{end_date}.json"
    if not m16_path.exists():
        m16_path = output_dir / "m16_phase_e_upgrade_report.json"
    m16 = _read_json(m16_path) if m16_path.exists() else {}
    upgrade_ready = bool(m16.get("ok", False)) if m16 else False
    upgrade_reasons = m16.get("reasons", []) if isinstance(m16.get("reasons", []), list) else []
    upgrade_blocker = ""
    if not upgrade_ready and upgrade_reasons:
        upgrade_blocker = str(upgrade_reasons[0] or "")

    week = _iso_week_label(end_date)
    out = {
        "week": week,
        "end_date": end_date,
        "window": {"start_ms": int(start_ms), "end_ms": int(end_ms), "days": int(n)},
        "gate_ok_rate": f"{gate_ok_rate*100.0:.1f}%",
        "gate_ok_days": int(ok_days),
        "gate_days_present": int(len(present)),
        "critical_alerts": int(crit_alerts + halt_n),
        "warning_alerts": int(only_reduce_n),
        "m5_error_rate_avg": f"{avg_err_rate*100.0:.3f}%",
        "m5_slippage_avg_bps": float(avg_slip),
        "only_reduce_count": int(only_reduce_n),
        "halt_count": int(halt_n),
        "upgrade_ready": bool(upgrade_ready),
        "upgrade_blocker": upgrade_blocker,
        "sources": {
            "daily_reports_dir": daily_reports.as_posix(),
            "alerts_jsonl": (output_dir / "alerts.jsonl").as_posix(),
            "risk_events_jsonl": (output_dir / "risk_events.jsonl").as_posix(),
            "m16_report": m16_path.as_posix() if m16_path.exists() else None,
        },
        "days": [{"date": x["date"], "present": x["present"], "daily_gate_ok": x["daily_gate_ok"], "file": x["file"]} for x in daily_objs],
        "exec_quality": exec_rows,
    }

    out_path = Path(str(args.out)).resolve() if str(args.out or "").strip() else (output_dir / "weekly_reports" / f"weekly_summary_{week}.json")
    _write_json(out_path, out)
    print(json.dumps({"ok": True, "weekly_summary": out_path.as_posix(), "week": week}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


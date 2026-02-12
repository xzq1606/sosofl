from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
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


def _utc_day_window_ms(date_yyyymmdd: str) -> tuple[int, int]:
    d = datetime.strptime(date_yyyymmdd, "%Y%m%d").replace(tzinfo=timezone.utc)
    start = int(d.replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)
    end = int((d + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)
    return start, end


def _window_ms(cfg: dict, date_yyyymmdd: str | None) -> dict:
    w = cfg.get("window", {}) if isinstance(cfg.get("window", {}), dict) else {}
    mode = str(w.get("mode", "rolling") or "rolling").strip().lower()
    wh = float(w.get("window_hours", 48) or 48)
    now_ms = int(time.time() * 1000)
    if mode == "daily" and date_yyyymmdd:
        s, e = _utc_day_window_ms(date_yyyymmdd)
        return {"mode": "daily", "window_hours": 24.0, "start_ms": s, "end_ms": e}
    start_ms = now_ms - int(wh * 3600 * 1000)
    return {"mode": "rolling", "window_hours": wh, "start_ms": start_ms, "end_ms": now_ms}


def _run_module(module: str, args: list[str], env: dict) -> tuple[bool, str]:
    cmd = [sys.executable, "-m", module] + [str(x) for x in args if str(x)]
    p = subprocess.run(cmd, env=env, cwd=str(Path(__file__).resolve().parents[1]), capture_output=True, text=True)
    out = (p.stdout or "") + ("\n" + p.stderr if p.stderr else "")
    return p.returncode == 0, out[-4000:]


def _m17_stats(report: dict) -> dict:
    checks = report.get("checks", {}) if isinstance(report.get("checks", {}), dict) else {}
    alerts = checks.get("alerts", {}) if isinstance(checks.get("alerts", {}), dict) else {}
    alerts_stats = alerts.get("stats", {}) if isinstance(alerts.get("stats", {}), dict) else {}
    risk = checks.get("risk_events", {}) if isinstance(checks.get("risk_events", {}), dict) else {}
    risk_stats = risk.get("stats", {}) if isinstance(risk.get("stats", {}), dict) else {}
    exe = checks.get("executor_events", {}) if isinstance(checks.get("executor_events", {}), dict) else {}
    exe_stats = exe.get("stats", {}) if isinstance(exe.get("stats", {}), dict) else {}
    return {
        "alerts_critical": _to_int(alerts_stats.get("critical", 0), 0),
        "alerts_total": _to_int(alerts_stats.get("total", 0), 0),
        "halt_transitions": _to_int(risk_stats.get("halt_transitions", 0), 0),
        "only_reduce_transitions": _to_int(risk_stats.get("only_reduce_transitions", 0), 0),
        "executor_span_minutes": float(exe_stats.get("span_minutes", 0.0) or 0.0),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--cfg", default="")
    ap.add_argument("--date", default="")
    args = ap.parse_args()

    output_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    out_root = Path(output_dir)
    cfg_path = str(args.cfg or "").strip() or str(os.environ.get("M18_CFG", "") or "").strip() or "configs/m18_b_to_c_acceptance_rolling48.json"
    cfg = _read_json(Path(cfg_path))

    date = str(args.date or "").strip() or datetime.now(timezone.utc).strftime("%Y%m%d")
    window = _window_ms(cfg, date if (cfg.get("window", {}) if isinstance(cfg.get("window", {}), dict) else {}).get("mode") == "daily" else None)

    reasons: list[str] = []
    checks: dict = {"window": window}

    env = dict(os.environ)
    env["OUTPUT_DIR"] = str(out_root)

    m17_cfg = cfg.get("m17", {}) if isinstance(cfg.get("m17", {}), dict) else {}
    m17_enabled = bool(m17_cfg.get("enabled", True))
    m17_report_path = out_root / "m17_a_to_b_gate_report.json"
    m17_ok = None
    m17_detail = {"enabled": m17_enabled, "report": m17_report_path.as_posix()}
    if m17_enabled:
        use_existing = bool(m17_cfg.get("use_existing_report_only", False))
        if not use_existing:
            m17_cfg_path = str(m17_cfg.get("cfg_path", "") or "").strip() or "configs/m17_a_to_b_acceptance_rolling48.json"
            ok_run, out_run = _run_module("tools.m17_a_to_b_gate", ["--output-dir", str(out_root), "--cfg", str(m17_cfg_path), "--date", str(date)], env)
            m17_detail["run_ok"] = bool(ok_run)
            m17_detail["run_tail"] = out_run
            m17_detail["cfg_path"] = str(m17_cfg_path).replace("\\", "/")
            if not ok_run:
                reasons.append("m17_run_failed")
        rep = _read_json(m17_report_path)
        m17_ok = bool(rep.get("ok", False))
        m17_detail["ok"] = bool(m17_ok)
        m17_detail["reasons"] = rep.get("reasons", []) if isinstance(rep.get("reasons", []), list) else []
        m17_detail["stats"] = _m17_stats(rep)
        checks["m17"] = m17_detail

        if not m17_ok:
            reasons.append("m17_not_ok")

        cap_crit = _to_int((cfg.get("alerts", {}) if isinstance(cfg.get("alerts", {}), dict) else {}).get("critical_alerts_cap", 0), 0)
        crit = _to_int(m17_detail.get("stats", {}).get("alerts_critical", 0), 0)
        if crit > cap_crit:
            reasons.append(f"critical_alerts={crit} cap={cap_crit}")

        halt_cap = _to_int((cfg.get("risk_events", {}) if isinstance(cfg.get("risk_events", {}), dict) else {}).get("halt_cap", 0), 0)
        halt = _to_int(m17_detail.get("stats", {}).get("halt_transitions", 0), 0)
        if halt > halt_cap:
            reasons.append(f"halt_transitions={halt} cap={halt_cap}")

        min_span = float(cfg.get("require_executor_span_minutes", 0) or 0)
        slack = float(cfg.get("executor_span_slack_minutes", 1.0) or 1.0)
        if slack < 0:
            slack = 0.0
        span = float(m17_detail.get("stats", {}).get("executor_span_minutes", 0.0) or 0.0)
        need_span = max(0.0, float(min_span) - float(slack))
        if min_span > 0 and span < need_span:
            reasons.append(f"executor_span_minutes={span} need>={min_span} slack={slack}")

    m9_cfg = cfg.get("m9_execution", {}) if isinstance(cfg.get("m9_execution", {}), dict) else {}
    if bool(m9_cfg.get("enabled", True)):
        args_m9 = ["--output-dir", str(out_root), "--max-age-sec", str(float(m9_cfg.get("max_age_sec", 600) or 600))]
        if bool(m9_cfg.get("require_apply", True)):
            args_m9.append("--require-apply")
        if bool(m9_cfg.get("require_no_order_errors", True)):
            args_m9.append("--require-no-order-errors")
        if bool(m9_cfg.get("require_stops", False)):
            args_m9.append("--require-stops")
        ok_m9, out_m9 = _run_module("tools.m9_execution_check", args_m9, env)
        checks["m9_execution"] = {"ok": bool(ok_m9), "tail": out_m9}
        if not ok_m9:
            reasons.append("m9_not_ok")

    m14_cfg = cfg.get("m14_profitability", {}) if isinstance(cfg.get("m14_profitability", {}), dict) else {}
    if bool(m14_cfg.get("enabled", True)):
        m14_cfg_path = str(m14_cfg.get("cfg_path", "") or "").strip() or "configs/m14_acceptance.json"
        ok_m14, out_m14 = _run_module("tools.m14_profitability_check", ["--output-dir", str(out_root), "--cfg", str(m14_cfg_path)], env)
        checks["m14_profitability"] = {"ok": bool(ok_m14), "cfg_path": str(m14_cfg_path).replace("\\", "/"), "tail": out_m14}
        if not ok_m14:
            reasons.append("m14_not_ok")

    report = {
        "ok": len(reasons) == 0,
        "ts_ms": int(time.time() * 1000),
        "date": date,
        "output_dir": out_root.as_posix(),
        "cfg_path": str(cfg_path).replace("\\", "/"),
        "checks": checks,
        "reasons": reasons,
    }
    out_path = out_root / "m18_b_to_c_gate_report.json"
    _write_json(out_path, report)
    head = "M18 GO" if report["ok"] else "M18 NO-GO"
    print(head)
    print(json.dumps({"ok": report["ok"], "report": out_path.as_posix(), "reasons": reasons}, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())

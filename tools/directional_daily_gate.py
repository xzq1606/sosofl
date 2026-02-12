from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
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


def _copy_if_exists(src: Path, dst: Path) -> bool:
    if not src.exists():
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(src.read_bytes())
    return True


def _run(cmd: list[str], env: dict, cwd: Path) -> tuple[bool, str]:
    p = subprocess.run(cmd, cwd=str(cwd), env=env, capture_output=True, text=True)
    out = (p.stdout or "") + ("\n" + p.stderr if p.stderr else "")
    return p.returncode == 0, out


def _extract_json_block(s: str) -> dict:
    m = re.search(r"\{[\s\S]*\}", s)
    if not m:
        return {}
    try:
        obj = json.loads(m.group(0))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}

def _append_jsonl(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")

def _latest_plan_path(run_dir: Path) -> Path | None:
    try:
        cands = sorted(run_dir.glob("execution_plan_*.csv"), key=lambda p: p.name, reverse=True)
        return cands[0] if cands else None
    except Exception:
        return None

def _detect_production_gate_profile(run_dir: Path, env: dict) -> str:
    p = str(env.get("PHASEE_PRODUCTION_GATE_PROFILE", "") or "").strip()
    if p:
        return p
    st = _read_json(run_dir / "acceptance_state.json")
    prof = str(st.get("profile", "") or "").strip()
    if prof:
        return prof
    return "rollout_300"


def _write_b_stage_summary(daily_rep_dir: Path, date: str, env: dict, run_dir: Path) -> str:
    m17 = {}
    p = run_dir / "m17_a_to_b_gate_report.json"
    if p.exists():
        try:
            obj = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(obj, dict):
                m17 = obj
        except Exception:
            m17 = {}

    checks = m17.get("checks", {}) if isinstance(m17.get("checks", {}), dict) else {}
    window = checks.get("window", {}) if isinstance(checks.get("window", {}), dict) else {}
    alerts = checks.get("alerts", {}) if isinstance(checks.get("alerts", {}), dict) else {}
    alerts_stats = alerts.get("stats", {}) if isinstance(alerts.get("stats", {}), dict) else {}
    risk = checks.get("risk_events", {}) if isinstance(checks.get("risk_events", {}), dict) else {}
    risk_stats = risk.get("stats", {}) if isinstance(risk.get("stats", {}), dict) else {}
    exe = checks.get("executor_events", {}) if isinstance(checks.get("executor_events", {}), dict) else {}
    exe_stats = exe.get("stats", {}) if isinstance(exe.get("stats", {}), dict) else {}

    out = {
        "date": date,
        "run_dir": run_dir.as_posix(),
        "executor_mode": str(env.get("EXECUTOR_MODE", "") or "").strip(),
        "apply_execution_plan": str(env.get("APPLY_EXECUTION_PLAN", "") or "").strip(),
        "confirm_execute_plan": str(env.get("CONFIRM_EXECUTE_PLAN", "") or "").strip(),
        "binance_testnet": str(env.get("BINANCE_TESTNET", "") or "").strip(),
        "m17": {
            "ok": bool(m17.get("ok", False)),
            "reasons": m17.get("reasons", []) if isinstance(m17.get("reasons", []), list) else [],
            "cfg_path": str(m17.get("cfg_path", "") or ""),
        },
        "window": {
            "mode": str(window.get("mode", "") or ""),
            "window_hours": window.get("window_hours", None),
            "start_ms": window.get("start_ms", None),
            "end_ms": window.get("end_ms", None),
        },
        "alerts": {
            "critical": alerts_stats.get("critical", None),
            "total": alerts_stats.get("total", None),
            "last_critical_ts_ms": alerts_stats.get("last_critical_ts_ms", None),
        },
        "risk_events": {
            "halt_transitions": risk_stats.get("halt_transitions", None),
            "only_reduce_transitions": risk_stats.get("only_reduce_transitions", None),
            "total": risk_stats.get("total", None),
            "last": risk_stats.get("last", None),
        },
        "executor_events": {
            "count": exe_stats.get("count", None),
            "span_minutes": exe_stats.get("span_minutes", None),
            "age_minutes": exe_stats.get("age_minutes", None),
            "last_ts_ms": exe_stats.get("last_ts_ms", None),
        },
        "paths": {
            "m17_report": p.as_posix(),
        },
    }

    out_path = daily_rep_dir / f"b_stage_summary_{date}.json"
    _write_json(out_path, out)
    return out_path.as_posix()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--profile", default="")
    ap.add_argument("--date", default="")
    ap.add_argument("--min-beta", type=float, default=0.0)
    args = ap.parse_args()

    run_dir = Path(str(args.run_dir)).resolve()
    cfg = _read_json(run_dir / "phase_e_config.json")
    profile = str(args.profile or "").strip() or str(cfg.get("profile", "") or "").strip() or "directional_short_scale50_phase_e"

    date = str(args.date or "").strip() or datetime.now(timezone.utc).strftime("%Y%m%d")
    daily_scan_dir = run_dir / "daily_beta_scans"
    daily_rep_dir = run_dir / "daily_reports"
    daily_rep_dir.mkdir(parents=True, exist_ok=True)

    env = dict(os.environ)
    env["OUTPUT_DIR"] = str(run_dir)
    env["ACCEPTANCE_PROFILE"] = profile

    symbols = cfg.get("symbols", ["BTC/USDT", "ETH/USDT"])
    tr = cfg.get("trend", {}) if isinstance(cfg.get("trend", {}), dict) else {}
    t_fast = int(tr.get("trend_ma_fast", 168) or 168)
    t_mid = int(tr.get("trend_ma_mid", 600) or 600)
    t_slow = int(tr.get("trend_ma_slow", 2376) or 2376)
    t_cb = int(tr.get("trend_confirm_bars", 1) or 1)

    exe = sys.executable
    repo_root = Path(__file__).resolve().parents[1]

    ok_beta, beta_out = _run(
        [
            exe,
            "tools/directional_beta_scan.py",
            "--symbols",
            ",".join([str(x) for x in symbols]),
            "--days",
            "90",
            "--interval",
            "1h",
            "--execution-mode",
            "dynamic",
            "--trend-filter-enabled",
            "--trend-ma-fast",
            str(t_fast),
            "--trend-ma-mid",
            str(t_mid),
            "--trend-ma-slow",
            str(t_slow),
            "--trend-confirm-bars",
            str(t_cb),
            "--min-beta",
            str(float(args.min_beta)),
            "--output-dir",
            str(run_dir),
        ],
        env=env,
        cwd=repo_root,
    )
    (daily_rep_dir / f"beta_scan_{date}.log").write_text(beta_out, encoding="utf-8")
    beta_paths = _extract_json_block(beta_out)
    scan_csv = Path(str(beta_paths.get("scan_csv", "") or "")).resolve() if beta_paths.get("scan_csv") else None
    wl_csv = Path(str(beta_paths.get("whitelist_csv", "") or "")).resolve() if beta_paths.get("whitelist_csv") else None

    scan_dst = daily_scan_dir / f"beta_scan_{date}.csv"
    wl_dst = daily_scan_dir / f"symbols_whitelist_{date}.csv"
    ok_scan_copy = bool(scan_csv and _copy_if_exists(scan_csv, scan_dst))
    ok_wl_copy = bool(wl_csv and _copy_if_exists(wl_csv, wl_dst))
    if ok_scan_copy:
        _copy_if_exists(scan_dst, daily_scan_dir / "beta_scan_latest.csv")
    if ok_wl_copy:
        _copy_if_exists(wl_dst, daily_scan_dir / "symbols_whitelist_latest.csv")

    plan_for_apply = _latest_plan_path(run_dir)
    apply_cmd = [exe, "-m", "tools.execute_plan", "--output-dir", str(daily_rep_dir), "--dry-run"]
    if plan_for_apply:
        apply_cmd += ["--plan", str(plan_for_apply)]
    ok_apply, apply_out = _run(apply_cmd, env=env, cwd=repo_root)
    (daily_rep_dir / f"apply_plan_{date}.log").write_text(apply_out, encoding="utf-8")

    ok_m5, m5_out = _run([exe, "-m", "tools.m5_exec_quality_report", "--output-dir", str(run_dir)], env=env, cwd=repo_root)
    (daily_rep_dir / f"m5_exec_quality_report_{date}.log").write_text(m5_out, encoding="utf-8")

    prod_gate_profile = _detect_production_gate_profile(run_dir, env)
    ok_gate, gate_out = _run([exe, "tools/production_gate.py", "--profile", prod_gate_profile], env=env, cwd=repo_root)
    (daily_rep_dir / f"production_gate_{date}.log").write_text(gate_out, encoding="utf-8")

    ok_execq, execq_out = _run([exe, "tools/directional_exec_quality_daily.py", "--output-dir", str(run_dir), "--date", str(date)], env=env, cwd=repo_root)
    (daily_rep_dir / f"exec_quality_{date}.log").write_text(execq_out, encoding="utf-8")

    m16_cfg = str(env.get("M16_CFG", "") or "").strip() or str(env.get("PHASE_E_UPGRADE_GATE_CFG", "") or "").strip()
    if not m16_cfg:
        m16_cfg = str((repo_root / "configs" / "m16_phase_e_upgrade_acceptance.json").resolve())
    ok_m16, m16_out = _run(
        [exe, "-m", "tools.m16_phase_e_upgrade_gate", "--output-dir", str(run_dir), "--cfg", str(m16_cfg), "--date", str(date)],
        env=env,
        cwd=repo_root,
    )
    (daily_rep_dir / f"phase_e_upgrade_gate_{date}.log").write_text(m16_out, encoding="utf-8")

    m17_cfg = str(env.get("M17_CFG", "") or "").strip() or str(env.get("A_TO_B_GATE_CFG", "") or "").strip()
    if not m17_cfg:
        m17_cfg = str((repo_root / "configs" / "m17_a_to_b_acceptance.json").resolve())
    ok_m17, m17_out = _run(
        [exe, "-m", "tools.m17_a_to_b_gate", "--output-dir", str(run_dir), "--cfg", str(m17_cfg), "--date", str(date)],
        env=env,
        cwd=repo_root,
    )
    (daily_rep_dir / f"a_to_b_gate_{date}.log").write_text(m17_out, encoding="utf-8")

    _copy_if_exists(run_dir / "m15_directional_beta_report.json", daily_rep_dir / f"m15_directional_beta_report_{date}.json")
    _copy_if_exists(run_dir / "m5_exec_quality_report.json", daily_rep_dir / f"m5_exec_quality_report_{date}.json")
    _copy_if_exists(run_dir / "m16_phase_e_upgrade_report.json", daily_rep_dir / f"m16_phase_e_upgrade_report_{date}.json")
    _copy_if_exists(run_dir / "m17_a_to_b_gate_report.json", daily_rep_dir / f"m17_a_to_b_gate_report_{date}.json")
    _copy_if_exists(run_dir / "cost_deviation_report.json", daily_rep_dir / f"cost_deviation_report_{date}.json")
    _copy_if_exists(daily_rep_dir / "execute_plan_result.json", daily_rep_dir / f"execute_plan_result_{date}.json")

    b_sum = _write_b_stage_summary(daily_rep_dir, date, env, run_dir)

    m16_rep = _read_json(daily_rep_dir / f"m16_phase_e_upgrade_report_{date}.json")
    m16_summary = (m16_rep.get("summary", {}) if isinstance(m16_rep, dict) else {}) if isinstance((m16_rep or {}).get("summary", {}), dict) else {}
    m16_reasons = (m16_rep.get("reasons", []) if isinstance(m16_rep, dict) else []) if isinstance((m16_rep or {}).get("reasons", []), list) else []

    daily = {
        "date": date,
        "run_dir": run_dir.as_posix(),
        "profile": profile,
        "apply_plan_ok": bool(ok_apply),
        "gate_ok": bool(ok_gate),
        "production_gate_profile": prod_gate_profile,
        "production_gate_ok": bool(ok_gate),
        "beta_scan_ok": bool(ok_beta),
        "beta_scan_csv": scan_dst.as_posix() if ok_scan_copy else None,
        "whitelist_csv": wl_dst.as_posix() if ok_wl_copy else None,
        "m5_exec_quality_report_ok": bool(ok_m5),
        "exec_quality_ok": bool(ok_execq),
        "phase_e_upgrade_gate_ok": bool(ok_m16),
        "phase_e_upgrade_gate_cfg": str(m16_cfg).replace("\\", "/"),
        "phase_e_upgrade_gate_report": (daily_rep_dir / f"m16_phase_e_upgrade_report_{date}.json").as_posix(),
        "phase_e_upgrade_gate_summary": {
            "eligible_for_upgrade": bool(m16_summary.get("eligible_for_upgrade", False)),
            "blocking_reasons": [str(x) for x in m16_summary.get("blocking_reasons", [])] if isinstance(m16_summary.get("blocking_reasons", []), list) else [],
            "reasons_top": [str(x) for x in m16_reasons[:12]],
        },
        "a_to_b_gate_ok": bool(ok_m17),
        "a_to_b_gate_cfg": str(m17_cfg).replace("\\", "/"),
        "a_to_b_gate_report": (daily_rep_dir / f"m17_a_to_b_gate_report_{date}.json").as_posix(),
        "b_stage_summary": str(b_sum or ""),
    }
    _write_json(daily_rep_dir / f"daily_summary_{date}.json", daily)
    enforce_upgrade = str(env.get("ENFORCE_PHASE_E_UPGRADE_GATE", "") or "").strip().upper() in {"1", "TRUE", "YES", "Y"}
    enforce_a_to_b = str(env.get("ENFORCE_A_TO_B_GATE", "") or "").strip().upper() in {"1", "TRUE", "YES", "Y"}
    ok_all = bool(
        ok_gate
        and ok_beta
        and ok_execq
        and ok_apply
        and ok_m5
        and ((not enforce_upgrade) or ok_m16)
        and ((not enforce_a_to_b) or ok_m17)
    )
    if not ok_all:
        _append_jsonl(
            run_dir / "alerts.jsonl",
            {
                "ts_ms": int(time.time() * 1000),
                "kind": "phase_e_daily_gate",
                "severity": "WARNING",
                "status": "FAIL",
                "note": "NO-GO",
                "date": date,
                "run_dir": run_dir.as_posix(),
                "profile": profile,
                "daily_summary": (daily_rep_dir / f"daily_summary_{date}.json").as_posix(),
                "checks": {
                    "beta_scan_ok": bool(ok_beta),
                    "apply_plan_ok": bool(ok_apply),
                    "m5_exec_quality_report_ok": bool(ok_m5),
                    "production_gate_ok": bool(ok_gate),
                    "production_gate_profile": prod_gate_profile,
                    "exec_quality_ok": bool(ok_execq),
                    "phase_e_upgrade_gate_ok": bool(ok_m16),
                    "a_to_b_gate_ok": bool(ok_m17),
                },
            },
        )
    print(json.dumps(daily, ensure_ascii=False, indent=2))
    return 0 if ok_all else 1


if __name__ == "__main__":
    raise SystemExit(main())

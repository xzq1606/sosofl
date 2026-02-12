import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from tools.runtime_env import apply_env_overlay, get_profile_env, get_repo_root, load_profile, require_output_dir
from tools.action_protocol import NextActionKind, make_next


def _exists_and_nonempty(p: Path) -> tuple[bool, str]:
    if not p.exists():
        return False, "missing"
    try:
        if p.is_file() and p.stat().st_size <= 0:
            return False, "empty"
    except Exception:
        return False, "stat_error"
    return True, "ok"


def _load_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _run(argv: list[str], env: dict | None, timeout_sec: int | None) -> tuple[int, str]:
    p = subprocess.run(
        argv,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=env,
        timeout=timeout_sec,
    )
    return p.returncode, (p.stdout or "")


def _load_json_str(s: str) -> dict:
    try:
        obj = json.loads(s)
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _latest_file(path: Path, glob_pat: str) -> Path | None:
    try:
        items = list(path.glob(glob_pat))
    except Exception:
        return None
    items = [p for p in items if p.exists() and p.is_file()]
    if not items:
        return None
    try:
        items.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    except Exception:
        return items[0]
    return items[0]


def _safe_int(x: object, default: int = 0) -> int:
    try:
        return int(float(x)) if isinstance(x, (int, float)) else int(str(x).strip())
    except Exception:
        return int(default)


def _age_sec(now_ms: int, ts_ms: int | None) -> float | None:
    if not ts_ms or int(ts_ms) <= 0:
        return None
    try:
        return float(now_ms - int(ts_ms)) / 1000.0
    except Exception:
        return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="handover_check")
    ap.add_argument("--profile", default="")
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--run-production-gate-smoke", action="store_true")
    ap.add_argument("--gate-timeout-sec", type=int, default=900)
    ap.add_argument("--no-oneclick", action="store_true")
    ap.add_argument("--oneclick-timeout-sec", type=int, default=60)
    ap.add_argument("--write", default="", help="将报告写入指定路径（json）")
    ap.add_argument("--write-default", action="store_true", help='将报告写入 "$OUTPUT_DIR/evidence/handover/handover_check_<ts_ms>.json"')
    ap.add_argument("--pretty", action="store_true")
    args = ap.parse_args(argv)

    repo_root = get_repo_root()
    prof = load_profile(args.profile) if str(args.profile).strip() else {}
    merged_env = apply_env_overlay(dict(os.environ), get_profile_env(args.profile), override_existing=False)

    if str(args.output_dir).strip():
        merged_env["OUTPUT_DIR"] = str(args.output_dir).strip()

    output_dir = require_output_dir(env=merged_env)
    out_root = Path(output_dir)
    now_ms = int(time.time() * 1000)

    files = [
        "healthcheck.json",
        "live_pnl_snapshot.jsonl",
        "reconciliation_report.jsonl",
        "executor_events.jsonl",
        "alerts.jsonl",
        "daily_status.json",
        "daily_status_simple.md",
        "income_events.jsonl",
        "income_cursor.json",
        "daily_attribution.json",
        "cost_assumptions.json",
        "cost_deviation_report.json",
        "build_info.json",
    ]
    file_checks = []
    for name in files:
        ok, reason = _exists_and_nonempty(out_root / name)
        file_checks.append({"file": name, "ok": ok, "reason": reason})

    daily_status = _load_json(out_root / "daily_status.json")
    daily_attr_present = isinstance(daily_status.get("attribution", None), dict) if isinstance(daily_status, dict) else False
    cost_dev_present = bool(daily_status.get("cost_deviation_report", None)) if isinstance(daily_status, dict) else False

    issues = []
    for it in file_checks:
        if not it["ok"] and it["file"] in {
            "healthcheck.json",
            "live_pnl_snapshot.jsonl",
            "reconciliation_report.jsonl",
            "executor_events.jsonl",
            "daily_status.json",
        }:
            issues.append(f"missing_core_file:{it['file']}:{it['reason']}")
    if not daily_attr_present:
        issues.append("daily_status_missing_attribution")
    if not cost_dev_present:
        issues.append("daily_status_missing_cost_deviation_report")

    oneclick = None
    if not bool(args.no_oneclick):
        exe = sys.executable
        argv = [exe, "-m", "tools.oneclick_bundle", "--output-dir", str(output_dir), "--format", "json", "--timeout-sec", str(int(args.oneclick_timeout_sec))]
        rc = 0
        out = ""
        try:
            rc, out = _run(argv, env=merged_env, timeout_sec=max(1, int(args.oneclick_timeout_sec) + 10))
        except subprocess.TimeoutExpired:
            rc, out = 124, "TIMEOUT"
        obj = _load_json_str(out)
        oneclick = {
            "argv": argv,
            "rc": int(rc),
            "ok": (rc == 0) and bool(obj),
            "verdict": obj.get("verdict", None),
            "action": obj.get("action", None),
            "blockers": obj.get("blockers", None),
            "next": obj.get("next", None),
            "evidence": obj.get("evidence", None),
            "continuity": obj.get("continuity", None),
            "output_tail": out[-2000:],
        }
        if not oneclick.get("ok", False):
            issues.append("oneclick_bundle_fail")

    release_ev = None
    rel_latest = _latest_file(out_root / "evidence" / "releases", "release_evidence_*.json")
    if rel_latest is not None:
        rel = _load_json(rel_latest)
        release_ev = {"path": str(rel_latest).replace("\\", "/"), "ts_ms": rel.get("ts_ms", None), "release_name": rel.get("release_name", None), "ok": rel.get("ok", None)}

    health = _load_json(out_root / "healthcheck.json")
    health_ts = _safe_int(health.get("ts_ms", 0), 0) if isinstance(health, dict) else 0
    health_mode = str(health.get("mode", "") or "").strip() if isinstance(health, dict) else ""
    health_pause = bool(health.get("pause_entries", False)) if isinstance(health, dict) else False
    health_conn = health.get("connectivity", {}) if isinstance(health.get("connectivity", {}), dict) else {}
    health_conn_ok = health_conn.get("ok", None)
    health_conn_err = str(health_conn.get("error", "") or "").strip() or None

    ops = _load_json(out_root / "ops_state.json")
    ops_pause = bool(ops.get("pause_entries", False)) if isinstance(ops, dict) else False
    ops_ts = _safe_int(ops.get("ts_ms", 0), 0) if isinstance(ops, dict) else 0

    decision_bundle_present = (out_root / "decision_bundle.json").exists()
    build_info_present = (out_root / "build_info.json").exists()

    output_dir_kind = "unknown"
    if health_mode.upper() == "DRY_RUN" and out_root.name.lower() == "reports":
        output_dir_kind = "local_reports_dry_run"
    elif health_mode.upper() == "LIVE":
        output_dir_kind = "live"

    triage = {
        "output_dir_kind": output_dir_kind,
        "healthcheck": {
            "mode": health_mode or None,
            "ts_ms": (health_ts or None),
            "age_sec": _age_sec(now_ms, health_ts),
            "pause_entries": bool(health_pause),
            "connectivity_ok": health_conn_ok,
            "connectivity_error": health_conn_err,
        },
        "ops_state": {"pause_entries": bool(ops_pause), "ts_ms": (ops_ts or None), "age_sec": _age_sec(now_ms, ops_ts)},
        "decision_bundle_present": bool(decision_bundle_present),
        "build_info_present": bool(build_info_present),
        "release_evidence_present": bool(release_ev),
    }

    next_actions = []
    if output_dir_kind == "local_reports_dry_run":
        next_actions.append(
            make_next(
                kind=NextActionKind.SWITCH_OUTPUT_DIR,
                source="handover_check",
                params={"recommended_output_dir": "/var/lib/quant-sosofl/phase_e_current"},
                line='NEXT export OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current; python -m tools.quantctl handoff check --output-dir "$OUTPUT_DIR" --pretty',
            )
        )
    if _age_sec(now_ms, health_ts) is not None and float(_age_sec(now_ms, health_ts) or 0) > 3600:
        next_actions.append(
            make_next(
                kind=NextActionKind.CHECK_SYSTEMD_EXECUTOR_LOOP,
                source="handover_check",
                params={"unit": "quant-sosofl-phasee-executor-loop.service"},
                line="NEXT systemctl status quant-sosofl-phasee-executor-loop.service",
            )
        )
    if not decision_bundle_present:
        next_actions.append(
            make_next(
                kind=NextActionKind.CHECK_SYSTEMD_PIPELINE_CONTROLLER,
                source="handover_check",
                params={"unit": "quant-sosofl-phasee-pipeline-controller.timer"},
                line="NEXT systemctl status quant-sosofl-phasee-pipeline-controller.timer",
            )
        )
        next_actions.append(
            make_next(
                kind=NextActionKind.RUN_PIPELINE_CONTROLLER,
                source="handover_check",
                params={"policy": "configs/phase_e_pipeline_policy.json"},
                line='NEXT python -m tools.phase_e_pipeline_controller --policy configs/phase_e_pipeline_policy.json --output-dir "$OUTPUT_DIR"',
            )
        )
        next_actions.append(
            make_next(
                kind=NextActionKind.RUN_PRODUCTION_GATE,
                source="handover_check",
                params={"profile": "smoke"},
                line="NEXT python -m tools.production_gate --profile smoke",
            )
        )
    if bool(health_pause or ops_pause):
        next_actions.append(
            make_next(
                kind=NextActionKind.INSPECT_RESUME_BLOCKERS,
                source="handover_check",
                params={},
                line='NEXT python -m tools.quantctl oneclick resume --output-dir "$OUTPUT_DIR"',
            )
        )
        next_actions.append(
            make_next(
                kind=NextActionKind.RESUME_APPLY,
                source="handover_check",
                params={"apply": True},
                line='NEXT OPS_PAUSE_REASON=oneclick_resume python -m tools.quantctl oneclick resume --output-dir "$OUTPUT_DIR" --apply',
            )
        )
    if not release_ev:
        next_actions.append(
            make_next(
                kind=NextActionKind.RUN_RELEASE_EVIDENCE,
                source="handover_check",
                params={"write": "$OUTPUT_DIR/evidence/releases/release_evidence_manual.json"},
                line='NEXT python -m tools.release_evidence --write "$OUTPUT_DIR/evidence/releases/release_evidence_manual.json"',
            )
        )

    gate = None
    if bool(args.run_production_gate_smoke):
        exe = sys.executable
        gate_argv = [exe, "-m", "tools.production_gate", "--profile", "smoke"]
        rc = 0
        out = ""
        try:
            rc, out = _run(gate_argv, env=merged_env, timeout_sec=max(1, int(args.gate_timeout_sec)))
        except subprocess.TimeoutExpired:
            rc, out = 124, "TIMEOUT"
        gate = {"argv": gate_argv, "rc": int(rc), "ok": rc == 0, "output_tail": out[-2000:]}
        if rc != 0:
            issues.append("production_gate_smoke_fail")

    report = {
        "ts_ms": now_ms,
        "repo_root": str(repo_root).replace("\\", "/"),
        "profile": str(args.profile or ""),
        "profile_config": prof if isinstance(prof, dict) else {},
        "output_dir": str(output_dir).replace("\\", "/"),
        "checks": {
            "files": file_checks,
            "daily_status_has_attribution": bool(daily_attr_present),
            "daily_status_has_cost_deviation_report": bool(cost_dev_present),
            "oneclick_bundle": oneclick,
            "latest_release_evidence": release_ev,
            "triage": triage,
            "next_actions": next_actions,
        },
        "gate": gate,
        "ok": len(issues) == 0,
        "issues": issues,
    }

    write_path = None
    if str(args.write or "").strip():
        write_path = Path(str(args.write)).expanduser()
    elif bool(args.write_default):
        write_path = (out_root / "evidence" / "handover" / f"handover_check_{now_ms}.json").resolve()
    if write_path is not None:
        try:
            write_path.parent.mkdir(parents=True, exist_ok=True)
            write_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            report["report_path"] = str(write_path).replace("\\", "/")
        except Exception:
            report["report_path"] = ""

    print(json.dumps(report, ensure_ascii=False, indent=2 if args.pretty else None))
    if issues:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

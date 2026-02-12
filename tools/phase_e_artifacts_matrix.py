import argparse
import json
import re
from pathlib import Path


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _read_text(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""


def _parse_unit_kv(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith(";"):
            continue
        if line.startswith("[") and line.endswith("]"):
            continue
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[str(k).strip()] = str(v).strip()
    return out


def _read_phasee_units() -> dict:
    root = _repo_root()
    systemd_dir = root / "deploy" / "systemd"
    services = sorted(systemd_dir.glob("quant-sosofl-phasee-*.service"), key=lambda p: p.name)
    timers = sorted(systemd_dir.glob("quant-sosofl-phasee-*.timer"), key=lambda p: p.name)

    svc_map: dict[str, dict] = {}
    for p in services:
        kv = _parse_unit_kv(_read_text(p))
        svc_map[p.name] = {
            "path": p.as_posix(),
            "description": kv.get("Description", ""),
            "working_directory": kv.get("WorkingDirectory", ""),
            "environment_file": kv.get("EnvironmentFile", ""),
            "exec_start_pre": kv.get("ExecStartPre", ""),
            "exec_start": kv.get("ExecStart", ""),
        }

    timer_map: dict[str, dict] = {}
    for p in timers:
        kv = _parse_unit_kv(_read_text(p))
        unit = kv.get("Unit", "")
        timer_map[p.name] = {
            "path": p.as_posix(),
            "unit": unit,
            "on_calendar": kv.get("OnCalendar", ""),
            "on_boot_sec": kv.get("OnBootSec", ""),
            "on_unit_active_sec": kv.get("OnUnitActiveSec", ""),
            "randomized_delay_sec": kv.get("RandomizedDelaySec", ""),
        }

    units: list[dict] = []
    for name, svc in svc_map.items():
        base = name.replace(".service", "")
        timer = timer_map.get(f"{base}.timer")
        units.append(
            {
                "service": name,
                "timer": timer.get("path") if timer else "",
                "schedule": {
                    "on_calendar": (timer or {}).get("on_calendar", ""),
                    "on_boot_sec": (timer or {}).get("on_boot_sec", ""),
                    "on_unit_active_sec": (timer or {}).get("on_unit_active_sec", ""),
                    "randomized_delay_sec": (timer or {}).get("randomized_delay_sec", ""),
                },
                **svc,
            }
        )
    return {"services": svc_map, "timers": timer_map, "units": units}


def _tool_outputs_by_service() -> dict[str, dict]:
    out_dir = "/var/lib/quant-sosofl/phase_e_current"
    return {
        "quant-sosofl-phasee-executor-loop.service": {
            "writes": [
                "healthcheck.json",
                "executor_events.jsonl",
                "risk_events.jsonl",
                "reconciliation_report.jsonl",
                "alerts.jsonl",
                "live_pnl_snapshot.jsonl",
                "oms_state.json",
                "live_pnl_daily.csv",
            ]
        },
        "quant-sosofl-phasee-production-gate.service": {
            "writes": [f"acceptance_runs/<run_id>/production_gate_report.json", f"acceptance_runs/<run_id>/production_gate.log", "alerts.jsonl"]
        },
        "quant-sosofl-phasee-production-gate-evidence.service": {
            "writes": [
                "evidence/production_gate/production_gate_evidence_latest.json",
                "evidence/production_gate/production_gate_evidence_YYYYMMDD_HHMMSS.json",
                "evidence/production_gate/production_gate_evidence_alert_state.json",
                "alerts.jsonl (optional)",
            ]
        },
        "quant-sosofl-phasee-status-snapshot.service": {
            "writes": ["status_snapshot.json", "snapshots/status_snapshot_latest.json", "snapshots/status_snapshot_<ts_ms>.json"]
        },
        "quant-sosofl-phasee-error-budget.service": {"writes": ["error_budget_report.json"]},
        "quant-sosofl-phasee-capital-readiness.service": {"writes": ["capital_readiness_report.json"]},
        "quant-sosofl-phasee-daily-attribution.service": {"writes": ["daily_attribution.json"]},
        "quant-sosofl-phasee-cost-deviation-report.service": {"writes": ["cost_deviation_report.json", "cost_deviation_events.jsonl"]},
        "quant-sosofl-phasee-profitability-soft-gate.service": {"writes": ["phase_e_profitability_soft_gate_report.json", "alerts.jsonl (on fail)"]},
        "quant-sosofl-phasee-official-alignment.service": {"writes": ["official_alignment_report.json", "binance_official_alignment_state.json", "alerts.jsonl"]},
        "quant-sosofl-phasee-multi-symbol-evidence.service": {"writes": ["evidence/multi_symbol_positions/multi_symbol_positions_YYYYMMDD_HHMMSS.json"]},
        "quant-sosofl-phasee-weekly-profit-review.service": {"writes": ["weekly_profit_review.json", "weekly_profit_review_<week>.json"]},
        "quant-sosofl-phasee-overlay-calibration.service": {"writes": ["options_expiry_overlay_calibration_report.json"]},
        "quant-sosofl-phasee-alert-notifier.service": {"writes": ["telegram_notifier_state.json"]},
        "quant-sosofl-phasee-auto-remediate.service": {"writes": ["auto_remediate_state.json", "alerts.jsonl"]},
        "quant-sosofl-phasee-auto-upgrade.service": {"writes": ["phase_e_auto_upgrade_state.json", "alerts.jsonl"]},
        "quant-sosofl-phasee-auto-rollback.service": {"writes": ["ops_state.json", "alerts.jsonl"]},
        "quant-sosofl-phasee-daily-status.service": {"writes": ["daily_status_simple.md", "custom_reports:daily_status.json"]},
        "quant-sosofl-phasee-daily-gate.service": {
            "writes": [
                "daily_reports:daily_summary_YYYYMMDD.json",
                "daily_reports:b_stage_summary_YYYYMMDD.json",
                "daily_beta_scans/beta_scan_YYYYMMDD.csv",
                "daily_beta_scans/symbols_whitelist_YYYYMMDD.csv",
                "alerts.jsonl (on no-go)",
            ]
        },
        "quant-sosofl-phasee-plan-publish.service": {
            "writes": [
                "plan_publish_report.json",
                "plan_publish_events.jsonl",
                "plan_gen/stage/<date>_<ts>_<strategy>/execution_plan_<date>.csv",
                "plan_gen/published/<strategy>/execution_plan_<date>.csv (when --publish)",
                "execution_plan_<date>.csv (when --publish)",
                "execution_plan_latest.txt (when --publish)",
            ]
        },
        "quant-sosofl-phasee-strategy-refresh.service": {"writes": ["strategy_refresh_report.json", "strategy_refresh_events.jsonl", "plan_publish_report.json (via plan_publish)"]},
        "quant-sosofl-phasee-pipeline-controller.service": {
            "writes": [
                "pipeline_report.json",
                "pipeline_events.jsonl",
                "phase_e_soft_gate_report.json",
                "soft_gate_events.jsonl",
                "decision_bundle.json",
                "decision_summary.json",
                "decision_summary.md",
                "pipeline_state.json",
                "effective_cost_floor_report.json (conditional)",
                "risk_budget_report.json (conditional)",
                "position_risk_report.json (conditional)",
                "concentration_budget_report.json (conditional)",
                "concentration_sizing_report.json (conditional)",
                "research_guardrails_report.json (conditional)",
                "m14_calibration_report.json (conditional)",
            ]
        },
        "out_dir": {"value": out_dir},
    }


def _artifact_consumers() -> list[dict]:
    return [
        {"artifact": "decision_bundle.json", "producers": ["phase_e_pipeline_controller"], "consumers": ["phase_e_continuity_check", "phase_e_auto_upgrade"]},
        {"artifact": "pipeline_report.json", "producers": ["phase_e_pipeline_controller"], "consumers": ["phase_e_auto_upgrade", "telegram_notifier"]},
        {"artifact": "phase_e_soft_gate_report.json", "producers": ["phase_e_pipeline_controller"], "consumers": ["ops/triage (human)"]},
        {"artifact": "status_snapshot.json", "producers": ["phase_e_status_snapshot"], "consumers": ["ops/triage (human)", "phase_e_daily_checklist (human)"]},
        {"artifact": "error_budget_report.json", "producers": ["error_budget_report"], "consumers": ["phase_e_pipeline_controller", "phase_e_plan_publish", "phase_e_auto_upgrade"]},
        {"artifact": "capital_readiness_report.json", "producers": ["capital_readiness_report"], "consumers": ["phase_e_pipeline_controller", "phase_e_auto_upgrade", "weekly_profit_review"]},
        {"artifact": "cost_deviation_report.json", "producers": ["cost_deviation_report"], "consumers": ["daily_status", "weekly_profit_review", "m14_profitability_check", "effective_cost_floor_report", "net_alpha/strategy_screening_report"]},
        {"artifact": "daily_attribution.json", "producers": ["daily_attribution"], "consumers": ["m14_calibration_report", "m14_profitability_check", "cost_deviation_report (reads attribution)"]},
        {"artifact": "official_alignment_report.json", "producers": ["binance_official_alignment_monitor"], "consumers": ["m21_official_alignment_gate", "pack_phasee_evidence"]},
        {"artifact": "production_gate_report.json", "producers": ["production_gate"], "consumers": ["phase_e_pipeline_controller", "phase_e_continuity_check", "phase_e_status_snapshot", "m16_phase_e_upgrade_gate", "weekly_profit_review", "error_budget_report"]},
        {"artifact": "plan_publish_report.json", "producers": ["phase_e_plan_publish"], "consumers": ["alpha_canary_gate", "pack_phasee_evidence"]},
        {"artifact": "execution_plan_latest.txt", "producers": ["phase_e_plan_publish"], "consumers": ["phase_e_pipeline_controller", "alpha_canary_gate", "directional_exec_quality_daily", "concentration_plan_sizer"]},
    ]


def _extract_lock_path(exec_start: str) -> str:
    s = str(exec_start or "")
    m = re.search(r"\bflock\b\s+-n\s+(\S+)", s)
    return m.group(1) if m else ""


def _md_escape(s: str) -> str:
    return str(s or "").replace("|", "\\|").strip()


def _render_markdown(units: dict) -> str:
    phasee = _read_phasee_units()
    tool_map = _tool_outputs_by_service()
    lines = []
    lines.append("# Phase E 产物契约与定时器映射")
    lines.append("")
    lines.append("目标：把 Phase E 的 systemd 定时器、入口命令、互斥锁与输出产物对齐成一张可审计的“证据链地图”。")
    lines.append("")
    lines.append(f"- 默认 OUTPUT_DIR（生产推荐）：{tool_map.get('out_dir', {}).get('value')}")
    lines.append("- Phase E env 文件：/etc/quant-sosofl/env.phase_e（systemd units 读取）")
    lines.append("")
    lines.append("## 定时器与入口")
    lines.append("| Unit | Schedule | ExecStart | Lock | Writes |")
    lines.append("|---|---|---|---|---|")
    for u in phasee.get("units", []):
        svc = str(u.get("service") or "")
        sched = u.get("schedule", {}) if isinstance(u.get("schedule", {}), dict) else {}
        sch = ", ".join([x for x in [sched.get("on_calendar"), sched.get("on_boot_sec"), sched.get("on_unit_active_sec")] if str(x or "").strip()])
        exec_start = str(u.get("exec_start") or "")
        lock = _extract_lock_path(exec_start)
        writes = tool_map.get(svc, {}).get("writes", [])
        w = "<br/>".join([_md_escape(x) for x in (writes or [])]) if isinstance(writes, list) else ""
        lines.append(
            "| {unit} | {sch} | {cmd} | {lock} | {w} |".format(
                unit=_md_escape(svc.replace(".service", "")),
                sch=_md_escape(sch),
                cmd=_md_escape(exec_start),
                lock=_md_escape(lock),
                w=w,
            )
        )
    lines.append("")
    lines.append("## 核心产物：生产者与消费者")
    lines.append("| Artifact | Producers | Consumers |")
    lines.append("|---|---|---|")
    for row in _artifact_consumers():
        lines.append(
            "| {a} | {p} | {c} |".format(
                a=_md_escape(row.get("artifact", "")),
                p=_md_escape(", ".join(row.get("producers") or [])),
                c=_md_escape(", ".join(row.get("consumers") or [])),
            )
        )
    lines.append("")
    lines.append("## 备注：控制面互斥")
    lines.append("- 当启用 PHASEE_CONTROL_PLANE_ENFORCE=1 时，发布/升档/回滚/止血等“写控制面状态”的动作需要双钥匙解锁并抢占 phasee_control_plane.lock。")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--format", choices=["json", "md"], default="json")
    ap.add_argument("--write", default="")
    args = ap.parse_args(argv)

    units = _read_phasee_units()
    payload = {
        "phasee_units": units,
        "outputs_by_service": _tool_outputs_by_service(),
        "artifact_consumers": _artifact_consumers(),
    }

    if args.format == "md":
        text = _render_markdown(units)
    else:
        text = json.dumps(payload, ensure_ascii=False, indent=2)

    if str(args.write or "").strip():
        p = Path(str(args.write)).resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

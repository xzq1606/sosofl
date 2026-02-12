from __future__ import annotations

from typing import Any, TypedDict


class SuggestedActionName:
    CHECK_DAILY_REPORT_TIMERS = "CHECK_DAILY_REPORT_TIMERS"
    RUN_DAILY_REPORTS_BACKFILL_REPORT = "RUN_DAILY_REPORTS_BACKFILL_REPORT"
    RUN_DAILY_REPORTS_BACKFILL_STUB = "RUN_DAILY_REPORTS_BACKFILL_STUB"
    RUN_DAILY_REPORTS_BACKFILL_RECONSTRUCT = "RUN_DAILY_REPORTS_BACKFILL_RECONSTRUCT"


class NextActionKind:
    DAILY_REPORTS_BACKFILL = "daily_reports_backfill"
    RESUME_APPLY = "resume_apply"
    AUTO_UPGRADE_DRY_RUN = "auto_upgrade_dry_run"
    CONTINUE_SOAK = "continue_soak"
    FIX_STOP_CHAIN = "fix_stop_chain"
    WAIT_DAY0_SAMPLE = "wait_day0_sample"
    INSPECT_RESUME_BLOCKERS = "inspect_resume_blockers"
    SWITCH_OUTPUT_DIR = "switch_output_dir"
    CHECK_SYSTEMD_EXECUTOR_LOOP = "check_systemd_executor_loop"
    CHECK_SYSTEMD_PIPELINE_CONTROLLER = "check_systemd_pipeline_controller"
    RUN_PIPELINE_CONTROLLER = "run_pipeline_controller"
    RUN_PRODUCTION_GATE = "run_production_gate"
    RUN_RELEASE_EVIDENCE = "run_release_evidence"
    CONTINUE = "continue"


class NextAction(TypedDict, total=False):
    kind: str
    source: str
    params: dict
    line: str


class SuggestedAction(TypedDict, total=False):
    action: str
    reason: str
    detail: Any


def suggested_to_next_kind(action: str) -> str | None:
    a = str(action or "").strip()
    if a in {
        SuggestedActionName.RUN_DAILY_REPORTS_BACKFILL_REPORT,
        SuggestedActionName.RUN_DAILY_REPORTS_BACKFILL_STUB,
        SuggestedActionName.RUN_DAILY_REPORTS_BACKFILL_RECONSTRUCT,
    }:
        return NextActionKind.DAILY_REPORTS_BACKFILL
    return None


def backfill_mode_from_suggested(action: str) -> tuple[str, bool]:
    a = str(action or "").strip()
    if a == SuggestedActionName.RUN_DAILY_REPORTS_BACKFILL_STUB:
        return "stub", False
    if a == SuggestedActionName.RUN_DAILY_REPORTS_BACKFILL_RECONSTRUCT:
        return "reconstruct", True
    return "report", False


def make_next(*, kind: str, source: str, params: dict | None, line: str) -> NextAction:
    out: NextAction = {"kind": str(kind), "source": str(source), "line": str(line)}
    if params is not None:
        out["params"] = params
    return out


def make_suggested(*, action: str, reason: str, detail: Any = None) -> SuggestedAction:
    out: SuggestedAction = {"action": str(action), "reason": str(reason)}
    if detail is not None:
        out["detail"] = detail
    return out

from __future__ import annotations

import argparse
import ast
import json
import os
import subprocess
import sys
from pathlib import Path


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _python_bin() -> str:
    return sys.executable


def _run_module(module: str, args: list[str], *, env: dict[str, str] | None, dry_run: bool) -> int:
    cmd = [_python_bin(), "-m", module] + list(args or [])
    if dry_run:
        print(" ".join(cmd))
        return 0
    res = subprocess.run(cmd, cwd=str(_repo_root()), env=env, text=True)
    return int(res.returncode)


def _run_script(script_relpath: str, args: list[str], *, env: dict[str, str] | None, dry_run: bool) -> int:
    script_path = (_repo_root() / str(script_relpath)).resolve()
    cmd = [_python_bin(), str(script_path)] + list(args or [])
    if dry_run:
        print(" ".join(cmd))
        return 0
    res = subprocess.run(cmd, cwd=str(_repo_root()), env=env, text=True)
    return int(res.returncode)


def _run_module_capture(module: str, args: list[str], *, env: dict[str, str] | None, dry_run: bool) -> tuple[int, str]:
    cmd = [_python_bin(), "-m", module] + list(args or [])
    if dry_run:
        print(" ".join(cmd))
        return 0, ""
    res = subprocess.run(cmd, cwd=str(_repo_root()), env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return int(res.returncode), str(res.stdout or "")


def _merged_env(output_dir: str | None, extra_env: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ)
    if output_dir:
        env["OUTPUT_DIR"] = str(output_dir)
    if extra_env:
        for k, v in extra_env.items():
            if v is None:
                continue
            env[str(k)] = str(v)
    env["PYTHONPATH"] = str(_repo_root())
    return env


def _add_common_io(ap: argparse.ArgumentParser) -> None:
    ap.add_argument("--output-dir", default="", help="覆盖 OUTPUT_DIR（默认读取环境变量）")
    ap.add_argument("--dry-run", action="store_true", help="只打印将执行的命令，不实际执行")


def _parse_json_output(text: str) -> dict:
    try:
        obj = json.loads(text)
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _parse_dict_output(text: str) -> dict:
    try:
        obj = ast.literal_eval(text.strip())
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _print_handoff_capsule(
    *,
    output_dir: str,
    audit_dir: str,
    audit_archive: str,
    evidence_pack: str,
    run_id: str | None,
) -> None:
    pack_path = evidence_pack or ""
    audit_path = audit_archive or audit_dir
    run_hint = run_id or "latest"
    lines = [
        "交接胶囊：",
        "- 本次目标：一键生成交接审计包与证据包",
        "- 现状诊断（确认了哪些事实）：以 OUTPUT_DIR 与 decision_bundle 为唯一裁判口径",
        "- 我做了什么（关键文件/入口）：生成 ops_audit_pack 与 phasee_evidence_pack",
        "- 我没做什么（刻意不碰的范围）：未执行升档/止血等控制面写操作",
        "- 验证（跑了什么/看了哪些产物路径）：ops_audit_pack + pack_phasee_evidence",
        "- 结论（READY/HOLD/GO/NO-GO 等）：READY",
        f"- 证据三元组（路径 + ts_ms + gate report）：路径={pack_path or audit_path} ts_ms=see {audit_dir}/meta.json gate_report=see {output_dir}/acceptance_runs/{run_hint}/production_gate_report.json",
        "- 风险与回滚（撤销步骤与影响范围）：仅生成证据包与审计包，无需回滚",
        "- 下一步（按优先级 1-3 条）：1) 交接会上复述 decision_bundle 与 refs 2) 完成交接演练 3) 签收表落盘",
    ]
    print("\n".join(lines))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="quantctl")
    sub = ap.add_subparsers(dest="cmd", required=True)

    ap_qa = sub.add_parser("qa", help="质量与自检")
    sub_qa = ap_qa.add_subparsers(dest="qa_cmd", required=True)
    ap_qa_run = sub_qa.add_parser("run", help="运行仓库自检（qa_check）")
    _add_common_io(ap_qa_run)

    ap_ops = sub.add_parser("ops", help="运维与止血（控制面）")
    _add_common_io(ap_ops)
    sub_ops = ap_ops.add_subparsers(dest="ops_cmd", required=True)
    ap_pause = sub_ops.add_parser("pause", help="暂停/恢复开仓（写 ops_state.json）")
    ap_pause.add_argument("action", choices=["on", "off", "status"])
    ap_pause.add_argument("--reason", default="")
    ap_snapshot = sub_ops.add_parser("snapshot", help="生成运维快照（可选包含 systemd/timers/locks）")
    ap_snapshot.add_argument("--env-file", default="")
    ap_snapshot.add_argument("--repo-dir", default=".")
    ap_snapshot.add_argument("--pretty", action="store_true")
    ap_snapshot.add_argument("--run-qa-check", action="store_true")
    ap_snapshot.add_argument("--run-production-gate", action="store_true")

    ap_release = sub.add_parser("release", help="发布与证据链")
    sub_release = ap_release.add_subparsers(dest="rel_cmd", required=True)
    ap_rel_bundle = sub_release.add_parser("bundle", help="生成发布包（含 sha256sum）")
    ap_rel_bundle.add_argument("--repo-dir", default="")
    ap_rel_bundle.add_argument("--out-dir", default="")
    ap_rel_bundle.add_argument("--release-name", default="")
    ap_rel_bundle.add_argument("--mode", default="full")
    ap_rel_bundle.add_argument("--key-file", action="append", default=[])
    ap_rel_bundle.add_argument("--exclude", action="append", default=[])
    _add_common_io(ap_rel_bundle)
    ap_rel_verify = sub_release.add_parser("verify", help="核验 release（sha256sum 与 repo）")
    ap_rel_verify.add_argument("--repo-dir", default="")
    ap_rel_verify.add_argument("--sha256sum", default="")
    ap_rel_verify.add_argument("--write-report", default="")
    _add_common_io(ap_rel_verify)
    ap_rel_evidence = sub_release.add_parser("evidence", help="写入 release 证据链（hash/env/systemd 摘要）")
    ap_rel_evidence.add_argument("--repo-dir", default="")
    ap_rel_evidence.add_argument("--env-file", default="")
    ap_rel_evidence.add_argument("--write", default="")
    ap_rel_evidence.add_argument("--release-id", default="")
    _add_common_io(ap_rel_evidence)

    ap_server = sub.add_parser("server", help="服务器验收与一致性（发布契约）")
    _add_common_io(ap_server)
    sub_server = ap_server.add_subparsers(dest="server_cmd", required=True)
    ap_sa = sub_server.add_parser("acceptance", help="服务器验收（单报告，一键 NO-GO）")
    _add_common_io(ap_sa)
    ap_sa.add_argument("--repo-dir", default=".")
    ap_sa.add_argument("--sha256sum", default="sha256sum.txt")
    ap_sa.add_argument("--env-file", default="")
    ap_sa.add_argument("--write-report", default="")
    ap_sa.add_argument("--run-qa-check", action="store_true")
    ap_sa.add_argument("--run-production-gate", action="store_true")
    ap_sa.add_argument("--continuity-window-minutes", type=int, default=60)
    ap_sa.add_argument("--continuity-write-alert", action="store_true")
    ap_sa.add_argument("--profiles", default="")

    ap_phasee = sub.add_parser("phasee", help="Phase E（裁判/门禁/放量）")
    _add_common_io(ap_phasee)
    sub_phasee = ap_phasee.add_subparsers(dest="phasee_cmd", required=True)

    ap_gate = sub_phasee.add_parser("gate", help="门禁（只读产物）")
    sub_gate = ap_gate.add_subparsers(dest="gate_cmd", required=True)
    ap_gate_prod = sub_gate.add_parser("production", help="production_gate（GO/NO-GO）")
    ap_gate_prod.add_argument("--profile", default="")
    ap_gate_prod.add_argument("--m6-cfg", default="")
    ap_gate_prod.add_argument("--wait-sec", type=int, default=0)
    ap_gate_prod.add_argument("--poll-sec", type=int, default=15)

    ap_gate_testnet = sub_gate.add_parser("testnet-live", help="testnet_live_gate（30m/分钟级验收）")
    ap_gate_testnet.add_argument("--window-minutes", type=int, default=30)
    ap_gate_testnet.add_argument("--max-error-rate", type=float, default=0.05)
    ap_gate_testnet.add_argument("--min-loops", type=int, default=10)
    ap_gate_testnet.add_argument("--require-live-mode", action="store_true")
    ap_gate_testnet.add_argument("--write-report", default="")

    ap_judge = sub_phasee.add_parser("judge", help="裁判（写入 decision_bundle 等）")
    sub_judge = ap_judge.add_subparsers(dest="judge_cmd", required=True)
    ap_pipeline = sub_judge.add_parser("pipeline", help="运行 Phase E pipeline controller")
    ap_pipeline.add_argument("--policy", default="configs/phase_e_pipeline_policy.json")
    ap_pipeline.add_argument("--apply", action="store_true")

    ap_conclude = sub_judge.add_parser("conclude", help="运行自动结论（不做升档写盘）")
    ap_conclude.add_argument("--write-latest", action="store_true")
    ap_conclude.add_argument("--write-alert", action="store_true")

    ap_snapshot = sub_judge.add_parser("status-snapshot", help="产出 status_snapshot.json")
    ap_cont = sub_judge.add_parser("continuity", help="连续性检查（产物是否断档/卡死）")
    ap_cont.add_argument("--window-minutes", type=int, default=60)
    ap_cont.add_argument("--write-alert", action="store_true")

    ap_report = sub_phasee.add_parser("report", help="报表（盈利/运维可见）")
    sub_report = ap_report.add_subparsers(dest="report_cmd", required=True)
    sub_report.add_parser("daily-status", help="daily_status（日报/归因/成本）")
    ap_weekly = sub_report.add_parser("weekly-profit", help="weekly_profit_review（周复盘）")
    ap_weekly.add_argument("--out-json", default="")
    ap_shadow_cc = sub_report.add_parser("shadow-cc", help="Shadow / Champion-Challenger 对比（只读）")
    ap_shadow_cc.add_argument("--shadow-dir", default="")
    ap_shadow_cc.add_argument("--challenger-screening-cfg", default="")
    ap_shadow_cc.add_argument("--whitelist-csv", default="")
    ap_shadow_cc.add_argument("--base-alpha-cfg", default="")
    ap_shadow_cc.add_argument("--plan-publish-alpha-cfg", default="")
    ap_shadow_cc.add_argument("--max-positions", type=int, default=0)
    ap_shadow_cc_cal = sub_report.add_parser("shadow-cc-calibration", help="Shadow C/C 门禁阈值校准报告")
    ap_shadow_cc_cal.add_argument("--max-reports", type=int, default=200)
    ap_shadow_cc_cal.add_argument("--cfg", default="configs/shadow_cc_gate_policy.json")
    ap_shadow_cc_cal.add_argument("--write-report", action="store_true")

    ap_rollout = sub_phasee.add_parser("rollout", help="放量（升档）")
    sub_rollout = ap_rollout.add_subparsers(dest="rollout_cmd", required=True)
    ap_up = sub_rollout.add_parser("upgrade", help="phase_e_auto_upgrade（默认 dry-run）")
    ap_up.add_argument("--current-profile", default="")
    ap_up.add_argument("--required-consecutive", type=int, default=8)
    ap_up.add_argument("--max-age-sec", type=int, default=3 * 3600)
    ap_up.add_argument("--execute", action="store_true")
    ap_cons = sub_rollout.add_parser("profile-consistency", help="rollout profile 一致性检查（notional/short-only）")
    ap_cons.add_argument("--profiles", default="")
    ap_env = sub_rollout.add_parser("apply-env-profile", help="把 profile.env 应用到 env.phase_e（默认 dry-run）")
    ap_env.add_argument("--profile", required=True)
    ap_env.add_argument("--env-path", default="/etc/quant-sosofl/env.phase_e")
    ap_env.add_argument("--no-override-existing", action="store_true")
    ap_env.add_argument("--execute", action="store_true")
    ap_promote = sub_rollout.add_parser("promote", help="策略切换：自动 promote challenger（默认 dry-run）")
    ap_promote.add_argument("--required-consecutive", type=int, default=3)
    ap_promote.add_argument("--shadow-cc-gate-cfg", default="configs/shadow_cc_gate_policy.json")
    ap_promote.add_argument("--gate-max-age-sec", type=int, default=6 * 3600)
    ap_promote.add_argument("--refresh-now", action="store_true")
    ap_promote.add_argument("--rollback", action="store_true")
    ap_promote.add_argument("--rollback-run-id", default="")
    ap_promote.add_argument("--execute", action="store_true")

    ap_autopilot = sub_phasee.add_parser("autopilot", help="一键裁判+一键执行（显式 --apply 才执行）")
    _add_common_io(ap_autopilot)
    ap_autopilot.add_argument("--policy", default="configs/phase_e_pipeline_policy.json")
    ap_autopilot.add_argument("--run-conclude", action=argparse.BooleanOptionalAction, default=False)
    ap_autopilot.add_argument("--resume-policy", default="configs/oneclick_resume_policy.json")
    ap_autopilot.add_argument("--timeout-sec", type=float, default=20.0)
    ap_autopilot.add_argument("--apply", action="store_true")

    ap_one = sub.add_parser("oneclick", help="一键运维（状态/结论/恢复开仓）")
    sub_one = ap_one.add_subparsers(dest="oneclick_cmd", required=True)
    ap_one_status = sub_one.add_parser("status", help="输出一行状态 + 证据")
    _add_common_io(ap_one_status)
    ap_one_status.add_argument("--format", choices=["text", "json"], default="text")
    ap_one_conclude = sub_one.add_parser("conclude", help="输出一行结论 + 证据三元组")
    _add_common_io(ap_one_conclude)
    ap_one_conclude.add_argument("--format", choices=["text", "json"], default="text")
    ap_one_conclude.add_argument("--no-run-conclude", action="store_true")
    ap_one_resume = sub_one.add_parser("resume", help="恢复开仓：默认只判定，--apply 才执行")
    _add_common_io(ap_one_resume)
    ap_one_resume.add_argument("--format", choices=["text", "json"], default="text")
    ap_one_resume.add_argument("--apply", action="store_true")
    ap_one_resume.add_argument("--window-sec", type=int, default=600)
    ap_one_resume.add_argument("--probe-max-age-sec", type=int, default=120)
    ap_one_resume.add_argument("--no-require-gate", action="store_true")
    ap_one_resume.add_argument("--gate-max-age-sec", type=int, default=3600)
    ap_one_resume.add_argument("--reason", default="")
    ap_one_bundle = sub_one.add_parser("bundle", help="汇总输出：status+conclude+resume_check")
    _add_common_io(ap_one_bundle)
    ap_one_bundle.add_argument("--format", choices=["text", "json"], default="text")
    ap_one_bundle.add_argument("--run-conclude", action=argparse.BooleanOptionalAction, default=False)
    ap_one_bundle.add_argument("--resume-policy", default="configs/oneclick_resume_policy.json")
    ap_one_bundle.add_argument("--timeout-sec", type=float, default=12.0)
    ap_one_day0 = sub_one.add_parser("day0", help="Day0 验收：真实成交/费用/资金费样本")
    _add_common_io(ap_one_day0)
    ap_one_day0.add_argument("--format", choices=["text", "json"], default="text")
    ap_one_day0.add_argument("--window-hours", type=float, default=6.0)
    ap_one_stop = sub_one.add_parser("stop", help="Stop/条件单链路验收（-4120 防线）")
    _add_common_io(ap_one_stop)
    ap_one_stop.add_argument("--format", choices=["text", "json"], default="text")
    ap_one_stop.add_argument("--window-minutes", type=float, default=60.0)
    ap_one_execute = sub_one.add_parser("execute", help="执行一键（显式 --apply 才执行）")
    _add_common_io(ap_one_execute)
    ap_one_execute.add_argument("--format", choices=["text", "json"], default="text")
    ap_one_execute.add_argument("--apply", action="store_true")
    ap_one_execute.add_argument("--run-conclude", action=argparse.BooleanOptionalAction, default=False)
    ap_one_execute.add_argument("--resume-policy", default="configs/oneclick_resume_policy.json")
    ap_one_execute.add_argument("--timeout-sec", type=float, default=20.0)

    ap_handoff = sub.add_parser("handoff", help="一键交接（审计包+证据包+胶囊）")
    _add_common_io(ap_handoff)
    sub_handoff = ap_handoff.add_subparsers(dest="handoff_cmd", required=True)
    ap_handoff_pack = sub_handoff.add_parser("pack", help="生成交接审计包与证据包")
    ap_handoff_pack.add_argument("--env-file", default="")
    ap_handoff_pack.add_argument("--repo-dir", default=".")
    ap_handoff_pack.add_argument("--profile", default="smoke")
    ap_handoff_pack.add_argument("--run-id", default="")
    ap_handoff_pack.add_argument("--out-dir", default="")
    ap_handoff_check = sub_handoff.add_parser("check", help="交接自检（handover_check，包含 oneclick 摘要与 next）")
    _add_common_io(ap_handoff_check)
    ap_handoff_check.add_argument("--profile", default="")
    ap_handoff_check.add_argument("--run-production-gate-smoke", action="store_true")
    ap_handoff_check.add_argument("--gate-timeout-sec", type=int, default=900)
    ap_handoff_check.add_argument("--no-oneclick", action="store_true")
    ap_handoff_check.add_argument("--oneclick-timeout-sec", type=int, default=60)
    ap_handoff_check.add_argument("--write", default="")
    ap_handoff_check.add_argument("--write-default", action="store_true")
    ap_handoff_check.add_argument("--pretty", action="store_true")
    ap_handoff_prompt = sub_handoff.add_parser("prompt", help="生成可复制的一键交接提示词（给下一个 Trae GPT-5.2）")
    _add_common_io(ap_handoff_prompt)
    ap_handoff_prompt.add_argument("--no-run", action="store_true")
    ap_handoff_prompt.add_argument("--include-recent-changes-snippet", action="store_true")

    args = ap.parse_args(argv)
    out = str(getattr(args, "output_dir", "") or "").strip()
    out_dir = out or None
    dry_run = bool(getattr(args, "dry_run", False))

    if args.cmd == "qa":
        env = _merged_env(out_dir)
        if args.qa_cmd == "run":
            return _run_module("tools.qa_check", [], env=env, dry_run=dry_run)
        raise SystemExit("unknown_qa_cmd")

    if args.cmd == "ops":
        if args.ops_cmd == "pause":
            env = _merged_env(out_dir)
            argv2 = [str(args.action)]
            if str(args.reason or "").strip():
                argv2 += ["--reason", str(args.reason)]
            return _run_module("tools.ops_pause", argv2, env=env, dry_run=dry_run)
        if args.ops_cmd == "snapshot":
            env = _merged_env(out_dir)
            argv2 = []
            if str(args.env_file or "").strip():
                argv2 += ["--env-file", str(args.env_file)]
            if str(args.repo_dir or "").strip():
                argv2 += ["--repo-dir", str(args.repo_dir)]
            if bool(args.pretty):
                argv2.append("--pretty")
            if bool(args.run_qa_check):
                argv2.append("--run-qa-check")
            if bool(args.run_production_gate):
                argv2.append("--run-production-gate")
            return _run_module("tools.ops_snapshot", argv2, env=env, dry_run=dry_run)
        raise SystemExit("unknown_ops_cmd")

    if args.cmd == "server":
        env = _merged_env(out_dir)
        if args.server_cmd == "acceptance":
            argv2 = ["--repo-dir", str(args.repo_dir), "--sha256sum", str(args.sha256sum)]
            if out_dir:
                argv2 += ["--output-dir", str(out_dir)]
            if str(args.env_file or "").strip():
                argv2 += ["--env-file", str(args.env_file)]
            if str(args.write_report or "").strip():
                argv2 += ["--write-report", str(args.write_report)]
            if bool(args.run_qa_check):
                argv2.append("--run-qa-check")
            if bool(args.run_production_gate):
                argv2.append("--run-production-gate")
            argv2 += ["--continuity-window-minutes", str(int(args.continuity_window_minutes))]
            if bool(args.continuity_write_alert):
                argv2.append("--continuity-write-alert")
            if str(args.profiles or "").strip():
                argv2 += ["--profiles", str(args.profiles)]
            return _run_module("tools.server_acceptance", argv2, env=env, dry_run=dry_run)
        raise SystemExit("unknown_server_cmd")

    if args.cmd == "phasee":
        env = _merged_env(out_dir)
        if args.phasee_cmd == "autopilot":
            argv2 = ["--policy", str(args.policy)]
            if out_dir:
                argv2 += ["--output-dir", str(out_dir)]
            rc0 = _run_module("tools.phase_e_pipeline_controller", argv2, env=env, dry_run=dry_run)
            if rc0 != 0:
                return rc0
            argv3 = ["--format", "text"]
            argv3 += ["--timeout-sec", str(float(args.timeout_sec))]
            if bool(args.run_conclude):
                argv3.append("--run-conclude")
            else:
                argv3.append("--no-run-conclude")
            if bool(args.apply):
                argv3.append("--apply")
            if str(args.resume_policy or "").strip():
                argv3 += ["--resume-policy", str(args.resume_policy)]
            if out_dir:
                argv3 += ["--output-dir", str(out_dir)]
            return _run_script("tools/oneclick_execute.py", argv3, env=env, dry_run=dry_run)
        if args.phasee_cmd == "gate":
            if args.gate_cmd == "production":
                argv2 = []
                if str(args.profile or "").strip():
                    argv2 += ["--profile", str(args.profile)]
                if str(args.m6_cfg or "").strip():
                    argv2 += ["--m6-cfg", str(args.m6_cfg)]
                if int(args.wait_sec) > 0:
                    argv2 += ["--wait-sec", str(int(args.wait_sec))]
                if int(args.poll_sec) != 15:
                    argv2 += ["--poll-sec", str(int(args.poll_sec))]
                return _run_module("tools.production_gate", argv2, env=env, dry_run=dry_run)
            if args.gate_cmd == "testnet-live":
                argv2 = []
                if out_dir:
                    argv2 += ["--output-dir", str(out_dir)]
                argv2 += ["--window-minutes", str(int(args.window_minutes))]
                argv2 += ["--max-error-rate", str(float(args.max_error_rate))]
                argv2 += ["--min-loops", str(int(args.min_loops))]
                if bool(args.require_live_mode):
                    argv2.append("--require-live-mode")
                if str(args.write_report or "").strip():
                    argv2 += ["--write-report", str(args.write_report)]
                return _run_module("tools.testnet_live_gate", argv2, env=env, dry_run=dry_run)
            raise SystemExit("unknown_gate_cmd")

        if args.phasee_cmd == "judge":
            if args.judge_cmd == "pipeline":
                argv2 = ["--policy", str(args.policy)]
                if out_dir:
                    argv2 += ["--output-dir", str(out_dir)]
                if bool(args.apply):
                    argv2.append("--apply")
                return _run_module("tools.phase_e_pipeline_controller", argv2, env=env, dry_run=dry_run)
            if args.judge_cmd == "conclude":
                argv2 = []
                if out_dir:
                    argv2 += ["--output-dir", str(out_dir)]
                if bool(args.write_latest):
                    argv2.append("--write-latest")
                if bool(args.write_alert):
                    argv2.append("--write-alert")
                return _run_module("tools.phase_e_auto_conclude", argv2, env=env, dry_run=dry_run)
            if args.judge_cmd == "status-snapshot":
                argv2 = []
                if out_dir:
                    argv2 += ["--output-dir", str(out_dir)]
                return _run_module("tools.phase_e_status_snapshot", argv2, env=env, dry_run=dry_run)
            if args.judge_cmd == "continuity":
                argv2 = []
                if out_dir:
                    argv2 += ["--output-dir", str(out_dir)]
                argv2 += ["--window-minutes", str(int(args.window_minutes))]
                if bool(args.write_alert):
                    argv2.append("--write-alert")
                return _run_module("tools.phase_e_continuity_check", argv2, env=env, dry_run=dry_run)
            raise SystemExit("unknown_judge_cmd")

        if args.phasee_cmd == "report":
            if args.report_cmd == "daily-status":
                return _run_module("tools.daily_status", [], env=env, dry_run=dry_run)
            if args.report_cmd == "weekly-profit":
                argv2 = []
                if out_dir:
                    argv2 += ["--output-dir", str(out_dir)]
                if str(args.out_json or "").strip():
                    argv2 += ["--out-json", str(args.out_json)]
                return _run_module("tools.weekly_profit_review", argv2, env=env, dry_run=dry_run)
            if args.report_cmd == "shadow-cc":
                argv2 = []
                if out_dir:
                    argv2 += ["--output-dir", str(out_dir)]
                if str(args.shadow_dir or "").strip():
                    argv2 += ["--shadow-dir", str(args.shadow_dir)]
                if str(args.challenger_screening_cfg or "").strip():
                    argv2 += ["--challenger-screening-cfg", str(args.challenger_screening_cfg)]
                if str(args.whitelist_csv or "").strip():
                    argv2 += ["--whitelist-csv", str(args.whitelist_csv)]
                if str(args.base_alpha_cfg or "").strip():
                    argv2 += ["--base-alpha-cfg", str(args.base_alpha_cfg)]
                if str(args.plan_publish_alpha_cfg or "").strip():
                    argv2 += ["--plan-publish-alpha-cfg", str(args.plan_publish_alpha_cfg)]
                if int(args.max_positions or 0) > 0:
                    argv2 += ["--max-positions", str(int(args.max_positions))]
                return _run_module("tools.shadow_cc_compare", argv2, env=env, dry_run=dry_run)
            if args.report_cmd == "shadow-cc-calibration":
                argv2 = []
                if out_dir:
                    argv2 += ["--output-dir", str(out_dir)]
                argv2 += ["--max-reports", str(int(args.max_reports))]
                if str(args.cfg or "").strip():
                    argv2 += ["--cfg", str(args.cfg)]
                if bool(args.write_report):
                    argv2.append("--write-report")
                return _run_module("tools.shadow_cc_calibration_report", argv2, env=env, dry_run=dry_run)
            raise SystemExit("unknown_report_cmd")

        if args.phasee_cmd == "rollout":
            if args.rollout_cmd == "upgrade":
                extra_env = {}
                argv2 = ["--required-consecutive", str(int(args.required_consecutive)), "--max-age-sec", str(int(args.max_age_sec))]
                if str(args.current_profile or "").strip():
                    argv2 += ["--current-profile", str(args.current_profile)]
                if not bool(args.execute):
                    argv2.append("--dry-run")
                else:
                    extra_env["PHASEE_ALLOW_AUTO_UPGRADE"] = "1"
                env2 = _merged_env(out_dir, extra_env=extra_env)
                return _run_module("tools.phase_e_auto_upgrade", argv2, env=env2, dry_run=dry_run)
            if args.rollout_cmd == "profile-consistency":
                argv2 = []
                if out_dir:
                    argv2 += ["--output-dir", str(out_dir)]
                if str(args.profiles or "").strip():
                    argv2 += ["--profiles", str(args.profiles)]
                return _run_module("tools.rollout_profile_consistency_check", argv2, env=env, dry_run=dry_run)
            if args.rollout_cmd == "apply-env-profile":
                argv2 = ["--profile", str(args.profile), "--env-path", str(args.env_path)]
                if bool(args.no_override_existing):
                    argv2.append("--no-override-existing")
                if not bool(args.execute):
                    argv2.append("--dry-run")
                return _run_module("tools.phase_e_apply_env_profile", argv2, env=env, dry_run=dry_run)
            if args.rollout_cmd == "promote":
                extra_env = {}
                argv2 = [
                    "--required-consecutive",
                    str(int(args.required_consecutive)),
                    "--shadow-cc-gate-cfg",
                    str(args.shadow_cc_gate_cfg),
                    "--gate-max-age-sec",
                    str(int(args.gate_max_age_sec)),
                ]
                if bool(args.refresh_now):
                    argv2.append("--refresh-now")
                if bool(args.rollback):
                    argv2.append("--rollback")
                if str(args.rollback_run_id or "").strip():
                    argv2 += ["--rollback-run-id", str(args.rollback_run_id)]
                if bool(args.execute):
                    argv2.append("--execute")
                    extra_env["PHASEE_ALLOW_AUTO_PROMOTE"] = "1"
                env2 = _merged_env(out_dir, extra_env=extra_env)
                return _run_module("tools.phase_e_auto_promote", argv2, env=env2, dry_run=dry_run)
            raise SystemExit("unknown_rollout_cmd")

        raise SystemExit("unknown_phasee_cmd")

    if args.cmd == "oneclick":
        env = _merged_env(out_dir)
        if args.oneclick_cmd == "status":
            argv2 = ["--format", str(args.format)]
            if out_dir:
                argv2 += ["--output-dir", str(out_dir)]
            return _run_script("tools/oneclick_status.py", argv2, env=env, dry_run=dry_run)
        if args.oneclick_cmd == "conclude":
            argv2 = ["--format", str(args.format)]
            if bool(args.no_run_conclude):
                argv2.append("--no-run-conclude")
            if out_dir:
                argv2 += ["--output-dir", str(out_dir)]
            return _run_script("tools/oneclick_conclude.py", argv2, env=env, dry_run=dry_run)
        if args.oneclick_cmd == "resume":
            argv2 = ["--format", str(args.format)]
            argv2 += ["--window-sec", str(int(args.window_sec))]
            argv2 += ["--probe-max-age-sec", str(int(args.probe_max_age_sec))]
            argv2 += ["--gate-max-age-sec", str(int(args.gate_max_age_sec))]
            if bool(args.no_require_gate):
                argv2.append("--no-require-gate")
            if bool(args.apply):
                argv2.append("--apply")
            if out_dir:
                argv2 += ["--output-dir", str(out_dir)]
            if str(args.reason or "").strip():
                env["OPS_PAUSE_REASON"] = str(args.reason)
            return _run_script("tools/oneclick_resume.py", argv2, env=env, dry_run=dry_run)
        if args.oneclick_cmd == "bundle":
            argv2 = ["--format", str(args.format)]
            if bool(args.run_conclude):
                argv2.append("--run-conclude")
            else:
                argv2.append("--no-run-conclude")
            if str(args.resume_policy or "").strip():
                argv2 += ["--resume-policy", str(args.resume_policy)]
            argv2 += ["--timeout-sec", str(float(args.timeout_sec))]
            if out_dir:
                argv2 += ["--output-dir", str(out_dir)]
            return _run_script("tools/oneclick_bundle.py", argv2, env=env, dry_run=dry_run)
        if args.oneclick_cmd == "day0":
            argv2 = ["--format", str(args.format)]
            argv2 += ["--window-hours", str(float(args.window_hours))]
            if out_dir:
                argv2 += ["--output-dir", str(out_dir)]
            return _run_script("tools/oneclick_day0.py", argv2, env=env, dry_run=dry_run)
        if args.oneclick_cmd == "stop":
            argv2 = ["--format", str(args.format)]
            argv2 += ["--window-minutes", str(float(args.window_minutes))]
            if out_dir:
                argv2 += ["--output-dir", str(out_dir)]
            return _run_script("tools/oneclick_stop.py", argv2, env=env, dry_run=dry_run)
        if args.oneclick_cmd == "execute":
            argv2 = ["--format", str(args.format)]
            argv2 += ["--timeout-sec", str(float(args.timeout_sec))]
            if bool(args.run_conclude):
                argv2.append("--run-conclude")
            else:
                argv2.append("--no-run-conclude")
            if bool(args.apply):
                argv2.append("--apply")
            if str(args.resume_policy or "").strip():
                argv2 += ["--resume-policy", str(args.resume_policy)]
            if out_dir:
                argv2 += ["--output-dir", str(out_dir)]
            return _run_script("tools/oneclick_execute.py", argv2, env=env, dry_run=dry_run)
        raise SystemExit("unknown_oneclick_cmd")

    if args.cmd == "handoff":
        env = _merged_env(out_dir)
        if args.handoff_cmd == "pack":
            output_dir = out_dir or str(env.get("OUTPUT_DIR", "") or "").strip()
            if not output_dir:
                raise SystemExit("missing_output_dir")
            audit_args = ["--repo-dir", str(args.repo_dir), "--profile", str(args.profile)]
            if str(args.env_file or "").strip():
                audit_args += ["--env-file", str(args.env_file)]
            if str(args.out_dir or "").strip():
                audit_args += ["--out-dir", str(args.out_dir)]
            audit_args += ["--include-qa-check", "--include-production-gate", "--include-daily-status", "--include-system-logs"]
            rc_audit, out_audit = _run_module_capture("tools.ops_audit_pack", audit_args, env=env, dry_run=dry_run)
            if rc_audit != 0:
                print(out_audit)
                return rc_audit
            audit_result = _parse_json_output(out_audit)
            audit_dir = str(audit_result.get("audit_dir", "") or "").strip()
            audit_archive = str(audit_result.get("archive", "") or "").strip()
            run_id = str(args.run_id or "").strip() or None
            evidence_args = ["--output-dir", str(output_dir)]
            if run_id:
                evidence_args += ["--run-id", str(run_id)]
            rc_evi, out_evi = _run_module_capture("tools.pack_phasee_evidence", evidence_args, env=env, dry_run=dry_run)
            if rc_evi != 0:
                print(out_evi)
                return rc_evi
            evi_result = _parse_dict_output(out_evi)
            evi_pack = str(evi_result.get("pack_path", "") or "").strip()
            _print_handoff_capsule(
                output_dir=str(output_dir),
                audit_dir=audit_dir or (str(args.out_dir or "").strip() or "."),
                audit_archive=audit_archive,
                evidence_pack=evi_pack,
                run_id=run_id,
            )
            return 0
        if args.handoff_cmd == "check":
            argv2 = []
            if str(args.profile or "").strip():
                argv2 += ["--profile", str(args.profile)]
            if out_dir:
                argv2 += ["--output-dir", str(out_dir)]
            if bool(args.run_production_gate_smoke):
                argv2.append("--run-production-gate-smoke")
            if int(args.gate_timeout_sec) != 900:
                argv2 += ["--gate-timeout-sec", str(int(args.gate_timeout_sec))]
            if bool(args.no_oneclick):
                argv2.append("--no-oneclick")
            if int(args.oneclick_timeout_sec) != 60:
                argv2 += ["--oneclick-timeout-sec", str(int(args.oneclick_timeout_sec))]
            if str(args.write or "").strip():
                argv2 += ["--write", str(args.write)]
            if bool(args.write_default):
                argv2.append("--write-default")
            if bool(args.pretty):
                argv2.append("--pretty")
            return _run_module("tools.handover_check", argv2, env=env, dry_run=dry_run)
        if args.handoff_cmd == "prompt":
            argv2 = []
            if out_dir:
                argv2 += ["--output-dir", str(out_dir)]
            if bool(args.no_run):
                argv2.append("--no-run")
            if bool(args.include_recent_changes_snippet):
                argv2.append("--include-recent-changes-snippet")
            return _run_module("tools.handoff_prompt", argv2, env=env, dry_run=dry_run)
        raise SystemExit("unknown_handoff_cmd")

    if args.cmd == "release":
        env = _merged_env(out_dir)
        if args.rel_cmd == "bundle":
            argv2 = []
            if str(args.repo_dir or "").strip():
                argv2 += ["--repo-dir", str(args.repo_dir)]
            if str(args.out_dir or "").strip():
                argv2 += ["--out-dir", str(args.out_dir)]
            if str(args.release_name or "").strip():
                argv2 += ["--release-name", str(args.release_name)]
            if str(args.mode or "").strip():
                argv2 += ["--mode", str(args.mode)]
            for kf in list(getattr(args, "key_file", []) or []):
                if str(kf or "").strip():
                    argv2 += ["--key-file", str(kf)]
            for ex in list(getattr(args, "exclude", []) or []):
                if str(ex or "").strip():
                    argv2 += ["--exclude", str(ex)]
            return _run_module("tools.release_bundle", argv2, env=env, dry_run=dry_run)
        if args.rel_cmd == "verify":
            argv2 = []
            if str(args.repo_dir or "").strip():
                argv2 += ["--repo-dir", str(args.repo_dir)]
            if str(args.sha256sum or "").strip():
                argv2 += ["--sha256sum", str(args.sha256sum)]
            if str(args.write_report or "").strip():
                argv2 += ["--write-report", str(args.write_report)]
            return _run_module("tools.release_verify", argv2, env=env, dry_run=dry_run)
        if args.rel_cmd == "evidence":
            argv2 = []
            if str(args.repo_dir or "").strip():
                argv2 += ["--repo-dir", str(args.repo_dir)]
            if str(args.env_file or "").strip():
                argv2 += ["--env-file", str(args.env_file)]
            if str(args.write or "").strip():
                argv2 += ["--write", str(args.write)]
            if str(args.release_id or "").strip():
                argv2 += ["--release-id", str(args.release_id)]
            return _run_module("tools.release_evidence", argv2, env=env, dry_run=dry_run)
        raise SystemExit("unknown_release_cmd")

    raise SystemExit("unknown_cmd")


if __name__ == "__main__":
    raise SystemExit(main())

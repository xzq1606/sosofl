import os
import subprocess
import sys
from pathlib import Path
import json
import time

try:
    from tools.runtime_env import apply_env_overlay, get_profile_env, get_repo_root, is_yes, load_profile, require_output_dir
except ImportError:
    from runtime_env import apply_env_overlay, get_profile_env, get_repo_root, is_yes, load_profile, require_output_dir


def _run(label: str, argv: list[str], env: dict | None = None) -> tuple[bool, str]:
    p = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
    out = p.stdout or ""
    return (p.returncode == 0), out

def _current_run_id() -> str | None:
    try:
        from tools.acceptance_run_registry import get_current_run_id

        return get_current_run_id()
    except Exception:
        return None


def _append_alert(output_dir: str, kind: str, note: str | None = None, **extra):
    try:
        payload = {"ts_ms": int(time.time() * 1000), "run_id": _current_run_id(), "kind": kind, "note": note}
        payload.update(extra)
        Path(output_dir).mkdir(parents=True, exist_ok=True)
        with (Path(output_dir) / "alerts.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _artifact_dir(output_dir: str, run_id: str | None) -> Path:
    out_root = Path(output_dir)
    if run_id:
        return (out_root / "acceptance_runs" / run_id).resolve()
    return (out_root / "gates").resolve()


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _guard_drill_env(output_dir: str, env: dict) -> None:
    if is_yes(env.get("DRILL_MODE", "")):
        return
    force_fail = is_yes(env.get("BINANCE_CONNECTIVITY_FORCE_FAIL", ""))
    skew_raw = str(env.get("BINANCE_CONNECTIVITY_FORCE_SERVER_TIME_SKEW_MS", "") or "").strip()
    skew_nonzero = bool(skew_raw) and skew_raw not in {"0", "0.0"}
    if force_fail or skew_nonzero:
        _append_alert(
            output_dir,
            "drill_env_detected",
            "NO-GO",
            force_fail=bool(force_fail),
            time_skew_ms=skew_raw if skew_raw else "0",
        )
        raise SystemExit("PRODUCTION_GATE NO-GO: drill env detected (set DRILL_MODE=1 to allow)")

def _bootstrap_live_artifacts(output_dir: str, env: dict) -> None:
    mode = str(env.get("EXECUTOR_MODE", env.get("EXECUTION_MODE", "")) or "").upper()
    if mode != "LIVE":
        return
    out_root = Path(output_dir)
    need = False
    if not (out_root / "healthcheck.json").exists():
        need = True
    if not (out_root / "live_pnl_snapshot.jsonl").exists():
        need = True
    if not need:
        return
    try:
        loops = int(str(env.get("PRODUCTION_GATE_BOOTSTRAP_LOOPS", "0") or "0").strip() or "0")
    except Exception:
        loops = 0
    try:
        loop_seconds = float(str(env.get("PRODUCTION_GATE_BOOTSTRAP_LOOP_SECONDS", "10") or "10").strip() or "10")
    except Exception:
        loop_seconds = 10.0
    if loops <= 0:
        loops = 8
    if loop_seconds <= 0:
        loop_seconds = 10.0
    boot_env = dict(env)
    try:
        from tools.runtime_env import get_repo_root

        root = get_repo_root()
    except Exception:
        root = Path(__file__).resolve().parents[1]
    out_lines: list[str] = []
    ok = True
    for i in range(int(loops)):
        p = subprocess.run([sys.executable, str(root / "run_executor.py")], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=boot_env)
        if int(p.returncode) != 0:
            ok = False
        tail = (p.stdout or "").splitlines()[-40:]
        out_lines += [f"[bootstrap {i+1}/{int(loops)} rc={int(p.returncode)}]"] + tail
        if i + 1 < int(loops):
            time.sleep(float(loop_seconds))
    _append_alert(
        output_dir,
        "production_gate_bootstrap",
        "OK" if ok else "FAIL",
        loops=int(loops),
        loop_seconds=float(loop_seconds),
        output_tail=out_lines[-120:],
    )

def _require_binance_secrets_for_live(env: dict, require_m5: bool) -> None:
    mode = str(env.get("EXECUTOR_MODE", env.get("EXECUTION_MODE", "")) or "").upper()
    if mode != "LIVE" and not bool(require_m5):
        return
    testnet = str(env.get("BINANCE_TESTNET", "") or "").strip().upper() in {"1", "TRUE", "YES", "Y"}
    output_dir = str(env.get("OUTPUT_DIR", "") or "").strip().replace("\\", "/").lower()
    secrets_file = str(env.get("BINANCE_SECRETS_FILE", "") or "").strip().lower()
    if testnet:
        if secrets_file and "mainnet" in secrets_file:
            raise SystemExit("Refusing: BINANCE_TESTNET=1 but BINANCE_SECRETS_FILE looks like mainnet")
        if "mainnet" in output_dir:
            raise SystemExit("Refusing: BINANCE_TESTNET=1 but OUTPUT_DIR looks like mainnet")
    else:
        if secrets_file and (secrets_file.endswith("/binance.json") or secrets_file.endswith("\\binance.json")):
            raise SystemExit("Refusing: BINANCE_TESTNET=0 but BINANCE_SECRETS_FILE looks like testnet")
        if output_dir.endswith("/phase_e_current") or "/phase_e_current/" in output_dir:
            raise SystemExit("Refusing: BINANCE_TESTNET=0 but OUTPUT_DIR looks like testnet current dir")
    try:
        from tools.binance_secrets import load_binance_key_secret
    except Exception:
        from binance_secrets import load_binance_key_secret
    try:
        load_binance_key_secret()
    except BaseException as e:
        raise SystemExit(
            "Missing BINANCE secrets for LIVE mode. Provide BINANCE_API_KEY/BINANCE_API_SECRET or set BINANCE_SECRETS_FILE "
            "to a JSON like docs/binance_secrets.example.json. "
            f"detail={str(e)}"
        )

def main():
    argv = sys.argv[1:]
    m6_cfg = None
    profile = None
    wait_sec = int(os.environ.get("PRODUCTION_GATE_WAIT_SEC", "0").strip() or "0")
    poll_sec = int(os.environ.get("PRODUCTION_GATE_POLL_SEC", "15").strip() or "15")
    require_exec = os.environ.get("REQUIRE_EXECUTION_CHECK", "").strip()
    require_m5 = os.environ.get("REQUIRE_M5", "").strip()
    require_m6 = os.environ.get("REQUIRE_M6", "").strip()
    require_m8 = os.environ.get("REQUIRE_M8", "").strip()
    require_m10 = os.environ.get("REQUIRE_M10", "").strip()
    require_m11 = os.environ.get("REQUIRE_M11", "").strip()
    require_m12 = os.environ.get("REQUIRE_M12", "").strip()
    require_m13 = os.environ.get("REQUIRE_M13", "").strip()
    require_m14 = os.environ.get("REQUIRE_M14", "").strip()
    require_m15 = os.environ.get("REQUIRE_M15", "").strip()
    require_m16 = os.environ.get("REQUIRE_M16", "").strip()
    require_m17 = os.environ.get("REQUIRE_M17", "").strip()
    require_m19 = os.environ.get("REQUIRE_M19", os.environ.get("REQUIRE_UNATTENDED_CHECK", "")).strip()
    require_m20 = os.environ.get("REQUIRE_M20", os.environ.get("REQUIRE_CONSECUTIVE_GO_CHECK", "")).strip()
    require_m21 = os.environ.get("REQUIRE_M21", os.environ.get("REQUIRE_OFFICIAL_ALIGNMENT_CHECK", "")).strip()
    require_m22 = os.environ.get("REQUIRE_M22", os.environ.get("REQUIRE_SHORT_ONLY_CHECK", "")).strip()
    require_m23 = os.environ.get("REQUIRE_M23", "").strip()
    cfg_path = os.environ.get("M9_CFG", "").strip()
    if not cfg_path:
        cfg_path = str(get_repo_root() / "configs" / "m9_acceptance.json")
    cfg = {}
    try:
        p = Path(cfg_path)
        if p.exists():
            cfg = json.loads(p.read_text(encoding="utf-8"))
            if not isinstance(cfg, dict):
                cfg = {}
    except Exception:
        cfg = {}
    if "--m6-cfg" in argv:
        i = argv.index("--m6-cfg")
        if i + 1 >= len(argv):
            raise SystemExit("Usage: python tools/production_gate.py [--m6-cfg <cfg_path>]")
        m6_cfg = argv[i + 1]
    if "--wait-sec" in argv:
        i = argv.index("--wait-sec")
        if i + 1 >= len(argv):
            raise SystemExit("Usage: python tools/production_gate.py [--wait-sec <seconds>]")
        wait_sec = int(argv[i + 1])
    if "--poll-sec" in argv:
        i = argv.index("--poll-sec")
        if i + 1 >= len(argv):
            raise SystemExit("Usage: python tools/production_gate.py [--poll-sec <seconds>]")
        poll_sec = int(argv[i + 1])
    if "--profile" in argv:
        i = argv.index("--profile")
        if i + 1 >= len(argv):
            raise SystemExit("Usage: python tools/production_gate.py [--profile <name>]")
        profile = argv[i + 1]
    if m6_cfg is None:
        m6_cfg = os.environ.get("PRODUCTION_M6_CFG", "").strip() or None
    if profile is None:
        profile = os.environ.get("ACCEPTANCE_PROFILE", "").strip() or None

    exe = sys.executable
    root = get_repo_root()
    default_m6_cfg = str(root / "configs" / "m6_acceptance.json")

    prof = load_profile(profile) if profile else {}
    merged_env = apply_env_overlay(dict(os.environ), get_profile_env(profile), override_existing=False)
    output_dir = require_output_dir(env=merged_env)
    require_ach = str(merged_env.get("REQUIRE_ACHIEVEMENT", str(cfg.get("require_achievement", True))) or "").strip()
    max_ach_bps = str(merged_env.get("MAX_ACHIEVEMENT_BPS", str(cfg.get("max_achievement_bps", 300))) or "").strip()
    max_age_sec = str(merged_env.get("M9_MAX_AGE_SEC", str(cfg.get("max_age_sec", 900))) or "").strip()
    try:
        from tools.acceptance_run_registry import start_run

        start_run(profile=str(profile or ""), note="production_gate", force_new=True)
    except Exception:
        pass
    run_id = _current_run_id()
    artifacts_dir = _artifact_dir(output_dir, run_id)
    gate_log_path = artifacts_dir / "production_gate.log"
    gate_report_path = artifacts_dir / "production_gate_report.json"
    log_lines: list[str] = []

    if m6_cfg is None and prof:
        m6_cfg = str(prof.get("m6_cfg") or "").strip() or None
    m6_cfg = m6_cfg or default_m6_cfg
    if not require_exec and prof:
        require_exec = str(prof.get("require_execution_check", "") or "").strip()
    if not require_m5 and prof and ("require_m5" in prof):
        require_m5 = str(prof.get("require_m5")).strip()
    if not require_m6 and prof and ("require_m6" in prof):
        require_m6 = str(prof.get("require_m6")).strip()
    if not require_m8 and prof and ("require_m8" in prof):
        require_m8 = str(prof.get("require_m8")).strip()
    if not require_m10 and prof:
        require_m10 = str(prof.get("require_m10", "") or "").strip()
    if not require_m11 and prof:
        require_m11 = str(prof.get("require_m11", "") or "").strip()
    if not require_m12 and prof:
        require_m12 = str(prof.get("require_m12", "") or "").strip()
    if not require_m13 and prof:
        require_m13 = str(prof.get("require_m13", "") or "").strip()
    if not require_m14 and prof:
        require_m14 = str(prof.get("require_m14", "") or "").strip()
    if not require_m15 and prof:
        require_m15 = str(prof.get("require_m15", "") or "").strip()
    if not require_m16 and prof:
        require_m16 = str(prof.get("require_m16", "") or "").strip()
    if not require_m17 and prof:
        require_m17 = str(prof.get("require_m17", "") or "").strip()
    if not require_m19 and prof:
        require_m19 = str(prof.get("require_m19", "") or "").strip()
    if not require_m20 and prof:
        require_m20 = str(prof.get("require_m20", "") or "").strip()
    if not require_m21 and prof:
        require_m21 = str(prof.get("require_m21", "") or "").strip()
    if not require_m22 and prof:
        require_m22 = str(prof.get("require_m22", "") or "").strip()
    if not require_m23 and prof:
        require_m23 = str(prof.get("require_m23", "") or "").strip()

    effective_require_m5 = bool(is_yes(require_m5) or (not str(require_m5).strip()))
    try:
        _guard_drill_env(output_dir, merged_env)
        _require_binance_secrets_for_live(merged_env, require_m5=effective_require_m5)
        _bootstrap_live_artifacts(output_dir, merged_env)
        os.environ.update(merged_env)
    except SystemExit as e:
        ts_ms = int(time.time() * 1000)
        msg = str(e)
        fatal_kind = "FATAL"
        lo = msg.lower()
        if "drill env detected" in lo:
            fatal_kind = "drill_env_detected"
        elif ("missing binance" in lo) or ("binance_secrets_file" in lo):
            fatal_kind = "missing_or_invalid_secrets"
        if msg:
            log_lines.append(msg)
        _write_text(gate_log_path, "\n".join(log_lines).strip() + "\n")
        _write_json(
            gate_report_path,
            {
                "ts_ms": ts_ms,
                "ok": False,
                "run_id": run_id,
                "profile": str(profile or ""),
                "output_dir": str(output_dir),
                "attempt": 0,
                "failed": ["FATAL"],
                "fatal_error": fatal_kind,
                "fatal_error_detail": msg,
                "steps": [],
                "artifacts": {"log": gate_log_path.as_posix(), "report": gate_report_path.as_posix()},
            },
        )
        print(f"PRODUCTION_GATE ARTIFACTS: report={gate_report_path.as_posix()} log={gate_log_path.as_posix()}")
        raise

    steps = []
    if effective_require_m5:
        steps.append(("m5_gate", [exe, "-m", "tools.m5_gate"]))
    if is_yes(require_m6) or (not str(require_m6).strip()):
        steps.append(("m6_soak_check", [exe, "-m", "tools.m6_soak_check", str(m6_cfg)]))
        steps.append(("soak_summary", [exe, "-m", "tools.soak_summary", "--cfg", str(m6_cfg), "--output-dir", output_dir]))
    steps.append(("m7_risk_policy_check", [exe, "-m", "tools.m7_risk_policy_check"]))
    if is_yes(require_m8) or (not str(require_m8).strip()):
        steps.append(("m8_ops_check", [exe, "-m", "tools.m8_ops_check"]))
    mode = str(merged_env.get("EXECUTOR_MODE", merged_env.get("EXECUTION_MODE", "")) or "").upper()
    if mode == "LIVE":
        steps.append(("m9_stop_coverage_check", [exe, "-m", "tools.m9_stop_coverage_check", "--output-dir", output_dir]))
    if is_yes(require_exec):
        argv_m9 = [
            exe,
            "-m",
            "tools.m9_execution_check",
            "--output-dir",
            output_dir,
            "--require-apply",
            "--require-no-order-errors",
            "--require-stops",
            "--max-age-sec",
            max_age_sec,
        ]
        if str(require_ach).strip().upper() in {"1", "TRUE", "YES", "Y"}:
            argv_m9 += ["--require-achievement", "--max-achievement-bps", max_ach_bps]
        steps.append(
            (
                "m9_execution_check",
                argv_m9,
            )
        )

    if is_yes(require_m10):
        m10_cfg_path = os.environ.get("M10_CFG", "").strip() or str(prof.get("m10_cfg") or "").strip() or str(root / "configs" / "m10_acceptance.json")
        m10_cfg = {}
        try:
            p = Path(m10_cfg_path)
            if p.exists():
                m10_cfg = json.loads(p.read_text(encoding="utf-8"))
                if not isinstance(m10_cfg, dict):
                    m10_cfg = {}
        except Exception:
            m10_cfg = {}
        argv_m10 = [exe, "-m", "tools.m10_healthcheck_check", "--output-dir", output_dir]
        if bool(m10_cfg.get("require_connectivity", True)):
            argv_m10.append("--require-connectivity")
        if bool(m10_cfg.get("require_time_skew_field", True)):
            argv_m10.append("--require-time-skew-field")
        if bool(m10_cfg.get("require_time_skew_numeric", False)):
            argv_m10.append("--require-time-skew-numeric")
            max_abs_skew_ms = m10_cfg.get("max_abs_skew_ms", None)
            if max_abs_skew_ms is not None:
                argv_m10 += ["--max-abs-skew-ms", str(max_abs_skew_ms)]
        if bool(m10_cfg.get("require_private_api_probe_ok", False)):
            argv_m10.append("--require-private-api-probe-ok")
        steps.append(("m10_healthcheck_check", argv_m10))

    if is_yes(require_m11):
        m11_cfg_path = os.environ.get("M11_CFG", "").strip() or str(prof.get("m11_cfg") or "").strip() or str(root / "configs" / "m11_acceptance.json")
        m11_cfg = {}
        try:
            p = Path(m11_cfg_path)
            if p.exists():
                m11_cfg = json.loads(p.read_text(encoding="utf-8"))
                if not isinstance(m11_cfg, dict):
                    m11_cfg = {}
        except Exception:
            m11_cfg = {}
        m11_out = os.environ.get("M11_OUTPUT_DIR", "").strip() or str(prof.get("m11_output_dir") or "").strip()
        if not m11_out:
            m11_out = str(Path(output_dir) / "drills" / "m11")
        argv_m11 = [exe, "-m", "tools.m11_resilience_drill_runner", "--output-dir", m11_out, "--testnet"]
        if bool(m11_cfg.get("expect_time_skew_halt", True)):
            argv_m11.append("--expect-time-skew-halt")
        steps.append(("m11_resilience_drill_runner", argv_m11))

    if is_yes(require_m12):
        m12_cfg_path = os.environ.get("M12_CFG", "").strip() or str(prof.get("m12_cfg") or "").strip() or str(root / "configs" / "m12_acceptance.json")
        steps.append(("m12_exec_quality_check", [exe, "-m", "tools.m12_exec_quality_check", "--output-dir", output_dir, "--cfg", m12_cfg_path]))

    if is_yes(require_m13):
        m13_cfg_path = os.environ.get("M13_CFG", "").strip() or str(prof.get("m13_cfg") or "").strip() or str(root / "configs" / "m13_acceptance.json")
        steps.append(("m13_ops_handoff_check", [exe, "-m", "tools.m13_ops_handoff_check", "--cfg", m13_cfg_path]))

    if is_yes(require_m14):
        m14_cfg_path = os.environ.get("M14_CFG", "").strip() or str(prof.get("m14_cfg") or "").strip() or str(root / "configs" / "m14_acceptance.json")
        steps.append(("m14_profitability_check", [exe, "-m", "tools.m14_profitability_check", "--output-dir", output_dir, "--cfg", m14_cfg_path]))

    if is_yes(require_m15):
        m15_cfg_path = os.environ.get("M15_CFG", "").strip() or str(prof.get("m15_cfg") or "").strip() or str(root / "configs" / "m15_directional_acceptance.json")
        steps.append(("m15_directional_beta_check", [exe, "-m", "tools.m15_directional_beta_check", "--output-dir", output_dir, "--cfg", m15_cfg_path]))

    if is_yes(require_m16):
        m16_cfg_path = os.environ.get("M16_CFG", "").strip() or str(prof.get("m16_cfg") or "").strip() or str(root / "configs" / "exec_quality_redline_policy_live.json")
        steps.append(("m16_exec_quality_redline_check", [exe, "-m", "tools.exec_quality_redline_report", "--output-dir", output_dir, "--cfg", m16_cfg_path, "--write-report"]))

    if is_yes(require_m17):
        m17_cfg_path = os.environ.get("M17_CFG", "").strip() or str(prof.get("m17_cfg") or "").strip() or str(root / "configs" / "cost_deviation_redline_policy_live.json")
        steps.append(("m17_cost_deviation_redline_check", [exe, "-m", "tools.cost_deviation_redline_report", "--output-dir", output_dir, "--cfg", m17_cfg_path, "--write-report"]))

    if is_yes(require_m19):
        max_age = os.environ.get("M19_UNATTENDED_MAX_AGE_SEC", "").strip() or "900"
        steps.append(("m19_unattended_ops_check", [exe, "-m", "tools.m19_unattended_ops_check", "--output-dir", output_dir, "--max-age-sec", str(max_age)]))

    if is_yes(require_m20):
        min_go = os.environ.get("M20_MIN_GO", os.environ.get("CONSECUTIVE_GO_MIN", "")).strip() or "3"
        lookback = os.environ.get("M20_LOOKBACK", os.environ.get("CONSECUTIVE_GO_LOOKBACK", "")).strip() or "20"
        steps.append(
            (
                "m20_consecutive_go_check",
                [
                    exe,
                    "-m",
                    "tools.m20_consecutive_go_check",
                    "--output-dir",
                    output_dir,
                    "--profile",
                    str(profile or ""),
                    "--min-go",
                    str(min_go),
                    "--lookback",
                    str(lookback),
                ],
            )
        )

    if is_yes(require_m21):
        max_age = os.environ.get("M21_MAX_AGE_SEC", "").strip() or "21600"
        allow_missing = os.environ.get("M21_ALLOW_MISSING", "").strip() or "0"
        steps.append(
            (
                "m21_official_alignment_gate",
                [
                    exe,
                    "-m",
                    "tools.m21_official_alignment_gate",
                    "--output-dir",
                    output_dir,
                    "--max-age-sec",
                    str(max_age),
                ]
                + (["--allow-missing"] if is_yes(allow_missing) else []),
            )
        )


    if is_yes(require_m22):
        min_ts_ms = os.environ.get("M22_MIN_TS_MS", "").strip() or "0"
        steps.append(
            (
                "m22_short_only_invariant_gate",
                [
                    exe,
                    "-m",
                    "tools.m22_short_only_invariant_gate",
                    "--output-dir",
                    output_dir,
                    "--min-ts-ms",
                    str(min_ts_ms),
                ],
            )
        )

    if is_yes(require_m23):
        m23_cfg_path = os.environ.get("M23_CFG", "").strip() or str(prof.get("m23_cfg") or "").strip() or str(root / "configs" / "m23_plan_diversification_acceptance.json")
        steps.append(("m23_plan_diversification_gate", [exe, "-m", "tools.m23_plan_diversification_gate", "--output-dir", output_dir, "--cfg", m23_cfg_path]))
    transient = {"m5_gate", "m6_soak_check"}
    deadline = time.time() + max(0, int(wait_sec))
    attempt = 0
    while True:
        attempt += 1
        ts_ms = int(time.time() * 1000)
        if attempt > 1:
            line = f"=== production_gate attempt {attempt} ==="
            print(line)
            log_lines.append(line)
        failed = []
        step_results: list[dict] = []
        for name, step_argv in steps:
            ok, out = _run(name, step_argv, env=merged_env)
            head = f"=== {name}: {'PASS' if ok else 'FAIL'} ==="
            body = (out or "").strip()
            print(head)
            if body:
                print(body)
            log_lines.append(head)
            if body:
                log_lines.append(body)
            if not ok:
                failed.append(name)
            step_results.append({"name": name, "ok": bool(ok), "argv": [str(x) for x in (step_argv or [])], "stdout_tail": (out or "").splitlines()[-120:]})
        if not failed:
            print("PRODUCTION_GATE GO")
            log_lines.append("PRODUCTION_GATE GO")
            _write_text(gate_log_path, "\n".join(log_lines).strip() + "\n")
            _append_alert(
                output_dir,
                "production_gate",
                "GO",
                severity="INFO",
                status="GO",
                profile=str(profile or ""),
                attempt=int(attempt),
                failed=[],
            )
            _write_json(
                gate_report_path,
                {
                    "ts_ms": ts_ms,
                    "ok": True,
                    "run_id": run_id,
                    "profile": str(profile or ""),
                    "output_dir": str(output_dir),
                    "attempt": int(attempt),
                    "failed": [],
                    "steps": step_results,
                    "artifacts": {"log": gate_log_path.as_posix(), "report": gate_report_path.as_posix()},
                },
            )
            print(f"PRODUCTION_GATE ARTIFACTS: report={gate_report_path.as_posix()} log={gate_log_path.as_posix()}")
            return
        now = time.time()
        if now >= deadline or any(x not in transient for x in failed):
            log_lines.append(f"PRODUCTION_GATE NO-GO: failed={failed}")
            _write_text(gate_log_path, "\n".join(log_lines).strip() + "\n")
            _append_alert(
                output_dir,
                "production_gate",
                "NO_GO",
                severity="CRITICAL",
                status="NO_GO",
                profile=str(profile or ""),
                attempt=int(attempt),
                failed=failed,
            )
            _write_json(
                gate_report_path,
                {
                    "ts_ms": ts_ms,
                    "ok": False,
                    "run_id": run_id,
                    "profile": str(profile or ""),
                    "output_dir": str(output_dir),
                    "attempt": int(attempt),
                    "failed": failed,
                    "steps": step_results,
                    "artifacts": {"log": gate_log_path.as_posix(), "report": gate_report_path.as_posix()},
                },
            )
            print(f"PRODUCTION_GATE ARTIFACTS: report={gate_report_path.as_posix()} log={gate_log_path.as_posix()}")
            raise SystemExit(f"PRODUCTION_GATE NO-GO: failed={failed}")
        remain = max(0, int(deadline - now))
        sleep_sec = min(max(1, int(poll_sec)), max(1, remain))
        print(f"PRODUCTION_GATE RETRY: failed={failed} remain_sec={remain} sleep_sec={sleep_sec}")
        log_lines.append(f"PRODUCTION_GATE RETRY: failed={failed} remain_sec={remain} sleep_sec={sleep_sec}")
        time.sleep(sleep_sec)


if __name__ == "__main__":
    main()

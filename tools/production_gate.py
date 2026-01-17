import os
import subprocess
import sys
from pathlib import Path
import json


def _run(label: str, argv: list[str]) -> tuple[bool, str]:
    p = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    out = p.stdout or ""
    return (p.returncode == 0), out


def _is_yes(s: str | None) -> bool:
    return str(s or "").strip().upper() in {"1", "TRUE", "YES", "Y"}


def _load_profile(name: str) -> dict:
    try:
        root = Path(__file__).resolve().parents[1]
        p = root / "configs" / "profiles" / f"{name}.json"
        if not p.exists():
            return {}
        obj = json.loads(p.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def main():
    argv = sys.argv[1:]
    m6_cfg = None
    profile = None
    require_exec = os.environ.get("REQUIRE_EXECUTION_CHECK", "").strip()
    require_m10 = os.environ.get("REQUIRE_M10", "").strip()
    require_m11 = os.environ.get("REQUIRE_M11", "").strip()
    require_m12 = os.environ.get("REQUIRE_M12", "").strip()
    require_m13 = os.environ.get("REQUIRE_M13", "").strip()
    output_dir = os.environ.get("OUTPUT_DIR", "reports").strip() or "reports"
    cfg_path = os.environ.get("M9_CFG", "").strip()
    if not cfg_path:
        cfg_path = str(Path(__file__).resolve().parents[1] / "configs" / "m9_acceptance.json")
    cfg = {}
    try:
        p = Path(cfg_path)
        if p.exists():
            cfg = json.loads(p.read_text(encoding="utf-8"))
            if not isinstance(cfg, dict):
                cfg = {}
    except Exception:
        cfg = {}
    require_ach = os.environ.get("REQUIRE_ACHIEVEMENT", str(cfg.get("require_achievement", True))).strip()
    max_ach_bps = os.environ.get("MAX_ACHIEVEMENT_BPS", str(cfg.get("max_achievement_bps", 300))).strip()
    max_age_sec = os.environ.get("M9_MAX_AGE_SEC", str(cfg.get("max_age_sec", 900))).strip()
    if "--m6-cfg" in argv:
        i = argv.index("--m6-cfg")
        if i + 1 >= len(argv):
            raise SystemExit("Usage: python tools/production_gate.py [--m6-cfg <cfg_path>]")
        m6_cfg = argv[i + 1]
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
    root = Path(__file__).resolve().parents[1]
    tools = root / "tools"
    default_m6_cfg = str(root / "configs" / "m6_acceptance.json")
    prof = _load_profile(profile) if profile else {}
    if m6_cfg is None and prof:
        m6_cfg = str(prof.get("m6_cfg") or "").strip() or None
    m6_cfg = m6_cfg or default_m6_cfg
    if not require_exec and prof:
        require_exec = str(prof.get("require_execution_check", "") or "").strip()
    if not require_m10 and prof:
        require_m10 = str(prof.get("require_m10", "") or "").strip()
    if not require_m11 and prof:
        require_m11 = str(prof.get("require_m11", "") or "").strip()
    if not require_m12 and prof:
        require_m12 = str(prof.get("require_m12", "") or "").strip()
    if not require_m13 and prof:
        require_m13 = str(prof.get("require_m13", "") or "").strip()

    steps = [
        ("m5_gate", [exe, str(tools / "m5_gate.py")]),
        ("m6_soak_check", [exe, str(tools / "m6_soak_check.py"), str(m6_cfg)]),
        ("m7_risk_policy_check", [exe, str(tools / "m7_risk_policy_check.py")]),
        ("m8_ops_check", [exe, str(tools / "m8_ops_check.py")]),
    ]
    if _is_yes(require_exec):
        argv_m9 = [
            exe,
            str(tools / "m9_execution_check.py"),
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

    if _is_yes(require_m10):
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
        argv_m10 = [exe, str(tools / "m10_healthcheck_check.py"), "--output-dir", output_dir]
        if bool(m10_cfg.get("require_connectivity", True)):
            argv_m10.append("--require-connectivity")
        if bool(m10_cfg.get("require_time_skew_field", True)):
            argv_m10.append("--require-time-skew-field")
        steps.append(("m10_healthcheck_check", argv_m10))

    if _is_yes(require_m11):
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
        argv_m11 = [exe, str(tools / "m11_resilience_drill_runner.py"), "--output-dir", m11_out, "--testnet"]
        if bool(m11_cfg.get("expect_time_skew_halt", True)):
            argv_m11.append("--expect-time-skew-halt")
        steps.append(("m11_resilience_drill_runner", argv_m11))

    if _is_yes(require_m12):
        m12_cfg_path = os.environ.get("M12_CFG", "").strip() or str(prof.get("m12_cfg") or "").strip() or str(root / "configs" / "m12_acceptance.json")
        steps.append(("m12_exec_quality_check", [exe, str(tools / "m12_exec_quality_check.py"), "--output-dir", output_dir, "--cfg", m12_cfg_path]))

    if _is_yes(require_m13):
        m13_cfg_path = os.environ.get("M13_CFG", "").strip() or str(prof.get("m13_cfg") or "").strip() or str(root / "configs" / "m13_acceptance.json")
        steps.append(("m13_ops_handoff_check", [exe, str(tools / "m13_ops_handoff_check.py"), "--cfg", m13_cfg_path]))

    failed = []
    for name, argv in steps:
        ok, out = _run(name, argv)
        print(f"=== {name}: {'PASS' if ok else 'FAIL'} ===")
        print(out.strip())
        if not ok:
            failed.append(name)

    if failed:
        raise SystemExit(f"PRODUCTION_GATE NO-GO: failed={failed}")
    print("PRODUCTION_GATE GO")


if __name__ == "__main__":
    main()

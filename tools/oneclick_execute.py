from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _now_ms() -> int:
    return int(time.time() * 1000)


def _p(path: Path) -> str:
    try:
        return str(path.resolve()).replace("\\", "/")
    except Exception:
        return str(path).replace("\\", "/")


def _append_alert(output_dir: Path, payload: dict) -> None:
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        with (output_dir / "alerts.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except Exception:
        return


def _run_json(script_rel: str, argv: list[str], *, output_dir: str, timeout_sec: float) -> tuple[int, dict, str]:
    root = _repo_root()
    env = dict(os.environ)
    env["PYTHONPATH"] = str(root)
    env["OUTPUT_DIR"] = str(output_dir)
    p = subprocess.run(
        [sys.executable, str((root / script_rel).resolve()), *argv],
        cwd=str(root),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=float(timeout_sec),
    )
    out = (p.stdout or "").strip()
    try:
        obj = json.loads(out or "{}")
    except Exception:
        obj = {}
    if not isinstance(obj, dict):
        obj = {}
    return int(p.returncode), obj, out[-800:]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="oneclick_execute")
    ap.add_argument("--output-dir", default="", help="覆盖 OUTPUT_DIR（默认读取环境变量）")
    ap.add_argument("--format", choices=["text", "json"], default="text")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--run-conclude", action=argparse.BooleanOptionalAction, default=False)
    ap.add_argument("--resume-policy", default="configs/oneclick_resume_policy.json")
    ap.add_argument("--timeout-sec", type=float, default=20.0)
    args = ap.parse_args(argv)

    out = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "") or "").strip() or "reports"
    output_dir = Path(out)
    ts_ms = _now_ms()

    bundle_rc, bundle, bundle_tail = _run_json(
        "tools/oneclick_bundle.py",
        ["--output-dir", out, "--format", "json", ("--run-conclude" if bool(args.run_conclude) else "--no-run-conclude")],
        output_dir=out,
        timeout_sec=float(args.timeout_sec),
    )
    verdict = str(bundle.get("verdict", "") or "UNKNOWN").strip().upper() or "UNKNOWN"
    action = str(bundle.get("action", "") or "").strip().upper()
    blockers = bundle.get("blockers", []) if isinstance(bundle.get("blockers", []), list) else []
    blockers = [str(x) for x in blockers if str(x).strip()]
    blockers_s = ",".join(blockers) if blockers else "none"

    applied: dict | None = None
    note = None
    if verdict != "GO":
        note = "bundle_verdict_not_go"
    elif not action:
        note = "missing_action"
    elif not bool(args.apply):
        note = "dry_run_no_apply"
    else:
        if action == "RESUME_APPLY_OK":
            rc, obj, tail = _run_json(
                "tools/oneclick_resume.py",
                ["--output-dir", out, "--format", "json", "--apply", "--policy", str(args.resume_policy)],
                output_dir=out,
                timeout_sec=float(args.timeout_sec),
            )
            applied = {"kind": "resume", "returncode": rc, "result": obj, "tail": tail}
        elif action == "UPGRADE_OK":
            rc1, _, tail1 = _run_json(
                "tools/phase_e_auto_upgrade.py",
                ["--dry-run"],
                output_dir=out,
                timeout_sec=float(args.timeout_sec),
            )
            rc2, _, tail2 = _run_json(
                "tools/phase_e_auto_upgrade.py",
                [],
                output_dir=out,
                timeout_sec=float(args.timeout_sec),
            )
            applied = {"kind": "upgrade", "dry_run": {"returncode": rc1, "tail": tail1}, "apply": {"returncode": rc2, "tail": tail2}}
        else:
            note = f"unsupported_action={action}"

    status = "EXECUTE_APPLIED" if applied is not None else ("EXECUTE_READY" if verdict == "GO" else "EXECUTE_BLOCKED")
    payload = {
        "schema": "oneclick_execute_v1",
        "ts_ms": ts_ms,
        "output_dir": _p(output_dir),
        "bundle_returncode": int(bundle_rc),
        "verdict": verdict,
        "action": action or None,
        "blockers": blockers,
        "apply_requested": bool(args.apply),
        "note": note,
        "applied": applied,
        "evidence": {
            "decision_bundle": _p(output_dir / "decision_bundle.json") if (output_dir / "decision_bundle.json").exists() else "",
            "gate_report": ((bundle.get("evidence") or {}).get("gate_report_path") if isinstance(bundle.get("evidence"), dict) else None),
        },
    }

    _append_alert(
        output_dir,
        {
            "ts_ms": ts_ms,
            "kind": "oneclick_execute",
            "status": "PASS" if applied is not None else ("SKIP" if note == "dry_run_no_apply" else "FAIL"),
            "verdict": verdict,
            "action": action,
            "blockers": blockers,
            "note": note,
        },
    )

    if str(args.format) == "json":
        sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        return 0

    sys.stdout.write(f"{status} verdict={verdict} action={action or 'none'} blockers={blockers_s}\n")
    concl = payload["evidence"]["decision_bundle"] or ""
    sys.stdout.write(f"EVIDENCE conclude={concl} ts_ms={ts_ms} gate_report={payload['evidence']['gate_report']}\n")
    if applied is None and verdict == "GO":
        sys.stdout.write("NEXT re-run with --apply to execute suggested action\n")
    elif applied is None:
        sys.stdout.write("NEXT fix blockers then rerun oneclick_bundle\n")
    else:
        sys.stdout.write("APPLIED ok=true\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path


def _now_ms() -> int:
    return int(time.time() * 1000)


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _run(cmd: list[str], *, env: dict[str, str], timeout_sec: int) -> dict:
    t0 = time.time()
    try:
        p = subprocess.run(
            cmd,
            cwd=str(_repo_root()),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=int(timeout_sec),
        )
        out = str(p.stdout or "")
        return {
            "ok": int(p.returncode) == 0,
            "returncode": int(p.returncode),
            "duration_sec": round(time.time() - t0, 3),
            "cmd": cmd,
            "stdout_tail": out.splitlines()[-80:],
        }
    except Exception as e:
        return {
            "ok": False,
            "returncode": 2,
            "duration_sec": round(time.time() - t0, 3),
            "cmd": cmd,
            "error": f"{type(e).__name__}: {e}",
        }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--repo-dir", default=".")
    ap.add_argument("--sha256sum", default="sha256sum.txt")
    ap.add_argument("--env-file", default="")
    ap.add_argument("--write-report", default="")
    ap.add_argument("--run-qa-check", action="store_true")
    ap.add_argument("--run-production-gate", action="store_true")
    ap.add_argument("--continuity-window-minutes", type=int, default=60)
    ap.add_argument("--continuity-write-alert", action="store_true")
    ap.add_argument("--profiles", default="")
    args = ap.parse_args(argv)

    env = dict(os.environ)
    out_dir = str(args.output_dir or "").strip() or str(env.get("OUTPUT_DIR", "") or "").strip()
    if not out_dir:
        out_dir = "/var/lib/quant-sosofl/phase_e_current" if os.name != "nt" else str(Path(os.environ.get("TEMP", ".")) / "qs_server_acceptance")
    env["OUTPUT_DIR"] = str(out_dir).replace("\\", "/")
    env["PYTHONPATH"] = str(_repo_root())

    out_root = Path(env["OUTPUT_DIR"]).resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    report_path = Path(str(args.write_report)).resolve() if str(args.write_report or "").strip() else (out_root / "server_acceptance_report.json")
    release_verify_report = out_root / "release_verify_report.json"
    ts_ms = _now_ms()

    steps: list[dict] = []

    repo_dir = str(Path(str(args.repo_dir)).resolve())
    sha_path = str(Path(str(args.sha256sum)).resolve() if str(args.sha256sum).strip() else "")
    if str(args.sha256sum).strip() and not Path(str(args.sha256sum)).is_absolute():
        sha_path = str((Path(repo_dir) / str(args.sha256sum)).resolve())

    steps.append(
        {
            "name": "release_verify",
            "result": _run(
                [
                    sys.executable,
                    "-m",
                    "tools.release_verify",
                    "--repo-dir",
                    repo_dir,
                    "--sha256sum",
                    sha_path,
                    "--write-report",
                    release_verify_report.as_posix(),
                ],
                env=env,
                timeout_sec=300,
            ),
        }
    )

    ops_argv = [sys.executable, "-m", "tools.ops_snapshot"]
    if str(args.env_file or "").strip():
        ops_argv += ["--env-file", str(args.env_file)]
    ops_argv += ["--repo-dir", repo_dir]
    if bool(args.run_qa_check):
        ops_argv.append("--run-qa-check")
    if bool(args.run_production_gate):
        ops_argv.append("--run-production-gate")
    ops_argv.append("--pretty")
    steps.append({"name": "ops_snapshot", "result": _run(ops_argv, env=env, timeout_sec=120)})

    steps.append(
        {
            "name": "phase_e_continuity_check",
            "result": _run(
                [
                    sys.executable,
                    "-m",
                    "tools.phase_e_continuity_check",
                    "--output-dir",
                    out_root.as_posix(),
                    "--window-minutes",
                    str(int(args.continuity_window_minutes)),
                ]
                + (["--write-alert"] if bool(args.continuity_write_alert) else []),
                env=env,
                timeout_sec=120,
            ),
        }
    )

    prof_argv = [sys.executable, "-m", "tools.rollout_profile_consistency_check", "--root", repo_dir, "--output-dir", out_root.as_posix()]
    if str(args.profiles or "").strip():
        prof_argv += ["--profiles", str(args.profiles)]
    steps.append({"name": "rollout_profile_consistency_check", "result": _run(prof_argv, env=env, timeout_sec=60)})

    cont_rep_path = out_root / "phase_e_continuity_report.json"
    cont_ok = None
    if cont_rep_path.exists():
        try:
            obj = json.loads(_read_text(cont_rep_path) or "{}")
            if isinstance(obj, dict):
                cont_ok = obj.get("ok", None)
        except Exception:
            cont_ok = None

    ok = True
    for s in steps:
        r = s.get("result", {}) if isinstance(s.get("result", {}), dict) else {}
        if not bool(r.get("ok", False)):
            ok = False
    if cont_ok is False:
        ok = False

    rep = {
        "schema": "server_acceptance_report_v1",
        "ts_ms": ts_ms,
        "repo_dir": repo_dir.replace("\\", "/"),
        "output_dir": out_root.as_posix(),
        "ok": bool(ok),
        "release_verify_report": release_verify_report.as_posix(),
        "phase_e_continuity_report": cont_rep_path.as_posix() if cont_rep_path.exists() else None,
        "steps": steps,
    }
    _write_json(report_path, rep)
    print(json.dumps({"ok": bool(ok), "report": report_path.as_posix()}, ensure_ascii=False))
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())


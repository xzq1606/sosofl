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


def _read_json(path: Path) -> dict:
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}

def _str_path(p: Path) -> str:
    try:
        return str(p.resolve()).replace("\\", "/")
    except Exception:
        return str(p).replace("\\", "/")


def _pick_gate_report_path(output_dir: Path, conclude: dict | None) -> str:
    if isinstance(conclude, dict):
        ev = conclude.get("evidence", {})
        if isinstance(ev, dict):
            pg = ev.get("production_gate", {})
            if isinstance(pg, dict):
                latest = pg.get("latest", {})
                if isinstance(latest, dict):
                    rp = str(latest.get("report_path", "") or "").strip()
                    if rp:
                        return rp
    st = _read_json(output_dir / "acceptance_state.json") or {}
    rid = str(st.get("current_run_id", "") or "").strip()
    if rid:
        return _str_path(output_dir / "acceptance_runs" / rid / "production_gate_report.json")
    return ""



def _latest_canary_run(out_root: Path) -> Path | None:
    base = out_root / "canary_rollouts"
    if not base.exists():
        return None
    xs = [p for p in base.glob("run_*") if p.is_dir()]
    xs.sort(key=lambda p: p.name)
    return xs[-1] if xs else None


def _run_json(module_path: str, argv: list[str], *, output_dir: str, timeout_sec: float = 30.0, allow_nonzero: bool = False) -> dict:
    cmd = [sys.executable, "-u", module_path, *argv]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=float(timeout_sec), env={**os.environ, "OUTPUT_DIR": str(output_dir)})
    except subprocess.TimeoutExpired:
        return {"_ok": False, "_returncode": 124, "_stderr": "timeout", "_argv": cmd}
    out = (p.stdout or "").strip()
    err = (p.stderr or "").strip()
    obj = {}
    if out:
        try:
            obj = json.loads(out)
        except Exception:
            obj = {"_raw": out}
    obj = obj if isinstance(obj, dict) else {"_raw": out}
    obj["_returncode"] = int(p.returncode)
    obj["_stderr"] = err
    obj["_argv"] = cmd
    if (not allow_nonzero) and int(p.returncode) != 0:
        obj["_ok"] = False
    else:
        obj["_ok"] = True
    return obj


def _next_line(payload: dict) -> str:
    verdict = str(payload.get("verdict", "") or "").strip()
    action = str(payload.get("action", "") or "").strip()
    if verdict != "GO":
        return 'NEXT inspect canary report blockers; rerun python -m tools.oneclick_bundle --output-dir "$OUTPUT_DIR"'
    if action == "CANARY_APPLY_OK":
        if bool(payload.get("rehearsal", {}).get("ok", False)):
            return "NEXT continue soak; wait next gate runs"
        return 'NEXT run execute plan (non-dry-run) to clear ENV_CHANGED; then rerun rehearsal_report'
    return 'NEXT rerun with --apply: python -m tools.oneclick_canary_notional_scaler --output-dir "$OUTPUT_DIR" --apply'


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="oneclick_canary_notional_scaler")
    ap.add_argument("--output-dir", default="", help="覆盖 OUTPUT_DIR（默认读取环境变量）")
    ap.add_argument("--apply", action=argparse.BooleanOptionalAction, default=False)
    ap.add_argument("--format", choices=["text", "json"], default="text")
    ap.add_argument("--timeout-sec", type=float, default=60.0)
    args = ap.parse_args(argv)

    out = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "") or "").strip() or "reports"
    out_root = Path(out).resolve()
    now_ms = _now_ms()

    conclude_path = out_root / "daily_reports" / "phase_e_auto_conclude_latest.json"
    conclude = _read_json(conclude_path) if conclude_path.exists() else {}
    conclude_ts_ms = conclude.get("ts_ms", None)
    try:
        conclude_ts_ms = int(conclude_ts_ms) if conclude_ts_ms is not None else None
    except Exception:
        conclude_ts_ms = None
    gate_report_path = _pick_gate_report_path(out_root, conclude)

    cr_argv = ["--output-dir", out, "--mode", "notional_scaler", "--no-require-decision-bundle-go"]
    if bool(args.apply):
        cr_argv.append("--apply")
    else:
        cr_argv.append("--dry-run")
    cr = _run_json("tools/phase_e_canary_rollout.py", cr_argv, output_dir=out, timeout_sec=float(args.timeout_sec), allow_nonzero=True)

    run_dir = _latest_canary_run(out_root)
    report_path = (run_dir / "canary_rollout_report.json") if isinstance(run_dir, Path) else None
    report = _read_json(report_path) if isinstance(report_path, Path) and report_path.exists() else {}

    decision_gate = report.get("decision_gate", {}) if isinstance(report.get("decision_gate", {}), dict) else {}
    decision_enforced = bool(decision_gate.get("enforced", False))
    decision_ok = decision_gate.get("ok", None)
    applied = bool(report.get("applied", False))
    ok = bool(report.get("ok", False))
    blockers = []
    if decision_enforced and (decision_ok is False):
        blockers.append(f"decision_bundle:{decision_gate.get('detail')}")
    if not ok:
        blockers.append(str(report.get("error", "") or "canary_rollout_failed"))
    blockers = [str(x) for x in blockers if str(x).strip()]
    blockers_s = ",".join(blockers) if blockers else "none"

    rehearsal = None
    if bool(args.apply) and applied:
        rehearsal = _run_json(
            "tools/phase_e_canary_rehearsal_report.py",
            ["--output-dir", out, "--write-report"],
            output_dir=out,
            timeout_sec=float(args.timeout_sec),
            allow_nonzero=True,
        )

    verdict = "GO" if ok else "NO_GO"
    action = "CANARY_APPLY_OK" if (bool(args.apply) and applied and ok) else ("CANARY_DRY_RUN_OK" if ok else "CANARY_FAILED")
    payload = {
        "schema": "oneclick_canary_notional_scaler_v1",
        "ts_ms": now_ms,
        "output_dir": out_root.as_posix(),
        "verdict": verdict,
        "action": action,
        "blockers": blockers,
        "evidence": {
            "conclude_path": _str_path(conclude_path),
            "conclude_ts_ms": conclude_ts_ms,
            "gate_report_path": gate_report_path,
            "canary_run_dir": (run_dir.as_posix() if isinstance(run_dir, Path) else None),
            "canary_report_path": (report_path.as_posix() if isinstance(report_path, Path) else None),
            "env_change_marker_path": (out_root / "phase_e_env_change_marker.json").as_posix(),
            "execute_plan_result_path": (out_root / "execute_plan_result.json").as_posix(),
        },
        "canary_rollout_call": cr,
        "canary_report": report,
        "rehearsal": (rehearsal or {}),
    }

    if str(args.format) == "json":
        sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        return 0 if verdict == "GO" else 2

    sys.stdout.write(f"{verdict} action={action} blockers={blockers_s}\n")
    sys.stdout.write(
        "EVIDENCE "
        f"conclude={payload['evidence'].get('conclude_path')} "
        f"ts_ms={payload['evidence'].get('conclude_ts_ms')} "
        f"gate_report={payload['evidence'].get('gate_report_path')} "
        f"canary={payload['evidence'].get('canary_report_path')} "
        f"rehearsal={(payload.get('rehearsal', {}) or {}).get('schema')}\n"
    )
    sys.stdout.write(_next_line(payload) + "\n")
    return 0 if verdict == "GO" else 2


if __name__ == "__main__":
    raise SystemExit(main())

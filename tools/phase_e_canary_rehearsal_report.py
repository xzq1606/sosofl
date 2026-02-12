from __future__ import annotations

import argparse
import json
import os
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


def _latest_run_dir(out_root: Path) -> Path | None:
    base = out_root / "canary_rollouts"
    if not base.exists():
        return None
    xs = [p for p in base.glob("run_*") if p.is_dir()]
    xs.sort(key=lambda p: p.name)
    return xs[-1] if xs else None


def build_report(output_dir: str, run_dir: str = "") -> dict:
    out_root = Path(str(output_dir)).resolve()
    rd = Path(str(run_dir)).resolve() if str(run_dir or "").strip() else (_latest_run_dir(out_root) or None)
    marker = _read_json(out_root / "phase_e_env_change_marker.json")
    exec_res = _read_json(out_root / "execute_plan_result.json")
    gate_ref = None
    try:
        p = out_root / "production_gate_latest.json"
        if p.exists():
            obj = _read_json(p)
            if isinstance(obj, dict):
                gate_ref = str(obj.get("_path") or "") or None
    except Exception:
        gate_ref = None

    rep = _read_json(rd / "canary_rollout_report.json") if isinstance(rd, Path) else {}
    rollback_rep = _read_json(rd / "canary_rollout_rollback_report.json") if isinstance(rd, Path) else {}
    ts_apply = int(rep.get("ts_ms", 0) or 0) if isinstance(rep, dict) else 0
    ts_marker = int(marker.get("ts_ms", 0) or 0) if isinstance(marker, dict) else 0
    ts_exec = int(exec_res.get("ts_ms", 0) or 0) if isinstance(exec_res, dict) else 0

    checks: list[dict] = []
    checks.append({"check": "run_dir_present", "ok": bool(isinstance(rd, Path)), "ref": (rd.as_posix() if isinstance(rd, Path) else None)})
    checks.append({"check": "marker_present", "ok": bool(ts_marker > 0), "ref": (out_root / "phase_e_env_change_marker.json").as_posix()})
    checks.append({"check": "exec_present", "ok": bool(ts_exec > 0), "ref": (out_root / "execute_plan_result.json").as_posix()})
    if ts_marker > 0 and ts_exec > 0:
        checks.append({"check": "exec_after_marker", "ok": bool(ts_exec >= ts_marker), "detail": {"exec_ts_ms": ts_exec, "marker_ts_ms": ts_marker}})

    ok = all(bool(c.get("ok")) for c in checks if isinstance(c, dict))
    return {
        "schema": "phase_e_canary_rehearsal_report_v1",
        "ts_ms": _now_ms(),
        "output_dir": out_root.as_posix(),
        "run_dir": (rd.as_posix() if isinstance(rd, Path) else None),
        "ok": bool(ok),
        "checks": checks,
        "refs": {
            "canary_rollout_report": (rd / "canary_rollout_report.json").as_posix() if isinstance(rd, Path) else None,
            "canary_rollout_rollback_report": (rd / "canary_rollout_rollback_report.json").as_posix() if isinstance(rd, Path) else None,
            "env_change_marker": (out_root / "phase_e_env_change_marker.json").as_posix(),
            "execute_plan_result": (out_root / "execute_plan_result.json").as_posix(),
            "production_gate_latest": gate_ref,
        },
        "observed": {"apply_ts_ms": ts_apply or None, "marker_ts_ms": ts_marker or None, "exec_ts_ms": ts_exec or None},
        "latest_apply": rep if isinstance(rep, dict) else {},
        "latest_rollback": rollback_rep if isinstance(rollback_rep, dict) else {},
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default=os.environ.get("OUTPUT_DIR", "reports"))
    ap.add_argument("--run-dir", default="")
    ap.add_argument("--write-report", action="store_true")
    args = ap.parse_args(argv)

    rep = build_report(str(args.output_dir), run_dir=str(args.run_dir))
    if bool(args.write_report):
        p = Path(str(args.output_dir)).resolve() / "phase_e_canary_rehearsal_report.json"
        p.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(rep, ensure_ascii=False))
    return 0 if bool(rep.get("ok", False)) else 2


if __name__ == "__main__":
    raise SystemExit(main())

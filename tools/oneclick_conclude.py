from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _read_json(path: Path) -> dict | None:
    if not path.exists() or not path.is_file():
        return None
    try:
        obj = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return None
    return obj if isinstance(obj, dict) else None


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


def _run_auto_conclude(output_dir: Path) -> int:
    root = _repo_root()
    env = dict(os.environ)
    env["PYTHONPATH"] = str(root)
    argv = [
        sys.executable,
        "-m",
        "tools.phase_e_auto_conclude",
        "--output-dir",
        str(output_dir),
        "--write-latest",
        "--write-alert",
    ]
    p = subprocess.run(
        argv,
        cwd=str(root),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    return int(p.returncode)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="oneclick_conclude")
    ap.add_argument("--output-dir", default="", help="覆盖 OUTPUT_DIR（默认读取环境变量）")
    ap.add_argument("--format", choices=["text", "json"], default="text")
    ap.add_argument("--run-conclude", action=argparse.BooleanOptionalAction, default=True)
    args = ap.parse_args(argv)

    out = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "") or "").strip() or "reports"
    output_dir = Path(out)

    if bool(args.run_conclude):
        _run_auto_conclude(output_dir)

    conclude_path = output_dir / "daily_reports" / "phase_e_auto_conclude_latest.json"
    conclude = _read_json(conclude_path) or {}
    status = str(conclude.get("status", "") or conclude.get("action", "") or "UNKNOWN").strip() or "UNKNOWN"
    ts_ms = conclude.get("ts_ms", None)
    try:
        ts_ms = int(ts_ms) if ts_ms is not None else None
    except Exception:
        ts_ms = None
    gate_report_path = _pick_gate_report_path(output_dir, conclude)

    payload = {
        "schema": "oneclick_conclude_v1",
        "status": status,
        "evidence": {
            "conclude_path": _str_path(conclude_path),
            "conclude_ts_ms": ts_ms,
            "gate_report_path": gate_report_path,
        },
        "reasons": conclude.get("reasons", []) if isinstance(conclude.get("reasons", []), list) else [],
    }

    if str(args.format) == "json":
        sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        return 0

    sys.stdout.write(f"{status}\n")
    sys.stdout.write(
        f"EVIDENCE conclude={payload['evidence']['conclude_path']} ts_ms={payload['evidence']['conclude_ts_ms']} gate_report={payload['evidence']['gate_report_path']}\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

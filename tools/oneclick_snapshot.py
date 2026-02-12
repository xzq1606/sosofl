from __future__ import annotations

import argparse
import json
import os
import shutil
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


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _run_json(script_rel: str, argv: list[str], *, output_dir: str, timeout_sec: float, allow_nonzero: bool = False) -> dict:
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
    if p.returncode != 0 and not bool(allow_nonzero):
        raise RuntimeError(f"script_failed:{script_rel}:{p.returncode}")
    try:
        obj = json.loads((p.stdout or "").strip() or "{}")
    except Exception:
        obj = {}
    return obj if isinstance(obj, dict) else {}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="oneclick_snapshot")
    ap.add_argument("--output-dir", default="", help="覆盖 OUTPUT_DIR（默认读取环境变量）")
    ap.add_argument("--timeout-sec", type=float, default=30.0)
    ap.add_argument("--tag", default="", help="可选标签（用于目录名）")
    args = ap.parse_args(argv)

    out = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "") or "").strip() or "reports"
    out_root = Path(out)
    now_ms = _now_ms()
    tag = str(args.tag or "").strip()
    tag_s = "".join(ch for ch in tag if ch.isalnum() or ch in {"-", "_"}).strip("-_")
    snap_dir = out_root / "snapshots" / (f"{now_ms}_{tag_s}" if tag_s else f"{now_ms}")
    snap_dir.mkdir(parents=True, exist_ok=True)

    status = _run_json("tools/oneclick_status.py", ["--output-dir", out, "--format", "json"], output_dir=out, timeout_sec=args.timeout_sec)
    bundle = _run_json(
        "tools/oneclick_bundle.py",
        ["--output-dir", out, "--format", "json", "--no-run-conclude"],
        output_dir=out,
        timeout_sec=args.timeout_sec,
        allow_nonzero=True,
    )

    cr_path = out_root / "capital_readiness_report.json"
    subprocess.run(
        [sys.executable, str((_repo_root() / "tools" / "capital_readiness_report.py").resolve()), "--output-dir", out],
        cwd=str(_repo_root()),
        env=dict(os.environ, PYTHONPATH=str(_repo_root()), OUTPUT_DIR=str(out)),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=float(args.timeout_sec),
    )

    _write_json(snap_dir / "oneclick_status.json", status)
    _write_json(snap_dir / "oneclick_bundle.json", bundle)
    if cr_path.exists() and cr_path.is_file():
        shutil.copy2(cr_path, snap_dir / "capital_readiness_report.json")
    else:
        _write_json(snap_dir / "capital_readiness_report.json", {"missing": True, "path": _p(cr_path)})

    meta = {
        "ts_ms": now_ms,
        "output_dir": str(out_root).replace("\\", "/"),
        "snapshot_dir": _p(snap_dir),
        "paths": {
            "oneclick_status": _p(snap_dir / "oneclick_status.json"),
            "oneclick_bundle": _p(snap_dir / "oneclick_bundle.json"),
            "capital_readiness_report": _p(snap_dir / "capital_readiness_report.json"),
        },
    }
    _write_json(snap_dir / "meta.json", meta)

    try:
        sys.stdout.write(f"SNAPSHOT {meta['snapshot_dir']}\n")
        sys.stdout.write(f"EVIDENCE meta={meta['paths']['capital_readiness_report']} ts_ms={now_ms}\n")
    except BrokenPipeError:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


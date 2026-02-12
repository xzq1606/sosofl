import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path


def _output_root() -> Path:
    try:
        from tools.runtime_env import get_output_dir

        return Path(get_output_dir())
    except Exception:
        return Path(str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports")


def _run(argv: list[str]) -> tuple[int, str]:
    p = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    return int(p.returncode), (p.stdout or "").strip()

def _tail_jsonl(path: Path, max_lines: int = 5000) -> list[dict]:
    if not path.exists():
        return []
    try:
        with path.open("rb") as f:
            f.seek(0, 2)
            size = f.tell()
            if size <= 0:
                return []
            buf = b""
            pos = size
            lines: list[bytes] = []
            while pos > 0 and len(lines) <= max_lines:
                read_size = min(64 * 1024, pos)
                pos -= read_size
                f.seek(pos, 0)
                chunk = f.read(read_size)
                buf = chunk + buf
                parts = buf.split(b"\n")
                buf = parts[0]
                tail = parts[1:]
                for b in reversed(tail):
                    if b.strip():
                        lines.append(b)
                    if len(lines) >= max_lines:
                        break
            lines = list(reversed(lines[:max_lines]))
    except Exception:
        return []
    out: list[dict] = []
    for b in lines:
        try:
            ln = b.decode("utf-8", errors="ignore")
            obj = json.loads(ln)
            if isinstance(obj, dict):
                out.append(obj)
        except Exception:
            continue
    return out


def _snap_stats(start_ms: int, max_gap_ms: int) -> dict:
    snaps = _tail_jsonl(_output_root() / "live_pnl_snapshot.jsonl")
    snaps = [s for s in snaps if int(s.get("ts_ms", 0) or 0) >= int(start_ms)]
    snaps.sort(key=lambda x: int(x.get("ts_ms", 0) or 0))
    if len(snaps) < 2:
        return {"count": len(snaps), "covered_ms": 0, "max_gap_ms": 0, "ok_gap": True}
    covered_ms = int(snaps[-1]["ts_ms"]) - int(snaps[0]["ts_ms"])
    gaps = []
    for a, b in zip(snaps, snaps[1:]):
        gaps.append(int(b["ts_ms"]) - int(a["ts_ms"]))
    max_gap = max(gaps) if gaps else 0
    return {
        "count": len(snaps),
        "covered_ms": int(covered_ms),
        "max_gap_ms": int(max_gap),
        "ok_gap": bool(int(max_gap) <= int(max_gap_ms)),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--m6-cfg", default="configs/m6_acceptance_dev_quick.json")
    ap.add_argument("--profile", default="")
    ap.add_argument("--keep-pause", action="store_true")
    args = ap.parse_args()

    exe = sys.executable
    try:
        from tools.runtime_env import get_repo_root, resolve_cfg_path

        root = get_repo_root()
    except Exception:
        root = Path(__file__).resolve().parents[1]
        def resolve_cfg_path(p: str) -> str:
            return str((root / p).as_posix())
    out_root = _output_root()

    if not bool(args.keep_pause):
        rc, out = _run([exe, "-m", "tools.ops_pause", "off", "--reason", "preflight_gate"])
        print(out)
        if rc != 0:
            raise SystemExit(rc)

    start_ms = int(time.time() * 1000)

    try:
        cfg_obj = json.loads(Path(resolve_cfg_path(args.m6_cfg)).read_text(encoding="utf-8"))
    except Exception:
        cfg_obj = {}
    try:
        min_hours = float(cfg_obj.get("min_hours_covered", 0.01) or 0.01)
    except Exception:
        min_hours = 0.01
    try:
        max_gap_sec = float(cfg_obj.get("max_snapshot_gap_sec", 60) or 60)
    except Exception:
        max_gap_sec = 60.0

    need_ms = int(min_hours * 3600 * 1000)
    max_gap_ms = int(max_gap_sec * 1000)
    interval = int(max(5, min(15, int(max_gap_sec / 2))))
    max_wait_sec = max(120, int(min_hours * 3600) + int(max_gap_sec * 3) + 30)
    start = time.time()
    while True:
        rc, out = _run([exe, str(root / "run_executor.py")])
        print(out)
        if rc != 0:
            raise SystemExit(rc)

        stats = _snap_stats(start_ms=start_ms, max_gap_ms=max_gap_ms)
        if int(stats.get("count", 0) or 0) >= 2 and int(stats.get("covered_ms", 0) or 0) >= int(need_ms) and bool(stats.get("ok_gap", True)):
            break
        if (time.time() - start) >= float(max_wait_sec):
            raise SystemExit(f"Preflight timeout: stats={stats} need_ms={need_ms} max_gap_ms={max_gap_ms}")
        time.sleep(interval)

    argv_pg = [exe, str(root / "tools" / "production_gate.py"), "--m6-cfg", str(args.m6_cfg)]
    profile = str(args.profile or "").strip()
    if profile:
        argv_pg += ["--profile", profile]
    rc, out = _run(argv_pg)
    print(out)
    raise SystemExit(rc)


if __name__ == "__main__":
    main()

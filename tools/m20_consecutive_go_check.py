import argparse
import json
import os
import time
from pathlib import Path


def _now_ms() -> int:
    return int(time.time() * 1000)


def _read_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        obj = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _to_int(x, default: int = 0) -> int:
    try:
        return int(x)
    except Exception:
        return default


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--profile", default="")
    ap.add_argument("--min-go", type=int, default=3)
    ap.add_argument("--lookback", type=int, default=20)
    args = ap.parse_args()

    out_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "") or "").strip() or "reports"
    out = Path(out_dir)
    runs_root = out / "acceptance_runs"
    profile = str(args.profile or "").strip()
    min_go = max(1, int(args.min_go))
    lookback = max(1, int(args.lookback))
    now_ms = _now_ms()

    runs: list[dict] = []
    streak = 0
    dirs = []
    if runs_root.exists():
        dirs = sorted([p for p in runs_root.iterdir() if p.is_dir()], key=lambda p: p.name, reverse=True)
    for d in dirs[:lookback]:
        rep = d / "production_gate_report.json"
        obj = _read_json(rep)
        ok = bool(obj.get("ok"))
        rep_profile = str(obj.get("profile", "") or "").strip()
        same_profile = True
        if profile:
            same_profile = rep_profile == profile
        runs.append(
            {
                "run_id": d.name,
                "ok": ok,
                "profile": rep_profile or None,
                "same_profile": bool(same_profile),
                "report": rep.as_posix(),
            }
        )
        if ok and same_profile:
            streak += 1
        else:
            break

    ok_final = streak >= min_go
    report = {
        "ts_ms": now_ms,
        "ok": ok_final,
        "output_dir": out.as_posix(),
        "profile": profile or None,
        "min_go": min_go,
        "lookback": lookback,
        "consecutive_go": streak,
        "examined": runs[: min(len(runs), 12)],
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if ok_final else 2


if __name__ == "__main__":
    raise SystemExit(main())


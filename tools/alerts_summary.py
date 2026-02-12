import json
import os
import sys
from collections import Counter
from pathlib import Path


def _output_root() -> Path:
    try:
        from tools.runtime_env import get_output_dir

        return Path(get_output_dir())
    except Exception:
        return Path(str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports")


def _load_jsonl(path: Path, limit: int | None = None) -> list[dict]:
    if not path.exists():
        return []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except Exception:
        return []
    if limit is not None and len(lines) > limit:
        lines = lines[-limit:]
    out: list[dict] = []
    for ln in lines:
        if ln.startswith("\ufeff"):
            ln = ln.lstrip("\ufeff")
        try:
            obj = json.loads(ln)
        except Exception:
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out


def main(argv: list[str] | None = None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    limit = None
    if "--tail" in argv:
        i = argv.index("--tail")
        if i + 1 >= len(argv):
            print("Usage: python tools/alerts_summary.py [--tail <N>]")
            return 2
        try:
            limit = int(argv[i + 1])
        except Exception:
            return 2

    out = _output_root()
    alerts = _load_jsonl(out / "alerts.jsonl", limit=limit)
    if not alerts:
        print(f"ALERTS empty: {(out / 'alerts.jsonl').as_posix()} not found or no valid rows")
        return 0

    kind = Counter()
    status = Counter()
    reasons = Counter()
    for a in alerts:
        kind[str(a.get("kind", "UNKNOWN"))] += 1
        status[str(a.get("status", ""))] += 1
        rs = a.get("reasons", None)
        if isinstance(rs, list):
            for r in rs:
                reasons[str(r)] += 1

    print("=== alerts_summary ===")
    print(f"rows={len(alerts)}")
    print("kinds:")
    for k, c in kind.most_common():
        print(f"  {k}: {c}")
    if status:
        print("status:")
        for k, c in status.most_common():
            print(f"  {k}: {c}")
    if reasons:
        print("top_reasons:")
        for k, c in reasons.most_common(20):
            print(f"  {k}: {c}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

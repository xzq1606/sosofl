import argparse
import json
import os
import time
from pathlib import Path


def _utc_ms() -> int:
    return int(time.time() * 1000)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    args = ap.parse_args()

    output_dir = str(args.output_dir or os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    out_root = Path(output_dir).resolve()

    from tools.phase_gate import _check_m9

    ok, detail = _check_m9(out_root)
    payload = {"ts_ms": _utc_ms(), "status": "PASS" if ok else "FAIL", "ok": bool(ok), "output_dir": out_root.as_posix(), "detail": str(detail)}
    print(json.dumps(payload, ensure_ascii=False))
    if not ok:
        raise SystemExit(f"M9_STOP_COVERAGE NO-GO: {detail}")


if __name__ == "__main__":
    main()


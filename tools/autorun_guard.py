import json
import os
import time
from pathlib import Path


def _output_root() -> Path:
    try:
        from tools.runtime_env import get_output_dir

        return Path(get_output_dir())
    except Exception:
        return Path(str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports")


def main():
    now_ms = int(time.time() * 1000)
    state = {
        "ts_ms": now_ms,
        "status": "OK",
    }
    out = _output_root()
    out.mkdir(parents=True, exist_ok=True)
    (out / "autorun_status.json").write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    print("AUTORUN_GUARD OK")


if __name__ == "__main__":
    main()

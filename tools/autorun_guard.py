import json
import time
from pathlib import Path


def main():
    now_ms = int(time.time() * 1000)
    state = {
        "ts_ms": now_ms,
        "status": "OK",
    }
    Path("reports").mkdir(parents=True, exist_ok=True)
    Path("reports/autorun_status.json").write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    print("AUTORUN_GUARD OK")


if __name__ == "__main__":
    main()


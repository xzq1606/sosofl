import argparse
import json
import os
import time
from pathlib import Path


def _state_path() -> Path:
    output_dir = os.environ.get("OUTPUT_DIR", "reports")
    return Path(output_dir) / "ops_state.json"


def _read_state(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _write_state(path: Path, state: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["on", "off", "status"])
    args = ap.parse_args()

    path = _state_path()
    state = _read_state(path)
    now_ms = int(time.time() * 1000)

    if args.action == "status":
        pause_entries = bool(state.get("pause_entries", False))
        print(f"pause_entries={pause_entries} ({path.as_posix()})")
        return

    pause_entries = args.action == "on"
    state["pause_entries"] = pause_entries
    state["ts_ms"] = now_ms
    _write_state(path, state)
    print(f"SET pause_entries={pause_entries} -> {path.as_posix()}")


if __name__ == "__main__":
    main()


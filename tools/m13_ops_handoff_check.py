import argparse
import json
import os
from pathlib import Path


def _load_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return obj if isinstance(obj, dict) else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cfg", default="configs/m13_acceptance.json")
    args = ap.parse_args()

    cfg = _load_json(Path(args.cfg)) or {}
    req = cfg.get("required_paths", []) if isinstance(cfg.get("required_paths", []), list) else []
    missing = []
    for p in req:
        pp = Path(str(p))
        if not pp.exists():
            missing.append(str(p))
    if missing:
        raise SystemExit(f"M13 NO-GO: missing required_paths={missing}")
    print("M13_OPS_HANDOFF PASS")


if __name__ == "__main__":
    main()


from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _cache_root() -> Path:
    p = str(os.environ.get("BINANCE_DATA_CACHE_DIR", "") or "").strip()
    if p:
        return Path(p).resolve()
    return (Path(__file__).resolve().parents[1] / "temp_debug" / "binance_data_cache").resolve()


def _safe_name(s: str) -> str:
    out = []
    for ch in str(s or ""):
        if ch.isalnum():
            out.append(ch)
    return "".join(out) or "x"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", required=True, help="e.g. BTC/USDT")
    ap.add_argument("--interval", default="1h")
    ap.add_argument("--src-days", type=int, required=True)
    ap.add_argument("--dst-days", type=int, required=True)
    ap.add_argument("--cache-dir", default="")
    args = ap.parse_args()

    cache_dir = Path(str(args.cache_dir or "").strip() or str(_cache_root())).resolve()
    cache_dir.mkdir(parents=True, exist_ok=True)

    um = str(args.symbol).replace("/", "").strip()
    src = cache_dir / f"{_safe_name(um)}_{_safe_name(args.interval)}_{int(args.src_days)}d.json"
    dst = cache_dir / f"{_safe_name(um)}_{_safe_name(args.interval)}_{int(args.dst_days)}d.json"

    obj = json.loads(src.read_text(encoding="utf-8"))
    xs = obj.get("data", []) if isinstance(obj, dict) else []
    if not isinstance(xs, list) or not xs:
        raise SystemExit(f"empty cache: {src.as_posix()}")

    ts_vals = []
    for it in xs:
        if not isinstance(it, dict):
            continue
        try:
            ts_vals.append(int(it.get("timestamp", 0) or 0))
        except Exception:
            continue
    max_ts = max(ts_vals) if ts_vals else 0
    if max_ts <= 0:
        raise SystemExit("invalid timestamps")

    cutoff = int(max_ts) - int(int(args.dst_days) * 24 * 3600 * 1000)
    ys = [it for it in xs if isinstance(it, dict) and int(it.get("timestamp", 0) or 0) >= cutoff]
    ys.sort(key=lambda d: int(d.get("timestamp", 0) or 0))

    dst.write_text(json.dumps({"ts_ms": _utc_ms(), "data": ys}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"src": src.as_posix(), "dst": dst.as_posix(), "rows": len(ys)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


import argparse
import json
import os
import time
from pathlib import Path

from tools.net_probe import probe_http_get, to_dict as probe_to_dict


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--attempts", type=int, default=60)
    ap.add_argument("--interval-sec", type=float, default=1.0)
    ap.add_argument("--timeout-sec", type=float, default=5.0)
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    attempts = int(args.attempts)
    interval_sec = float(args.interval_sec)
    timeout_sec = float(args.timeout_sec)

    out_path = Path(str(args.out).strip()) if str(args.out).strip() else (Path(os.environ.get("TEMP", ".")) / f"qs_net_probe_{int(time.time())}.json")

    targets = [
        {"name": "binance_spot_time", "url": "https://api.binance.com/api/v3/time"},
        {"name": "binance_futures_ping", "url": "https://fapi.binance.com/fapi/v1/ping"},
    ]

    runs = []
    for use_env_proxy in [True, False]:
        for t in targets:
            r = probe_http_get(url=t["url"], attempts=attempts, interval_sec=interval_sec, timeout_sec=timeout_sec, use_env_proxy=use_env_proxy)
            obj = probe_to_dict(r)
            obj["name"] = t["name"]
            obj["use_env_proxy"] = bool(use_env_proxy)
            runs.append(obj)

    rep = {
        "ts_ms": _utc_ms(),
        "attempts": attempts,
        "interval_sec": interval_sec,
        "timeout_sec": timeout_sec,
        "env_proxy": {k: os.environ.get(k) for k in ["HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"] if os.environ.get(k)},
        "runs": runs,
    }
    _write_json(out_path, rep)
    print(out_path.as_posix())


if __name__ == "__main__":
    main()


import argparse
import json
import os
import time
from pathlib import Path
import sys

# Fix sys.path to allow importing tools.* when run directly
sys.path.append(str(Path(__file__).resolve().parents[1]))

import binance.api
from binance.cm_futures import CMFutures
from binance.um_futures import UMFutures

from tools.binance_error_classify import classify_error

try:
    from tools.binance_secrets import load_binance_key_secret
except Exception:
    from binance_secrets import load_binance_key_secret


TESTNET_BASE_URL = str(os.environ.get("BINANCE_TESTNET_BASE_URL", "https://testnet.binancefuture.com") or "").strip() or "https://testnet.binancefuture.com"


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _is_yes(s: str | None) -> bool:
    return str(s or "").strip().upper() in {"1", "TRUE", "YES", "Y"}

def _futures_flavor() -> str:
    v = str(os.environ.get("BINANCE_FUTURES_FLAVOR", "UM") or "UM").strip().upper()
    return "CM" if v in {"CM", "COIN", "COINM", "COIN-M"} else "UM"


def _append_jsonl(path: Path, obj: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def _classify_error(msg: str) -> dict:
    cls = classify_error(msg)
    return {"category": cls.category, "hint": cls.hint}


def _client(testnet: bool):
    key, secret = load_binance_key_secret()
    flavor = _futures_flavor()
    if testnet:
        return (CMFutures if flavor == "CM" else UMFutures)(key=key, secret=secret, base_url=TESTNET_BASE_URL)
    return (CMFutures if flavor == "CM" else UMFutures)(key=key, secret=secret)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--testnet", action="store_true")
    ap.add_argument("--timeout-sec", type=float, default=8.0)
    args = ap.parse_args()

    output_dir = args.output_dir or os.environ.get("OUTPUT_DIR", "reports")
    out_root = Path(output_dir)
    testnet = bool(args.testnet or _is_yes(os.environ.get("BINANCE_TESTNET")))
    timeout_sec = float(args.timeout_sec or 8.0)

    force_open_orders_fail = _is_yes(os.environ.get("BINANCE_FORCE_OPEN_ORDERS_FAIL"))
    force_positions_fail = _is_yes(os.environ.get("BINANCE_FORCE_POSITIONS_FAIL"))
    probe_symbol = str(os.environ.get("BINANCE_PROBE_SYMBOL", "BTCUSDT") or "BTCUSDT").strip() or "BTCUSDT"

    payload = {
        "ts_ms": _utc_ms(),
        "kind": "BINANCE_PRIVATE_PROBE",
        "output_dir": str(output_dir).replace("\\", "/"),
        "testnet": testnet,
        "base_url": TESTNET_BASE_URL if testnet else "",
        "futures_flavor": _futures_flavor(),
        "timeout_sec": timeout_sec,
        "time_offset_ms": 0,
        "time_server_ms": 0,
        "time_local_ms": 0,
        "ok": True,
        "open_orders_ok": True,
        "positions_ok": True,
        "open_orders_error": "",
        "positions_error": "",
        "results": [],
    }

    t_deadline = time.time() + max(0.5, timeout_sec)
    cli = None
    time_offset = 0
    if not (force_open_orders_fail and force_positions_fail):
        cli = _client(testnet)
        try:
            local_ms = int(time.time() * 1000)
            st = int(cli.time().get("serverTime", 0))
            if st > 0:
                time_offset = st - local_ms
                payload["time_local_ms"] = local_ms
                payload["time_server_ms"] = st
                payload["time_offset_ms"] = time_offset
        except Exception:
            pass
    
    if abs(time_offset) > 500:
        # Monkey patch get_timestamp to fix time skew
        def patched_get_timestamp():
            return int(time.time() * 1000) + time_offset
        binance.api.get_timestamp = patched_get_timestamp
        # print(f"DEBUG: patched get_timestamp with offset={time_offset}", file=sys.stderr)

    def _time_left() -> float:
        return max(0.0, t_deadline - time.time())

    def _run_one(name: str, fn):
        t0 = time.time()
        try:
            if _time_left() <= 0:
                raise TimeoutError("probe_timeout")
            res = fn()
            dt_ms = int((time.time() - t0) * 1000)
            sample = {"type": str(type(res))}
            if isinstance(res, list):
                sample = {"type": str(type(res)), "len": len(res)}
            elif isinstance(res, dict):
                sample = res
            payload["results"].append({"probe": name, "ok": True, "ms": dt_ms, "sample": sample})
            return True, res
        except Exception as e:
            dt_ms = int((time.time() - t0) * 1000)
            msg = str(e)
            payload["results"].append({"probe": name, "ok": False, "ms": dt_ms, "error": msg, "class": _classify_error(msg)})
            return False, msg

    ok_pos = False
    if force_positions_fail:
        ok_pos = False
        payload["results"].append(
            {
                "probe": "positions",
                "ok": False,
                "ms": 0,
                "error": "BINANCE_FORCE_POSITIONS_FAIL=1",
                "class": {"category": "FORCED", "hint": "演练用：强制失败"},
            }
        )
    else:
        ok_pos, res = _run_one("positions", lambda: cli.get_position_risk())
        if not ok_pos:
            payload["positions_error"] = str(res)[:1200]
    payload["positions_ok"] = bool(ok_pos)

    ok_oo = False
    if force_open_orders_fail:
        ok_oo = False
        payload["results"].append(
            {
                "probe": "open_orders",
                "ok": False,
                "ms": 0,
                "error": "BINANCE_FORCE_OPEN_ORDERS_FAIL=1",
                "class": {"category": "FORCED", "hint": "演练用：强制失败"},
            }
        )
    else:
        ok_oo, res = _run_one("open_orders", lambda: cli.get_orders(symbol=probe_symbol))
        if not ok_oo:
            payload["open_orders_error"] = str(res)[:1200]
    payload["open_orders_ok"] = bool(ok_oo)


    payload["ok"] = bool(payload["open_orders_ok"]) and bool(payload["positions_ok"])
    if not payload["ok"]:
        payload["positions_error"] = str(payload.get("positions_error") or "").strip()
        payload["open_orders_error"] = str(payload.get("open_orders_error") or "").strip()

    _append_jsonl(out_root / "executor_events.jsonl", payload)
    print(json.dumps(payload, ensure_ascii=False))
    raise SystemExit(0 if payload["ok"] else 2)


if __name__ == "__main__":
    main()


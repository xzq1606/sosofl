import argparse
import json
import os
import sys
import time
from pathlib import Path

# Fix sys.path to allow importing tools.* when run directly
sys.path.append(str(Path(__file__).resolve().parents[1]))

from binance.um_futures import UMFutures

from tools.binance_error_classify import classify_error


TESTNET_BASE_URL = str(os.environ.get("BINANCE_TESTNET_BASE_URL", "https://testnet.binancefuture.com") or "").strip() or "https://testnet.binancefuture.com"


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _is_yes(s: str | None) -> bool:
    return str(s or "").strip().upper() in {"1", "TRUE", "YES", "Y"}


def _append_jsonl(path: Path, obj: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def _public_client(testnet: bool) -> UMFutures:
    return UMFutures(base_url=TESTNET_BASE_URL) if testnet else UMFutures()


def _classify_error(msg: str) -> dict:
    cls = classify_error(msg)
    return {"category": cls.category, "hint": cls.hint}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--testnet", action="store_true")
    ap.add_argument("--timeout-sec", type=float, default=8.0)
    args = ap.parse_args()

    try:
        from tools.runtime_env import get_output_dir

        output_dir = args.output_dir or get_output_dir()
    except Exception:
        output_dir = args.output_dir or os.environ.get("OUTPUT_DIR", "reports")
    out_root = Path(output_dir)
    testnet = bool(args.testnet or _is_yes(os.environ.get("BINANCE_TESTNET")))

    if _is_yes(os.environ.get("BINANCE_CONNECTIVITY_FORCE_FAIL")):
        payload = {
            "ts_ms": _utc_ms(),
            "kind": "BINANCE_CONNECTIVITY",
            "output_dir": str(output_dir).replace("\\", "/"),
            "testnet": testnet,
            "ok": False,
            "results": [
                {
                    "probe": "forced",
                    "ok": False,
                    "ms": 0,
                    "error": "BINANCE_CONNECTIVITY_FORCE_FAIL=1",
                    "class": {"category": "FORCED", "hint": "演练用：强制失败"},
                }
            ],
        }
        _append_jsonl(out_root / "executor_events.jsonl", payload)
        print(json.dumps(payload, ensure_ascii=False))
        raise SystemExit(2)

    cli = _public_client(testnet)

    probes = [
        ("time", lambda: cli.time()),
        ("exchange_info", lambda: cli.exchange_info()),
        ("ticker_price", lambda: cli.ticker_price(symbol="BTCUSDT")),
        ("mark_price", lambda: cli.mark_price(symbol="BTCUSDT")),
    ]

    results = []
    ok_all = True
    skew_add_ms = 0
    try:
        skew_add_ms = int(float(os.environ.get("BINANCE_CONNECTIVITY_FORCE_SERVER_TIME_SKEW_MS", "0") or 0))
    except Exception:
        skew_add_ms = 0
    for name, fn in probes:
        t0 = time.time()
        t0_ms = _utc_ms()
        try:
            res = fn()
            dt_ms = int((time.time() - t0) * 1000)
            t1_ms = _utc_ms()
            if skew_add_ms and name in {"time", "exchange_info"} and isinstance(res, dict) and "serverTime" in res:
                try:
                    res["serverTime"] = int(res.get("serverTime", 0) or 0) + int(skew_add_ms)
                except Exception:
                    pass
            # Keep only minimal sample to avoid huge output (exchange_info can be several MB)
            sample: dict = {}
            if isinstance(res, dict):
                if "serverTime" in res:
                    sample["serverTime"] = res["serverTime"]
                    sample["localTime"] = t1_ms
                    sample["t0_ms"] = t0_ms
                    sample["t1_ms"] = t1_ms
                if name == "ticker_price":
                    sample = {"symbol": res.get("symbol"), "price": res.get("price")}
                elif name == "mark_price":
                    sample = {"symbol": res.get("symbol"), "markPrice": res.get("markPrice")}
                elif name == "exchange_info":
                    sample = {"serverTime": res.get("serverTime"), "symbols_count": len(res.get("symbols", []))}
                    sample["localTime"] = t1_ms
                    sample["t0_ms"] = t0_ms
                    sample["t1_ms"] = t1_ms
            else:
                sample = {"type": str(type(res))}
            results.append({"probe": name, "ok": True, "ms": dt_ms, "sample": sample})
        except Exception as e:
            dt_ms = int((time.time() - t0) * 1000)
            msg = str(e)
            cls = _classify_error(msg)
            results.append({"probe": name, "ok": False, "ms": dt_ms, "error": msg, "class": cls})
            ok_all = False

    payload = {
        "ts_ms": _utc_ms(),
        "kind": "BINANCE_CONNECTIVITY",
        "output_dir": str(output_dir).replace("\\", "/"),
        "testnet": testnet,
        "ok": ok_all,
        "results": results,
    }
    _append_jsonl(out_root / "executor_events.jsonl", payload)
    print(json.dumps(payload, ensure_ascii=False))
    raise SystemExit(0 if ok_all else 2)


if __name__ == "__main__":
    main()

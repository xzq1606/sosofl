import argparse
import json
import os
import sys
import time
from pathlib import Path
from uuid import uuid4

sys.path.append(str(Path(__file__).resolve().parents[1]))

from binance.um_futures import UMFutures

try:
    from tools.binance_secrets import load_binance_key_secret
except Exception:
    from binance_secrets import load_binance_key_secret


TESTNET_BASE_URL = str(os.environ.get("BINANCE_TESTNET_BASE_URL", "https://testnet.binancefuture.com") or "").strip() or "https://testnet.binancefuture.com"


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _is_yes(s: str | None) -> bool:
    return str(s or "").strip().upper() in {"1", "TRUE", "YES", "Y"}


def _append_jsonl(path: Path, obj: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def _client(testnet: bool) -> UMFutures:
    key, secret = load_binance_key_secret()
    if testnet:
        return UMFutures(key=key, secret=secret, base_url=TESTNET_BASE_URL)
    return UMFutures(key=key, secret=secret)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--testnet", action="store_true")
    ap.add_argument("--symbol", default="BTCUSDT")
    ap.add_argument("--side", default="BUY")
    ap.add_argument("--type", default="STOP_MARKET")
    ap.add_argument("--trigger-price", default="1000000")
    ap.add_argument("--quantity", default="0.001")
    ap.add_argument("--working-type", default="CONTRACT_PRICE")
    ap.add_argument("--reduce-only", default="false")
    ap.add_argument("--place-only", action="store_true")
    args = ap.parse_args()

    output_dir = args.output_dir or os.environ.get("OUTPUT_DIR", "reports")
    out_root = Path(output_dir)
    testnet = bool(args.testnet or _is_yes(os.environ.get("BINANCE_TESTNET")))

    cli = _client(testnet)
    ts = _utc_ms()
    cid = (f"qs_algo_{ts}_{uuid4().hex[:6]}")[:36]

    payload = {
        "algoType": "CONDITIONAL",
        "symbol": str(args.symbol or "BTCUSDT").strip().upper(),
        "side": str(args.side or "BUY").strip().upper(),
        "type": str(args.type or "STOP_MARKET").strip().upper(),
        "triggerPrice": str(args.trigger_price or "").strip(),
        "quantity": str(args.quantity or "").strip(),
        "workingType": str(args.working_type or "CONTRACT_PRICE").strip().upper(),
        "reduceOnly": str(args.reduce_only or "false").strip().lower(),
        "newOrderRespType": "RESULT",
        "clientAlgoId": cid,
    }

    t0 = time.time()
    res = cli.sign_request("POST", "/fapi/v1/algoOrder", payload)
    dt_ms = int((time.time() - t0) * 1000)
    algo_id = int(res.get("algoId", 0) or 0) if isinstance(res, dict) else 0

    out = {
        "ts_ms": ts,
        "kind": "BINANCE_ALGO_PROBE",
        "output_dir": str(output_dir).replace("\\", "/"),
        "testnet": testnet,
        "base_url": TESTNET_BASE_URL if testnet else "",
        "ok": bool(isinstance(res, dict) and algo_id > 0),
        "ms": dt_ms,
        "clientAlgoId": cid,
        "algoId": algo_id,
        "place_result": res,
        "cancel_result": {},
    }

    if out["ok"] and (not args.place_only):
        t1 = time.time()
        can = cli.sign_request("DELETE", "/fapi/v1/algoOrder", {"algoId": algo_id})
        out["cancel_result"] = can
        out["cancel_ms"] = int((time.time() - t1) * 1000)

    _append_jsonl(out_root / "executor_events.jsonl", out)
    (out_root / "binance_algo_probe.json").write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False))
    raise SystemExit(0 if out["ok"] else 2)


if __name__ == "__main__":
    main()

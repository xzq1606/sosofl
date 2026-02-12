import argparse
import json
import os
import time
from pathlib import Path

from binance.um_futures import UMFutures
from binance.cm_futures import CMFutures

from tools.binance_error_classify import classify_error

try:
    from tools.binance_secrets import load_binance_key_secret
except Exception:
    from binance_secrets import load_binance_key_secret

TESTNET_BASE_URL = str(os.environ.get("BINANCE_TESTNET_BASE_URL", "https://testnet.binancefuture.com") or "").strip() or "https://testnet.binancefuture.com"

def _futures_flavor() -> str:
    v = str(os.environ.get("BINANCE_FUTURES_FLAVOR", "UM") or "UM").strip().upper()
    return "CM" if v in {"CM", "COIN", "COINM", "COIN-M"} else "UM"


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _is_yes(s: str | None) -> bool:
    return str(s or "").strip().upper() in {"1", "TRUE", "YES", "Y"}


def _classify_error(msg: str) -> dict:
    cls = classify_error(msg)
    return {"category": cls.category, "hint": cls.hint}


def _client(testnet: bool) -> UMFutures:
    key, secret = load_binance_key_secret()
    if testnet:
        return (CMFutures if _futures_flavor() == "CM" else UMFutures)(key=key, secret=secret, base_url=TESTNET_BASE_URL)
    return (CMFutures if _futures_flavor() == "CM" else UMFutures)(key=key, secret=secret)


def _public_client(testnet: bool) -> UMFutures:
    return UMFutures(base_url=TESTNET_BASE_URL) if testnet else UMFutures()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--testnet", action="store_true")
    ap.add_argument("--output", default="")
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--timeout-sec", type=float, default=8.0)
    args = ap.parse_args()

    testnet = bool(args.testnet or _is_yes(os.environ.get("BINANCE_TESTNET")))
    output_dir = args.output_dir.strip() if args.output_dir else ""
    if not output_dir:
        try:
            from tools.runtime_env import get_output_dir

            output_dir = str(Path(get_output_dir()) / "canary")
        except Exception:
            output_dir = str(Path(str(os.environ.get("OUTPUT_DIR", "reports") or "reports")) / "canary")
    out_name = str(args.output or "umfutures_signed_canary.json").strip()
    out_path = Path(output_dir) / Path(out_name).name
    out_path.parent.mkdir(parents=True, exist_ok=True)

    load_binance_key_secret()

    now_ms = _utc_ms()
    server_ms = 0
    skew_ms = None

    pub = _public_client(testnet)
    try:
        r = pub.time()
        if isinstance(r, dict) and "serverTime" in r:
            server_ms = int(r.get("serverTime", 0) or 0)
    except Exception:
        server_ms = 0
    if server_ms <= 0:
        try:
            info = pub.exchange_info()
            if isinstance(info, dict) and "serverTime" in info:
                server_ms = int(info.get("serverTime", 0) or 0)
        except Exception:
            server_ms = 0
    if server_ms > 0:
        skew_ms = int(server_ms) - int(now_ms)

    cli = _client(testnet)

    probes = [
        ("get_position_risk", lambda: cli.get_position_risk()),
        ("account", lambda: cli.account()),
        ("balance", lambda: cli.balance()),
    ]

    results = []
    ok_all = True
    for name, fn in probes:
        t0 = time.time()
        try:
            res = fn()
            dt_ms = int((time.time() - t0) * 1000)
            sample = {"type": str(type(res))}
            if isinstance(res, list):
                sample["len"] = len(res)
            elif isinstance(res, dict):
                sample = res
            results.append({"probe": name, "ok": True, "ms": dt_ms, "sample": sample})
        except Exception as e:
            dt_ms = int((time.time() - t0) * 1000)
            msg = str(e)
            results.append({"probe": name, "ok": False, "ms": dt_ms, "error": msg, "class": _classify_error(msg)})
            ok_all = False

    payload = {
        "ts_ms": now_ms,
        "kind": "UMFUTURES_SIGNED_CANARY",
        "testnet": testnet,
        "ok": ok_all,
        "time": {"server_ms": server_ms or None, "skew_ms": skew_ms},
        "results": results,
        "sdk": {"package": "binance-futures-connector"},
    }
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False))
    raise SystemExit(0 if ok_all else 2)


if __name__ == "__main__":
    main()

import argparse
import json
import os
import time
from pathlib import Path

from binance.um_futures import UMFutures

try:
    from tools.binance_secrets import load_binance_key_secret
except Exception:
    from binance_secrets import load_binance_key_secret

TESTNET_BASE_URL = "https://demo-fapi.binance.com"


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _is_yes(s: str | None) -> bool:
    return str(s or "").strip().upper() in {"1", "TRUE", "YES", "Y"}


def _classify_error(msg: str) -> dict:
    m = (msg or "").strip()
    up = m.upper()
    if "-1022" in up or "INVALID_SIGNATURE" in up:
        return {"category": "INVALID_SIGNATURE", "hint": "签名规则/编码顺序可能变化，或 SDK 版本不兼容"}
    if "-1021" in up or "TIMESTAMP" in up:
        return {"category": "TIME_SKEW", "hint": "时间不同步/recvWindow 太小/本机时钟问题"}
    if "-2015" in up or "INVALID API-KEY" in up or "UNAUTHORIZED" in up:
        return {"category": "AUTH", "hint": "密钥无效/权限不足/IP 白名单/账户类型不匹配"}
    if "429" in up or "TOO MANY REQUESTS" in up:
        return {"category": "RATE_LIMIT", "hint": "触发限频，需要退避与降低频率"}
    if "451" in up or "RESTRICTED LOCATION" in up:
        return {"category": "RESTRICTED_LOCATION", "hint": "出口网络/地域被限制"}
    return {"category": "UNKNOWN", "hint": "未知错误，保留原始报错排查"}


def _client(testnet: bool) -> UMFutures:
    key, secret = load_binance_key_secret()
    if testnet:
        return UMFutures(key=key, secret=secret, base_url=TESTNET_BASE_URL)
    return UMFutures(key=key, secret=secret)


def _public_client(testnet: bool) -> UMFutures:
    return UMFutures(base_url=TESTNET_BASE_URL) if testnet else UMFutures()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--testnet", action="store_true")
    ap.add_argument("--output", default="reports/canary/umfutures_signed_canary.json")
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--timeout-sec", type=float, default=8.0)
    args = ap.parse_args()

    testnet = bool(args.testnet or _is_yes(os.environ.get("BINANCE_TESTNET")))
    output_dir = args.output_dir.strip() if args.output_dir else ""
    out_path = Path(args.output)
    if output_dir:
        out_path = Path(output_dir) / out_path.name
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

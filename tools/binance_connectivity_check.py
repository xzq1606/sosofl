import argparse
import json
import os
import sys
import time
from pathlib import Path

from binance.um_futures import UMFutures


TESTNET_BASE_URL = "https://demo-fapi.binance.com"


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
    m = (msg or "").strip()
    up = m.upper()
    if "RESTRICTED LOCATION" in up or "ELIGIBILITY" in up or "451" in up:
        return {"category": "NETWORK_RESTRICTED", "hint": "出口网络/地域被交易所限制（常见 451）"}
    if "TIMED OUT" in up or "TIMEOUT" in up:
        return {"category": "NETWORK_TIMEOUT", "hint": "网络超时/不通"}
    if "NAME OR SERVICE NOT KNOWN" in up or "DNS" in up or "GETADDRINFO" in up:
        return {"category": "NETWORK_DNS", "hint": "DNS/解析失败"}
    if "CONNECTION" in up and ("REFUSED" in up or "RESET" in up):
        return {"category": "NETWORK_CONNECTION", "hint": "连接被拒/被重置（代理/防火墙）"}
    if "UNAUTHORIZED" in up or "INVALID API" in up or "-2015" in up:
        return {"category": "AUTH", "hint": "密钥/权限/IP 白名单问题"}
    if "-1021" in up:
        return {"category": "TIME_SKEW", "hint": "时间不同步（本机时钟/时区）"}
    if "-1013" in up:
        return {"category": "FILTER", "hint": "精度/过滤器不满足（tickSize/stepSize/minQty）"}
    if "-1100" in up or "ILLEGAL CHARS" in up:
        return {"category": "PARAM", "hint": "参数格式错误"}
    return {"category": "UNKNOWN", "hint": "未知错误，保留原始报错排查"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--testnet", action="store_true")
    ap.add_argument("--timeout-sec", type=float, default=8.0)
    args = ap.parse_args()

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
        try:
            res = fn()
            dt_ms = int((time.time() - t0) * 1000)
            if skew_add_ms and name == "exchange_info" and isinstance(res, dict) and "serverTime" in res:
                try:
                    res["serverTime"] = int(res.get("serverTime", 0) or 0) + int(skew_add_ms)
                except Exception:
                    pass
            results.append({"probe": name, "ok": True, "ms": dt_ms, "sample": res if isinstance(res, dict) else {"type": str(type(res))}})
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

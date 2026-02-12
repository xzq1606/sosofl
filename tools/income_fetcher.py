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


TESTNET_BASE_URL = str(os.environ.get("BINANCE_TESTNET_BASE_URL", "https://testnet.binancefuture.com") or "").strip() or "https://testnet.binancefuture.com"


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _is_yes(s: str | None) -> bool:
    return str(s or "").strip().upper() in {"1", "TRUE", "YES", "Y"}


def _to_int(x, default: int = 0) -> int:
    try:
        return int(x)
    except Exception:
        return default


def _to_float(x, default: float = 0.0) -> float:
    try:
        return float(x)
    except Exception:
        return default


def _client(testnet: bool) -> UMFutures:
    key, secret = load_binance_key_secret()
    if testnet:
        return UMFutures(key=key, secret=secret, base_url=TESTNET_BASE_URL)
    return UMFutures(key=key, secret=secret)


def _append_jsonl(path: Path, obj: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def _read_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return obj if isinstance(obj, dict) else None


def _write_json(path: Path, obj: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _dedupe_key(r: dict) -> tuple:
    return (
        str(r.get("incomeType", "") or ""),
        str(r.get("symbol", "") or ""),
        str(r.get("asset", "") or ""),
        _to_int(r.get("time", 0), 0),
        str(r.get("tranId", "") or ""),
        str(r.get("tradeId", "") or ""),
        float(_to_float(r.get("income", 0.0), 0.0)),
    )


def fetch_income_incremental(cli: UMFutures, output_dir: str, end_ms: int | None = None, lookback_days: int = 14) -> dict:
    out_root = Path(str(output_dir)).resolve()
    end_ms_i = int(end_ms or _utc_ms())
    cursor_path = out_root / "income_cursor.json"
    cursor = _read_json(cursor_path) or {}

    last_time_ms = _to_int(cursor.get("last_time_ms", 0), 0)
    last_tran_ids = cursor.get("last_tran_ids", [])
    last_tran_ids = [str(x) for x in (last_tran_ids or []) if str(x).strip()]

    if last_time_ms <= 0:
        last_time_ms = end_ms_i - int(max(1, int(lookback_days)) * 24 * 3600 * 1000)
        last_tran_ids = []

    start_ms = int(last_time_ms)
    new_rows = []
    max_time = int(last_time_ms)
    tran_ids_at_max = set(last_tran_ids)

    while True:
        rows = cli.get_income_history(startTime=int(start_ms), endTime=int(end_ms_i), limit=1000)
        if not isinstance(rows, list) or not rows:
            break

        for r in rows:
            if not isinstance(r, dict):
                continue
            t = _to_int(r.get("time", 0), 0)
            if t < last_time_ms:
                continue
            tran_id = str(r.get("tranId", "") or "").strip()
            if t == last_time_ms and tran_id and tran_id in tran_ids_at_max:
                continue
            new_rows.append(r)
            if t > max_time:
                max_time = t
                tran_ids_at_max = set()
            if t == max_time and tran_id:
                tran_ids_at_max.add(tran_id)

        last_row = rows[-1] if isinstance(rows[-1], dict) else None
        last_t = _to_int((last_row or {}).get("time", 0), 0)
        if last_t <= 0:
            break
        start_ms = int(last_t) + 1
        if start_ms > end_ms_i:
            break
        if len(rows) < 1000:
            break

    deduped = []
    seen = set()
    for r in new_rows:
        k = _dedupe_key(r)
        if k in seen:
            continue
        seen.add(k)
        deduped.append(r)

    for r in deduped:
        obj = dict(r)
        obj["fetched_ts_ms"] = end_ms_i
        obj["kind"] = "INCOME_EVENT"
        _append_jsonl(out_root / "income_events.jsonl", obj)

    _write_json(
        cursor_path,
        {"last_time_ms": int(max_time), "last_tran_ids": sorted(tran_ids_at_max), "updated_ts_ms": end_ms_i, "output_dir": str(output_dir).replace("\\", "/")},
    )
    return {"ok": True, "output_dir": str(output_dir).replace("\\", "/"), "rows_written": len(deduped), "cursor": {"last_time_ms": int(max_time), "tran_ids": len(tran_ids_at_max)}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--testnet", action="store_true")
    ap.add_argument("--lookback-days", type=int, default=14)
    args = ap.parse_args()

    output_dir = args.output_dir or os.environ.get("OUTPUT_DIR", "reports")
    testnet = bool(args.testnet or _is_yes(os.environ.get("BINANCE_TESTNET")))

    cli = _client(testnet)
    res = fetch_income_incremental(cli, output_dir=output_dir, end_ms=_utc_ms(), lookback_days=int(args.lookback_days))
    print(json.dumps(res, ensure_ascii=False))
    raise SystemExit(0)


if __name__ == "__main__":
    main()

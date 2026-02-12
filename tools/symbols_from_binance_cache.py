import argparse
import csv
import os
from pathlib import Path


def _safe_name(s: str) -> str:
    out = []
    for ch in str(s or ""):
        if ch.isalnum() or ch in {"_", "-", "."}:
            out.append(ch)
        else:
            out.append("_")
    return "".join(out) or "x"


def _default_cache_root() -> Path:
    p = str(os.environ.get("BINANCE_DATA_CACHE_DIR", "") or "").strip()
    if p:
        return Path(p).resolve()
    return (Path(__file__).resolve().parents[1] / "temp_debug" / "binance_data_cache").resolve()


def _um_to_symbol(um: str) -> str:
    um = str(um or "").strip().upper()
    special_inv = {
        "POLUSDT": "MATIC/USDT",
        "1000SHIBUSDT": "SHIB/USDT",
        "1000PEPEUSDT": "PEPE/USDT",
        "1000FLOKIUSDT": "FLOKI/USDT",
        "1000BONKUSDT": "BONK/USDT",
        "1000SATSUSDT": "SATS/USDT",
    }
    if um in special_inv:
        return special_inv[um]
    if um.endswith("USDT"):
        return f"{um[:-4]}/USDT"
    if um.endswith("USD"):
        return f"{um[:-3]}/USD"
    return um


def _write_symbols_csv(path: Path, symbols: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=["Symbol"])
        wr.writeheader()
        for s in symbols:
            wr.writerow({"Symbol": s})


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache-dir", default="")
    ap.add_argument("--interval", default="1h")
    ap.add_argument("--min-days", type=int, default=90)
    ap.add_argument("--max-symbols", type=int, default=20)
    ap.add_argument("--output-csv", required=True)
    args = ap.parse_args(argv)

    cache_dir = Path(str(args.cache_dir or "").strip() or str(_default_cache_root())).resolve()
    if not cache_dir.exists():
        raise SystemExit(f"cache dir not found: {cache_dir.as_posix()}")

    interval = str(args.interval or "").strip() or "1h"
    min_days = max(1, int(args.min_days or 90))
    max_symbols = max(1, int(args.max_symbols or 20))
    pat = f"*_{_safe_name(interval)}_*d.json"
    files = sorted(cache_dir.glob(pat), key=lambda p: p.stat().st_mtime, reverse=True)

    cands: list[tuple[int, str]] = []
    for p in files:
        stem = str(p.stem or "")
        parts = [x for x in stem.split("_") if x]
        if len(parts) < 3:
            continue
        last = parts[-1]
        if not last.endswith("d"):
            continue
        try:
            days = int(last[:-1])
        except Exception:
            continue
        if days < min_days:
            continue
        um = parts[0]
        sym = _um_to_symbol(um)
        if "/USDT" not in sym and "/USD" not in sym:
            continue
        cands.append((days, sym))

    uniq: dict[str, int] = {}
    for days, sym in cands:
        if sym not in uniq:
            uniq[sym] = days
        else:
            uniq[sym] = max(int(uniq[sym]), int(days))

    ranked = sorted([(d, s) for s, d in uniq.items()], key=lambda x: (-int(x[0]), str(x[1])))
    symbols = [s for _, s in ranked][:max_symbols]

    out_csv = Path(str(args.output_csv)).resolve()
    _write_symbols_csv(out_csv, symbols)
    print(out_csv.as_posix())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


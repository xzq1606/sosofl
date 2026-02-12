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


def _confirm_or_exit(args):
    if args.yes:
        return
    if str(os.environ.get("CONFIRM_FLATTEN", "")).upper() == "YES":
        return
    raise SystemExit("Refusing to flatten without --yes or CONFIRM_FLATTEN=YES")


def _client(testnet: bool):
    key, secret = load_binance_key_secret()
    if testnet:
        return UMFutures(key=key, secret=secret, base_url=TESTNET_BASE_URL)
    return UMFutures(key=key, secret=secret)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--testnet", action="store_true")
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--output", default="")
    args = ap.parse_args()

    _confirm_or_exit(args)

    cli = _client(args.testnet or (str(os.environ.get("BINANCE_TESTNET", "")).strip() in {"1", "true", "True", "YES", "yes"}))

    pos = cli.get_position_risk()
    out = []
    for p in pos or []:
        try:
            symbol = str(p.get("symbol", "") or "")
            amt_s = p.get("positionAmt", "0")
            amt = float(amt_s)
        except Exception:
            continue
        if abs(amt) <= 0:
            continue
        side = "SELL" if amt > 0 else "BUY"
        qty_s = str(amt_s).strip()
        qty = qty_s[1:] if qty_s.startswith("-") else qty_s
        item = {"symbol": symbol, "position_amt": amt}
        if args.dry_run:
            item["result"] = {"dry_run": True}
        else:
            cid = f"qs_flatall_{os.urandom(10).hex()}"
            res = cli.new_order(symbol=symbol, side=side, type="MARKET", quantity=qty, reduceOnly=True, newClientOrderId=cid)
            item["result"] = res
        out.append(item)
        time.sleep(0.05)

    try:
        from tools.runtime_env import get_output_dir

        default_out = str(Path(get_output_dir()) / "flatten_all_positions.json").replace("\\", "/")
    except Exception:
        default_out = str(Path(str(os.environ.get("OUTPUT_DIR", "reports") or "reports")) / "flatten_all_positions.json").replace("\\", "/")
    out_path = str(args.output or default_out).replace("\\", "/")
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    Path(out_path).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Flattened {len(out)} positions -> {out_path}")


if __name__ == "__main__":
    main()

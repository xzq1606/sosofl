import argparse
import csv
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


def _norm_symbol(sym: str) -> str:
    return "".join(ch for ch in (sym or "").upper() if ch.isalnum())


def _load_plan_symbols(plan_path: Path) -> set[str]:
    out = set()
    with plan_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            sym = str(row.get("Symbol", "") or "").strip()
            if not sym:
                continue
            out.add(_norm_symbol(sym))
    return out


def _latest_plan_path(output_dir: str) -> Path | None:
    root = Path(output_dir)
    cands = sorted(root.glob("execution_plan_*.csv"), key=lambda p: p.stat().st_mtime, reverse=True)
    return cands[0] if cands else None


def _load_allowlist(policy_path: Path) -> set[str]:
    if not policy_path.exists():
        return set()
    try:
        obj = json.loads(policy_path.read_text(encoding="utf-8"))
    except Exception:
        return set()
    rules = obj.get("rules", {}) if isinstance(obj, dict) else {}
    allow = rules.get("position_not_in_plan_allowlist", []) if isinstance(rules, dict) else []
    out = set()
    for s in allow or []:
        out.add(_norm_symbol(str(s)))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--testnet", action="store_true")
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--plan", default="")
    ap.add_argument("--policy", default=str(os.environ.get("RISK_POLICY_PATH", "configs/risk_policy.json") or "configs/risk_policy.json"))
    ap.add_argument("--output", default="")
    args = ap.parse_args()

    _confirm_or_exit(args)

    try:
        from tools.runtime_env import get_output_dir

        output_dir = get_output_dir()
    except Exception:
        output_dir = str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    plan_path = Path(args.plan) if args.plan else _latest_plan_path(output_dir)
    if not plan_path or not plan_path.exists():
        raise SystemExit("Missing execution plan; pass --plan or run pipeline to generate execution_plan_YYYYMMDD.csv")

    plan_syms = _load_plan_symbols(plan_path)
    allow_syms = _load_allowlist(Path(args.policy))

    cli = _client(args.testnet or (str(os.environ.get("BINANCE_TESTNET", "")).strip() in {"1", "true", "True", "YES", "yes"}))
    pos = cli.get_position_risk()

    actions = []
    for p in pos or []:
        try:
            symbol = str(p.get("symbol", "") or "")
            amt_s = p.get("positionAmt", "0")
            amt = float(amt_s)
        except Exception:
            continue
        if abs(amt) <= 0:
            continue
        ns = _norm_symbol(symbol)
        if ns in plan_syms or ns in allow_syms:
            continue

        side = "SELL" if amt > 0 else "BUY"
        qty_s = str(amt_s).strip()
        qty = qty_s[1:] if qty_s.startswith("-") else qty_s
        item = {"symbol": symbol, "position_amt": amt, "planned": False}
        if args.dry_run:
            item["result"] = {"dry_run": True}
        else:
            cid = f"qs_flat_np_{os.urandom(10).hex()}"
            res = cli.new_order(symbol=symbol, side=side, type="MARKET", quantity=qty, reduceOnly=True, newClientOrderId=cid)
            item["result"] = res
        actions.append(item)
        time.sleep(0.05)

    payload = {
        "ts_ms": int(time.time() * 1000),
        "plan_path": plan_path.as_posix(),
        "policy_path": str(Path(args.policy).as_posix()),
        "allowlist_norm": sorted(allow_syms),
        "planned_symbols_norm": sorted(plan_syms),
        "flattened": actions,
        "flattened_count": len(actions),
    }
    out_path = str(args.output or (Path(output_dir) / "flatten_positions_not_in_plan.json")).replace("\\", "/")
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    Path(out_path).write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Flattened {len(actions)} NOT-IN-PLAN positions -> {out_path}")


if __name__ == "__main__":
    main()

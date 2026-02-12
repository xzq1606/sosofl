"""
Funding Carry Arbitrage Executor
Executes delta-neutral positions: Long Spot + Short Perp = Earn funding rate
"""
import argparse
import csv
import hashlib
import json
import os
import time
from pathlib import Path

from binance.um_futures import UMFutures

try:
    from tools.binance_spot import (
        spot_client,
        spot_public_client,
        get_spot_balance,
        get_spot_price,
        get_spot_filters,
        format_spot_qty,
        place_spot_order,
    )
except ImportError:
    from binance_spot import (
        spot_client,
        spot_public_client,
        get_spot_balance,
        get_spot_price,
        get_spot_filters,
        format_spot_qty,
        place_spot_order,
    )

try:
    from tools.binance_secrets import load_binance_key_secret
except ImportError:
    from binance_secrets import load_binance_key_secret

try:
    from tools.binance_call_policy import call_with_policy
except ImportError:
    from binance_call_policy import call_with_policy


TESTNET_FUTURES_URL = str(os.environ.get("BINANCE_TESTNET_BASE_URL", "https://testnet.binancefuture.com") or "").strip() or "https://testnet.binancefuture.com"


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _is_yes(s: str | None) -> bool:
    return str(s or "").strip().upper() in {"1", "TRUE", "YES", "Y"}


def _to_float(x, default: float = 0.0) -> float:
    try:
        return float(x)
    except Exception:
        return default


def _http_timeout_sec() -> float:
    try:
        return float(os.environ.get("BINANCE_HTTP_TIMEOUT_SEC", "8") or 8)
    except Exception:
        return 8.0


def _append_jsonl(path: Path, obj: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def _norm_symbol(sym: str) -> str:
    """Normalize symbol: XMR/USDT -> XMRUSDT"""
    return "".join(ch for ch in (sym or "").upper() if ch.isalnum())


def _futures_client(testnet: bool):
    key, secret = load_binance_key_secret()
    timeout_sec = _http_timeout_sec()
    if testnet:
        return UMFutures(key=key, secret=secret, base_url=TESTNET_FUTURES_URL, timeout=timeout_sec)
    return UMFutures(key=key, secret=secret, timeout=timeout_sec)


def _futures_public_client(testnet: bool):
    timeout_sec = _http_timeout_sec()
    return UMFutures(base_url=TESTNET_FUTURES_URL, timeout=timeout_sec) if testnet else UMFutures(timeout=timeout_sec)


def get_futures_position(cli: UMFutures, symbol: str) -> dict:
    """Get current futures position for a symbol."""
    try:
        pos_list = cli.get_position_risk(symbol=symbol)
        for p in pos_list or []:
            if str(p.get("symbol", "") or "").upper() == symbol.upper():
                return p
    except Exception:
        pass
    return {}


def get_futures_mark_price(cli: UMFutures, symbol: str) -> float:
    """Get futures mark price."""
    try:
        r = cli.mark_price(symbol=symbol)
        if isinstance(r, dict):
            return _to_float(r.get("markPrice", 0.0), 0.0)
    except Exception:
        pass
    return 0.0


def get_funding_rate(cli: UMFutures, symbol: str) -> dict:
    """Get current funding rate info."""
    try:
        r = cli.mark_price(symbol=symbol)
        if isinstance(r, dict):
            return {
                "fundingRate": _to_float(r.get("lastFundingRate", 0.0), 0.0),
                "nextFundingTime": r.get("nextFundingTime"),
                "markPrice": _to_float(r.get("markPrice", 0.0), 0.0),
            }
    except Exception:
        pass
    return {}


def get_futures_filters(cli: UMFutures, symbol: str) -> dict:
    """Get futures trading filters."""
    try:
        info = cli.exchange_info()
        for s in info.get("symbols", []) or []:
            if str(s.get("symbol", "") or "").upper() == symbol.upper():
                filters = {}
                for f in s.get("filters", []) or []:
                    ft = str(f.get("filterType", "") or "")
                    if ft:
                        filters[ft] = f
                return filters
    except Exception:
        pass
    return {}


def _round_step(qty: float, step: float) -> float:
    if step <= 0:
        return qty
    n = int(qty / step)
    return float(n) * float(step)


def format_futures_qty(qty: float, filters: dict) -> str | None:
    """Format futures quantity according to LOT_SIZE."""
    lot = filters.get("LOT_SIZE", {}) if isinstance(filters.get("LOT_SIZE", {}), dict) else {}
    step = _to_float(lot.get("stepSize", 0.0), 0.0)
    min_qty = _to_float(lot.get("minQty", 0.0), 0.0)
    
    q = _round_step(abs(float(qty)), step if step > 0 else 0.0)
    if min_qty > 0 and q < min_qty:
        return None
    
    if step > 0:
        dp = max(0, len(str(step).split(".")[1].rstrip("0")) if "." in str(step) else 0)
    else:
        dp = 8
    fmt = f"{{:.{dp}f}}"
    return fmt.format(q).rstrip("0").rstrip(".") if "." in fmt.format(q) else fmt.format(q)


def place_futures_order(
    cli: UMFutures,
    output_dir: str,
    run_id: str | None,
    exec_mode: str,
    symbol: str,
    side: str,
    qty: str,
    reduce_only: bool = False,
    client_order_id: str | None = None,
) -> tuple[bool, dict | str]:
    """Place a futures market order with logging."""
    payload = {
        "symbol": symbol,
        "side": side.upper(),
        "type": "MARKET",
        "quantity": qty,
    }
    if reduce_only:
        payload["reduceOnly"] = True
    if client_order_id:
        payload["newClientOrderId"] = client_order_id
    
    _append_jsonl(
        Path(output_dir) / "executor_events.jsonl",
        {
            "ts_ms": _utc_ms(),
            "run_id": run_id,
            "mode": exec_mode,
            "kind": "PERP_ORDER_SENT",
            "payload": payload,
        },
    )
    
    try:
        ok, res, err_cls = call_with_policy(
            name="futures_new_order",
            fn=lambda: cli.new_order(**payload),
            output_dir=output_dir,
            run_id=run_id,
            exec_mode=exec_mode,
            breaker_key="order_write",
        )
        
        if ok and isinstance(res, dict):
            _append_jsonl(
                Path(output_dir) / "executor_events.jsonl",
                {
                    "ts_ms": _utc_ms(),
                    "run_id": run_id,
                    "mode": exec_mode,
                    "kind": "PERP_ORDER_ACK",
                    "symbol": res.get("symbol", symbol),
                    "orderId": res.get("orderId"),
                    "status": res.get("status"),
                    "executedQty": res.get("executedQty"),
                    "side": res.get("side"),
                },
            )
            return True, res
        
        _append_jsonl(
            Path(output_dir) / "executor_events.jsonl",
            {
                "ts_ms": _utc_ms(),
                "run_id": run_id,
                "mode": exec_mode,
                "kind": "PERP_ORDER_ERROR",
                "symbol": symbol,
                "error": str(res),
            },
        )
        return False, str(res)
    
    except Exception as e:
        _append_jsonl(
            Path(output_dir) / "executor_events.jsonl",
            {
                "ts_ms": _utc_ms(),
                "run_id": run_id,
                "mode": exec_mode,
                "kind": "PERP_ORDER_ERROR",
                "symbol": symbol,
                "error": str(e),
            },
        )
        return False, str(e)


def execute_carry_position(
    spot_cli,
    perp_cli,
    output_dir: str,
    run_id: str | None,
    exec_mode: str,
    symbol: str,
    target_notional: float,
    dry_run: bool = True,
    testnet: bool = True,
) -> dict:
    """
    Execute funding carry arbitrage:
    - Long spot (buy and hold)
    - Short perp (sell to hedge delta)
    """
    result = {
        "ts_ms": _utc_ms(),
        "symbol": symbol,
        "target_notional": target_notional,
        "dry_run": dry_run,
        "testnet": testnet,
        "spot_action": None,
        "perp_action": None,
        "errors": [],
    }
    
    perp_symbol = _norm_symbol(symbol)
    spot_symbol = perp_symbol  # Same for USDT pairs
    base_asset = perp_symbol.replace("USDT", "")
    
    # Get current state
    spot_price = get_spot_price(spot_cli if not dry_run else spot_public_client(testnet), spot_symbol)
    mark_price = get_futures_mark_price(perp_cli if not dry_run else _futures_public_client(testnet), perp_symbol)
    
    if spot_price <= 0 or mark_price <= 0:
        result["errors"].append(f"Missing price: spot={spot_price}, mark={mark_price}")
        return result
    
    result["spot_price"] = spot_price
    result["mark_price"] = mark_price
    
    # Get funding rate info
    funding_info = get_funding_rate(perp_cli if not dry_run else _futures_public_client(testnet), perp_symbol)
    result["funding_rate"] = funding_info.get("fundingRate", 0.0)
    
    # Calculate target quantities
    target_qty = target_notional / spot_price
    result["target_qty"] = target_qty
    
    # Get current positions
    if not dry_run:
        spot_balance = get_spot_balance(spot_cli, base_asset)
        perp_pos = get_futures_position(perp_cli, perp_symbol)
        perp_amt = _to_float(perp_pos.get("positionAmt", 0.0), 0.0)
    else:
        spot_balance = 0.0
        perp_amt = 0.0
    
    result["current_spot_qty"] = spot_balance
    result["current_perp_qty"] = perp_amt
    
    # Calculate deltas
    spot_delta = target_qty - spot_balance
    perp_delta = -target_qty - perp_amt  # Target perp is negative (short)
    
    result["spot_delta"] = spot_delta
    result["perp_delta"] = perp_delta
    
    # Minimum notional thresholds
    min_notional = 10.0
    
    if dry_run:
        result["spot_action"] = "DRY_RUN_SPOT_BUY" if spot_delta > 0 else "DRY_RUN_SPOT_SELL" if spot_delta < 0 else "NOOP"
        result["perp_action"] = "DRY_RUN_PERP_SELL" if perp_delta < 0 else "DRY_RUN_PERP_BUY" if perp_delta > 0 else "NOOP"
        return result
    
    # Execute spot leg
    spot_notional = abs(spot_delta * spot_price)
    if spot_notional >= min_notional:
        spot_side = "BUY" if spot_delta > 0 else "SELL"
        cid = f"carry_spot_{hashlib.sha256(f'{symbol}:{_utc_ms()}'.encode()).hexdigest()[:16]}"
        
        if spot_side == "BUY":
            # For market buy, use quoteOrderQty (USDT amount)
            spot_qty_s = f"{spot_notional:.2f}"
        else:
            # For market sell, use quantity (BTC amount)
            spot_filters = get_spot_filters(spot_cli, spot_symbol)
            spot_qty_s = format_spot_qty(abs(spot_delta), spot_filters)
        
        if spot_qty_s:
            ok, res = place_spot_order(
                spot_cli,
                output_dir,
                run_id,
                exec_mode,
                spot_symbol,
                spot_side,
                spot_qty_s,
                "MARKET",
                cid,
            )
            result["spot_action"] = "SPOT_BUY" if spot_delta > 0 else "SPOT_SELL"
            result["spot_order_ok"] = ok
            result["spot_order"] = res
        else:
            result["spot_action"] = "SKIP_QTY_TOO_SMALL"
    else:
        result["spot_action"] = "NOOP_BELOW_MIN"
    
    # Execute perp leg
    if abs(perp_delta * mark_price) >= min_notional:
        perp_filters = get_futures_filters(perp_cli, perp_symbol)
        perp_qty_s = format_futures_qty(abs(perp_delta), perp_filters)
        
        if perp_qty_s:
            perp_side = "SELL" if perp_delta < 0 else "BUY"
            reduce_only = (perp_delta > 0 and perp_amt < 0) or (perp_delta < 0 and perp_amt > 0)
            cid = f"carry_perp_{hashlib.sha256(f'{symbol}:{_utc_ms()}'.encode()).hexdigest()[:16]}"
            
            ok, res = place_futures_order(
                perp_cli,
                output_dir,
                run_id,
                exec_mode,
                perp_symbol,
                perp_side,
                perp_qty_s,
                reduce_only,
                cid,
            )
            result["perp_action"] = "PERP_SELL" if perp_delta < 0 else "PERP_BUY"
            result["perp_order_ok"] = ok
            result["perp_order"] = res
        else:
            result["perp_action"] = "SKIP_QTY_TOO_SMALL"
    else:
        result["perp_action"] = "NOOP_BELOW_MIN"
    
    return result


def load_carry_plan(plan_path: Path) -> list[dict]:
    """Load execution plan for carry strategy."""
    rows = []
    with plan_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for r in reader:
            sym = str(r.get("Symbol", "") or "").strip()
            if not sym:
                continue
            capital = _to_float(r.get("Capital", 0.0), 0.0)
            if capital <= 0:
                continue
            rows.append({
                "symbol": sym,
                "target_notional": capital,
            })
    return rows


def main():
    ap = argparse.ArgumentParser(description="Execute Funding Carry Arbitrage Strategy")
    ap.add_argument("--plan", default="", help="Path to execution plan CSV")
    ap.add_argument("--output-dir", default="", help="Output directory")
    ap.add_argument("--testnet", action="store_true", help="Use testnet")
    ap.add_argument("--dry-run", action="store_true", help="Dry run mode")
    ap.add_argument("--yes", action="store_true", help="Confirm execution")
    ap.add_argument("--symbol", default="", help="Single symbol to trade")
    ap.add_argument("--notional", type=float, default=50.0, help="Target notional per symbol")
    args = ap.parse_args()
    
    output_dir = args.output_dir or os.environ.get("OUTPUT_DIR", "reports")
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    
    run_id = None
    try:
        from tools.acceptance_run_registry import get_current_run_id
        run_id = get_current_run_id()
    except Exception:
        run_id = None
    
    exec_mode = str(os.environ.get("EXECUTOR_MODE", "dry_run")).upper()
    env_testnet = _is_yes(os.environ.get("BINANCE_TESTNET"))
    spot_testnet = _is_yes(os.environ.get("BINANCE_SPOT_TESTNET")) or env_testnet
    testnet = bool(args.testnet or env_testnet)
    
    live_intent = (not args.dry_run) and exec_mode in {"LIVE", "TESTNET_LIVE", "CARRY_LIVE"}
    confirmed = args.yes or _is_yes(os.environ.get("CONFIRM_EXECUTE_PLAN"))
    do_live = bool(live_intent and confirmed)
    dry_run = bool(args.dry_run or (not do_live))
    
    _append_jsonl(
        Path(output_dir) / "executor_events.jsonl",
        {
            "ts_ms": _utc_ms(),
            "run_id": run_id,
            "mode": exec_mode,
            "kind": "CARRY_EXECUTOR_START",
            "dry_run": dry_run,
            "testnet": testnet,
            "spot_testnet": spot_testnet,
        },
    )
    
    # Determine targets
    targets = []
    if args.symbol:
        targets.append({"symbol": args.symbol, "target_notional": args.notional})
    elif args.plan:
        plan_path = Path(args.plan)
        if plan_path.exists():
            targets = load_carry_plan(plan_path)
    
    if not targets:
        print("No targets specified. Use --symbol or --plan")
        return 1
    
    # Create clients
    spot_cli = spot_client(spot_testnet) if do_live else None
    perp_cli = _futures_client(testnet) if do_live else None
    
    results = []
    for t in targets:
        print(f"Processing {t['symbol']} target={t['target_notional']} USDT...")
        
        result = execute_carry_position(
            spot_cli,
            perp_cli,
            output_dir,
            run_id,
            exec_mode,
            t["symbol"],
            t["target_notional"],
            dry_run=dry_run,
            testnet=testnet,
        )
        results.append(result)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    
    # Save results
    out_path = Path(output_dir) / "carry_execute_result.json"
    out_path.write_text(
        json.dumps({"ts_ms": _utc_ms(), "results": results}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    
    _append_jsonl(
        Path(output_dir) / "executor_events.jsonl",
        {
            "ts_ms": _utc_ms(),
            "run_id": run_id,
            "mode": exec_mode,
            "kind": "CARRY_EXECUTOR_END",
            "dry_run": dry_run,
            "count": len(results),
        },
    )
    
    print(f"\nResults saved to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

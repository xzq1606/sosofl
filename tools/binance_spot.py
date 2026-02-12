"""
Binance Spot API module for funding carry arbitrage strategy.
Supports both testnet and mainnet spot trading.
"""
import argparse
import json
import os
import time
from pathlib import Path

from binance.spot import Spot

try:
    from tools.binance_secrets import load_binance_key_secret
except ImportError:
    from binance_secrets import load_binance_key_secret

try:
    from tools.binance_call_policy import call_with_policy
except ImportError:
    from binance_call_policy import call_with_policy


SPOT_TESTNET_BASE_URL = "https://testnet.binance.vision"
SPOT_MAINNET_BASE_URL = "https://api.binance.com"


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _is_yes(s: str | None) -> bool:
    return str(s or "").strip().upper() in {"1", "TRUE", "YES", "Y"}


def _http_timeout_sec() -> float:
    try:
        return float(os.environ.get("BINANCE_HTTP_TIMEOUT_SEC", "8") or 8)
    except Exception:
        return 8.0


def _append_jsonl(path: Path, obj: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def load_spot_key_secret() -> tuple[str, str]:
    """Load spot API credentials from env or secrets file."""
    # First try spot-specific keys
    key = os.environ.get("BINANCE_SPOT_API_KEY", "").strip()
    secret = os.environ.get("BINANCE_SPOT_API_SECRET", "").strip()
    if key and secret:
        return key, secret
    
    # Try secrets file with spot keys
    secrets_file = os.environ.get("BINANCE_SPOT_SECRETS_FILE", "").strip()
    if secrets_file:
        p = Path(secrets_file)
        if p.exists():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                key = str(data.get("BINANCE_SPOT_API_KEY", "") or "").strip()
                secret = str(data.get("BINANCE_SPOT_API_SECRET", "") or "").strip()
                if key and secret:
                    return key, secret
            except Exception:
                pass
    
    # Fall back to general binance secrets file for spot keys
    secrets_file = os.environ.get("BINANCE_SECRETS_FILE", "").strip()
    if secrets_file:
        p = Path(secrets_file)
        if p.exists():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                # Try spot-specific keys first
                key = str(data.get("BINANCE_SPOT_API_KEY", "") or "").strip()
                secret = str(data.get("BINANCE_SPOT_API_SECRET", "") or "").strip()
                if key and secret:
                    return key, secret
            except Exception:
                pass
    
    raise ValueError("Missing BINANCE_SPOT_API_KEY/BINANCE_SPOT_API_SECRET")


def spot_client(testnet: bool = False) -> Spot:
    """Create authenticated Spot client."""
    key, secret = load_spot_key_secret()
    timeout_sec = _http_timeout_sec()
    base_url = SPOT_TESTNET_BASE_URL if testnet else SPOT_MAINNET_BASE_URL
    return Spot(api_key=key, api_secret=secret, base_url=base_url, timeout=timeout_sec)


def spot_public_client(testnet: bool = False) -> Spot:
    """Create public (unauthenticated) Spot client."""
    timeout_sec = _http_timeout_sec()
    base_url = SPOT_TESTNET_BASE_URL if testnet else SPOT_MAINNET_BASE_URL
    return Spot(base_url=base_url, timeout=timeout_sec)


def get_spot_balance(cli: Spot, asset: str) -> float:
    """Get available balance for a specific asset."""
    try:
        account = cli.account()
        for b in account.get("balances", []) or []:
            if str(b.get("asset", "") or "").upper() == asset.upper():
                return float(b.get("free", 0.0) or 0.0)
    except Exception:
        pass
    return 0.0


def get_spot_price(cli: Spot, symbol: str) -> float:
    """Get current spot price for a symbol."""
    try:
        ticker = cli.ticker_price(symbol=symbol)
        if isinstance(ticker, dict):
            return float(ticker.get("price", 0.0) or 0.0)
    except Exception:
        pass
    return 0.0


def get_spot_filters(cli: Spot, symbol: str) -> dict:
    """Get trading filters for a symbol."""
    try:
        info = cli.exchange_info(symbol=symbol)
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


def format_spot_qty(qty: float, filters: dict) -> str | None:
    """Format quantity according to LOT_SIZE filter."""
    lot = filters.get("LOT_SIZE", {}) if isinstance(filters.get("LOT_SIZE", {}), dict) else {}
    step = float(lot.get("stepSize", 0.0) or 0.0)
    min_qty = float(lot.get("minQty", 0.0) or 0.0)
    
    q = _round_step(abs(float(qty)), step if step > 0 else 0.0)
    if min_qty > 0 and q < min_qty:
        return None
    
    if step > 0:
        dp = max(0, len(str(step).split(".")[1].rstrip("0")) if "." in str(step) else 0)
    else:
        dp = 8
    fmt = f"{{:.{dp}f}}"
    return fmt.format(q).rstrip("0").rstrip(".") if "." in fmt.format(q) else fmt.format(q)


def place_spot_order(
    cli: Spot,
    output_dir: str,
    run_id: str | None,
    exec_mode: str,
    symbol: str,
    side: str,
    qty: str,
    order_type: str = "MARKET",
    client_order_id: str | None = None,
) -> tuple[bool, dict | str]:
    """Place a spot order with logging."""
    payload = {
        "symbol": symbol,
        "side": side.upper(),
        "type": order_type,
    }
    
    if order_type == "MARKET":
        if side.upper() == "BUY":
            payload["quoteOrderQty"] = qty  # Use quote currency for market buy
        else:
            payload["quantity"] = qty
    else:
        payload["quantity"] = qty
    
    if client_order_id:
        payload["newClientOrderId"] = client_order_id
    
    _append_jsonl(
        Path(output_dir) / "executor_events.jsonl",
        {
            "ts_ms": _utc_ms(),
            "run_id": run_id,
            "mode": exec_mode,
            "kind": "SPOT_ORDER_SENT",
            "payload": payload,
        },
    )
    
    try:
        ok, res, err_cls = call_with_policy(
            name="spot_new_order",
            fn=lambda: cli.new_order(**payload),
            output_dir=output_dir,
            run_id=run_id,
            exec_mode=exec_mode,
            breaker_key="spot_order_write",
        )
        
        if ok and isinstance(res, dict):
            _append_jsonl(
                Path(output_dir) / "executor_events.jsonl",
                {
                    "ts_ms": _utc_ms(),
                    "run_id": run_id,
                    "mode": exec_mode,
                    "kind": "SPOT_ORDER_ACK",
                    "symbol": res.get("symbol", symbol),
                    "orderId": res.get("orderId"),
                    "clientOrderId": res.get("clientOrderId"),
                    "status": res.get("status"),
                    "executedQty": res.get("executedQty"),
                    "cummulativeQuoteQty": res.get("cummulativeQuoteQty"),
                },
            )
            return True, res
        
        _append_jsonl(
            Path(output_dir) / "executor_events.jsonl",
            {
                "ts_ms": _utc_ms(),
                "run_id": run_id,
                "mode": exec_mode,
                "kind": "SPOT_ORDER_ERROR",
                "symbol": symbol,
                "error": str(res),
                "class": {
                    "category": err_cls.category if err_cls else "UNKNOWN",
                    "hint": err_cls.hint if err_cls else "",
                } if err_cls else None,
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
                "kind": "SPOT_ORDER_ERROR",
                "symbol": symbol,
                "error": str(e),
            },
        )
        return False, str(e)


def check_spot_connectivity(testnet: bool = False) -> dict:
    """Check spot API connectivity."""
    result = {
        "ts_ms": _utc_ms(),
        "testnet": testnet,
        "base_url": SPOT_TESTNET_BASE_URL if testnet else SPOT_MAINNET_BASE_URL,
        "public_ok": False,
        "private_ok": False,
        "server_time": None,
        "account_ok": False,
        "error": None,
    }
    
    # Test public API
    try:
        pub_cli = spot_public_client(testnet)
        st = pub_cli.time()
        result["server_time"] = st.get("serverTime")
        result["public_ok"] = True
    except Exception as e:
        result["error"] = f"public_api: {e}"
        return result
    
    # Test private API
    try:
        cli = spot_client(testnet)
        account = cli.account()
        result["private_ok"] = True
        result["account_ok"] = "balances" in account
    except ValueError as e:
        result["error"] = f"credentials: {e}"
    except Exception as e:
        result["error"] = f"private_api: {e}"
    
    return result


def main():
    """CLI for testing spot connectivity."""
    ap = argparse.ArgumentParser(description="Test Binance Spot API connectivity")
    ap.add_argument("--testnet", action="store_true", help="Use testnet")
    ap.add_argument("--output-dir", default="reports", help="Output directory")
    args = ap.parse_args()
    
    testnet = args.testnet or _is_yes(os.environ.get("BINANCE_SPOT_TESTNET"))
    
    print(f"Testing Spot API (testnet={testnet})...")
    result = check_spot_connectivity(testnet)
    
    out_path = Path(args.output_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    (out_path / "spot_connectivity.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    
    print(json.dumps(result, ensure_ascii=False, indent=2))
    
    if result["public_ok"] and result["private_ok"]:
        print("SPOT_CONNECTIVITY PASS")
        return 0
    else:
        print(f"SPOT_CONNECTIVITY FAIL: {result.get('error')}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

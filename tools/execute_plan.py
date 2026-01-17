import argparse
import csv
import json
import os
import time
import hashlib
from pathlib import Path

from binance.um_futures import UMFutures

try:
    from tools.binance_secrets import load_binance_key_secret
except Exception:
    from binance_secrets import load_binance_key_secret


TESTNET_BASE_URL = "https://demo-fapi.binance.com"


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _norm_symbol(sym: str) -> str:
    return "".join(ch for ch in (sym or "").upper() if ch.isalnum())


def _is_yes(s: str | None) -> bool:
    return str(s or "").strip().upper() in {"1", "TRUE", "YES", "Y"}


def _client(testnet: bool):
    key, secret = load_binance_key_secret()
    if testnet:
        return UMFutures(key=key, secret=secret, base_url=TESTNET_BASE_URL)
    return UMFutures(key=key, secret=secret)

def _public_client(testnet: bool):
    return UMFutures(base_url=TESTNET_BASE_URL) if testnet else UMFutures()


def _append_jsonl(path: Path, obj: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def _load_plan_rows(plan_path: Path) -> list[dict]:
    with plan_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        return [dict(r) for r in reader]


def _latest_plan_path(output_dir: str) -> Path | None:
    root = Path(output_dir)
    cands = sorted(root.glob("execution_plan_*.csv"), key=lambda p: p.stat().st_mtime, reverse=True)
    if cands:
        return cands[0]
    cands = sorted(Path("reports").glob("execution_plan_*.csv"), key=lambda p: p.stat().st_mtime, reverse=True)
    return cands[0] if cands else None


def _load_risk_policy(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return obj if isinstance(obj, dict) else {}


def _read_ops_pause(output_dir: str) -> bool:
    p = Path(output_dir) / "ops_state.json"
    if not p.exists():
        return False
    try:
        obj = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return False
    if not isinstance(obj, dict):
        return False
    return bool(obj.get("pause_entries", False))

def _set_ops_pause(output_dir: str, pause_entries: bool):
    p = Path(output_dir) / "ops_state.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    state = {}
    if p.exists():
        try:
            state = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            state = {}
    if not isinstance(state, dict):
        state = {}
    state["pause_entries"] = bool(pause_entries)
    state["ts_ms"] = _utc_ms()
    p.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _write_oms_state(output_dir: str, obj: dict):
    p = Path(output_dir) / "oms_state.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _to_float(x, default: float = 0.0) -> float:
    try:
        return float(x)
    except Exception:
        return default


def _to_int(x, default: int = 0) -> int:
    try:
        return int(x)
    except Exception:
        return default


def _symbol_filters(cli: UMFutures) -> dict[str, dict]:
    info = cli.exchange_info()
    out: dict[str, dict] = {}
    for s in info.get("symbols", []) or []:
        try:
            sym = str(s.get("symbol", "") or "").upper()
        except Exception:
            continue
        filters = {}
        for f in s.get("filters", []) or []:
            try:
                ft = str(f.get("filterType", "") or "")
            except Exception:
                continue
            filters[ft] = f
        out[sym] = filters
    return out


def _fetch_mark_price(cli: UMFutures, symbol: str) -> float:
    try:
        r = cli.mark_price(symbol=symbol)
        if isinstance(r, dict):
            return _to_float(r.get("markPrice", 0.0), 0.0)
    except Exception:
        pass
    try:
        r = cli.ticker_price(symbol=symbol)
        if isinstance(r, dict):
            return _to_float(r.get("price", 0.0), 0.0)
    except Exception:
        pass
    return 0.0


def _round_step(qty: float, step: float) -> float:
    if step <= 0:
        return qty
    n = int(qty / step)
    return float(n) * float(step)


def _format_qty(qty: float, filters: dict) -> str | None:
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


def _format_price(px: float, filters: dict) -> str:
    pf = filters.get("PRICE_FILTER", {}) if isinstance(filters.get("PRICE_FILTER", {}), dict) else {}
    tick = _to_float(pf.get("tickSize", 0.0), 0.0)
    p = float(px)
    if tick > 0:
        p = _round_step(p, tick)
        dp = max(0, len(str(tick).split(".")[1].rstrip("0")) if "." in str(tick) else 0)
    else:
        dp = 8
    fmt = f"{{:.{dp}f}}"
    return fmt.format(p).rstrip("0").rstrip(".") if "." in fmt.format(p) else fmt.format(p)

def _cid(prefix: str, plan_hash: str, symbol: str, kind: str) -> str:
    base = f"{prefix}:{plan_hash}:{_norm_symbol(symbol)}:{kind}"
    h = hashlib.sha256(base.encode("utf-8")).hexdigest()[:24]
    out = f"{prefix}_{h}"
    return out[:36]


def _safe_new_order(cli: UMFutures, output_dir: str, run_id: str | None, exec_mode: str, payload: dict) -> tuple[bool, dict | str]:
    try:
        res = cli.new_order(**payload)
        return True, res
    except Exception as e:
        msg = str(e)
        _append_jsonl(
            Path(output_dir) / "executor_events.jsonl",
            {
                "ts_ms": _utc_ms(),
                "run_id": run_id,
                "mode": exec_mode,
                "kind": "ORDER_ERROR",
                "payload": {k: v for k, v in payload.items() if k not in {"newClientOrderId"}},
                "clientOrderId": payload.get("newClientOrderId"),
                "error": msg,
            },
        )
        return False, msg

def _safe_cancel_open_orders(cli: UMFutures, symbol: str) -> tuple[bool, dict | str]:
    try:
        res = cli.cancel_open_orders(symbol=symbol)
        return True, res
    except Exception as e:
        return False, str(e)

def _safe_cancel_order(cli: UMFutures, symbol: str, order_id: int | None = None, client_order_id: str | None = None) -> tuple[bool, dict | str]:
    try:
        kwargs = {}
        if order_id is not None:
            kwargs["orderId"] = int(order_id)
        elif client_order_id:
            kwargs["origClientOrderId"] = str(client_order_id)
        else:
            return False, "missing orderId/origClientOrderId"
        res = cli.cancel_order(symbol=symbol, **kwargs)
        return True, res
    except Exception as e:
        return False, str(e)


def _safe_query_order(cli: UMFutures, symbol: str, order_id: int | None = None, client_order_id: str | None = None) -> tuple[bool, dict | str]:
    try:
        kwargs = {}
        if order_id is not None:
            kwargs["orderId"] = int(order_id)
        elif client_order_id:
            kwargs["origClientOrderId"] = str(client_order_id)
        else:
            return False, "missing orderId/origClientOrderId"
        res = cli.query_order(symbol=symbol, **kwargs)
        return True, res
    except Exception as e:
        return False, str(e)


def _wait_market_terminal(
    cli: UMFutures,
    output_dir: str,
    run_id: str | None,
    exec_mode: str,
    symbol: str,
    order_id: int | None,
    client_order_id: str | None,
    timeout_sec: float = 20.0,
    poll_sec: float = 0.5,
) -> dict:
    start = time.time()
    last = {}
    last_ok = False
    last_err = ""
    timed_out = False
    while True:
        ok, res = _safe_query_order(cli, symbol, order_id=order_id, client_order_id=client_order_id)
        last_ok = ok
        if ok and isinstance(res, dict):
            last = res
            st = str(res.get("status", "") or "").upper()
            if st in {"FILLED", "CANCELED", "REJECTED", "EXPIRED"}:
                break
        else:
            last_err = str(res)
        if (time.time() - start) >= float(timeout_sec):
            timed_out = True
            break
        time.sleep(float(poll_sec))

    if timed_out and last_ok and isinstance(last, dict):
        st = str(last.get("status", "") or "").upper()
        if st in {"NEW", "PARTIALLY_FILLED"}:
            okc, resc = _safe_cancel_order(cli, symbol, order_id=order_id, client_order_id=client_order_id)
            _append_jsonl(
                Path(output_dir) / "executor_events.jsonl",
                {
                    "ts_ms": _utc_ms(),
                    "run_id": run_id,
                    "mode": exec_mode,
                    "kind": "ORDER_CANCEL_TIMEOUT",
                    "symbol": symbol,
                    "orderId": order_id,
                    "clientOrderId": client_order_id,
                    "ok": okc,
                    "result": resc,
                },
            )
            ok2, res2 = _safe_query_order(cli, symbol, order_id=order_id, client_order_id=client_order_id)
            if ok2 and isinstance(res2, dict):
                last = res2
            else:
                last_err = str(res2)

    payload = {
        "ts_ms": _utc_ms(),
        "run_id": run_id,
        "mode": exec_mode,
        "kind": "ORDER_FINAL_STATE",
        "symbol": symbol,
        "orderId": order_id,
        "clientOrderId": client_order_id,
        "ok": last_ok,
        "timed_out": timed_out,
    }
    if last_ok:
        payload["order"] = last
    else:
        payload["error"] = last_err
    _append_jsonl(Path(output_dir) / "executor_events.jsonl", payload)
    return last if isinstance(last, dict) else {}

def _pos_map(cli: UMFutures) -> dict[str, dict]:
    out = {}
    try:
        pos = cli.get_position_risk()
    except Exception:
        pos = []
    for p in pos or []:
        if not isinstance(p, dict):
            continue
        sym = str(p.get("symbol", "") or "").upper()
        if sym:
            out[sym] = p
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", default="")
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--policy", default="configs/risk_policy.json")
    ap.add_argument("--testnet", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("--max-actions", type=int, default=20)
    ap.add_argument("--min-notional-change", type=float, default=10.0)
    ap.add_argument("--stop-bps", type=float, default=200.0)
    args = ap.parse_args()

    output_dir = args.output_dir or os.environ.get("OUTPUT_DIR", "reports")
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    run_id = None
    try:
        from tools.acceptance_run_registry import get_current_run_id

        run_id = get_current_run_id()
    except Exception:
        run_id = None

    plan_path = Path(args.plan) if args.plan else _latest_plan_path(output_dir)
    if not plan_path or not plan_path.exists():
        raise SystemExit("Missing execution plan; pass --plan or run pipeline to generate execution_plan_YYYYMMDD.csv")
    plan_bytes = plan_path.read_bytes()
    plan_hash = hashlib.sha256(plan_bytes).hexdigest()

    pause_entries = _read_ops_pause(output_dir)
    policy = _load_risk_policy(Path(args.policy))
    limits = policy.get("limits", {}) if isinstance(policy.get("limits", {}), dict) else {}
    max_total_notional = _to_float(limits.get("max_total_notional", 0.0), 0.0)
    rules = policy.get("rules", {}) if isinstance(policy.get("rules", {}), dict) else {}
    position_not_in_plan_action = str(rules.get("position_not_in_plan_action", "ONLY_REDUCE") or "ONLY_REDUCE").upper()
    position_not_in_plan_allowlist = rules.get("position_not_in_plan_allowlist", []) if isinstance(rules.get("position_not_in_plan_allowlist", []), list) else []
    missing_stop_action = str(rules.get("missing_stop_action", "HALT") or "HALT").upper()
    order_not_filled_action = str(rules.get("order_not_filled_action", "HALT") or "HALT").upper()

    exec_mode = str(os.environ.get("EXECUTOR_MODE", "dry_run")).upper()
    env_testnet = _is_yes(os.environ.get("BINANCE_TESTNET"))
    testnet = bool(args.testnet or env_testnet)

    live_intent = (not args.dry_run) and exec_mode in {"LIVE", "PROD", "PRODUCTION", "TESTNET_LIVE", "LIVE_TESTNET"}
    confirmed = args.yes or _is_yes(os.environ.get("CONFIRM_EXECUTE_PLAN")) or _is_yes(os.environ.get("CONFIRM_LIVE"))
    do_live = bool(live_intent and confirmed)
    dry_run = bool(args.dry_run or (not do_live))

    ts_ms = _utc_ms()
    _append_jsonl(
        Path(output_dir) / "executor_events.jsonl",
        {
            "ts_ms": ts_ms,
            "run_id": run_id,
            "mode": exec_mode,
            "kind": "PLAN_EXECUTOR_START",
            "plan_path": plan_path.as_posix(),
            "plan_hash": plan_hash,
            "dry_run": dry_run,
            "testnet": testnet,
            "pause_entries": pause_entries,
        },
    )

    if do_live and not testnet:
        raise SystemExit("Refusing to place orders on mainnet; set BINANCE_TESTNET=1 (or pass --testnet)")

    rows = list(csv.DictReader(plan_bytes.decode("utf-8", errors="ignore").splitlines()))
    targets = []
    for r in rows or []:
        sym = str(r.get("Symbol", "") or "").strip()
        if not sym:
            continue
        capital = _to_float(r.get("Capital", 0.0), 0.0)
        lev = _to_float(r.get("Leverage", 1.0), 1.0)
        weight = _to_float(r.get("Weight", 0.0), 0.0)
        if capital <= 0.0 and weight <= 0.0:
            continue
        tgt = float(capital) * float(lev)
        targets.append({"sym_raw": sym, "sym": _norm_symbol(sym), "target_notional": tgt})
    targets.sort(key=lambda x: float(x.get("target_notional", 0.0) or 0.0), reverse=True)

    total_target = sum(float(t.get("target_notional", 0.0) or 0.0) for t in targets)
    scale = 1.0
    if max_total_notional > 0 and total_target > max_total_notional:
        scale = max_total_notional / max(1e-9, total_target)
        for t in targets:
            t["target_notional"] = float(t.get("target_notional", 0.0) or 0.0) * scale

    cli = None
    sym_filters = {}
    pos_map = {}
    cli_pub = None
    if do_live:
        cli_pub = _public_client(testnet)
        try:
            sym_filters = _symbol_filters(cli_pub)
        except Exception:
            sym_filters = {}
        cli = _client(testnet)
        pos = cli.get_position_risk()
        for p in pos or []:
            try:
                s = str(p.get("symbol", "") or "").upper()
            except Exception:
                continue
            pos_map[s] = p
    plan_symbols = {str(t["sym"]) for t in targets}
    allow = {str(_norm_symbol(x)) for x in position_not_in_plan_allowlist}

    actions_done = 0
    results = []
    cancels_done = 0

    if do_live:
        try:
            oo_all = cli.get_open_orders()
        except Exception:
            oo_all = []
        symbols_with_oo = {}
        for o in oo_all or []:
            try:
                sym = str(o.get("symbol", "") or "").upper()
            except Exception:
                sym = ""
            if not sym:
                continue
            symbols_with_oo.setdefault(sym, []).append(o)
        for sym, orders in symbols_with_oo.items():
            if sym in plan_symbols or sym in allow:
                continue
            if position_not_in_plan_action == "HALT":
                raise SystemExit(f"Open orders not in plan (HALT): {sym}")
            ok2, res2 = _safe_cancel_open_orders(cli, sym)
            _append_jsonl(
                Path(output_dir) / "executor_events.jsonl",
                {
                    "ts_ms": _utc_ms(),
                    "run_id": run_id,
                    "mode": exec_mode,
                    "kind": "CANCEL_ORDERS_NOT_IN_PLAN",
                    "symbol": sym,
                    "count": len(orders),
                    "ok": ok2,
                    "result": res2,
                },
            )
            cancels_done += 1

    if do_live and position_not_in_plan_action in {"ONLY_REDUCE", "HALT"}:
        extra = []
        for sym, p in pos_map.items():
            if sym in plan_symbols or sym in allow:
                continue
            amt = _to_float(p.get("positionAmt", 0.0), 0.0)
            if abs(amt) <= 0:
                continue
            extra.append((sym, amt))
        if extra and position_not_in_plan_action == "HALT":
            raise SystemExit(f"Positions not in plan (HALT): {[x[0] for x in extra]}")
        for sym, amt in extra:
            if actions_done >= int(args.max_actions):
                break
            filters = sym_filters.get(sym, {}) if isinstance(sym_filters.get(sym, {}), dict) else {}
            mark = _fetch_mark_price(cli_pub, sym) if cli_pub else 0.0
            qty_s = _format_qty(abs(amt), filters)
            item = {
                "symbol": sym,
                "cur_amt": amt,
                "mark_price": mark,
                "dry_run": dry_run,
                "action": "CLOSE_NOT_IN_PLAN",
            }
            if dry_run:
                results.append(item)
                actions_done += 1
                continue
            if not qty_s:
                item["action"] = "SKIP_QTY_TOO_SMALL"
                results.append(item)
                continue
            side = "SELL" if amt > 0 else "BUY"
            cid = _cid("qs_flat", plan_hash, sym, f"{side}_REDUCE")
            ok, res = _safe_new_order(
                cli,
                output_dir,
                run_id,
                exec_mode,
                {
                    "symbol": sym,
                    "side": side,
                    "type": "MARKET",
                    "quantity": qty_s,
                    "reduceOnly": True,
                    "newClientOrderId": cid,
                },
            )
            item["clientOrderId"] = cid
            item["order_ok"] = ok
            item["order"] = res
            results.append(item)
            actions_done += 1
    for t in targets:
        if actions_done >= int(args.max_actions):
            break
        sym = str(t["sym"])
        target_notional = float(t.get("target_notional", 0.0) or 0.0)
        if target_notional <= 0:
            continue

        p = pos_map.get(sym, {}) if isinstance(pos_map.get(sym, {}), dict) else {}
        amt = _to_float(p.get("positionAmt", 0.0), 0.0)
        mark = _to_float(p.get("markPrice", 0.0), 0.0)
        if mark <= 0 and cli_pub:
            mark = _fetch_mark_price(cli_pub, sym)
        cur_notional = abs(float(amt)) * float(mark) if mark > 0 else 0.0
        delta = float(target_notional) - float(cur_notional)

        filters = sym_filters.get(sym, {})
        if not isinstance(filters, dict):
            filters = {}

        post_amt_est = float(amt)

        item = {
            "symbol": sym,
            "target_notional": target_notional,
            "cur_amt": amt,
            "mark_price": mark,
            "cur_notional": cur_notional,
            "delta_notional": delta,
            "dry_run": dry_run,
        }

        if abs(delta) < float(args.min_notional_change):
            item["action"] = "NOOP"
            results.append(item)
        elif delta > 0 and pause_entries:
            item["action"] = "SKIP_INCREASE_PAUSED"
            results.append(item)
        elif dry_run:
            item["action"] = "MARKET_ADJUST"
            results.append(item)
            actions_done += 1
        else:
            if mark <= 0:
                raise SystemExit(f"Missing markPrice for {sym}")
            qty = abs(delta) / mark
            qty_s = _format_qty(qty, filters)
            if not qty_s:
                item["action"] = "SKIP_QTY_TOO_SMALL"
                results.append(item)
                qty_s = None
            else:
                side = "BUY" if delta > 0 else "SELL"
                reduce_only = bool(delta < 0)
                cid = _cid("qs_adj", plan_hash, sym, f"{side}_{'REDUCE' if reduce_only else 'OPEN'}")
                ok, res = _safe_new_order(
                    cli,
                    output_dir,
                    run_id,
                    exec_mode,
                    {
                        "symbol": sym,
                        "side": side,
                        "type": "MARKET",
                        "quantity": qty_s,
                        "reduceOnly": reduce_only,
                        "newClientOrderId": cid,
                    },
                )
                item["action"] = "MARKET_ADJUST"
                item["clientOrderId"] = cid
                item["order_ok"] = ok
                item["order"] = res
                if ok and isinstance(res, dict):
                    oid = _to_int(res.get("orderId", 0), 0)
                    final = _wait_market_terminal(cli, output_dir, run_id, exec_mode, sym, oid if oid > 0 else None, cid)
                    if isinstance(final, dict) and final:
                        item["order_final"] = {
                            "status": str(final.get("status", "") or ""),
                            "executedQty": final.get("executedQty", None),
                            "avgPrice": final.get("avgPrice", None),
                            "cumQuote": final.get("cumQuote", None),
                        }
                        st = str(final.get("status", "") or "").upper()
                        exq = _to_float(final.get("executedQty", 0.0), 0.0)
                        if side == "BUY":
                            post_amt_est = float(amt) + float(exq)
                        else:
                            post_amt_est = float(amt) - float(exq)
                        if st and st != "FILLED":
                            if order_not_filled_action == "ONLY_REDUCE":
                                _set_ops_pause(output_dir, True)
                                pause_entries = True
                                _append_jsonl(
                                    Path(output_dir) / "executor_events.jsonl",
                                    {
                                        "ts_ms": _utc_ms(),
                                        "run_id": run_id,
                                        "mode": exec_mode,
                                        "kind": "OPS_PAUSE_SET",
                                        "pause_entries": True,
                                        "reason": f"order_not_filled:{sym}:{st}",
                                    },
                                )
                            if order_not_filled_action == "HALT":
                                raise SystemExit(f"Order not filled for {sym} (HALT): status={st}")
                    else:
                        if order_not_filled_action == "ONLY_REDUCE":
                            _set_ops_pause(output_dir, True)
                            pause_entries = True
                            _append_jsonl(
                                Path(output_dir) / "executor_events.jsonl",
                                {
                                    "ts_ms": _utc_ms(),
                                    "run_id": run_id,
                                    "mode": exec_mode,
                                    "kind": "OPS_PAUSE_SET",
                                    "pause_entries": True,
                                    "reason": f"order_final_unknown:{sym}",
                                },
                            )
                        if order_not_filled_action == "HALT":
                            raise SystemExit(f"Order final state unknown for {sym} (HALT)")
                results.append(item)
                actions_done += 1

        if dry_run:
            continue

        try:
            open_orders = cli.get_open_orders(symbol=sym)
        except Exception:
            open_orders = []

        desired_stop_side = "SELL"
        if float(post_amt_est) < 0:
            desired_stop_side = "BUY"
        if mark <= 0 and cli_pub:
            mark = _fetch_mark_price(cli_pub, sym)
        if mark <= 0:
            raise SystemExit(f"Missing markPrice for {sym}")
        desired_stop_price = mark * (1.0 - float(args.stop_bps) / 10000.0)
        if float(post_amt_est) < 0:
            desired_stop_price = mark * (1.0 + float(args.stop_bps) / 10000.0)
        desired_stop_price_s = _format_price(desired_stop_price, filters)
        desired_stop_qty = abs(float(post_amt_est)) if float(post_amt_est) != 0 else (target_notional / mark)
        desired_stop_qty_s = _format_qty(desired_stop_qty, filters)
        if not desired_stop_qty_s:
            if missing_stop_action == "HALT":
                raise SystemExit(f"Stop qty too small for {sym} (HALT)")
            continue

        stop_orders = []
        for o in open_orders or []:
            if not isinstance(o, dict):
                continue
            typ = str(o.get("type", "") or "").upper()
            if typ not in {"STOP", "STOP_MARKET"}:
                continue
            if not bool(o.get("reduceOnly", False)):
                continue
            side = str(o.get("side", "") or "").upper()
            if side != desired_stop_side:
                continue
            stop_orders.append(o)

        stop_orders.sort(key=lambda x: _to_int(x.get("orderId", 0), 0))
        keep = stop_orders[0] if stop_orders else None
        extras = stop_orders[1:] if stop_orders and len(stop_orders) > 1 else []

        for o in extras:
            okc, resc = _safe_cancel_order(cli, sym, order_id=_to_int(o.get("orderId", 0), 0))
            _append_jsonl(
                Path(output_dir) / "executor_events.jsonl",
                {
                    "ts_ms": _utc_ms(),
                    "run_id": run_id,
                    "mode": exec_mode,
                    "kind": "STOP_CANCELED_EXTRA",
                    "symbol": sym,
                    "orderId": _to_int(o.get("orderId", 0), 0),
                    "ok": okc,
                    "result": resc,
                },
            )

        has_stop = bool(keep)
        need_replace = False
        if keep:
            cur_px = _to_float(keep.get("stopPrice", 0.0), 0.0)
            cur_qty = _to_float(keep.get("origQty", keep.get("quantity", 0.0)), 0.0)
            des_px = _to_float(desired_stop_price_s, 0.0)
            des_qty = _to_float(desired_stop_qty_s, 0.0)
            tick = _to_float((filters.get("PRICE_FILTER", {}) or {}).get("tickSize", 0.0), 0.0)
            step = _to_float((filters.get("LOT_SIZE", {}) or {}).get("stepSize", 0.0), 0.0)
            px_tol = max(0.0, tick) if tick > 0 else 0.0
            qty_tol = max(0.0, step) if step > 0 else 0.0
            if cur_px <= 0 or des_px <= 0:
                need_replace = True
            elif abs(cur_px - des_px) > max(px_tol, 1e-12):
                need_replace = True
            elif abs(cur_qty - des_qty) > max(qty_tol, 1e-12):
                need_replace = True

        if has_stop and (not need_replace):
            _append_jsonl(
                Path(output_dir) / "executor_events.jsonl",
                {
                    "ts_ms": _utc_ms(),
                    "run_id": run_id,
                    "mode": exec_mode,
                    "kind": "STOP_PRESENT",
                    "symbol": sym,
                    "order": keep or {},
                },
            )

        if (not has_stop) or need_replace:
            stop_cid = _cid("qs_stop", plan_hash, sym, f"{desired_stop_side}_STOP_{desired_stop_price_s}")
            ok2, stop_res = _safe_new_order(
                cli,
                output_dir,
                run_id,
                exec_mode,
                {
                    "symbol": sym,
                    "side": desired_stop_side,
                    "type": "STOP_MARKET",
                    "stopPrice": desired_stop_price_s,
                    "quantity": desired_stop_qty_s,
                    "reduceOnly": True,
                    "newClientOrderId": stop_cid,
                },
            )
            _append_jsonl(
                Path(output_dir) / "executor_events.jsonl",
                {
                    "ts_ms": _utc_ms(),
                    "run_id": run_id,
                    "mode": exec_mode,
                    "kind": "STOP_SENT",
                    "symbol": sym,
                    "stopPrice": desired_stop_price_s,
                    "side": desired_stop_side,
                    "clientOrderId": stop_cid,
                    "order_ok": ok2,
                    "result": stop_res,
                },
            )
            if (not ok2) and missing_stop_action == "HALT":
                raise SystemExit(f"Missing STOP for {sym} (HALT): {stop_res}")

            if ok2:
                new_oid = _to_int(stop_res.get("orderId", 0), 0) if isinstance(stop_res, dict) else 0
                okq, qres = _safe_query_order(cli, sym, order_id=new_oid if new_oid > 0 else None, client_order_id=stop_cid)
                qst = ""
                if okq and isinstance(qres, dict):
                    qst = str(qres.get("status", "") or "").upper()
                _append_jsonl(
                    Path(output_dir) / "executor_events.jsonl",
                    {
                        "ts_ms": _utc_ms(),
                        "run_id": run_id,
                        "mode": exec_mode,
                        "kind": "STOP_CONFIRMED" if (okq and qst in {"NEW", "PARTIALLY_FILLED"}) else "STOP_CONFIRM_FAILED",
                        "symbol": sym,
                        "clientOrderId": stop_cid,
                        "orderId": new_oid,
                        "ok": okq,
                        "status": qst,
                        "result": qres if okq else str(qres),
                    },
                )
                if ((not okq) or (qst not in {"NEW", "PARTIALLY_FILLED"})) and missing_stop_action == "HALT":
                    raise SystemExit(f"Missing STOP for {sym} (HALT): confirm_failed status={qst} res={qres}")

            if keep and need_replace and ok2:
                okc, resc = _safe_cancel_order(cli, sym, order_id=_to_int(keep.get("orderId", 0), 0))
                _append_jsonl(
                    Path(output_dir) / "executor_events.jsonl",
                    {
                        "ts_ms": _utc_ms(),
                        "run_id": run_id,
                        "mode": exec_mode,
                        "kind": "STOP_CANCELED_REPLACE",
                        "symbol": sym,
                        "orderId": _to_int(keep.get("orderId", 0), 0),
                        "ok": okc,
                        "result": resc,
                    },
                )

    achievements = []
    if do_live:
        post_map = _pos_map(cli)
        for t in targets:
            sym = str(t["sym"])
            target_notional = float(t.get("target_notional", 0.0) or 0.0)
            if target_notional <= 0:
                continue
            pp = post_map.get(sym, {}) if isinstance(post_map.get(sym, {}), dict) else {}
            post_amt = _to_float(pp.get("positionAmt", 0.0), 0.0)
            post_mark = _to_float(pp.get("markPrice", 0.0), 0.0)
            if post_mark <= 0 and cli_pub:
                post_mark = _fetch_mark_price(cli_pub, sym)
            post_notional = abs(float(post_amt)) * float(post_mark) if post_mark > 0 else 0.0
            diff = abs(float(post_notional) - float(target_notional))
            bps = (diff / float(target_notional) * 10000.0) if target_notional > 0 else 0.0
            achievements.append(
                {
                    "symbol": sym,
                    "target_notional": target_notional,
                    "post_amt": post_amt,
                    "post_mark": post_mark,
                    "post_notional": post_notional,
                    "diff_notional": diff,
                    "diff_bps": bps,
                }
            )
        _append_jsonl(
            Path(output_dir) / "executor_events.jsonl",
            {
                "ts_ms": _utc_ms(),
                "run_id": run_id,
                "mode": exec_mode,
                "kind": "PLAN_ACHIEVEMENT_SUMMARY",
                "testnet": testnet,
                "plan_hash": plan_hash,
                "count": len(achievements),
                "max_diff_bps": max([float(x.get("diff_bps", 0.0) or 0.0) for x in achievements] or [0.0]),
            },
        )

    _append_jsonl(
        Path(output_dir) / "executor_events.jsonl",
        {
            "ts_ms": _utc_ms(),
            "run_id": run_id,
            "mode": exec_mode,
            "kind": "PLAN_EXECUTOR_END",
            "dry_run": dry_run,
            "testnet": testnet,
            "pause_entries": pause_entries,
            "plan_path": plan_path.as_posix(),
            "plan_hash": plan_hash,
            "targets": len(targets),
            "total_target_notional": total_target,
            "scaled_total_target_notional": sum(float(t.get("target_notional", 0.0) or 0.0) for t in targets),
            "scale": scale,
            "actions": actions_done,
            "cancels": cancels_done,
        },
    )

    oms = {}
    try:
        p = Path(output_dir) / "oms_state.json"
        if p.exists():
            oms = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        oms = {}
    if not isinstance(oms, dict):
        oms = {}
    oms["ts_ms"] = _utc_ms()
    oms["mode"] = exec_mode
    oms["output_dir"] = str(output_dir).replace("\\", "/")
    oms["pause_entries"] = pause_entries
    oms["execution_plan_apply"] = {
        "ts_ms": _utc_ms(),
        "plan_path": plan_path.as_posix(),
        "plan_hash": plan_hash,
        "dry_run": dry_run,
        "testnet": testnet,
        "targets": len(targets),
        "actions": actions_done,
        "cancels": cancels_done,
        "achievements": achievements,
        "results_top": results[: min(50, len(results))],
    }
    _write_oms_state(output_dir, oms)
    out_path = Path(output_dir) / "execute_plan_result.json"
    out_path.write_text(
        json.dumps(
            {
                "ts_ms": _utc_ms(),
                "run_id": run_id,
                "mode": exec_mode,
                "dry_run": dry_run,
                "testnet": testnet,
                "plan_path": plan_path.as_posix(),
                "plan_hash": plan_hash,
                "targets": len(targets),
                "actions": actions_done,
                "cancels": cancels_done,
                "results": results,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"Wrote {out_path.as_posix()}")


if __name__ == "__main__":
    main()

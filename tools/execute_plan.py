import argparse
import csv
import json
import os
import time
import hashlib
from pathlib import Path

from binance.um_futures import UMFutures

try:
    from tools.binance_call_policy import call_with_policy
except ImportError:
    from binance_call_policy import call_with_policy

try:
    from tools.binance_secrets import load_binance_key_secret
except ImportError:
    from binance_secrets import load_binance_key_secret


TESTNET_BASE_URL = str(os.environ.get("BINANCE_TESTNET_BASE_URL", "https://testnet.binancefuture.com") or "").strip() or "https://testnet.binancefuture.com"


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _norm_symbol(sym: str) -> str:
    return "".join(ch for ch in (sym or "").upper() if ch.isalnum())


def _is_yes(s: str | None) -> bool:
    return str(s or "").strip().upper() in {"1", "TRUE", "YES", "Y"}

def _short_only_enforced() -> bool:
    return _is_yes(os.environ.get("SHORT_ONLY_ENFORCE", "") or "")

def _short_only_guard_payload(payload: dict) -> tuple[bool, str]:
    if not _short_only_enforced():
        return True, ""
    side = str(payload.get("side", "") or "").strip().upper()
    if side != "BUY":
        return True, ""
    reduce_only = bool(payload.get("reduceOnly", False))
    close_pos = str(payload.get("closePosition", "") or "").strip()
    if reduce_only or _is_yes(close_pos):
        return True, ""
    return False, "SHORT_ONLY_VIOLATION: refusing BUY without reduceOnly/closePosition"

def _http_timeout_sec() -> float:
    try:
        return float(os.environ.get("BINANCE_HTTP_TIMEOUT_SEC", "8") or 8)
    except Exception:
        return 8.0


def _client(testnet: bool):
    key, secret = load_binance_key_secret()
    timeout_sec = _http_timeout_sec()
    if testnet:
        return UMFutures(key=key, secret=secret, base_url=TESTNET_BASE_URL, timeout=timeout_sec)
    return UMFutures(key=key, secret=secret, timeout=timeout_sec)

def _public_client(testnet: bool):
    timeout_sec = _http_timeout_sec()
    return UMFutures(base_url=TESTNET_BASE_URL, timeout=timeout_sec) if testnet else UMFutures(timeout=timeout_sec)


def _maybe_patch_binance_timestamp(cli: UMFutures, *, output_dir: str, run_id: str | None, exec_mode: str, warn_abs_ms: int = 500) -> dict:
    try:
        import binance.api
    except Exception as e:
        return {"ok": False, "applied": False, "error": f"missing_binance_api:{str(e)[:200]}"}

    try:
        local_ms = _utc_ms()
        res = cli.time()
        server_ms = _to_int(res.get("serverTime", 0), 0) if isinstance(res, dict) else 0
        if server_ms <= 0:
            return {"ok": False, "applied": False, "error": "missing_serverTime"}
        offset_ms = int(server_ms) - int(local_ms)
    except Exception as e:
        return {"ok": False, "applied": False, "error": str(e)[:200]}

    applied = False
    if abs(int(offset_ms)) > int(warn_abs_ms):
        def patched_get_timestamp():
            return int(time.time() * 1000) + int(offset_ms)

        try:
            binance.api.get_timestamp = patched_get_timestamp
            applied = True
        except Exception:
            applied = False

    _append_jsonl(
        Path(output_dir) / "executor_events.jsonl",
        {
            "ts_ms": _utc_ms(),
            "run_id": run_id,
            "mode": exec_mode,
            "kind": "BINANCE_TIME_OFFSET",
            "ok": True,
            "applied": bool(applied),
            "warn_abs_ms": int(warn_abs_ms),
            "time_local_ms": int(local_ms),
            "time_server_ms": int(server_ms),
            "time_offset_ms": int(offset_ms),
        },
    )
    return {"ok": True, "applied": bool(applied), "time_offset_ms": int(offset_ms)}

def _position_side_for(dual_side_position: bool, side: str, reduce_only: bool) -> str | None:
    if not dual_side_position:
        return None
    s = str(side or "").strip().upper()
    if reduce_only:
        if s == "SELL":
            return "LONG"
        if s == "BUY":
            return "SHORT"
        return None
    if s == "BUY":
        return "LONG"
    if s == "SELL":
        return "SHORT"
    return None

def _get_dual_side_position(cli: UMFutures, *, output_dir: str, run_id: str | None, exec_mode: str) -> bool:
    try:
        r = cli.get_position_mode()
        dual = ""
        if isinstance(r, dict):
            dual = str(r.get("dualSidePosition", "") or "").strip()
        ok = _is_yes(dual)
        _append_jsonl(
            Path(output_dir) / "executor_events.jsonl",
            {
                "ts_ms": _utc_ms(),
                "run_id": run_id,
                "mode": exec_mode,
                "kind": "POSITION_MODE",
                "dualSidePosition": dual,
                "ok": ok,
            },
        )
        return ok
    except Exception as e:
        _append_jsonl(
            Path(output_dir) / "executor_events.jsonl",
            {
                "ts_ms": _utc_ms(),
                "run_id": run_id,
                "mode": exec_mode,
                "kind": "POSITION_MODE",
                "ok": None,
                "error": str(e),
            },
        )
        return False


def _append_jsonl(path: Path, obj: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")

_ledger_cache: dict[str, set[str]] = {}


def _ledger_path(output_dir: str) -> Path:
    return Path(output_dir) / "action_ledger.jsonl"


def _ledger_rotate(output_dir: str, max_bytes: int = 5_000_000, keep_files: int = 7):
    p = _ledger_path(output_dir)
    try:
        if (not p.exists()) or p.stat().st_size <= max_bytes:
            return
    except Exception:
        return
    ts = int(time.time())
    rotated = Path(output_dir) / f"action_ledger.{ts}.jsonl"
    try:
        p.rename(rotated)
    except Exception:
        try:
            p.unlink(missing_ok=True)  # type: ignore[arg-type]
        except Exception:
            pass
    try:
        cands = sorted(Path(output_dir).glob("action_ledger.*.jsonl"), key=lambda x: x.stat().st_mtime, reverse=True)
        for old in cands[keep_files:]:
            try:
                old.unlink()
            except Exception:
                pass
    except Exception:
        pass


def _ledger_load(output_dir: str, max_bytes: int = 500_000) -> set[str]:
    p = _ledger_path(output_dir)
    if not p.exists():
        return set()
    try:
        size = p.stat().st_size
        start = max(0, size - max_bytes)
        with p.open("rb") as f:
            f.seek(start, 0)
            data = f.read()
    except Exception:
        return set()
    try:
        text = data.decode("utf-8", errors="ignore")
    except Exception:
        return set()
    out: set[str] = set()
    for ln in text.splitlines():
        ln = ln.strip()
        if not ln:
            continue
        try:
            obj = json.loads(ln)
        except Exception:
            continue
        if not isinstance(obj, dict):
            continue
        k = str(obj.get("idempotency_key", "") or "").strip()
        if k:
            out.add(k)
    return out


def _ledger_has(output_dir: str, key: str) -> bool:
    k = str(key or "").strip()
    if not k:
        return False
    cache = _ledger_cache.get(output_dir)
    if cache is None:
        cache = _ledger_load(output_dir)
        _ledger_cache[output_dir] = cache
    return k in cache


def _ledger_add(output_dir: str, key: str, obj: dict):
    k = str(key or "").strip()
    if not k:
        return
    _ledger_rotate(output_dir)
    payload = {"ts_ms": _utc_ms(), "idempotency_key": k}
    payload.update(obj if isinstance(obj, dict) else {})
    _append_jsonl(_ledger_path(output_dir), payload)
    cache = _ledger_cache.get(output_dir)
    if cache is None:
        cache = set()
        _ledger_cache[output_dir] = cache
    cache.add(k)


def _load_plan_rows(plan_path: Path) -> list[dict]:
    with plan_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        return [dict(r) for r in reader]


def _row_mode(row: dict) -> str:
    if not isinstance(row, dict):
        return ""
    v = ""
    for k in ["Mode", "mode", "MODE"]:
        if k in row:
            v = str(row.get(k, "") or "").strip()
            break
    u = v.strip().upper()
    if u in {"OFF", "DISABLED", "DISABLE", "0", "FALSE", "NO", "N"}:
        return "OFF"
    if u in {"ON", "ENABLED", "ENABLE", "1", "TRUE", "YES", "Y"}:
        return "ON"
    return u


def _latest_plan_path(output_dir: str) -> Path | None:
    root = Path(output_dir)
    latest = root / "execution_plan_latest.csv"
    if latest.exists():
        return latest
    cands = sorted(root.glob("execution_plan_*.csv"), key=lambda p: p.stat().st_mtime, reverse=True)
    if cands:
        return cands[0]
    return None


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


def _read_decision_bundle(output_dir: str, decision_bundle_path: str = "") -> dict:
    p = Path(str(decision_bundle_path or "").strip())
    if not str(p):
        p = Path(output_dir) / "decision_bundle.json"
    elif not p.is_absolute():
        p = Path(output_dir) / p
    if not p.exists():
        return {}
    last_err: Exception | None = None
    for _ in range(3):
        try:
            obj = json.loads(p.read_text(encoding="utf-8", errors="ignore"))
            return obj if isinstance(obj, dict) else {}
        except Exception as e:
            last_err = e
            time.sleep(0.05)
    _ = last_err
    return {}


def _decision_bundle_allows_live(decision_bundle: dict) -> tuple[bool, str]:
    if not isinstance(decision_bundle, dict) or not decision_bundle:
        return False, "missing_decision_bundle"
    decision = str(decision_bundle.get("decision", "") or "").strip().upper()
    action = str(decision_bundle.get("action", "") or "").strip().upper()
    freeze_change = bool(decision_bundle.get("freeze_change", False))
    suggested = decision_bundle.get("suggested_actions", [])
    suggested = suggested if isinstance(suggested, list) else []
    deny = {
        "BLOCK",
        "HOLD",
        "PAUSE_ENTRIES",
        "ONLY_REDUCE",
        "FLATTEN",
    }
    for a in suggested:
        if not isinstance(a, dict):
            continue
        nm = str(a.get("action", "") or "").strip().upper()
        if nm in deny:
            return False, f"suggested_action={nm}"
    if freeze_change:
        return False, "freeze_change=true"
    if decision != "GO":
        return False, f"decision={decision or 'UNKNOWN'}"
    if action and action != "CONTINUE":
        return False, f"action={action}"
    return True, "PASS"


def _set_ops_pause(output_dir: str, pause_entries: bool, reason: str = ""):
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
    prev = str(state.get("reason", "") or "").strip()
    state["pause_entries"] = bool(pause_entries)
    state["ts_ms"] = _utc_ms()
    r = str(reason or "").strip()
    if pause_entries:
        if r:
            state["reason"] = r
        else:
            state.pop("reason", None)
    else:
        if prev:
            state["last_reason"] = prev
        state.pop("reason", None)
        if r:
            state["last_reason"] = r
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


def _clamp_stop_bps(x: float) -> float:
    try:
        b = abs(float(x))
    except Exception:
        return 50.0
    if not (b > 0):
        return 50.0
    if b >= 10000.0:
        return 9999.0
    return b


def _safe_stop_price_s(mark: float, *, desired_stop_side: str, stop_bps: float, filters: dict) -> tuple[str, float, float]:
    pf = filters.get("PRICE_FILTER", {}) if isinstance(filters.get("PRICE_FILTER", {}), dict) else {}
    tick = _to_float(pf.get("tickSize", 0.0), 0.0)
    bps = _clamp_stop_bps(stop_bps)
    side = str(desired_stop_side or "").strip().upper() or "SELL"
    m = _to_float(mark, 0.0)
    if m <= 0:
        m = 0.0
    px = m * (1.0 - float(bps) / 10000.0) if side == "SELL" else m * (1.0 + float(bps) / 10000.0)
    px_s = _format_price(px, filters)
    des_px = _to_float(px_s, 0.0)
    if des_px <= 0:
        if tick > 0:
            des_px = tick
        else:
            des_px = max(1e-8, m * 0.5 if side == "SELL" else m * 1.5)
    if tick > 0:
        if side == "SELL":
            if des_px >= m and m > tick:
                des_px = max(tick, _round_step(m - tick, tick))
        else:
            if des_px <= m:
                des_px = _round_step(m + tick, tick)
    px_s2 = _format_price(des_px, filters)
    des_px2 = _to_float(px_s2, 0.0)
    if des_px2 <= 0 and tick > 0:
        px_s2 = _format_price(tick, filters)
    return px_s2, float(tick), float(bps)


def _find_matching_stop_algo_order(open_algo_orders: list, *, desired_stop_side: str, desired_stop_price_s: str, tick: float) -> dict | None:
    if not isinstance(open_algo_orders, list) or not open_algo_orders:
        return None
    des_px = _to_float(desired_stop_price_s, 0.0)
    tol_px = max(1e-9, (1.5 * tick) if tick > 0 else (abs(des_px) * 1e-6 if des_px > 0 else 1e-8))
    for o in open_algo_orders:
        if not isinstance(o, dict):
            continue
        typ = str(o.get("type", "") or o.get("orderType", "") or "").upper()
        if typ not in {"STOP", "STOP_MARKET"}:
            continue
        if str(o.get("side", "") or "").upper() != str(desired_stop_side or "").upper():
            continue
        if not bool(o.get("reduceOnly", False)):
            continue
        cur_px = _to_float(o.get("triggerPrice", o.get("stopPrice", 0.0)), 0.0)
        if cur_px <= 0:
            continue
        if des_px > 0 and abs(cur_px - des_px) > tol_px:
            continue
        st = str(o.get("algoStatus", "") or "").upper()
        if st not in {"NEW", "TRIGGERED"}:
            continue
        return o
    return None


def _cid(prefix: str, plan_hash: str, symbol: str, kind: str) -> str:
    base = f"{prefix}:{plan_hash}:{_norm_symbol(symbol)}:{kind}"
    h = hashlib.sha256(base.encode("utf-8")).hexdigest()[:24]
    out = f"{prefix}_{h}"
    return out[:36]

def _safe_new_algo_order(cli: UMFutures, output_dir: str, run_id: str | None, exec_mode: str, payload: dict) -> tuple[bool, dict | str]:
    ok_guard, guard_msg = _short_only_guard_payload(payload if isinstance(payload, dict) else {})
    if not ok_guard:
        _set_ops_pause(output_dir, True, reason=f"short_only_blocked_algo_order:{guard_msg}")
        _append_jsonl(
            Path(output_dir) / "alerts.jsonl",
            {
                "ts_ms": _utc_ms(),
                "run_id": run_id,
                "kind": "short_only_blocked",
                "severity": "CRITICAL",
                "status": "NO_GO",
                "note": guard_msg,
                "mode": exec_mode,
                "blocked_kind": "ALGO_ORDER",
                "symbol": str((payload or {}).get("symbol", "") or "").strip(),
                "payload": {k: v for k, v in (payload or {}).items() if k not in {"clientAlgoId"}},
                "clientAlgoId": (payload or {}).get("clientAlgoId", None),
            },
        )
        _append_jsonl(
            Path(output_dir) / "executor_events.jsonl",
            {
                "ts_ms": _utc_ms(),
                "run_id": run_id,
                "mode": exec_mode,
                "kind": "SHORT_ONLY_BLOCKED",
                "blocked_kind": "ALGO_ORDER",
                "reason": guard_msg,
                "payload": {k: v for k, v in (payload or {}).items() if k not in {"clientAlgoId"}},
                "clientAlgoId": (payload or {}).get("clientAlgoId", None),
            },
        )
        raise SystemExit(guard_msg)
    cid = str(payload.get("clientAlgoId", "") or "").strip()
    sym = str(payload.get("symbol", "") or "").strip()
    if cid and sym and _ledger_has(output_dir, cid):
        okq, qres = _safe_query_algo_order(cli, output_dir, run_id, exec_mode, algo_id=None, client_algo_id=cid)
        _append_jsonl(
            Path(output_dir) / "executor_events.jsonl",
            {
                "ts_ms": _utc_ms(),
                "run_id": run_id,
                "mode": exec_mode,
                "kind": "ALGO_ORDER_DEDUP_QUERY",
                "symbol": sym,
                "clientAlgoId": cid,
                "ok": okq,
                "result": qres if okq else str(qres),
            },
        )
        if okq:
            return True, qres

    _append_jsonl(
        Path(output_dir) / "executor_events.jsonl",
        {
            "ts_ms": _utc_ms(),
            "run_id": run_id,
            "mode": exec_mode,
            "kind": "ALGO_ORDER_SENT",
            "payload": {k: v for k, v in payload.items() if k not in {"clientAlgoId"}},
            "clientAlgoId": payload.get("clientAlgoId"),
        },
    )
    ok, res, err_cls = call_with_policy(
        name="algo_order_place",
        fn=lambda: cli.sign_request("POST", "/fapi/v1/algoOrder", payload=dict(payload)),
        output_dir=output_dir,
        run_id=run_id,
        exec_mode=exec_mode,
        breaker_key="order_write",
    )
    if not ok:
        _append_jsonl(
            Path(output_dir) / "executor_events.jsonl",
            {
                "ts_ms": _utc_ms(),
                "run_id": run_id,
                "mode": exec_mode,
                "kind": "ALGO_ORDER_ERROR",
                "payload": {k: v for k, v in payload.items() if k not in {"clientAlgoId"}},
                "clientAlgoId": payload.get("clientAlgoId"),
                "error": str(res),
                "class": err_cls,
            },
        )
        return False, str(res)
    if cid:
        _ledger_add(output_dir, cid, {"kind": "algo_order_place", "symbol": sym, "clientAlgoId": cid})
    return True, res if isinstance(res, dict) else {"data": res}


def _safe_query_algo_order(cli: UMFutures, output_dir: str, run_id: str | None, exec_mode: str, algo_id: int | None, client_algo_id: str | None) -> tuple[bool, dict | str]:
    payload = {}
    if algo_id is not None and int(algo_id) > 0:
        payload["algoId"] = int(algo_id)
    if client_algo_id:
        payload["clientAlgoId"] = str(client_algo_id)
    ok, res, err_cls = call_with_policy(
        name="algo_order_query",
        fn=lambda: cli.sign_request("GET", "/fapi/v1/algoOrder", payload=payload),
        output_dir=output_dir,
        run_id=run_id,
        exec_mode=exec_mode,
        breaker_key="order_read",
    )
    if not ok:
        return False, str(res)
    return True, res if isinstance(res, dict) else {"data": res}


def _safe_open_algo_orders(cli: UMFutures, output_dir: str, run_id: str | None, exec_mode: str, symbol: str | None, algo_type: str | None = None) -> tuple[bool, list[dict] | str]:
    payload = {}
    if symbol:
        payload["symbol"] = str(symbol)
    if algo_type:
        payload["algoType"] = str(algo_type)
    ok, res, _ = call_with_policy(
        name="algo_open_orders",
        fn=lambda: cli.sign_request("GET", "/fapi/v1/openAlgoOrders", payload=payload),
        output_dir=output_dir,
        run_id=run_id,
        exec_mode=exec_mode,
        breaker_key="order_read",
    )
    if not ok:
        return False, str(res)
    if isinstance(res, list):
        out = [x for x in res if isinstance(x, dict)]
        return True, out
    return True, []


def _safe_cancel_algo_order(cli: UMFutures, output_dir: str, run_id: str | None, exec_mode: str, algo_id: int | None, client_algo_id: str | None) -> tuple[bool, dict | str]:
    payload = {}
    if algo_id is not None and int(algo_id) > 0:
        payload["algoId"] = int(algo_id)
    if client_algo_id:
        payload["clientAlgoId"] = str(client_algo_id)
    ok, res, err_cls = call_with_policy(
        name="algo_order_cancel",
        fn=lambda: cli.sign_request("DELETE", "/fapi/v1/algoOrder", payload=payload),
        output_dir=output_dir,
        run_id=run_id,
        exec_mode=exec_mode,
        breaker_key="order_write",
    )
    if not ok:
        _append_jsonl(
            Path(output_dir) / "executor_events.jsonl",
            {
                "ts_ms": _utc_ms(),
                "run_id": run_id,
                "mode": exec_mode,
                "kind": "ALGO_CANCEL_ERROR",
                "algoId": payload.get("algoId"),
                "clientAlgoId": payload.get("clientAlgoId"),
                "error": str(res),
                "class": err_cls,
            },
        )
        return False, str(res)
    return True, res if isinstance(res, dict) else {"data": res}



def _safe_new_order(cli: UMFutures, output_dir: str, run_id: str | None, exec_mode: str, payload: dict) -> tuple[bool, dict | str]:
    ok_guard, guard_msg = _short_only_guard_payload(payload if isinstance(payload, dict) else {})
    if not ok_guard:
        _set_ops_pause(output_dir, True, reason=f"short_only_blocked_order:{guard_msg}")
        _append_jsonl(
            Path(output_dir) / "alerts.jsonl",
            {
                "ts_ms": _utc_ms(),
                "run_id": run_id,
                "kind": "short_only_blocked",
                "severity": "CRITICAL",
                "status": "NO_GO",
                "note": guard_msg,
                "mode": exec_mode,
                "blocked_kind": "ORDER",
                "symbol": str((payload or {}).get("symbol", "") or "").strip(),
                "payload": {k: v for k, v in (payload or {}).items() if k not in {"newClientOrderId"}},
                "clientOrderId": (payload or {}).get("newClientOrderId", None),
            },
        )
        _append_jsonl(
            Path(output_dir) / "executor_events.jsonl",
            {
                "ts_ms": _utc_ms(),
                "run_id": run_id,
                "mode": exec_mode,
                "kind": "SHORT_ONLY_BLOCKED",
                "blocked_kind": "ORDER",
                "reason": guard_msg,
                "payload": {k: v for k, v in (payload or {}).items() if k not in {"newClientOrderId"}},
                "clientOrderId": (payload or {}).get("newClientOrderId", None),
            },
        )
        raise SystemExit(guard_msg)
    cid = str(payload.get("newClientOrderId", "") or "").strip()
    sym = str(payload.get("symbol", "") or "").strip()
    if cid and sym and _ledger_has(output_dir, cid):
        okq, qres = _safe_query_order(cli, output_dir, run_id, exec_mode, sym, client_order_id=cid)
        _append_jsonl(
            Path(output_dir) / "executor_events.jsonl",
            {
                "ts_ms": _utc_ms(),
                "run_id": run_id,
                "mode": exec_mode,
                "kind": "ORDER_DEDUP_QUERY",
                "symbol": sym,
                "clientOrderId": cid,
                "ok": okq,
                "result": qres if okq else str(qres),
            },
        )
        if okq:
            return True, qres
    _append_jsonl(
        Path(output_dir) / "executor_events.jsonl",
        {
            "ts_ms": _utc_ms(),
            "run_id": run_id,
            "mode": exec_mode,
            "kind": "ORDER_SENT",
            "payload": {k: v for k, v in payload.items() if k not in {"newClientOrderId"}},
            "clientOrderId": payload.get("newClientOrderId"),
        },
    )
    ok, res, err_cls = call_with_policy(
        name="new_order",
        fn=lambda: cli.new_order(**payload),
        output_dir=output_dir,
        run_id=run_id,
        exec_mode=exec_mode,
        breaker_key="order_write",
    )
    if ok:
        if isinstance(res, dict):
            _append_jsonl(
                Path(output_dir) / "executor_events.jsonl",
                {
                    "ts_ms": _utc_ms(),
                    "run_id": run_id,
                    "mode": exec_mode,
                    "kind": "ORDER_ACK",
                    "symbol": res.get("symbol", payload.get("symbol")),
                    "orderId": res.get("orderId"),
                    "clientOrderId": payload.get("newClientOrderId"),
                    "status": res.get("status"),
                    "type": res.get("type"),
                    "side": res.get("side"),
                    "origQty": res.get("origQty"),
                    "executedQty": res.get("executedQty"),
                    "avgPrice": res.get("avgPrice", None),
                },
            )
            if cid:
                _ledger_add(output_dir, cid, {"kind": "NEW_ORDER_ACK", "symbol": sym, "orderId": res.get("orderId", None)})
        return True, res
    msg = str(res)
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
            "class": {
                "category": err_cls.category,
                "hint": err_cls.hint,
                "is_retryable": bool(err_cls.is_retryable),
                "recommended_risk_mode": err_cls.recommended_risk_mode,
            }
            if err_cls
            else None,
        },
    )
    return False, msg


def _safe_get_account_trades(cli: UMFutures, output_dir: str, run_id: str | None, exec_mode: str, symbol: str, order_id: int | None) -> tuple[bool, list | str]:
    if not order_id:
        return False, "missing_order_id"
    ok, res, err_cls = call_with_policy(
        name="get_account_trades",
        fn=lambda: cli.get_account_trades(symbol=str(symbol), orderId=int(order_id)),
        output_dir=output_dir,
        run_id=run_id,
        exec_mode=exec_mode,
        breaker_key="read_api",
    )
    if ok and isinstance(res, list):
        return True, res
    if ok and isinstance(res, dict) and isinstance(res.get("data"), list):
        return True, res.get("data")
    if ok:
        return False, "unexpected_response"
    return False, str(res)

def _safe_cancel_open_orders(cli: UMFutures, output_dir: str, run_id: str | None, exec_mode: str, symbol: str) -> tuple[bool, dict | str]:
    _append_jsonl(
        Path(output_dir) / "executor_events.jsonl",
        {"ts_ms": _utc_ms(), "run_id": run_id, "mode": exec_mode, "kind": "CANCEL_OPEN_ORDERS_SENT", "symbol": symbol},
    )
    ok, res, err_cls = call_with_policy(
        name="cancel_open_orders",
        fn=lambda: cli.cancel_open_orders(symbol=symbol),
        output_dir=output_dir,
        run_id=run_id,
        exec_mode=exec_mode,
        breaker_key="order_write",
    )
    if ok:
        _append_jsonl(
            Path(output_dir) / "executor_events.jsonl",
            {"ts_ms": _utc_ms(), "run_id": run_id, "mode": exec_mode, "kind": "CANCEL_OPEN_ORDERS_ACK", "symbol": symbol, "ok": True},
        )
        return True, res
    _append_jsonl(
        Path(output_dir) / "executor_events.jsonl",
        {
            "ts_ms": _utc_ms(),
            "run_id": run_id,
            "mode": exec_mode,
            "kind": "CANCEL_OPEN_ORDERS_ACK",
            "symbol": symbol,
            "ok": False,
            "error": str(res),
            "class": {
                "category": err_cls.category,
                "hint": err_cls.hint,
                "is_retryable": bool(err_cls.is_retryable),
                "recommended_risk_mode": err_cls.recommended_risk_mode,
            }
            if err_cls
            else None,
        },
    )
    return False, str(res)

def _safe_get_open_orders(cli: UMFutures, output_dir: str, run_id: str | None, exec_mode: str, symbol: str) -> tuple[bool, list[dict] | str]:
    ok, res, err_cls = call_with_policy(
        name="get_open_orders",
        fn=lambda: cli.get_open_orders(symbol=str(symbol)),
        output_dir=output_dir,
        run_id=run_id,
        exec_mode=exec_mode,
        breaker_key="order_read",
    )
    if ok and isinstance(res, list):
        out = [x for x in res if isinstance(x, dict)]
        return True, out
    if ok:
        return False, "unexpected_response"
    return False, str(res)

def _safe_cancel_order(
    cli: UMFutures,
    output_dir: str,
    run_id: str | None,
    exec_mode: str,
    symbol: str,
    order_id: int | None = None,
    client_order_id: str | None = None,
) -> tuple[bool, dict | str]:
    try:
        kwargs = {}
        if order_id is not None:
            kwargs["orderId"] = int(order_id)
        elif client_order_id:
            kwargs["origClientOrderId"] = str(client_order_id)
        else:
            return False, "missing orderId/origClientOrderId"
        _append_jsonl(
            Path(output_dir) / "executor_events.jsonl",
            {
                "ts_ms": _utc_ms(),
                "run_id": run_id,
                "mode": exec_mode,
                "kind": "CANCEL_ORDER_SENT",
                "symbol": symbol,
                "orderId": order_id,
                "clientOrderId": client_order_id,
            },
        )
        ok, res, err_cls = call_with_policy(
            name="cancel_order",
            fn=lambda: cli.cancel_order(symbol=symbol, **kwargs),
            output_dir=output_dir,
            run_id=run_id,
            exec_mode=exec_mode,
            breaker_key="order_write",
        )
        if not ok:
            _append_jsonl(
                Path(output_dir) / "executor_events.jsonl",
                {
                    "ts_ms": _utc_ms(),
                    "run_id": run_id,
                    "mode": exec_mode,
                    "kind": "CANCEL_ORDER_ACK",
                    "symbol": symbol,
                    "orderId": order_id,
                    "clientOrderId": client_order_id,
                    "ok": False,
                    "error": str(res),
                    "class": {
                        "category": err_cls.category,
                        "hint": err_cls.hint,
                        "is_retryable": bool(err_cls.is_retryable),
                        "recommended_risk_mode": err_cls.recommended_risk_mode,
                    }
                    if err_cls
                    else None,
                },
            )
            return False, str(res)
        if isinstance(res, dict):
            _append_jsonl(
                Path(output_dir) / "executor_events.jsonl",
                {
                    "ts_ms": _utc_ms(),
                    "run_id": run_id,
                    "mode": exec_mode,
                    "kind": "CANCEL_ORDER_ACK",
                    "symbol": symbol,
                    "orderId": res.get("orderId", order_id),
                    "clientOrderId": client_order_id,
                    "ok": True,
                    "status": res.get("status"),
                },
            )
        return True, res
    except Exception as e:
        _append_jsonl(
            Path(output_dir) / "executor_events.jsonl",
            {
                "ts_ms": _utc_ms(),
                "run_id": run_id,
                "mode": exec_mode,
                "kind": "CANCEL_ORDER_ACK",
                "symbol": symbol,
                "orderId": order_id,
                "clientOrderId": client_order_id,
                "ok": False,
                "error": str(e),
            },
        )
        return False, str(e)


def _safe_query_order(
    cli: UMFutures,
    output_dir: str,
    run_id: str | None,
    exec_mode: str,
    symbol: str,
    order_id: int | None = None,
    client_order_id: str | None = None,
) -> tuple[bool, dict | str]:
    try:
        kwargs = {}
        if order_id is not None:
            kwargs["orderId"] = int(order_id)
        elif client_order_id:
            kwargs["origClientOrderId"] = str(client_order_id)
        else:
            return False, "missing orderId/origClientOrderId"
        ok, res, err_cls = call_with_policy(
            name="query_order",
            fn=lambda: cli.query_order(symbol=symbol, **kwargs),
            output_dir=output_dir,
            run_id=run_id,
            exec_mode=exec_mode,
            breaker_key="order_read",
        )
        if ok:
            return True, res
        cat = ""
        if isinstance(err_cls, dict):
            cat = str(err_cls.get("category", "") or "").strip()
        if cat == "ORDER_NOT_EXIST":
            return False, f"ORDER_NOT_EXIST:{str(res)}"
        return False, str(res)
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
        ok, res = _safe_query_order(cli, output_dir, run_id, exec_mode, symbol, order_id=order_id, client_order_id=client_order_id)
        last_ok = ok
        if ok and isinstance(res, dict):
            last = res
            st = str(res.get("status", "") or "").upper()
            if st in {"FILLED", "CANCELED", "REJECTED", "EXPIRED"}:
                break
        else:
            last_err = str(res)
            if last_err.startswith("ORDER_NOT_EXIST:"):
                break
        if (time.time() - start) >= float(timeout_sec):
            timed_out = True
            break
        time.sleep(float(poll_sec))

    if timed_out and last_ok and isinstance(last, dict):
        st = str(last.get("status", "") or "").upper()
        if st in {"NEW", "PARTIALLY_FILLED"}:
            okc, resc = _safe_cancel_order(cli, output_dir, run_id, exec_mode, symbol, order_id=order_id, client_order_id=client_order_id)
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
            ok2, res2 = _safe_query_order(cli, output_dir, run_id, exec_mode, symbol, order_id=order_id, client_order_id=client_order_id)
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

def _short_only_desired_amt(target_notional: float, mark: float) -> float:
    if mark <= 0:
        return 0.0
    return -abs(float(target_notional)) / float(mark)

def _decide_adjust_short_only(*, amt: float, mark: float, target_notional: float) -> tuple[float, float, str, bool]:
    desired_amt = _short_only_desired_amt(float(target_notional), float(mark))
    delta_qty = float(desired_amt) - float(amt)
    delta_notional = float(delta_qty) * float(mark)
    side = "BUY" if delta_qty > 0 else "SELL"
    reduce_only = bool(side == "BUY")
    return delta_qty, delta_notional, side, reduce_only


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", default="")
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--policy", default=str(os.environ.get("RISK_POLICY_PATH", "configs/risk_policy.json") or "configs/risk_policy.json"))
    ap.add_argument("--testnet", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--query-account-on-dry-run", action="store_true")
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("--require-decision-bundle-go", action=argparse.BooleanOptionalAction, default=True)
    ap.add_argument("--decision-bundle-path", default="")
    ap.add_argument("--max-actions", type=int, default=20)
    ap.add_argument("--min-notional-change", type=float, default=10.0)
    ap.add_argument("--stop-bps", type=float, default=float(os.environ.get("STOP_BPS", 200.0) or 200.0))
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
    max_notional_per_symbol = _to_float(limits.get("max_notional_per_symbol", 0.0), 0.0)
    env_max_total_notional = _to_float(os.environ.get("MAX_TOTAL_NOTIONAL", 0.0), 0.0)
    max_total_notional_source = "risk_policy"
    if env_max_total_notional > 0:
        max_total_notional = env_max_total_notional
        max_total_notional_source = "env"
    env_max_notional_per_symbol = _to_float(os.environ.get("MAX_NOTIONAL_PER_SYMBOL", 0.0), 0.0)
    if env_max_notional_per_symbol > 0:
        max_notional_per_symbol = env_max_notional_per_symbol
    rules = policy.get("rules", {}) if isinstance(policy.get("rules", {}), dict) else {}
    position_not_in_plan_action = str(rules.get("position_not_in_plan_action", "ONLY_REDUCE") or "ONLY_REDUCE").upper()
    position_not_in_plan_allowlist = rules.get("position_not_in_plan_allowlist", []) if isinstance(rules.get("position_not_in_plan_allowlist", []), list) else []
    missing_stop_action = str(rules.get("missing_stop_action", "HALT") or "HALT").upper()
    order_not_filled_action = str(rules.get("order_not_filled_action", "HALT") or "HALT").upper()

    exec_mode = str(os.environ.get("EXECUTOR_MODE", "dry_run") or "dry_run").strip().upper()
    env_testnet = _is_yes(os.environ.get("BINANCE_TESTNET"))
    testnet = bool(args.testnet or env_testnet)

    live_intent = (not args.dry_run) and exec_mode in {"LIVE", "PROD", "PRODUCTION", "TESTNET_LIVE", "LIVE_TESTNET"}
    confirmed = args.yes or _is_yes(os.environ.get("CONFIRM_EXECUTE_PLAN")) or _is_yes(os.environ.get("CONFIRM_LIVE"))
    do_live = bool(live_intent and confirmed)
    dry_run = bool(args.dry_run or (not do_live))

    if do_live and bool(args.require_decision_bundle_go):
        db = _read_decision_bundle(str(output_dir), str(args.decision_bundle_path or "").strip())
        ok_db, msg_db = _decision_bundle_allows_live(db)
        if not ok_db:
            raise SystemExit(f"DECISION_BUNDLE BLOCK: {msg_db} (pass --no-require-decision-bundle-go to override)")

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

    allow_mainnet = _is_yes(os.environ.get("ALLOW_MAINNET_LIVE")) or _is_yes(os.environ.get("CONFIRM_MAINNET"))
    if do_live and not testnet and (not allow_mainnet):
        raise SystemExit("Refusing to place orders on mainnet; set ALLOW_MAINNET_LIVE=1 (or CONFIRM_MAINNET=YES)")

    rows = list(csv.DictReader(plan_bytes.decode("utf-8", errors="ignore").splitlines()))
    targets = []
    for r in rows or []:
        sym = str(r.get("Symbol", "") or "").strip()
        if not sym:
            continue
        if _row_mode(r) == "OFF":
            continue
        capital = _to_float(r.get("Capital", 0.0), 0.0)
        lev = _to_float(r.get("Leverage", 1.0), 1.0)
        weight = _to_float(r.get("Weight", 0.0), 0.0)
        if capital <= 0.0 and weight <= 0.0:
            continue
        tgt = float(capital) * float(lev)
        targets.append({"sym_raw": sym, "sym": _norm_symbol(sym), "target_notional": tgt})
    targets.sort(key=lambda x: float(x.get("target_notional", 0.0) or 0.0), reverse=True)

    if max_notional_per_symbol > 0:
        for t in targets:
            t["target_notional"] = min(float(t.get("target_notional", 0.0) or 0.0), float(max_notional_per_symbol))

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
    dual_side_position = False
    try:
        cli_pub = _public_client(testnet)
    except Exception:
        cli_pub = None
    if cli_pub is not None:
        try:
            sym_filters = _symbol_filters(cli_pub)
        except Exception:
            sym_filters = {}
    if do_live or (dry_run and bool(getattr(args, "query_account_on_dry_run", False))):
        cli = _client(testnet)
        _maybe_patch_binance_timestamp(cli, output_dir=str(output_dir), run_id=run_id, exec_mode=exec_mode)
        dual_side_position = _get_dual_side_position(cli, output_dir=output_dir, run_id=run_id, exec_mode=exec_mode)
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
    short_only = _short_only_enforced()

    if do_live:
        try:
            oo_all = cli.get_orders()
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
            ok2, res2 = _safe_cancel_open_orders(cli, output_dir, run_id, exec_mode, sym)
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
            cid_kind = f"{side}_REDUCE_Q{qty_s}"
            if run_id:
                cid_kind += f"_RID{run_id}"
            cid = _cid("qs_flat", plan_hash, sym, cid_kind)
            pos_side = _position_side_for(dual_side_position, side=side, reduce_only=True)
            payload = {
                "symbol": sym,
                "side": side,
                "type": "MARKET",
                "quantity": qty_s,
                "reduceOnly": True,
                "newClientOrderId": cid,
            }
            if pos_side:
                payload["positionSide"] = pos_side
            ok, res = _safe_new_order(
                cli,
                output_dir,
                run_id,
                exec_mode,
                payload,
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
        delta_qty = 0.0
        desired_amt = None
        intended_side = None
        intended_reduce_only = None
        if short_only:
            if mark <= 0:
                raise SystemExit(f"Missing markPrice for {sym}")
            desired_amt = _short_only_desired_amt(target_notional, mark)
            delta_qty, _, intended_side, intended_reduce_only = _decide_adjust_short_only(amt=amt, mark=mark, target_notional=target_notional)
            delta = abs(float(delta_qty)) * float(mark)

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
        if short_only:
            item["short_only"] = True
            item["desired_amt"] = desired_amt
            item["delta_qty"] = float(delta_qty)
            item["intended_side"] = intended_side
            item["intended_reduce_only"] = intended_reduce_only

        if abs(delta) < float(args.min_notional_change):
            item["action"] = "NOOP"
            results.append(item)
        elif (delta > 0 and pause_entries) if (not short_only) else (float(delta_qty) < 0 and pause_entries):
            item["action"] = "SKIP_INCREASE_PAUSED"
            results.append(item)
        elif dry_run:
            item["action"] = "MARKET_ADJUST"
            results.append(item)
            actions_done += 1
        else:
            if mark <= 0:
                raise SystemExit(f"Missing markPrice for {sym}")
            if short_only:
                side = "BUY" if float(delta_qty) > 0 else "SELL"
                reduce_only = bool(side == "BUY")
            else:
                side = "BUY" if delta > 0 else "SELL"
                reduce_only = bool(delta < 0)
            qty = (abs(delta) / mark) if (not short_only) else abs(float(delta_qty))
            qty_s = _format_qty(qty, filters)
            if (not qty_s) and reduce_only:
                lot = filters.get("LOT_SIZE", {}) if isinstance(filters.get("LOT_SIZE", {}), dict) else {}
                min_qty = _to_float(lot.get("minQty", 0.0), 0.0)
                if min_qty > 0 and abs(float(amt)) >= min_qty:
                    qty_s = _format_qty(min_qty, filters)
            if not qty_s:
                item["action"] = "SKIP_QTY_TOO_SMALL"
                results.append(item)
                qty_s = None
            else:
                cid_kind = f"{side}_{'REDUCE' if reduce_only else 'OPEN'}_Q{qty_s}_T{target_notional:.2f}"
                if run_id:
                    cid_kind += f"_RID{run_id}"
                cid = _cid("qs_adj", plan_hash, sym, cid_kind)
                pos_side = _position_side_for(dual_side_position, side=side, reduce_only=True if (short_only and side == "BUY") else reduce_only)
                payload = {
                    "symbol": sym,
                    "side": side,
                    "type": "MARKET",
                    "quantity": qty_s,
                    "newClientOrderId": cid,
                }
                if reduce_only or (short_only and side == "BUY"):
                    payload["reduceOnly"] = True
                if pos_side:
                    payload["positionSide"] = pos_side
                ok, res = _safe_new_order(
                    cli,
                    output_dir,
                    run_id,
                    exec_mode,
                    payload,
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
                        if oid > 0:
                            okt, trades = _safe_get_account_trades(cli, output_dir, run_id, exec_mode, sym, oid)
                            item["account_trades_ok"] = bool(okt)
                            if okt and isinstance(trades, list):
                                compact = []
                                maker_n = 0
                                taker_n = 0
                                for tr in trades:
                                    if not isinstance(tr, dict):
                                        continue
                                    maker = bool(tr.get("maker", False))
                                    maker_n += 1 if maker else 0
                                    taker_n += 0 if maker else 1
                                    compact.append(
                                        {
                                            "id": tr.get("id", tr.get("tradeId", None)),
                                            "price": tr.get("price", None),
                                            "qty": tr.get("qty", None),
                                            "commission": tr.get("commission", None),
                                            "commissionAsset": tr.get("commissionAsset", None),
                                            "maker": maker,
                                            "time": tr.get("time", None),
                                        }
                                    )
                                item["account_trades"] = compact
                                total = maker_n + taker_n
                                item["order_final"]["maker_trade_count"] = maker_n
                                item["order_final"]["taker_trade_count"] = taker_n
                                item["order_final"]["maker_trade_ratio"] = (float(maker_n) / float(total)) if total > 0 else None
                        st = str(final.get("status", "") or "").upper()
                        exq = _to_float(final.get("executedQty", 0.0), 0.0)
                        if side == "BUY":
                            post_amt_est = float(amt) + float(exq)
                        else:
                            post_amt_est = float(amt) - float(exq)
                        if st and st != "FILLED":
                            if order_not_filled_action == "ONLY_REDUCE":
                                _set_ops_pause(output_dir, True, reason=f"execute_plan_order_not_filled:{sym}:{st}")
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
                            _set_ops_pause(output_dir, True, reason=f"execute_plan_order_final_unknown:{sym}")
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

        if (not testnet) and (not _is_yes(os.environ.get("USE_ALGO_STOP"))):
            desired_stop_side = "SELL"
            if float(post_amt_est) < 0:
                desired_stop_side = "BUY"
            step = _to_float((filters.get("LOT_SIZE", {}) or {}).get("stepSize", 0.0), 0.0)
            pos_tol = max(1e-9, step if step > 0 else 0.0)
            if pause_entries and abs(float(post_amt_est)) <= pos_tol:
                continue
            if mark <= 0 and cli_pub:
                mark = _fetch_mark_price(cli_pub, sym)
            if mark <= 0:
                raise SystemExit(f"Missing markPrice for {sym}")
            desired_stop_price_s, tick, stop_bps_used = _safe_stop_price_s(mark, desired_stop_side=desired_stop_side, stop_bps=float(args.stop_bps), filters=filters)
            if stop_bps_used != abs(float(args.stop_bps)):
                _append_jsonl(
                    Path(output_dir) / "executor_events.jsonl",
                    {
                        "ts_ms": _utc_ms(),
                        "run_id": run_id,
                        "mode": exec_mode,
                        "kind": "STOP_BPS_CLAMPED",
                        "symbol": sym,
                        "input_stop_bps": float(args.stop_bps),
                        "stop_bps_used": float(stop_bps_used),
                    },
                )
            stop_pos_side = _position_side_for(dual_side_position, side=desired_stop_side, reduce_only=True)

            ok_oo, open_orders = _safe_get_open_orders(cli, output_dir, run_id, exec_mode, sym)
            if (not ok_oo) or (not isinstance(open_orders, list)):
                open_orders = []
            stop_orders = []
            for o in open_orders:
                typ = str(o.get("type", "") or "").upper()
                if typ not in {"STOP", "STOP_MARKET"}:
                    continue
                side = str(o.get("side", "") or "").upper()
                if side != desired_stop_side:
                    continue
                if stop_pos_side:
                    if str(o.get("positionSide", "") or "").upper() != str(stop_pos_side).upper():
                        continue
                close_pos = str(o.get("closePosition", "") or "").strip()
                reduce_only = o.get("reduceOnly", None)
                if not (_is_yes(close_pos) or bool(reduce_only)):
                    continue
                stop_orders.append(o)
            stop_orders.sort(key=lambda x: _to_int(x.get("orderId", 0), 0))
            keep = stop_orders[0] if stop_orders else None
            extras = stop_orders[1:] if stop_orders and len(stop_orders) > 1 else []

            for o in extras:
                oid = _to_int(o.get("orderId", 0), 0)
                _safe_cancel_order(cli, output_dir, run_id, exec_mode, sym, order_id=oid if oid > 0 else None, client_order_id=str(o.get("clientOrderId", "") or "").strip() or None)

            tol_px = max(1e-9, 0.5 * tick if tick > 0 else 0.0)
            need_replace = False
            if keep:
                sp = str(keep.get("stopPrice", "") or keep.get("triggerPrice", "") or "").strip()
                try:
                    if sp and abs(float(sp) - float(desired_stop_price_s)) > tol_px:
                        need_replace = True
                except Exception:
                    need_replace = True
            if keep and need_replace:
                oid = _to_int(keep.get("orderId", 0), 0)
                _safe_cancel_order(cli, output_dir, run_id, exec_mode, sym, order_id=oid if oid > 0 else None, client_order_id=str(keep.get("clientOrderId", "") or "").strip() or None)
                keep = None

            if keep:
                _append_jsonl(
                    Path(output_dir) / "executor_events.jsonl",
                    {
                        "ts_ms": _utc_ms(),
                        "run_id": run_id,
                        "mode": exec_mode,
                        "kind": "STOP_PRESENT",
                        "symbol": sym,
                        "stopPrice": str(keep.get("stopPrice", "") or "").strip(),
                        "side": str(keep.get("side", "") or "").strip(),
                        "clientOrderId": str(keep.get("clientOrderId", "") or "").strip(),
                        "orderId": keep.get("orderId"),
                    },
                )

            if not keep:
                stop_nonce = _utc_ms()
                stop_kind = f"{desired_stop_side}_STOP_{desired_stop_price_s}_CLOSEPOS_TS{stop_nonce}"
                if run_id:
                    stop_kind += f"_RID{run_id}"
                stop_cid = _cid("qs_stop", plan_hash, sym, stop_kind)
                stop_payload = {
                    "symbol": sym,
                    "side": desired_stop_side,
                    "type": "STOP_MARKET",
                    "stopPrice": desired_stop_price_s,
                    "closePosition": "true",
                    "workingType": "CONTRACT_PRICE",
                    "newClientOrderId": stop_cid,
                }
                if stop_pos_side:
                    stop_payload["positionSide"] = stop_pos_side
                ok2, stop_res = _safe_new_order(cli, output_dir, run_id, exec_mode, stop_payload)
                _append_jsonl(
                    Path(output_dir) / "executor_events.jsonl",
                    {
                        "ts_ms": _utc_ms(),
                        "run_id": run_id,
                        "mode": exec_mode,
                        "kind": "STOP_CONFIRMED" if ok2 else "STOP_SENT",
                        "symbol": sym,
                        "stopPrice": desired_stop_price_s,
                        "side": desired_stop_side,
                        "clientOrderId": stop_cid,
                        "order_ok": ok2,
                        "result": stop_res,
                    },
                )
                if not ok2:
                    if missing_stop_action in {"ONLY_REDUCE", "HALT"}:
                        _set_ops_pause(output_dir, True, reason=f"execute_plan_missing_stop:{sym}:{stop_res}")
                        pause_entries = True
                        _append_jsonl(
                            Path(output_dir) / "executor_events.jsonl",
                            {
                                "ts_ms": _utc_ms(),
                                "run_id": run_id,
                                "mode": exec_mode,
                                "kind": "OPS_PAUSE_SET",
                                "pause_entries": True,
                                "reason": f"missing_stop:{sym}",
                            },
                        )
                    if missing_stop_action == "HALT":
                        raise SystemExit(f"Missing STOP for {sym} (HALT): {stop_res}")
            continue

        oko, open_algo_orders = _safe_open_algo_orders(cli, output_dir, run_id, exec_mode, symbol=sym, algo_type="CONDITIONAL")
        if (not oko) or (not isinstance(open_algo_orders, list)):
            open_algo_orders = []

        desired_stop_side = "SELL"
        if float(post_amt_est) < 0:
            desired_stop_side = "BUY"
        step = _to_float((filters.get("LOT_SIZE", {}) or {}).get("stepSize", 0.0), 0.0)
        pos_tol = max(1e-9, step if step > 0 else 0.0)
        if pause_entries and abs(float(post_amt_est)) <= pos_tol:
            continue
        if mark <= 0 and cli_pub:
            mark = _fetch_mark_price(cli_pub, sym)
        if mark <= 0:
            raise SystemExit(f"Missing markPrice for {sym}")
        desired_stop_price_s, tick, stop_bps_used = _safe_stop_price_s(mark, desired_stop_side=desired_stop_side, stop_bps=float(args.stop_bps), filters=filters)
        if stop_bps_used != abs(float(args.stop_bps)):
            _append_jsonl(
                Path(output_dir) / "executor_events.jsonl",
                {
                    "ts_ms": _utc_ms(),
                    "run_id": run_id,
                    "mode": exec_mode,
                    "kind": "STOP_BPS_CLAMPED",
                    "symbol": sym,
                    "input_stop_bps": float(args.stop_bps),
                    "stop_bps_used": float(stop_bps_used),
                },
            )
        desired_stop_qty = abs(float(post_amt_est)) if float(post_amt_est) != 0 else (target_notional / mark)
        desired_stop_qty_s = _format_qty(desired_stop_qty, filters)
        if not desired_stop_qty_s:
            if testnet:
                pos_qty_s = _format_qty(abs(float(post_amt_est)), filters)
                if pos_qty_s and (not pause_entries):
                    side_flat = "BUY" if float(post_amt_est) < 0 else "SELL"
                    cid_kind = f"{side_flat}_REDUCE_Q{pos_qty_s}_FLAT_TINY"
                    if run_id:
                        cid_kind += f"_RID{run_id}"
                    cid = _cid("qs_flat", plan_hash, sym, cid_kind)
                    pos_side = _position_side_for(dual_side_position, side=side_flat, reduce_only=True)
                    payload = {
                        "symbol": sym,
                        "side": side_flat,
                        "type": "MARKET",
                        "quantity": pos_qty_s,
                        "reduceOnly": True,
                        "newClientOrderId": cid,
                    }
                    if pos_side:
                        payload["positionSide"] = pos_side
                    ok_flat, res_flat = _safe_new_order(cli, output_dir, run_id, exec_mode, payload)
                    _append_jsonl(
                        Path(output_dir) / "executor_events.jsonl",
                        {
                            "ts_ms": _utc_ms(),
                            "run_id": run_id,
                            "mode": exec_mode,
                            "kind": "TINY_POSITION_FLAT_TESTNET",
                            "symbol": sym,
                            "cur_amt": float(post_amt_est),
                            "qty": pos_qty_s,
                            "clientOrderId": cid,
                            "order_ok": bool(ok_flat),
                            "result": res_flat if ok_flat else str(res_flat),
                        },
                    )
                    if ok_flat:
                        continue
                _append_jsonl(
                    Path(output_dir) / "executor_events.jsonl",
                    {
                        "ts_ms": _utc_ms(),
                        "run_id": run_id,
                        "mode": exec_mode,
                        "kind": "STOP_SKIP_TINY_TESTNET",
                        "symbol": sym,
                        "cur_amt": float(post_amt_est),
                        "reason": "stop_qty_too_small_skip_in_testnet",
                    },
                )
                continue
            stop_nonce = _utc_ms()
            stop_kind = f"{desired_stop_side}_STOP_{desired_stop_price_s}_CLOSEPOS_TS{stop_nonce}"
            if run_id:
                stop_kind += f"_RID{run_id}"
            stop_cid = _cid("qs_stopcp", plan_hash, sym, stop_kind)
            stop_pos_side = _position_side_for(dual_side_position, side=desired_stop_side, reduce_only=True)
            stop_payload = {
                "symbol": sym,
                "side": desired_stop_side,
                "type": "STOP_MARKET",
                "stopPrice": desired_stop_price_s,
                "closePosition": "true",
                "workingType": "CONTRACT_PRICE",
                "newClientOrderId": stop_cid,
            }
            if stop_pos_side:
                stop_payload["positionSide"] = stop_pos_side
            ok2, stop_res = _safe_new_order(cli, output_dir, run_id, exec_mode, stop_payload)
            _append_jsonl(
                Path(output_dir) / "executor_events.jsonl",
                {
                    "ts_ms": _utc_ms(),
                    "run_id": run_id,
                    "mode": exec_mode,
                    "kind": "STOP_SENT_CLOSEPOSITION",
                    "symbol": sym,
                    "stopPrice": desired_stop_price_s,
                    "side": desired_stop_side,
                    "clientOrderId": stop_cid,
                    "order_ok": ok2,
                    "result": stop_res,
                },
            )
            if ok2:
                continue
            if missing_stop_action == "HALT":
                _set_ops_pause(output_dir, True, reason=f"execute_plan_stop_qty_too_small:{sym}")
                pause_entries = True
                _append_jsonl(
                    Path(output_dir) / "executor_events.jsonl",
                    {
                        "ts_ms": _utc_ms(),
                        "run_id": run_id,
                        "mode": exec_mode,
                        "kind": "OPS_PAUSE_SET",
                        "pause_entries": True,
                        "reason": f"stop_qty_too_small:{sym}",
                    },
                )
                raise SystemExit(f"Stop qty too small for {sym} (HALT)")
            continue

        stop_orders = []
        for o in open_algo_orders or []:
            if not isinstance(o, dict):
                continue
            typ = str(o.get("type", "") or o.get("orderType", "") or "").upper()
            if typ not in {"STOP", "STOP_MARKET"}:
                continue
            if not bool(o.get("reduceOnly", False)):
                continue
            side = str(o.get("side", "") or "").upper()
            if side != desired_stop_side:
                continue
            stop_orders.append(o)

        stop_orders.sort(key=lambda x: _to_int(x.get("algoId", 0), 0))
        keep = stop_orders[0] if stop_orders else None
        extras = stop_orders[1:] if stop_orders and len(stop_orders) > 1 else []

        for o in extras:
            okc, resc = _safe_cancel_algo_order(
                cli,
                output_dir,
                run_id,
                exec_mode,
                algo_id=_to_int(o.get("algoId", 0), 0),
                client_algo_id=str(o.get("clientAlgoId", "") or "").strip() or None,
            )
            _append_jsonl(
                Path(output_dir) / "executor_events.jsonl",
                {
                    "ts_ms": _utc_ms(),
                    "run_id": run_id,
                    "mode": exec_mode,
                    "kind": "STOP_CANCELED_EXTRA",
                    "symbol": sym,
                    "algoId": _to_int(o.get("algoId", 0), 0),
                    "clientAlgoId": str(o.get("clientAlgoId", "") or "").strip(),
                    "ok": okc,
                    "result": resc,
                },
            )

        has_stop = bool(keep)
        need_replace = False
        if keep:
            cur_px = _to_float(keep.get("triggerPrice", keep.get("stopPrice", 0.0)), 0.0)
            cur_qty = _to_float(keep.get("quantity", 0.0), 0.0)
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
            stop_nonce = _utc_ms()
            stop_kind = f"{desired_stop_side}_STOP_{desired_stop_price_s}_Q{desired_stop_qty_s}_TS{stop_nonce}"
            if run_id:
                stop_kind += f"_RID{run_id}"
            stop_cid = _cid("qs_stop", plan_hash, sym, stop_kind)
            stop_pos_side = _position_side_for(dual_side_position, side=desired_stop_side, reduce_only=True)
            stop_payload = {
                "algoType": "CONDITIONAL",
                "symbol": sym,
                "side": desired_stop_side,
                "type": "STOP_MARKET",
                "triggerPrice": desired_stop_price_s,
                "quantity": desired_stop_qty_s,
                "reduceOnly": "true",
                "workingType": "CONTRACT_PRICE",
                "newOrderRespType": "RESULT",
                "clientAlgoId": stop_cid,
            }
            if stop_pos_side:
                stop_payload["positionSide"] = stop_pos_side
            ok2, stop_res = _safe_new_algo_order(
                cli,
                output_dir,
                run_id,
                exec_mode,
                stop_payload,
            )
            _append_jsonl(
                Path(output_dir) / "executor_events.jsonl",
                {
                    "ts_ms": _utc_ms(),
                    "run_id": run_id,
                    "mode": exec_mode,
                    "kind": "STOP_SENT",
                    "symbol": sym,
                    "triggerPrice": desired_stop_price_s,
                    "side": desired_stop_side,
                    "clientAlgoId": stop_cid,
                    "order_ok": ok2,
                    "result": stop_res,
                },
            )
            stop_dup_ok = False
            qres_dup: dict | str = ""
            if not ok2:
                msg = str(stop_res)
                if "-4116" in msg or "duplicated" in msg.lower():
                    okq, qres = _safe_query_algo_order(cli, output_dir, run_id, exec_mode, algo_id=None, client_algo_id=stop_cid)
                    qst = ""
                    dup_method = "QUERY_ALGO_ORDER"
                    if okq and isinstance(qres, dict):
                        qst = str(qres.get("algoStatus", "") or "").upper()
                        qres_dup = qres
                    stop_dup_ok = bool(okq and qst in {"NEW", "TRIGGERED"})
                    if not stop_dup_ok:
                        oko2, oo2 = _safe_open_algo_orders(cli, output_dir, run_id, exec_mode, symbol=sym, algo_type="CONDITIONAL")
                        found = None
                        found_st = ""
                        if oko2 and isinstance(oo2, list):
                            for o in oo2:
                                if not isinstance(o, dict):
                                    continue
                                if str(o.get("clientAlgoId", "") or "").strip() != stop_cid:
                                    continue
                                found_st = str(o.get("algoStatus", "") or "").upper()
                                if found_st in {"NEW", "TRIGGERED"}:
                                    found = o
                                    break
                        if found is not None:
                            stop_dup_ok = True
                            qres_dup = found
                            dup_method = "OPEN_ALGO_ORDERS_FALLBACK"
                            qst = found_st
                            okq = True
                            qres = found
                        if (not stop_dup_ok) and oko2 and isinstance(oo2, list):
                            found2 = _find_matching_stop_algo_order(oo2, desired_stop_side=desired_stop_side, desired_stop_price_s=desired_stop_price_s, tick=tick)
                            if isinstance(found2, dict):
                                stop_dup_ok = True
                                qres_dup = found2
                                dup_method = "OPEN_ALGO_ORDERS_MATCH_FALLBACK"
                                qst = str(found2.get("algoStatus", "") or "").upper()
                                okq = True
                                qres = found2
                    _append_jsonl(
                        Path(output_dir) / "executor_events.jsonl",
                        {
                            "ts_ms": _utc_ms(),
                            "run_id": run_id,
                            "mode": exec_mode,
                            "kind": "STOP_DUPLICATE_FOUND" if stop_dup_ok else "STOP_DUPLICATE_UNCONFIRMED",
                            "symbol": sym,
                            "clientAlgoId": stop_cid,
                            "ok": bool(okq),
                            "status": qst,
                            "method": dup_method,
                            "result": qres if bool(okq) else str(qres),
                        },
                    )
            if (not ok2) and (not stop_dup_ok):
                if missing_stop_action in {"ONLY_REDUCE", "HALT"}:
                    _set_ops_pause(output_dir, True, reason=f"execute_plan_missing_stop:{sym}:{stop_res}")
                    pause_entries = True
                    _append_jsonl(
                        Path(output_dir) / "executor_events.jsonl",
                        {
                            "ts_ms": _utc_ms(),
                            "run_id": run_id,
                            "mode": exec_mode,
                            "kind": "OPS_PAUSE_SET",
                            "pause_entries": True,
                            "reason": f"missing_stop:{sym}",
                        },
                    )
                if missing_stop_action == "HALT":
                    raise SystemExit(f"Missing STOP for {sym} (HALT): {stop_res}")
                continue

            confirmed = False
            okq = False
            qres: dict | str = ""
            qst = ""
            confirm_method = "QUERY_ALGO_ORDER"
            stop_cid_final = stop_cid
            algo_id_final = _to_int(stop_res.get("algoId", 0), 0) if (ok2 and isinstance(stop_res, dict)) else _to_int(qres_dup.get("algoId", 0), 0) if isinstance(qres_dup, dict) else 0
            for i in range(8):
                okq, qres = _safe_query_algo_order(cli, output_dir, run_id, exec_mode, algo_id=algo_id_final if algo_id_final > 0 else None, client_algo_id=stop_cid_final)
                qst = ""
                if okq and isinstance(qres, dict):
                    qst = str(qres.get("algoStatus", "") or "").upper()
                    if qst in {"NEW", "TRIGGERED"}:
                        confirmed = True
                        break
                if i < 7:
                    time.sleep(0.25 * (i + 1))

            if not confirmed:
                oko2, oo2 = _safe_open_algo_orders(cli, output_dir, run_id, exec_mode, symbol=sym, algo_type="CONDITIONAL")
                if oko2 and isinstance(oo2, list):
                    found = None
                    for o in oo2:
                        if not isinstance(o, dict):
                            continue
                        if str(o.get("clientAlgoId", "") or "").strip() == stop_cid_final:
                            found = o
                            break
                    if found is not None:
                        okq = True
                        qres = found
                        qst = str(found.get("algoStatus", "") or "").upper()
                        algo_id_final = _to_int(found.get("algoId", 0), 0)
                        confirmed = bool(qst in {"NEW", "TRIGGERED"})
                        confirm_method = "OPEN_ALGO_ORDERS"
                    if not confirmed:
                        found2 = _find_matching_stop_algo_order(oo2, desired_stop_side=desired_stop_side, desired_stop_price_s=desired_stop_price_s, tick=tick)
                        if isinstance(found2, dict):
                            okq = True
                            qres = found2
                            qst = str(found2.get("algoStatus", "") or "").upper()
                            algo_id_final = _to_int(found2.get("algoId", 0), 0)
                            stop_cid_final = str(found2.get("clientAlgoId", "") or "").strip() or stop_cid_final
                            confirmed = bool(qst in {"NEW", "TRIGGERED"})
                            confirm_method = "OPEN_ALGO_ORDERS_MATCH_FALLBACK"

            if (not confirmed) and missing_stop_action == "HALT":
                retry_nonce = _utc_ms()
                retry_kind = f"{desired_stop_side}_STOP_{desired_stop_price_s}_Q{desired_stop_qty_s}_RECREATE1_TS{retry_nonce}"
                if run_id:
                    retry_kind += f"_RID{run_id}"
                retry_cid = _cid("qs_stop2", plan_hash, sym, retry_kind)
                _append_jsonl(
                    Path(output_dir) / "executor_events.jsonl",
                    {
                        "ts_ms": _utc_ms(),
                        "run_id": run_id,
                        "mode": exec_mode,
                        "kind": "STOP_RECREATE_ATTEMPT",
                        "symbol": sym,
                        "prev_clientAlgoId": stop_cid_final,
                        "clientAlgoId": retry_cid,
                    },
                )
                retry_pos_side = _position_side_for(dual_side_position, side=desired_stop_side, reduce_only=True)
                retry_payload = {
                    "algoType": "CONDITIONAL",
                    "symbol": sym,
                    "side": desired_stop_side,
                    "type": "STOP_MARKET",
                    "triggerPrice": desired_stop_price_s,
                    "quantity": desired_stop_qty_s,
                    "reduceOnly": "true",
                    "workingType": "CONTRACT_PRICE",
                    "newOrderRespType": "RESULT",
                    "clientAlgoId": retry_cid,
                }
                if retry_pos_side:
                    retry_payload["positionSide"] = retry_pos_side
                okr, rres = _safe_new_algo_order(
                    cli,
                    output_dir,
                    run_id,
                    exec_mode,
                    retry_payload,
                )
                recreated_ok = False
                qst2 = ""
                qres2: dict | str = ""
                okq2 = False
                if okr and isinstance(rres, dict):
                    retry_aid = _to_int(rres.get("algoId", 0), 0)
                    for j in range(6):
                        okq2, qres2 = _safe_query_algo_order(cli, output_dir, run_id, exec_mode, algo_id=retry_aid if retry_aid > 0 else None, client_algo_id=retry_cid)
                        if okq2 and isinstance(qres2, dict):
                            qst2 = str(qres2.get("algoStatus", "") or "").upper()
                            if qst2 in {"NEW", "TRIGGERED"}:
                                recreated_ok = True
                                break
                        if j < 5:
                            time.sleep(0.25 * (j + 1))
                _append_jsonl(
                    Path(output_dir) / "executor_events.jsonl",
                    {
                        "ts_ms": _utc_ms(),
                        "run_id": run_id,
                        "mode": exec_mode,
                        "kind": "STOP_RECREATED_OK" if recreated_ok else "STOP_RECREATED_FAILED",
                        "symbol": sym,
                        "clientAlgoId": retry_cid,
                        "algoId": _to_int(rres.get("algoId", 0), 0) if isinstance(rres, dict) else 0,
                        "ok": okq2,
                        "status": qst2,
                        "result": qres2 if okq2 else str(qres2),
                    },
                )
                if recreated_ok:
                    confirmed = True
                    confirm_method = "RECREATED_QUERY"
                    stop_cid_final = retry_cid
                    algo_id_final = _to_int(rres.get("algoId", 0), 0) if isinstance(rres, dict) else 0
                    okq = okq2
                    qst = qst2
                    qres = qres2

            _append_jsonl(
                Path(output_dir) / "executor_events.jsonl",
                {
                    "ts_ms": _utc_ms(),
                    "run_id": run_id,
                    "mode": exec_mode,
                    "kind": "STOP_CONFIRMED" if confirmed else "STOP_CONFIRM_FAILED",
                    "symbol": sym,
                    "clientAlgoId": stop_cid_final,
                    "algoId": algo_id_final,
                    "ok": okq,
                    "status": qst,
                    "confirm_method": confirm_method,
                    "result": qres if okq else str(qres),
                },
            )
            if (not confirmed) and missing_stop_action == "HALT":
                _set_ops_pause(output_dir, True, reason=f"execute_plan_missing_stop_confirm_failed:{sym}:{qst}")
                pause_entries = True
                _append_jsonl(
                    Path(output_dir) / "executor_events.jsonl",
                    {
                        "ts_ms": _utc_ms(),
                        "run_id": run_id,
                        "mode": exec_mode,
                        "kind": "OPS_PAUSE_SET",
                        "pause_entries": True,
                        "reason": f"missing_stop_confirm_failed:{sym}",
                    },
                )
                raise SystemExit(f"Missing STOP for {sym} (HALT): confirm_failed status={qst} res={qres}")

            if keep and need_replace and confirmed:
                okc, resc = _safe_cancel_algo_order(
                    cli,
                    output_dir,
                    run_id,
                    exec_mode,
                    algo_id=_to_int(keep.get("algoId", 0), 0),
                    client_algo_id=str(keep.get("clientAlgoId", "") or "").strip() or None,
                )
                _append_jsonl(
                    Path(output_dir) / "executor_events.jsonl",
                    {
                        "ts_ms": _utc_ms(),
                        "run_id": run_id,
                        "mode": exec_mode,
                        "kind": "STOP_CANCELED_REPLACE",
                        "symbol": sym,
                        "algoId": _to_int(keep.get("algoId", 0), 0),
                        "clientAlgoId": str(keep.get("clientAlgoId", "") or "").strip(),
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
    allow_overwrite = _is_yes(os.environ.get("ALLOW_DRY_RUN_OVERWRITE", ""))
    if dry_run and not allow_overwrite:
        out_path = Path(output_dir) / "execute_plan_result_dry_run.json"
    else:
        out_path = Path(output_dir) / "execute_plan_result.json"
    out_path.write_text(
        json.dumps(
            {
                "ts_ms": _utc_ms(),
                "run_id": run_id,
                "producer": {
                    "id": str(os.environ.get("PRODUCER_ID", "") or "").strip() or None,
                    "run_id": str(os.environ.get("PRODUCER_RUN_ID", "") or "").strip() or None,
                },
                "mode": exec_mode,
                "dry_run": dry_run,
                "testnet": testnet,
                "plan_path": plan_path.as_posix(),
                "plan_hash": plan_hash,
                "limits": {
                    "risk_policy_path": str(Path(args.policy).resolve()).replace("\\", "/"),
                    "risk_policy_max_total_notional": _to_float(limits.get("max_total_notional", 0.0), 0.0),
                    "risk_policy_max_notional_per_symbol": _to_float(limits.get("max_notional_per_symbol", 0.0), 0.0),
                    "env_max_total_notional": env_max_total_notional,
                    "env_max_notional_per_symbol": env_max_notional_per_symbol,
                    "effective_max_total_notional": max_total_notional,
                    "effective_max_notional_per_symbol": max_notional_per_symbol,
                    "effective_max_total_notional_source": max_total_notional_source,
                },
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

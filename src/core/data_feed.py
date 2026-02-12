from __future__ import annotations

import os
import time
import json
from pathlib import Path
from typing import List

from binance.um_futures import UMFutures

from src.core.models import MarketData


def _to_um_symbol(symbol: str) -> str:
    s = str(symbol).replace("-", "").replace("_", "").replace("/", "")
    special = {
        "MATICUSDT": "POLUSDT",
        "SHIBUSDT": "1000SHIBUSDT",
        "PEPEUSDT": "1000PEPEUSDT",
        "FLOKIUSDT": "1000FLOKIUSDT",
        "BONKUSDT": "1000BONKUSDT",
        "SATSUSDT": "1000SATSUSDT",
    }
    if s in special:
        return special[s]
    if s.endswith("USDT"):
        return s
    if s.endswith("USD"):
        return s
    return s


def _interval_ms(interval: str) -> int:
    s = str(interval or "").strip().lower()
    if not s:
        return 60 * 60 * 1000
    try:
        if s.endswith("m"):
            return int(float(s[:-1]) * 60 * 1000)
        if s.endswith("h"):
            return int(float(s[:-1]) * 60 * 60 * 1000)
        if s.endswith("d"):
            return int(float(s[:-1]) * 24 * 60 * 60 * 1000)
    except Exception:
        return 60 * 60 * 1000
    return 60 * 60 * 1000


def _is_yes(v: str) -> bool:
    return str(v or "").strip() in {"1", "true", "True", "YES", "yes", "Y", "y"}


def _safe_name(s: str) -> str:
    out = []
    for ch in str(s or ""):
        if ch.isalnum() or ch in {"_", "-", "."}:
            out.append(ch)
        else:
            out.append("_")
    return "".join(out) or "x"


def _cache_root() -> Path:
    p = str(os.environ.get("BINANCE_DATA_CACHE_DIR", "") or "").strip()
    if p:
        return Path(p).resolve()
    return (Path(__file__).resolve().parents[2] / "temp_debug" / "binance_data_cache").resolve()


def _cache_path(um_symbol: str, interval: str, days: int) -> Path:
    root = _cache_root()
    root.mkdir(parents=True, exist_ok=True)
    name = f"{_safe_name(um_symbol)}_{_safe_name(interval)}_{int(days)}d.json"
    return root / name


def _slice_market_data_by_days(data: List[MarketData], days: int) -> List[MarketData]:
    if not data:
        return []
    try:
        end_ts = max(int(md.timestamp) for md in data)
    except Exception:
        return data
    start_ts = int(end_ts - int(days) * 24 * 3600 * 1000)
    out = [md for md in data if int(md.timestamp) >= start_ts and int(md.timestamp) <= int(end_ts)]
    out.sort(key=lambda md: int(md.timestamp))
    return out


def _load_cached_market_data_best_effort(um_symbol: str, interval: str, days: int) -> List[MarketData]:
    exact = _cache_path(um_symbol, interval, int(days))
    data = _load_cached_market_data(exact)
    if data:
        return data
    root = _cache_root()
    pat = f"{_safe_name(um_symbol)}_{_safe_name(interval)}_*d.json"
    candidates = sorted(root.glob(pat), key=lambda p: p.stat().st_mtime, reverse=True)
    best_path: Path | None = None
    best_days: int | None = None
    for p in candidates:
        stem = str(p.stem or "")
        parts = [x for x in stem.split("_") if x]
        if not parts:
            continue
        last = parts[-1]
        if not last.endswith("d"):
            continue
        try:
            file_days = int(last[:-1])
        except Exception:
            continue
        if file_days < int(days):
            continue
        if best_days is None or file_days < best_days:
            best_days = file_days
            best_path = p
    if best_path is None:
        return []
    data = _load_cached_market_data(best_path)
    return _slice_market_data_by_days(data, int(days))


def _load_cached_market_data(path: Path) -> List[MarketData]:
    if not path.exists():
        return []
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    xs = obj.get("data", []) if isinstance(obj, dict) else []
    if not isinstance(xs, list):
        return []
    out: List[MarketData] = []
    for it in xs:
        if not isinstance(it, dict):
            continue
        try:
            out.append(
                MarketData(
                    timestamp=int(it.get("timestamp", 0) or 0),
                    symbol=str(it.get("symbol", "") or ""),
                    spot_price=float(it.get("spot_price", 0.0) or 0.0),
                    perp_price=float(it.get("perp_price", 0.0) or 0.0),
                    perp_high=float(it.get("perp_high", 0.0) or 0.0),
                    perp_low=float(it.get("perp_low", 0.0) or 0.0),
                    perp_close=float(it.get("perp_close", 0.0) or 0.0),
                    funding_rate=float(it.get("funding_rate", 0.0) or 0.0),
                )
            )
        except Exception:
            continue
    return out


def _write_cached_market_data(path: Path, data: List[MarketData]) -> None:
    try:
        payload = {"ts_ms": int(time.time() * 1000), "data": [md.__dict__ for md in data]}
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except Exception:
        return


def _default_base_urls() -> list[str]:
    raw = str(os.environ.get("BINANCE_FAPI_BASE_URLS", "") or "").strip()
    if raw:
        xs = [x.strip() for x in raw.split(",") if x.strip()]
        return xs if xs else ["https://fapi.binance.com"]
    return ["https://fapi.binance.com", "https://fapi1.binance.com", "https://fapi2.binance.com", "https://fapi3.binance.com"]


class BinanceDataFeed:
    def __init__(self):
        try:
            timeout = float(os.environ.get("BINANCE_HTTP_TIMEOUT", "10") or "10")
        except Exception:
            timeout = 10.0
        self.clients: list[UMFutures] = []
        for base_url in _default_base_urls():
            try:
                c = UMFutures(timeout=timeout, base_url=base_url)
                if not _is_yes(os.environ.get("BINANCE_TRUST_ENV", "")):
                    c.session.trust_env = False
                self.clients.append(c)
            except Exception:
                continue
        if not self.clients:
            self.clients = [UMFutures(timeout=timeout)]
        self.client = self.clients[0]

    def fetch_history_sdk(self, symbol: str, days: int = 90, interval: str = "1h") -> List[MarketData]:
        um = _to_um_symbol(symbol)
        if _is_yes(os.environ.get("BINANCE_OFFLINE", "")):
            return _load_cached_market_data_best_effort(um, interval, int(days))
        cache_path = _cache_path(um, interval, int(days))

        end_time = int(time.time() * 1000)
        start_time = end_time - int(int(days) * 24 * 3600 * 1000)
        max_limit = 1500
        step_ms = max(1, _interval_ms(interval))

        try:
            retries = int(str(os.environ.get("BINANCE_HTTP_RETRIES", "2") or "2").strip() or "2")
        except Exception:
            retries = 2
        retries = max(0, int(retries))

        clients: list = []
        try:
            if getattr(self, "client", None) is not None:
                clients.append(self.client)
        except Exception:
            pass
        try:
            for c in getattr(self, "clients", []) or []:
                if c is None:
                    continue
                if c not in clients:
                    clients.append(c)
        except Exception:
            pass
        if not clients:
            clients = self.clients

        pages: list[list] = []
        for client in clients:
            pages = []
            cursor = int(start_time)
            last_ts: int | None = None
            for _ in range(64):
                kl = None
                for a in range(retries + 1):
                    try:
                        kl = client.klines(symbol=um, interval=interval, startTime=cursor, endTime=end_time, limit=max_limit)
                        break
                    except Exception:
                        if a < retries:
                            time.sleep(0.2 * (a + 1))
                        continue
                if not kl:
                    break
                pages.append(kl)
                try:
                    tail_ts = int(kl[-1][0])
                except Exception:
                    break
                if last_ts is not None and tail_ts <= last_ts:
                    break
                last_ts = tail_ts
                cursor = int(tail_ts + step_ms)
                if cursor >= int(end_time):
                    break
                if len(kl) < max_limit:
                    break
            if pages:
                break

        if not pages:
            cached = _load_cached_market_data(cache_path)
            return cached

        flat = [k for page in pages for k in (page or [])]
        flat.sort(key=lambda x: int(x[0]) if isinstance(x, (list, tuple)) and x else 0)
        uniq: list[list] = []
        seen: set[int] = set()
        for k in flat:
            try:
                ts = int(k[0])
            except Exception:
                continue
            if ts in seen:
                continue
            seen.add(ts)
            uniq.append(k)
        kl = uniq
        basis_bps = float(os.environ.get("BASIS_BPS", "0") or 0.0)
        disable_funding = os.environ.get("DISABLE_FUNDING", "0").strip() in {"1", "true", "True", "YES", "yes"}
        funding_by_ts: dict[int, dict] = {}
        if not disable_funding:
            try:
                fr = clients[0].funding_rate(symbol=um, startTime=start_time, endTime=end_time, limit=1000)
            except Exception:
                fr = []
            for r in fr or []:
                try:
                    ts = int(r.get("fundingTime"))
                    rate = float(r.get("fundingRate"))
                    mp = float(r.get("markPrice", 0.0) or 0.0)
                except Exception:
                    continue
                funding_by_ts[ts] = {"rate": rate, "mark": mp}
        out: List[MarketData] = []
        for k in kl or []:
            try:
                ts = int(k[0])
                high = float(k[2])
                low = float(k[3])
                close = float(k[4])
            except Exception:
                continue
            funding = funding_by_ts.get(ts)
            perp = float(funding.get("mark") or close) if funding else close
            frate = float(funding.get("rate") or 0.0) if funding else 0.0
            spot = perp / (1.0 + (basis_bps / 10000.0)) if basis_bps != 0 else perp
            out.append(
                MarketData(
                    timestamp=ts,
                    symbol=symbol,
                    spot_price=float(spot),
                    perp_price=float(perp),
                    perp_high=float(high),
                    perp_low=float(low),
                    perp_close=float(close),
                    funding_rate=float(frate),
                )
            )
        if out:
            _write_cached_market_data(cache_path, out)
        return out

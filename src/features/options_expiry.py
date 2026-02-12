from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class OptionsExpiryFeature:
    ts_ms: int
    symbol: str
    product_type: str
    nearest_expiry_ts_ms: int
    hours_to_expiry: float
    in_window: bool
    is_expiry_day: bool
    expiry_label: str


@dataclass(frozen=True)
class ExpiryEvent:
    ts_ms: int
    label: str
    products: tuple[str, ...]


def _product_type_from_symbol(symbol: str) -> str:
    s = str(symbol or "").upper()
    if "/" in s:
        base = s.split("/", 1)[0]
    else:
        base = s.replace("USDT", "").replace("USD", "")
    if "BTC" in base:
        return "BTC"
    if "ETH" in base:
        return "ETH"
    return "OTHER"


def _load_calendar(path: Path) -> list[ExpiryEvent]:
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        obj = {}
    events = obj.get("events", []) if isinstance(obj, dict) else []
    out: list[ExpiryEvent] = []
    for it in events:
        if not isinstance(it, dict):
            continue
        ts = int(it.get("ts_ms", 0) or 0)
        if ts <= 0:
            continue
        label = str(it.get("label", "") or "").strip() or str(ts)
        prods = it.get("products", [])
        if not isinstance(prods, list):
            prods = []
        ps = tuple(sorted({str(p).upper().strip() for p in prods if str(p).strip()}))
        out.append(ExpiryEvent(ts_ms=ts, label=label, products=ps))
    out.sort(key=lambda x: int(x.ts_ms))
    return out


class OptionsExpiryFeatureComputer:
    def __init__(self, calendar_path: str, *, window_hours: float = 48.0):
        self.calendar_path = str(calendar_path)
        self.window_hours = float(window_hours)
        self._events = _load_calendar(Path(self.calendar_path).resolve())

    def update(self, symbol: str, ts_ms: int) -> OptionsExpiryFeature:
        sym = str(symbol or "").strip()
        t = int(ts_ms)
        prod = _product_type_from_symbol(sym)

        best: ExpiryEvent | None = None
        best_abs_h = None
        for e in self._events:
            if e.products and ("ALL" not in e.products) and (prod not in e.products):
                continue
            h = (int(e.ts_ms) - t) / 3600_000.0
            ah = abs(float(h))
            if best_abs_h is None or ah < float(best_abs_h):
                best_abs_h = ah
                best = e

        if best is None:
            return OptionsExpiryFeature(
                ts_ms=t,
                symbol=sym,
                product_type=prod,
                nearest_expiry_ts_ms=0,
                hours_to_expiry=-1.0,
                in_window=False,
                is_expiry_day=False,
                expiry_label="",
            )

        hours_to = (int(best.ts_ms) - t) / 3600_000.0
        in_window = abs(float(hours_to)) <= float(self.window_hours)
        day_ms = 24 * 3600_000
        is_day = (int(t) // int(day_ms)) == (int(best.ts_ms) // int(day_ms))
        return OptionsExpiryFeature(
            ts_ms=t,
            symbol=sym,
            product_type=prod,
            nearest_expiry_ts_ms=int(best.ts_ms),
            hours_to_expiry=float(hours_to),
            in_window=bool(in_window),
            is_expiry_day=bool(is_day),
            expiry_label=str(best.label),
        )


from __future__ import annotations

import os
import time
from typing import List

from binance.um_futures import UMFutures

from src.core.models import MarketData


def _to_um_symbol(symbol: str) -> str:
    s = str(symbol).replace("-", "").replace("_", "").replace("/", "")
    if s.endswith("USDT"):
        return s
    if s.endswith("USD"):
        return s
    return s


class BinanceDataFeed:
    def __init__(self):
        self.client = UMFutures()

    def fetch_history_sdk(self, symbol: str, days: int = 90, interval: str = "1h") -> List[MarketData]:
        um = _to_um_symbol(symbol)
        limit = min(int(days * 24), 1500)
        end_time = int(time.time() * 1000)
        start_time = end_time - int(days * 24 * 3600 * 1000)
        kl = self.client.klines(symbol=um, interval=interval, startTime=start_time, endTime=end_time, limit=limit)
        basis_bps = float(os.environ.get("BASIS_BPS", "0") or 0.0)
        disable_funding = os.environ.get("DISABLE_FUNDING", "0").strip() in {"1", "true", "True", "YES", "yes"}
        funding_by_ts: dict[int, dict] = {}
        if not disable_funding:
            try:
                fr = self.client.funding_rate(symbol=um, startTime=start_time, endTime=end_time, limit=1000)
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
                close = float(k[4])
            except Exception:
                continue
            funding = funding_by_ts.get(ts)
            perp = float(funding.get("mark") or close) if funding else close
            frate = float(funding.get("rate") or 0.0) if funding else 0.0
            spot = perp / (1.0 + (basis_bps / 10000.0)) if basis_bps != 0 else perp
            out.append(MarketData(timestamp=ts, symbol=symbol, spot_price=float(spot), perp_price=float(perp), funding_rate=float(frate)))
        return out

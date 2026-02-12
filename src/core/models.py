from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class InstrumentType(str, Enum):
    SPOT = "SPOT"
    PERP = "PERP"


class Side(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


@dataclass(frozen=True)
class MarketData:
    timestamp: int
    symbol: str
    spot_price: float
    perp_price: float
    perp_high: float = 0.0
    perp_low: float = 0.0
    perp_close: float = 0.0
    funding_rate: float = 0.0


@dataclass
class Position:
    symbol: str
    instrument_type: InstrumentType
    qty: float
    entry_price: float


@dataclass
class Trade:
    trade_id: str
    symbol: str
    instrument_type: InstrumentType
    side: Side
    qty: float
    price: float
    fee: float
    timestamp: int
    is_maker: bool = False
    slippage_bps: float = 0.0


@dataclass(frozen=True)
class PnLComponent:
    timestamp: int
    symbol: str
    equity: float
    unrealized_pnl: float
    basis_impact: float = 0.0


@dataclass(frozen=True)
class TargetPosition:
    symbol: str
    target_spot_qty: float
    target_perp_qty: float

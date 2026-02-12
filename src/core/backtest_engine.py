from __future__ import annotations

import hashlib
from typing import Dict, List, Optional

from src.core.models import InstrumentType, MarketData, Position, Side, TargetPosition, Trade, PnLComponent
from src.reporting.accountant import Accountant
from src.strategies.base import BaseStrategy


def _sign(x: float) -> int:
    if x > 0:
        return 1
    if x < 0:
        return -1
    return 0


class BacktestEngine:
    def __init__(
        self,
        strategy: BaseStrategy,
        initial_cash: float = 10000.0,
        dynamic_execution: bool = False,
        maker_fill_ratio: float = 0.6,
        base_maker_fill_ratio: float = 0.8,
        vol_ema_alpha: float = 0.05,
        vol_to_maker_k: float = 50.0,
        maker_slippage_bps: float = 0.5,
        taker_slippage_bps: float = 2.0,
        maker_slippage_vol_mult: float = 0.1,
        taker_slippage_vol_mult: float = 0.3,
        maker_slippage_bps_cap: float = 1.0,
        taker_slippage_bps_cap: float = 3.0,
        fee_bps_add: float = 0.0,
        slippage_bps_add: float = 0.0,
        execution_seed: str = "seed",
        rebalance_deadband_bps: float = 30.0,
        min_notional_diff: float = 5.0,
        stop_bps_sim: float = 0.0,
    ):
        self.strategy = strategy
        self.accountant = Accountant(initial_equity=float(initial_cash))
        self.current_positions: Dict[str, Position] = {}
        self.cash = float(initial_cash)

        self.dynamic_execution = bool(dynamic_execution)
        self.maker_fill_ratio = float(maker_fill_ratio)
        self.base_maker_fill_ratio = float(base_maker_fill_ratio)
        self.vol_ema_alpha = float(vol_ema_alpha)
        self.vol_to_maker_k = float(vol_to_maker_k)
        self.execution_seed = str(execution_seed)
        self.rebalance_deadband_bps = float(rebalance_deadband_bps)
        self.min_notional_diff = float(min_notional_diff)
        self.stop_bps_sim = float(stop_bps_sim or 0.0)
        self.stop_events: list[dict] = []

        self.maker_slippage_bps = float(maker_slippage_bps)
        self.taker_slippage_bps = float(taker_slippage_bps)
        self.maker_slippage_vol_mult = float(maker_slippage_vol_mult)
        self.taker_slippage_vol_mult = float(taker_slippage_vol_mult)
        self.maker_slippage_bps_cap = float(maker_slippage_bps_cap)
        self.taker_slippage_bps_cap = float(taker_slippage_bps_cap)

        fee_add = float(fee_bps_add) / 10000.0
        slip_add = float(slippage_bps_add)
        self.taker_fee_rate = 0.0004 + fee_add
        self.maker_fee_rate = 0.0002 + fee_add
        self.maker_slippage_bps = float(self.maker_slippage_bps) + slip_add
        self.taker_slippage_bps = float(self.taker_slippage_bps) + slip_add

        self._prev_price: Optional[float] = None
        self._vol_ema: float = 0.0

    def run(self, market_data_list: List[MarketData]):
        for data in market_data_list:
            self._update_vol(data.perp_price)
            self._apply_stop_sim(data)
            self._settle_funding(data)
            self._snapshot_pnl(data)
            target = self.strategy.on_market_data(data, self.current_positions)
            if target:
                self._execute_target(target, data)

    def _apply_stop_sim(self, data: MarketData):
        bps = float(self.stop_bps_sim or 0.0)
        if bps <= 0:
            return
        symbol = str(data.symbol)
        key = f"{symbol}_{InstrumentType.PERP.value}"
        pos = self.current_positions.get(key)
        if not pos:
            return
        qty = float(pos.qty)
        if abs(qty) < 1e-9:
            return
        entry = float(pos.entry_price)
        if entry <= 0:
            return
        ts = int(data.timestamp)
        hi = float(data.perp_high or 0.0) if float(data.perp_high or 0.0) > 0 else float(data.perp_price)
        lo = float(data.perp_low or 0.0) if float(data.perp_low or 0.0) > 0 else float(data.perp_price)

        if qty < 0:
            stop_px = entry * (1.0 + bps / 10000.0)
            if hi >= stop_px:
                self._rebalance_leg(symbol, InstrumentType.PERP, 0.0, float(stop_px), ts)
                self.stop_events.append(
                    {
                        "ts_ms": int(ts),
                        "symbol": symbol,
                        "side": "BUY",
                        "qty_before": float(qty),
                        "entry_price": float(entry),
                        "stop_price": float(stop_px),
                        "perp_high": float(hi),
                        "perp_low": float(lo),
                    }
                )
        else:
            stop_px = entry * (1.0 - bps / 10000.0)
            if lo <= stop_px:
                self._rebalance_leg(symbol, InstrumentType.PERP, 0.0, float(stop_px), ts)
                self.stop_events.append(
                    {
                        "ts_ms": int(ts),
                        "symbol": symbol,
                        "side": "SELL",
                        "qty_before": float(qty),
                        "entry_price": float(entry),
                        "stop_price": float(stop_px),
                        "perp_high": float(hi),
                        "perp_low": float(lo),
                    }
                )

    def _update_vol(self, price: float):
        p = float(price)
        if self._prev_price is None or self._prev_price <= 0:
            self._prev_price = p
            return
        r = abs((p - self._prev_price) / self._prev_price)
        self._vol_ema = (self.vol_ema_alpha * r) + ((1.0 - self.vol_ema_alpha) * self._vol_ema)
        self._prev_price = p

    def _maker_prob(self) -> float:
        if not self.dynamic_execution:
            return max(0.0, min(1.0, self.maker_fill_ratio))
        mp = float(self.base_maker_fill_ratio) - (float(self._vol_ema) * float(self.vol_to_maker_k))
        return max(0.0, min(1.0, mp))

    def _rand01(self, key: str) -> float:
        h = hashlib.md5((self.execution_seed + "|" + key).encode("utf-8")).hexdigest()
        return int(h[:8], 16) / float(0xFFFFFFFF)

    def _snapshot_pnl(self, data: MarketData):
        spot_pos = self.current_positions.get(f"{data.symbol}_{InstrumentType.SPOT.value}")
        perp_pos = self.current_positions.get(f"{data.symbol}_{InstrumentType.PERP.value}")

        spot_u = (spot_pos.qty * (float(data.spot_price) - float(spot_pos.entry_price))) if spot_pos else 0.0
        perp_u = (perp_pos.qty * (float(data.perp_price) - float(perp_pos.entry_price))) if perp_pos else 0.0
        unreal = float(spot_u + perp_u)
        spot_val = (float(spot_pos.qty) * float(data.spot_price)) if spot_pos else 0.0
        equity = float(self.cash + spot_val + perp_u)
        self.accountant.record_snapshot(PnLComponent(timestamp=int(data.timestamp), symbol=str(data.symbol), equity=equity, unrealized_pnl=unreal, basis_impact=unreal))

    def _settle_funding(self, data: MarketData):
        perp_pos = self.current_positions.get(f"{data.symbol}_{InstrumentType.PERP.value}")
        if perp_pos and perp_pos.qty != 0:
            position_value = float(perp_pos.qty) * float(data.perp_price)
            funding_amount = -1.0 * position_value * float(data.funding_rate or 0.0)
            self.cash += float(funding_amount)
            self.accountant.record_funding(int(data.timestamp), str(data.symbol), float(funding_amount))

    def _execute_target(self, target: TargetPosition, data: MarketData):
        symbol = str(data.symbol)
        ts = int(data.timestamp)
        spot_key = f"{symbol}_{InstrumentType.SPOT.value}"
        perp_key = f"{symbol}_{InstrumentType.PERP.value}"
        spot_pos = self.current_positions.get(spot_key)
        perp_pos = self.current_positions.get(perp_key)
        current_spot_qty = float(spot_pos.qty) if spot_pos else 0.0
        current_perp_qty = float(perp_pos.qty) if perp_pos else 0.0
        target_spot_qty = float(target.target_spot_qty)
        target_perp_qty = float(target.target_perp_qty)
        diff_spot = target_spot_qty - current_spot_qty
        diff_perp = target_perp_qty - current_perp_qty
        if abs(diff_spot) < 1e-9 and abs(diff_perp) < 1e-9:
            return

        cur_notional = abs(current_spot_qty * float(data.spot_price)) + abs(current_perp_qty * float(data.perp_price))
        tgt_notional = abs(target_spot_qty * float(data.spot_price)) + abs(target_perp_qty * float(data.perp_price))
        anchor = max(cur_notional, tgt_notional)
        threshold = max(float(self.min_notional_diff), float(anchor) * float(self.rebalance_deadband_bps) / 10000.0)
        if threshold > 0:
            trade_notional = abs(diff_spot * float(data.spot_price)) + abs(diff_perp * float(data.perp_price))
            if trade_notional < threshold:
                return

        self._rebalance_leg(symbol, InstrumentType.SPOT, target_spot_qty, float(data.spot_price), ts)
        self._rebalance_leg(symbol, InstrumentType.PERP, target_perp_qty, float(data.perp_price), ts)

    def _rebalance_leg(self, symbol: str, instr_type: InstrumentType, target_qty: float, mark_price: float, ts: int):
        key = f"{symbol}_{instr_type.value}"
        pos = self.current_positions.get(key)
        current_qty = float(pos.qty) if pos else 0.0
        diff = float(target_qty) - current_qty
        if abs(diff) < 1e-9:
            return

        mp = self._maker_prob()
        is_maker = self._rand01(f"{ts}|{symbol}|{instr_type.value}|{diff}") < mp
        base_slip = self.maker_slippage_bps if is_maker else self.taker_slippage_bps
        vol_mult = self.maker_slippage_vol_mult if is_maker else self.taker_slippage_vol_mult
        cap = self.maker_slippage_bps_cap if is_maker else self.taker_slippage_bps_cap
        slippage_bps = min(float(base_slip) * (1.0 + float(self._vol_ema) * float(vol_mult)), float(cap))

        side = Side.BUY if diff > 0 else Side.SELL
        px = float(mark_price) * (1.0 + (slippage_bps / 10000.0) * (1.0 if side == Side.BUY else -1.0))
        fee_rate = self.maker_fee_rate if is_maker else self.taker_fee_rate
        trade_value = abs(float(diff) * float(px))
        fee = trade_value * float(fee_rate)
        self.cash -= float(fee)
        if instr_type == InstrumentType.SPOT:
            self.cash -= float(diff) * float(px)

        realized = 0.0
        if instr_type == InstrumentType.PERP and pos and current_qty != 0 and _sign(current_qty) != _sign(current_qty + diff):
            closed_qty = abs(current_qty)
            sign_pos = _sign(current_qty)
            realized = float(closed_qty) * (float(px) - float(pos.entry_price)) * float(sign_pos)
            self.cash += float(realized)
            new_qty = current_qty + diff
            if abs(new_qty) < 1e-9:
                self.current_positions.pop(key, None)
            else:
                self.current_positions[key] = Position(symbol=symbol, instrument_type=instr_type, qty=float(new_qty), entry_price=float(px))
        else:
            new_qty = current_qty + diff
            if abs(new_qty) < 1e-9:
                self.current_positions.pop(key, None)
            else:
                if pos and _sign(current_qty) == _sign(new_qty) and abs(new_qty) > abs(current_qty) and abs(current_qty) > 1e-9:
                    add_qty = abs(diff)
                    total_qty = abs(new_qty)
                    entry = ((abs(current_qty) * float(pos.entry_price)) + (add_qty * float(px))) / total_qty
                    self.current_positions[key] = Position(symbol=symbol, instrument_type=instr_type, qty=float(new_qty), entry_price=float(entry))
                else:
                    self.current_positions[key] = Position(symbol=symbol, instrument_type=instr_type, qty=float(new_qty), entry_price=float(px))

        trade = Trade(
            trade_id=f"T_{ts}_{instr_type.value}_{len(self.accountant.trades)}",
            symbol=symbol,
            instrument_type=instr_type,
            side=side,
            qty=float(diff),
            price=float(px),
            fee=float(fee),
            timestamp=int(ts),
            is_maker=bool(is_maker),
            slippage_bps=float(slippage_bps),
        )
        self.accountant.record_trade(trade)

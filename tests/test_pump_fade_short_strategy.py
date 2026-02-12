from src.core.models import MarketData, Position, InstrumentType
from src.strategies.pump_fade_short import PumpFadeShortConfig, PumpFadeShortStrategy


def test_pump_fade_short_strategy_enters_and_exits():
    cfg = PumpFadeShortConfig(
        symbol="TEST/USDT",
        pump_lookback=4,
        pump_return_threshold=0.2,
        fade_drawdown_threshold=0.1,
        recency_bars=10,
        score_threshold=50.0,
        hold_bars=3,
        max_capital=10000.0,
        leverage=1.0,
        cooldown_bars=1,
    )
    s = PumpFadeShortStrategy(cfg)
    prices = [100, 110, 120, 130, 125, 118, 115, 114, 113]
    highs = [p * 1.02 for p in prices]
    positions = {}
    entered = False
    exited = False
    cur_qty = 0.0
    for i, p in enumerate(prices):
        md = MarketData(timestamp=1_000_000 + i * 3600_000, symbol="TEST/USDT", spot_price=p, perp_price=p, perp_high=highs[i], perp_low=p * 0.98, perp_close=p, funding_rate=0.0)
        if abs(cur_qty) > 1e-9:
            positions = {"TEST/USDT_PERP": Position(symbol="TEST/USDT", instrument_type=InstrumentType.PERP, qty=cur_qty, entry_price=p)}
        else:
            positions = {}
        tp = s.on_market_data(md, positions)
        if tp is not None:
            cur_qty = float(tp.target_perp_qty)
            if cur_qty < 0:
                entered = True
            if cur_qty == 0 and entered:
                exited = True
    assert entered is True
    assert exited is True


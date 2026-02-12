def test_universe_rank_symbol_sanitize_rejects_non_um_symbols():
    import run_universe_rank as m

    assert m._is_valid_um_symbol("BTCUSDT") is True
    assert m._is_valid_um_symbol("1000PEPEUSDT") is True
    assert m._is_valid_um_symbol("BTC/USDT") is False
    assert m._is_valid_um_symbol("我踏马来了/USDT") is False
    assert m._is_valid_um_symbol("") is False


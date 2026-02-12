import os


def test_short_only_guard_blocks_buy_open(monkeypatch):
    monkeypatch.setenv("SHORT_ONLY_ENFORCE", "1")
    from tools.execute_plan import _short_only_guard_payload

    ok, msg = _short_only_guard_payload({"side": "BUY"})
    assert ok is False
    assert "SHORT_ONLY_VIOLATION" in msg


def test_short_only_guard_allows_buy_reduce_only(monkeypatch):
    monkeypatch.setenv("SHORT_ONLY_ENFORCE", "1")
    from tools.execute_plan import _short_only_guard_payload

    ok, msg = _short_only_guard_payload({"side": "BUY", "reduceOnly": True})
    assert ok is True
    assert msg == ""


def test_short_only_guard_allows_buy_close_position(monkeypatch):
    monkeypatch.setenv("SHORT_ONLY_ENFORCE", "1")
    from tools.execute_plan import _short_only_guard_payload

    ok, msg = _short_only_guard_payload({"side": "BUY", "closePosition": "true"})
    assert ok is True
    assert msg == ""


def test_decide_adjust_short_only_open_more_short(monkeypatch):
    monkeypatch.setenv("SHORT_ONLY_ENFORCE", "1")
    from tools.execute_plan import _decide_adjust_short_only, _short_only_desired_amt

    mark = 100.0
    target_notional = 200.0
    desired_amt = _short_only_desired_amt(target_notional, mark)
    assert desired_amt == -2.0

    delta_qty, delta_notional, side, reduce_only = _decide_adjust_short_only(amt=-1.0, mark=mark, target_notional=target_notional)
    assert delta_qty == -1.0
    assert delta_notional == -100.0
    assert side == "SELL"
    assert reduce_only is False


def test_decide_adjust_short_only_reduce_short(monkeypatch):
    monkeypatch.setenv("SHORT_ONLY_ENFORCE", "1")
    from tools.execute_plan import _decide_adjust_short_only

    delta_qty, delta_notional, side, reduce_only = _decide_adjust_short_only(amt=-3.0, mark=100.0, target_notional=200.0)
    assert delta_qty == 1.0
    assert delta_notional == 100.0
    assert side == "BUY"
    assert reduce_only is True


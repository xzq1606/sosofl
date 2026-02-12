from tools.pump_fade_gridsearch import _is_train, _split_floats, _split_ints


def test_split_floats():
    assert _split_floats("0.1,0.2") == [0.1, 0.2]


def test_split_ints():
    assert _split_ints("6,12") == [6, 12]


def test_is_train_split():
    assert _is_train(0, 10, 0.7) is True
    assert _is_train(6, 10, 0.7) is True
    assert _is_train(7, 10, 0.7) is False

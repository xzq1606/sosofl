from tools.top_digit_profitability_report import _digit_bucket, _zscore


def test_digit_bucket_mod_100():
    assert _digit_bucket(101.23, 0.01, 100) == 23
    assert _digit_bucket(101.0, 0.1, 100) == 10


def test_zscore_basic():
    assert _zscore(0.2, 0.2, 100) == 0.0


import os
import tempfile
from pathlib import Path

import pandas as pd


def test_pump_fade_signal_merge_loads_and_maps_columns():
    import run_universe_rank as ur

    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "sig.csv"
        p.write_text(
            "\n".join(
                [
                    "symbol,interval,days,bars,events_count,short_forward_return_mean,short_forward_return_median,short_forward_return_sharpe,short_forward_return_win_rate",
                    "ADA/USDT,4h,365,100,2,0.01,0.01,0.5,0.6",
                ]
            ),
            encoding="utf-8",
        )
        env0 = dict(os.environ)
        try:
            os.environ["PUMP_FADE_SIGNAL_CSV"] = str(p)
            sig = ur._load_pump_fade_signal_df()
        finally:
            os.environ.clear()
            os.environ.update(env0)

    assert sig is not None
    assert isinstance(sig, pd.DataFrame)
    assert list(sig.columns) == [
        "Symbol",
        "PumpFadeEvents",
        "PumpFadeShortMean",
        "PumpFadeShortMedian",
        "PumpFadeShortSharpe",
        "PumpFadeShortWinRate",
    ]
    assert sig.iloc[0]["Symbol"] == "ADA/USDT"
    assert int(sig.iloc[0]["PumpFadeEvents"]) == 2


def test_pump_fade_autorun_skips_when_existing_csv_provided():
    import run_universe_rank as ur

    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "sig.csv"
        p.write_text(
            "\n".join(
                [
                    "symbol,interval,days,bars,events_count,short_forward_return_mean,short_forward_return_median,short_forward_return_sharpe,short_forward_return_win_rate",
                    "ADA/USDT,4h,365,100,2,0.01,0.01,0.5,0.6",
                ]
            ),
            encoding="utf-8",
        )
        env0 = dict(os.environ)
        try:
            os.environ["PUMP_FADE_AUTORUN"] = "1"
            os.environ["PUMP_FADE_SIGNAL_CSV"] = str(p)
            out = ur._maybe_generate_pump_fade_signal_csv(["ADA/USDT"], d)
        finally:
            os.environ.clear()
            os.environ.update(env0)

    assert str(p).replace("\\", "/") in str(out).replace("\\", "/")


def test_pump_fade_edge_merge_loads_and_maps_columns():
    import run_universe_rank as ur

    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "edge.csv"
        p.write_text(
            "\n".join(
                [
                    "symbol,edge_score,pump_fade_score,regime_risk_score,pump_ret,drawdown,funding_pay_rate,cost_bps_roundtrip",
                    "ADA/USDT,12.3,88.0,40.0,0.3,0.2,0.0001,8",
                ]
            ),
            encoding="utf-8",
        )
        env0 = dict(os.environ)
        try:
            os.environ["PUMP_FADE_EDGE_CSV"] = str(p)
            sig = ur._load_pump_fade_edge_df()
        finally:
            os.environ.clear()
            os.environ.update(env0)

    assert sig is not None
    assert isinstance(sig, pd.DataFrame)
    assert list(sig.columns) == [
        "Symbol",
        "PumpFadeEdgeScore",
        "PumpFadeScore",
        "RegimeRiskScore",
        "PumpFadeFundingPayRate",
        "PumpFadeEdgeCostBps",
    ]
    assert sig.iloc[0]["Symbol"] == "ADA/USDT"
    assert float(sig.iloc[0]["PumpFadeEdgeScore"]) == 12.3


def test_pump_fade_edge_autorun_skips_when_existing_csv_provided():
    import run_universe_rank as ur

    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "edge.csv"
        p.write_text(
            "\n".join(
                [
                    "symbol,edge_score,pump_fade_score,regime_risk_score,pump_ret,drawdown,funding_pay_rate,cost_bps_roundtrip",
                    "ADA/USDT,12.3,88.0,40.0,0.3,0.2,0.0001,8",
                ]
            ),
            encoding="utf-8",
        )
        env0 = dict(os.environ)
        try:
            os.environ["PUMP_FADE_EDGE_AUTORUN"] = "1"
            os.environ["PUMP_FADE_EDGE_CSV"] = str(p)
            out = ur._maybe_generate_pump_fade_edge_csv(["ADA/USDT"], d)
        finally:
            os.environ.clear()
            os.environ.update(env0)

    assert str(p).replace("\\", "/") in str(out).replace("\\", "/")

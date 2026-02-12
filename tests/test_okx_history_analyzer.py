import json
import tempfile
from pathlib import Path


def test_okx_history_analyzer_parses_and_builds_priors():
    from tools.okx_history_analyzer import build_short_priors, parse_okx_order_history

    csv_text = "\n".join(
        [
            "用户ID:1,账户类型:Main",
            "委托ID,委托时间,交易类型,交易品种,杠杆倍数,方向,委托类型,委托数量,成交数量,数量单位,委托价格,成交均价,价格单位,收益,手续费,手续费单位,状态",
            "1,2026-01-01 00:00:00,永续合约,BTC-USDT-SWAP,10,开空,市价单,1,1,张,0,0,USDT,0,-0.10,USDT,完全成交",
            "2,2026-01-01 00:10:00,永续合约,BTC-USDT-SWAP,10,平空,市价单,1,1,张,0,0,USDT,1.5,-0.10,USDT,完全成交",
            "3,2026-01-01 01:00:00,永续合约,ETH-USDT-SWAP,20,开空,市价单,1,1,张,0,0,USDT,0,-0.20,USDT,完全成交",
            "4,2026-01-01 01:30:00,永续合约,ETH-USDT-SWAP,20,平空,市价单,1,1,张,0,0,USDT,-0.5,-0.20,USDT,完全成交",
        ]
    )

    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "orders.csv"
        p.write_text(csv_text, encoding="utf-8")
        rows = parse_okx_order_history(p)
        pri = build_short_priors(rows, max_symbols=10)

    assert pri["schema"] == "okx_short_priors_v1"
    assert pri["short_open_leverage"]["count"] == 2
    assert pri["short_open_leverage"]["p90"] in (10.0, 20.0)
    buckets = pri["buckets"]
    assert buckets["SHORT_CLOSE"]["count"] == 2
    assert buckets["SHORT_CLOSE"]["win_rate"] == 0.5
    assert pri["top_symbols_by_short_close_pnl"][0]["symbol"] == "BTC-USDT-SWAP"


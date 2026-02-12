import tempfile
from pathlib import Path


def test_okx_strategy_bill_analyzer_sums_net_and_fees():
    from tools.okx_strategy_bill_analyzer import build_bill_summary, parse_strategy_bill

    csv_text = "\n".join(
        [
            "用户ID:1,账户类型:Main",
            "时间,订单ID,策略单类型,手续费费率,手续费,币种名称,币对名称,交易量（每笔）,交易前余额,交易后余额,余额变化",
            "2025-11-03 15:31:47,1,合约网格,-0.0002,-0.01,USDT,BTC-USDT-SWAP,1,10,9.99,-0.01",
            "2025-11-03 15:32:47,2,合约网格,-0.0002,-0.01,USDT,BTC-USDT-SWAP,1,9.99,10.20,0.21",
            "2025-11-03 15:33:47,3,合约网格,-0.0002,-0.02,USDT,ETH-USDT-SWAP,1,5,4.98,-0.02",
        ]
    )

    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "bill.csv"
        p.write_text(csv_text, encoding="utf-8")
        rows = parse_strategy_bill(p)
        rep = build_bill_summary(rows)

    assert rep["schema"] == "okx_strategy_bill_summary_v1"
    assert rep["totals"]["count"] == 3
    assert abs(rep["totals"]["net_change"] - (0.18)) < 1e-9
    assert abs(rep["totals"]["fee_sum"] - (-0.04)) < 1e-9
    per_pair = {x["pair"]: x for x in rep["per_pair"]}
    assert per_pair["BTC-USDT-SWAP"]["count"] == 2
    assert abs(per_pair["BTC-USDT-SWAP"]["net_change"] - 0.20) < 1e-9


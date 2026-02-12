import json
import os
import sys
import tempfile
import unittest
from pathlib import Path


class _StubPublicClient:
    def __init__(self):
        self.exchange_info_called = 0
        self.mark_price_called = 0
        self.ticker_price_called = 0

    def exchange_info(self):
        self.exchange_info_called += 1
        return {
            "symbols": [
                {
                    "symbol": "BTCUSDT",
                    "filters": [
                        {"filterType": "LOT_SIZE", "stepSize": "0.001", "minQty": "0.001"},
                        {"filterType": "PRICE_FILTER", "tickSize": "0.1"},
                    ],
                }
            ]
        }

    def mark_price(self, *, symbol: str):
        self.mark_price_called += 1
        if str(symbol).upper() != "BTCUSDT":
            return {"markPrice": "0"}
        return {"markPrice": "50000"}

    def ticker_price(self, *, symbol: str):
        self.ticker_price_called += 1
        if str(symbol).upper() != "BTCUSDT":
            return {"price": "0"}
        return {"price": "50000"}


class TestExecutePlanDryRunNoSecrets(unittest.TestCase):
    def test_dry_run_works_without_secrets_and_uses_public_client(self):
        import tools.execute_plan as tool

        stub = _StubPublicClient()

        def _fake_public_client(testnet: bool):
            self.assertTrue(testnet)
            return stub

        env0 = dict(os.environ)
        argv0 = sys.argv[:]
        pub0 = tool._public_client
        load0 = tool.load_binance_key_secret
        try:
            tool._public_client = _fake_public_client

            def _load_secrets_should_not_be_called():
                raise AssertionError("load_binance_key_secret should not be called in dry-run")

            tool.load_binance_key_secret = _load_secrets_should_not_be_called

            with tempfile.TemporaryDirectory() as td:
                out = Path(td)
                plan = out / "execution_plan_latest.csv"
                plan.write_text("Symbol,Capital,Leverage,Weight,Mode\nBTCUSDT,100,1,1,ON\n", encoding="utf-8")
                policy = out / "risk_policy.json"
                policy.write_text("{}", encoding="utf-8")

                os.environ["OUTPUT_DIR"] = str(out)
                os.environ["EXECUTOR_MODE"] = "DRY_RUN"
                os.environ["BINANCE_TESTNET"] = "1"

                sys.argv = [
                    "execute_plan.py",
                    "--output-dir",
                    str(out),
                    "--plan",
                    str(plan),
                    "--policy",
                    str(policy),
                    "--testnet",
                    "--dry-run",
                ]
                tool.main()

                res_path = out / "execute_plan_result_dry_run.json"
                self.assertTrue(res_path.exists())
                res = json.loads(res_path.read_text(encoding="utf-8"))
                self.assertIs(res.get("dry_run"), True)
                self.assertIs(res.get("testnet"), True)
                lim = res.get("limits") or {}
                self.assertTrue(lim.get("effective_max_total_notional") is not None)
                self.assertTrue(lim.get("effective_max_total_notional_source") in {"env", "risk_policy"})

                oms = json.loads((out / "oms_state.json").read_text(encoding="utf-8"))
                apply_obj = oms.get("execution_plan_apply", {})
                self.assertIs(apply_obj.get("dry_run"), True)
                self.assertIs(apply_obj.get("testnet"), True)

                self.assertGreaterEqual(stub.exchange_info_called, 1)
                self.assertGreaterEqual(stub.mark_price_called + stub.ticker_price_called, 1)
        finally:
            tool._public_client = pub0
            tool.load_binance_key_secret = load0
            sys.argv = argv0
            os.environ.clear()
            os.environ.update(env0)


if __name__ == "__main__":
    unittest.main()

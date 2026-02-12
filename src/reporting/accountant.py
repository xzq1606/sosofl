from dataclasses import asdict
from typing import Dict, List

import pandas as pd

from src.core.models import PnLComponent, Trade

class Accountant:
    def __init__(self, initial_equity: float = 10000.0):
        self.trades: List[Trade] = []
        self.funding_payments: List[Dict] = []
        self.carry_costs: List[Dict] = []
        self.daily_snapshots: List[PnLComponent] = []
        self.initial_equity = float(initial_equity)
        
    def record_trade(self, trade: Trade):
        self.trades.append(trade)
        
    def record_funding(self, timestamp: int, symbol: str, amount: float, kind: str = "FUNDING"):
        self.funding_payments.append({
            "timestamp": timestamp,
            "symbol": symbol,
            "amount": amount,
            "kind": kind,
        })

    def record_carry_cost(self, timestamp: int, symbol: str, amount: float, kind: str):
        self.carry_costs.append({
            "timestamp": timestamp,
            "symbol": symbol,
            "amount": amount,
            "kind": kind,
        })
        
    def record_snapshot(self, snapshot: PnLComponent):
        self.daily_snapshots.append(snapshot)
        
    def generate_report(self) -> pd.DataFrame:
        total_fees = sum(t.fee for t in self.trades)
        total_funding = sum(f["amount"] for f in self.funding_payments if f.get("kind") == "FUNDING")
        total_borrow = sum(f["amount"] for f in self.carry_costs if f.get("kind") == "SPOT_BORROW")
        maker_trades = sum(1 for t in self.trades if getattr(t, "is_maker", False))
        avg_slip_bps = (sum(float(getattr(t, "slippage_bps", 0.0)) for t in self.trades) / len(self.trades)) if self.trades else 0.0

        equity_series = None
        max_dd = 0.0
        duration_years = 0.0
        if self.daily_snapshots:
            end_equity = float(self.daily_snapshots[-1].equity)
            end_unrealized = float(self.daily_snapshots[-1].unrealized_pnl)
            equity_series = pd.Series([s.equity for s in self.daily_snapshots], dtype="float64")
            rolling_max = equity_series.cummax()
            drawdown = (equity_series - rolling_max) / rolling_max.replace(0, pd.NA)
            max_dd = float(drawdown.min()) if len(drawdown) else 0.0
            try:
                ts0 = int(self.daily_snapshots[0].timestamp)
                ts1 = int(self.daily_snapshots[-1].timestamp)
                duration_years = max(0.0, (ts1 - ts0) / 1000.0 / 86400.0 / 365.0)
            except Exception:
                duration_years = 0.0
        else:
            end_equity = self.initial_equity
            end_unrealized = 0.0
            max_dd = 0.0

        net_pnl = end_equity - self.initial_equity
        price_pnl = net_pnl - total_funding - total_borrow + total_fees
        net_return = (net_pnl / self.initial_equity) if self.initial_equity else 0.0
        pnl_to_dd = (net_return / abs(max_dd)) if abs(max_dd) > 0 else 0.0
        cagr = 0.0
        if duration_years > 0 and self.initial_equity > 0:
            ratio = float(end_equity) / float(self.initial_equity)
            cagr = ((ratio ** (1.0 / duration_years)) - 1.0) if ratio > 0 else None
        sharpe = 0.0
        if equity_series is not None and len(equity_series) >= 3:
            rets = equity_series.pct_change().dropna()
            mu = float(rets.mean()) if len(rets) else 0.0
            sd = float(rets.std(ddof=1)) if len(rets) > 1 else 0.0
            freq = float(len(rets)) / float(duration_years) if duration_years > 0 else 0.0
            if sd > 0 and freq > 0:
                sharpe = (mu / sd) * (freq ** 0.5)

        report = {
            "Start Equity": self.initial_equity,
            "End Equity": end_equity,
            "Net PnL (Total)": net_pnl,
            "Net ReturnPct": net_return,
            "PnL_to_DD": pnl_to_dd,
            "CAGR": cagr,
            "Sharpe (Equity)": sharpe,
            "Total Funding": total_funding,
            "Total Borrow": total_borrow,
            "Total Fees": total_fees,
            "Price PnL": price_pnl,
            "Unrealized PnL (End)": end_unrealized,
            "Max Drawdown": max_dd,
            "Trade Count": len(self.trades),
            "Maker Trade Count": maker_trades,
            "Maker Ratio": (maker_trades / len(self.trades)) if self.trades else 0.0,
            "Avg Slippage (bps)": avg_slip_bps,
        }
        return pd.DataFrame([report])

    def to_csv(self, path: str):
        df_trades = pd.DataFrame([asdict(t) for t in self.trades])
        df_funding = pd.DataFrame(self.funding_payments)
        df_carry = pd.DataFrame(self.carry_costs)
        df_snapshots = pd.DataFrame([asdict(s) for s in self.daily_snapshots])
        
        if not df_trades.empty: df_trades.to_csv(f"{path}_trades.csv", index=False)
        if not df_funding.empty: df_funding.to_csv(f"{path}_funding.csv", index=False)
        if not df_carry.empty: df_carry.to_csv(f"{path}_carry.csv", index=False)
        if not df_snapshots.empty: df_snapshots.to_csv(f"{path}_snapshots.csv", index=False)

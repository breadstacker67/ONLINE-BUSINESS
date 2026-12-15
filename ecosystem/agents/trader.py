from __future__ import annotations

import json
from datetime import date

from .. import broker as brokers
from .. import config
from ..backtest import data, strategies
from .base import Agent


class TraderAgent(Agent):
    """Day trading bot. Only trades strategies the backtest lab approved, sizes
    every position by the risk rules, and never touches real money unless the
    live-trading lock is deliberately opened (see broker.py)."""
    id = "trader"
    name = "Tess"
    role = "Trading Department: day trading"

    def __init__(self, world, llm, broker=None):
        super().__init__(world, llm)
        self.broker = broker or brokers.SimBroker()

    def run(self, settings: dict) -> dict:
        path = config.RUNTIME / "approved_strategies.json"
        approved = json.loads(path.read_text()) if path.exists() else {}
        risk = settings["risk"]
        acct = self.broker.account()
        prices = {}

        def last_price(symbol):
            if symbol not in prices:
                bars, _ = data.get_bars(f"{settings['data_source']}:{symbol}")
                prices[symbol] = bars[-1]["close"]
            return prices[symbol]

        def mark(account):
            if "equity" in account:
                return account["equity"]
            return account["cash"] + sum(q * last_price(s) for s, q in account["positions"].items())

        equity = mark(acct)
        orders, signals = [], []
        halted = self._daily_loss_hit(equity, risk["daily_loss_limit_pct"])
        if halted:
            self.log(f"Daily loss limit ({risk['daily_loss_limit_pct']}%) hit, no new buys today.")
        if not approved:
            self.log("No approved strategies yet, standing by.")
        for symbol, spec in approved.items():
            if len(orders) >= risk["max_trades_per_day"]:
                self.log("Max trades for today reached.")
                break
            strat = getattr(strategies, spec["class"])(**spec["params"])
            source = f"{settings['data_source']}:{symbol}"
            bars, _ = data.get_bars(source)
            target = strat.positions(bars)[-1]
            price = prices[symbol] = bars[-1]["close"]
            held = acct["positions"].get(symbol, 0)
            signals.append({"symbol": symbol, "strategy": strat.name,
                            "signal": {1: "long", 0: "flat", -1: "short"}[target],
                            "price": round(price, 2)})
            if target > 0 and held <= 0 and not halted:
                qty = int(equity * risk["max_position_pct"] / 100 / price)
                if qty > 0:
                    orders.append(self.broker.submit(symbol, qty, "buy", price))
                    self.log(f"BUY {qty} {symbol} @ {price:.2f} ({strat.name}) [{self.broker.mode}]")
            elif target <= 0 and held > 0:
                orders.append(self.broker.submit(symbol, held, "sell", price))
                self.log(f"SELL {held} {symbol} @ {price:.2f} ({strat.name}) [{self.broker.mode}]")
        acct = self.broker.account()
        acct["equity"] = round(mark(acct), 2)
        self.report(status=f"{self.broker.mode} mode", mode=self.broker.mode,
                    account=acct, signals=signals, orders_today=orders)
        return {"account": acct, "signals": signals, "orders": orders}

    @staticmethod
    def _daily_loss_hit(equity: float, limit_pct: float) -> bool:
        path = config.RUNTIME / "day_start.json"
        today = str(date.today())
        saved = json.loads(path.read_text()) if path.exists() else {}
        if saved.get("date") != today:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"date": today, "equity": equity}))
            return False
        return equity < saved["equity"] * (1 - limit_pct / 100)

from __future__ import annotations

import csv
from collections import defaultdict

from .. import config
from .base import Agent

SYSTEM = ("You are a careful personal and small-business finance assistant for a student "
          "who is starting an online business. Be concrete. You are not a licensed advisor.")


class FinanceAgent(Agent):
    id = "finance"
    name = "Felix"
    role = "Finances"

    def run(self, trading_pnl: float = 0.0) -> dict:
        by_cat: dict[str, float] = defaultdict(float)
        with open(config.DATA / "finance" / "transactions.csv", newline="") as fh:
            for row in csv.DictReader(fh):
                by_cat[row["category"]] += float(row["amount"])
        income = by_cat.pop("income", 0.0)
        expenses = -sum(v for v in by_cat.values() if v < 0)
        net = income - expenses
        summary = {"income": round(income, 2), "expenses": round(expenses, 2),
                   "net": round(net, 2), "trading_pnl_sim": round(trading_pnl, 2),
                   "by_category": {k: round(v, 2) for k, v in sorted(by_cat.items())}}
        self.log(f"Books: income ${income:,.0f}, spend ${expenses:,.0f}, net ${net:,.0f}")
        tips = self.llm.ask(SYSTEM, f"This month's numbers: {summary}. "
                                    "Give 3 short, specific money moves for this week.", effort="low")
        self.report(status="books balanced", **summary, tips=tips)
        return {**summary, "tips": tips}

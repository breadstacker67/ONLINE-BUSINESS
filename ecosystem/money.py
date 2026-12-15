"""The ecosystem's real money: income and costs by department, in state/ledger.csv (stays on your computer).

Each row: date, department, kind (income|cost), amount (positive $), description, repeat ('' or 'monthly').
A monthly row counts once a month on the same day, from its date until today (subscriptions like Higgsfield).
Trading practice/sim P&L is shown separately and never counted as real revenue.
"""
from __future__ import annotations

import calendar
import csv
import json
from datetime import date

from . import config, firm

DEPARTMENTS = {"marketing": "AI Marketing Firm", "trading": "Day Trading", "finance": "Finance", "hq": "Headquarters"}
ALIASES = {"manager": "hq", "headquarters": "hq", "general": "hq", "studio": "marketing", "marketing firm": "marketing",
           "day trading": "trading", "backtesting": "trading", "topstep": "trading", "money": "finance"}
FIELDS = ["date", "department", "kind", "amount", "description", "repeat"]
SEED = [  # known subscriptions; edit the amounts in state/ledger.csv to match your real plans
    {"department": "marketing", "kind": "cost", "amount": 19.0, "description": "Higgsfield (Starter)", "repeat": "monthly"},
    {"department": "hq", "kind": "cost", "amount": 20.0, "description": "Claude subscription (edit to your plan)", "repeat": "monthly"},
]


def path():
    return firm.STATE / "ledger.csv"


def _dept(name: str) -> str:
    key = (name or "hq").strip().lower()
    key = ALIASES.get(key, key)
    if key not in DEPARTMENTS:
        raise ValueError(f"department must be one of: {', '.join(DEPARTMENTS)}")
    return key


def load() -> list[dict]:
    p = path()
    if not p.exists():
        today = str(date.today())
        _write([{**row, "date": today} for row in SEED])
    with open(p, newline="") as fh:
        rows = []
        for r in csv.DictReader(fh):
            try:
                rows.append({**r, "amount": float(r["amount"]), "repeat": (r.get("repeat") or "").strip()})
            except (TypeError, ValueError):
                continue
        return rows


def _write(rows: list[dict]) -> None:
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in FIELDS})


def add(kind: str, amount: float, description: str, department: str = "hq",
        on: str | None = None, monthly: bool = False) -> dict:
    kind = kind.strip().lower()
    kind = {"revenue": "income", "sale": "income", "payout": "income", "expense": "cost", "spend": "cost",
            "subscription": "cost"}.get(kind, kind)
    if kind not in ("income", "cost"):
        raise ValueError("kind must be income or cost")
    amount = abs(float(amount))
    if amount == 0:
        raise ValueError("amount must be more than 0")
    day = on or str(date.today())
    date.fromisoformat(day)
    row = {"date": day, "department": _dept(department), "kind": kind, "amount": round(amount, 2),
           "description": (description or kind).strip()[:120], "repeat": "monthly" if monthly else ""}
    rows = load()
    rows.append(row)
    _write(rows)
    firm.log("finance", f"logged {kind} ${amount:,.2f} ({row['department']}): {row['description']}")
    return row


def _occurrences(row: dict, today: date) -> list[date]:
    start = date.fromisoformat(row["date"])
    if start > today:
        return []
    if row["repeat"] != "monthly":
        return [start]
    out, y, m = [], start.year, start.month
    while True:
        d = date(y, m, min(start.day, calendar.monthrange(y, m)[1]))
        if d > today:
            return out
        out.append(d)
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def _bucket():
    return {"revenue": 0.0, "costs": 0.0, "profit": 0.0}


def _round(b: dict) -> dict:
    b["profit"] = b["revenue"] - b["costs"]
    return {k: round(v, 2) for k, v in b.items()}


def sim_trading() -> dict:
    """Practice/sim P&L from the trading floor and the latest backtest, never counted as real money."""
    out = {"label": "sim / practice: not real money", "sim_pnl": None, "backtest_net": None}
    state = config.WEB / "state.json"
    if state.exists():
        try:
            agents = json.loads(state.read_text()).get("agents", {})
            acct = agents.get("trader", {}).get("account") or {}
            if acct.get("mode") == "sim" and "equity" in acct:
                out["sim_pnl"] = round(acct["equity"] - 100_000, 2)
            fut = agents.get("backtester", {}).get("futures") or []
            if fut:
                out["backtest_net"] = fut[0].get("net")
                out["backtest_label"] = f"{fut[0].get('setup')} backtest ({fut[0].get('trades')} trades)"
        except (json.JSONDecodeError, AttributeError):
            pass
    return out


def summary(today: date | None = None) -> dict:
    today = today or date.today()
    totals = {"today": _bucket(), "month": _bucket(), "all_time": _bucket()}
    by_dept = {d: {"today": _bucket(), "month": _bucket(), "all_time": _bucket()} for d in DEPARTMENTS}
    recent, monthly_costs = [], 0.0
    for row in load():
        dept = row["department"] if row["department"] in DEPARTMENTS else "hq"
        key = "revenue" if row["kind"] == "income" else "costs"
        if row["repeat"] == "monthly" and row["kind"] == "cost":
            monthly_costs += row["amount"]
        for d in _occurrences(row, today):
            periods = ["all_time"]
            if (d.year, d.month) == (today.year, today.month):
                periods.append("month")
            if d == today:
                periods.append("today")
            for p in periods:
                totals[p][key] += row["amount"]
                by_dept[dept][p][key] += row["amount"]
            recent.append({"date": str(d), "department": dept, "kind": row["kind"],
                           "amount": row["amount"], "description": row["description"]})
    recent.sort(key=lambda r: r["date"], reverse=True)
    return {"as_of": str(today),
            "totals": {k: _round(v) for k, v in totals.items()},
            "by_department": {d: {"name": DEPARTMENTS[d], **{k: _round(v) for k, v in p.items()}}
                              for d, p in by_dept.items()},
            "monthly_subscriptions": round(monthly_costs, 2),
            "recent": recent[:12],
            "trading_practice": sim_trading()}

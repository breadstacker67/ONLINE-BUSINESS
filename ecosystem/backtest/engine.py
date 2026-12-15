"""Bar-by-bar backtester that mirrors TradingView's Strategy Tester defaults:
signals on a bar's close fill at the next bar's open, 100% of equity per trade,
percent commission per side."""
from __future__ import annotations

import math
from dataclasses import dataclass, field


@dataclass
class Result:
    strategy: str
    params: dict
    net_profit_pct: float
    buy_hold_pct: float
    trades: int
    win_rate: float
    profit_factor: float
    max_drawdown_pct: float
    sharpe: float
    equity: list = field(repr=False, default_factory=list)
    trade_log: list = field(repr=False, default_factory=list)

    def summary(self) -> dict:
        return {k: (round(v, 2) if isinstance(v, float) else v)
                for k, v in self.__dict__.items() if k not in ("equity", "trade_log")}


def run(strategy, bars, capital: float = 10_000, commission_pct: float = 0.05) -> Result:
    if len(bars) < 3:
        raise ValueError("need at least 3 bars")
    targets = strategy.positions(bars)
    fee = commission_pct / 100
    cash, qty, side = capital, 0.0, 0
    entry_price = entry_cost = 0.0
    equity, trades = [], []

    def close_position(price, when):
        nonlocal cash, qty, side
        proceeds = qty * price if side > 0 else qty * (2 * entry_price - price)
        proceeds -= abs(qty) * price * fee
        pnl = proceeds - entry_cost
        trades.append({"side": "long" if side > 0 else "short", "entry": entry_price,
                       "exit": price, "pnl": pnl, "exit_time": str(when)})
        cash += proceeds
        qty, side = 0.0, 0

    for i, bar in enumerate(bars):
        want = targets[i - 1] if i > 0 else 0  # decided on previous close
        if want != side:
            if side != 0:
                close_position(bar["open"], bar["time"])
            if want != 0:
                entry_price = bar["open"]
                qty = cash / (entry_price * (1 + fee))
                entry_cost = cash
                cash = 0.0
                side = want
        if side > 0:
            equity.append(cash + qty * bar["close"])
        elif side < 0:
            equity.append(cash + qty * (2 * entry_price - bar["close"]))
        else:
            equity.append(cash)
    if side != 0:
        close_position(bars[-1]["close"], bars[-1]["time"])
        equity[-1] = cash

    wins = [t["pnl"] for t in trades if t["pnl"] > 0]
    losses = [-t["pnl"] for t in trades if t["pnl"] <= 0]
    peak, max_dd = equity[0], 0.0
    for v in equity:
        peak = max(peak, v)
        max_dd = max(max_dd, (peak - v) / peak if peak else 0)
    rets = [equity[i] / equity[i - 1] - 1 for i in range(1, len(equity)) if equity[i - 1]]
    periods = periods_per_year(bars)
    mean = sum(rets) / len(rets) if rets else 0
    sd = math.sqrt(sum((r - mean) ** 2 for r in rets) / len(rets)) if rets else 0
    return Result(
        strategy=strategy.name, params=strategy.params,
        net_profit_pct=(equity[-1] / capital - 1) * 100,
        buy_hold_pct=(bars[-1]["close"] / bars[0]["open"] - 1) * 100,
        trades=len(trades),
        win_rate=len(wins) / len(trades) * 100 if trades else 0.0,
        profit_factor=(sum(wins) / sum(losses)) if losses and sum(losses) else float(len(wins) > 0) * 99,
        max_drawdown_pct=max_dd * 100,
        sharpe=(mean / sd * math.sqrt(periods)) if sd else 0.0,
        equity=equity, trade_log=trades,
    )


def periods_per_year(bars) -> float:
    """252 for daily bars; for intraday bars, assume ~23 trading hours a day (futures)."""
    try:
        gaps = sorted((bars[i]["time"] - bars[i - 1]["time"]).total_seconds() for i in range(1, len(bars)))
        step = gaps[len(gaps) // 2]
    except (TypeError, AttributeError, IndexError):
        return 252
    return 252 if step >= 86400 * 0.9 else 252 * 23 * 3600 / max(step, 1)


def walk_forward(strategy, bars, split: float = 0.7, **kw) -> tuple[Result, Result]:
    """In-sample vs out-of-sample check, to catch strategies that only fit the past."""
    cut = int(len(bars) * split)
    return run(strategy, bars[:cut], **kw), run(strategy, bars[cut:], **kw)


def rank(results: list[Result]) -> list[Result]:
    """Score by risk-adjusted return, penalise tiny trade counts."""
    def score(r: Result) -> float:
        return r.net_profit_pct / max(r.max_drawdown_pct, 1) * min(r.trades, 10) / 10
    return sorted(results, key=score, reverse=True)

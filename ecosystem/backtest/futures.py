"""Intraday futures backtester for MNQ/NQ/MES/ES with bracket orders and prop-firm (Topstep-style) rules.

Research only: this module simulates trades on historical bars. Nothing here can place an order.

Bars come from data.get_bars(): a TradingView "Export chart data" CSV (best: as much history as your
TradingView plan loads), 'yahoo:MNQ=F:5m' (last 60 days), 'topstepx:MNQ:5m', or 'demo-intraday:MNQ'.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")

# point value in $, tick size, estimated round-turn commission + fees in $ (check your broker)
SPECS = {
    "MNQ": {"point_value": 2.0, "tick": 0.25, "round_turn": 1.24},
    "NQ": {"point_value": 20.0, "tick": 0.25, "round_turn": 4.20},
    "MES": {"point_value": 5.0, "tick": 0.25, "round_turn": 1.24},
    "ES": {"point_value": 50.0, "tick": 0.25, "round_turn": 4.20},
}


@dataclass
class Rules:
    contracts: int = 1
    stop_after_first_win: bool = True
    max_trades_per_day: int = 2
    daily_loss_limit: float = 0.0          # $; 0 = off
    flat_by: str = "15:55"                 # New York time, close anything still open
    slippage_ticks: int = 1                # on market/stop fills
    # Topstep-style account check (defaults look like a 50K Combine: check your own plan)
    account_size: float = 50_000.0
    max_loss_limit: float = 2_000.0        # trailing, from the end-of-day balance high
    profit_target: float = 3_000.0
    consistency_pct: float = 50.0          # best day must be under this % of total profit; 0 = off


@dataclass
class Candidate:
    """A setup's trade idea. Entry is 'market' (next bar's open) or a limit price valid until `expire`."""
    signal: int                 # bar index the setup was confirmed on
    side: int                   # +1 long, -1 short
    stop: float
    rr: float = 2.0
    limit: float | None = None
    expire: int | None = None   # last bar index the limit may fill on
    target: float | None = None
    note: str = ""


@dataclass
class FuturesResult:
    setup: str
    symbol: str
    days: int
    trades: list = field(default_factory=list)
    daily: dict = field(default_factory=dict)
    topstep: dict = field(default_factory=dict)

    def stats(self) -> dict:
        t = self.trades
        wins = [x for x in t if x["pnl"] > 0]
        losses = [x for x in t if x["pnl"] <= 0]
        gross_win = sum(x["pnl"] for x in wins)
        gross_loss = -sum(x["pnl"] for x in losses)
        eq, peak, dd = 0.0, 0.0, 0.0
        for x in t:
            eq += x["pnl"]
            peak = max(peak, eq)
            dd = max(dd, peak - eq)
        return {
            "setup": self.setup, "symbol": self.symbol, "days": self.days, "trades": len(t),
            "trade_days": len({x["day"] for x in t}),
            "win_rate": round(100 * len(wins) / len(t), 1) if t else 0.0,
            "avg_r": round(sum(x["r"] for x in t) / len(t), 2) if t else 0.0,
            "net": round(sum(x["pnl"] for x in t), 2),
            "expectancy": round(sum(x["pnl"] for x in t) / len(t), 2) if t else 0.0,
            "profit_factor": round(gross_win / gross_loss, 2) if gross_loss else (999.0 if gross_win else 0.0),
            "max_drawdown": round(dd, 2),
            "best_day": round(max(self.daily.values()), 2) if self.daily else 0.0,
            "worst_day": round(min(self.daily.values()), 2) if self.daily else 0.0,
            "topstep": self.topstep,
        }


def split_days(bars: list[dict]) -> list[list[dict]]:
    """Group bars into trading days by New York calendar date, keeping only regular days with bars."""
    days, current, key = [], [], None
    for b in bars:
        k = b["time"].astimezone(NY).date()
        if k != key and current:
            days.append(current)
            current = []
        key = k
        current.append(b)
    if current:
        days.append(current)
    return days


def ny_hm(bar) -> tuple[int, int]:
    t = bar["time"].astimezone(NY)
    return t.hour, t.minute


def _hm(text: str) -> tuple[int, int]:
    h, m = text.split(":")
    return int(h), int(m)


def run(setup, bars: list[dict], symbol: str = "MNQ", rules: Rules | None = None) -> FuturesResult:
    rules = rules or Rules()
    spec = SPECS.get(symbol.upper().replace("1!", "").replace("=F", ""), SPECS["MNQ"])
    pv, tick, fee = spec["point_value"], spec["tick"], spec["round_turn"] * rules.contracts
    slip = rules.slippage_ticks * tick
    flat_h, flat_m = _hm(rules.flat_by)
    result = FuturesResult(setup=setup.name, symbol=symbol, days=0)

    for day in split_days(bars):
        day_key = str(day[0]["time"].astimezone(NY).date())
        cands = sorted(setup.candidates(day), key=lambda c: c.signal)
        if not any((9, 30) <= ny_hm(b) < (16, 0) for b in day):
            continue
        result.days += 1
        day_pnl, n_trades, won, free_from = 0.0, 0, False, 0
        for c in cands:
            if c.signal < free_from or n_trades >= rules.max_trades_per_day:
                continue
            if rules.stop_after_first_win and won:
                break
            if rules.daily_loss_limit and day_pnl <= -rules.daily_loss_limit:
                break
            fill_i, entry = _fill(c, day, slip)
            if fill_i is None or ny_hm(day[fill_i]) >= (flat_h, flat_m):
                # an unfilled limit stays working until it expires and blocks new setups (as in the Pine version)
                free_from = (c.expire if c.expire is not None else c.signal) + 1
                continue
            risk = abs(entry - c.stop)
            if risk <= 0 or (c.side > 0 and c.stop >= entry) or (c.side < 0 and c.stop <= entry):
                continue
            target = c.target if c.target is not None else entry + c.side * c.rr * risk
            exit_i, exit_px, why = _exit(c.side, day, fill_i, c.stop, target, slip, (flat_h, flat_m),
                                         limit_fill=c.limit is not None)
            points = (exit_px - entry) * c.side
            pnl = points * pv * rules.contracts - fee
            n_trades += 1
            day_pnl += pnl
            won = won or pnl > 0
            free_from = exit_i + 1
            result.trades.append({
                "day": day_key, "side": "long" if c.side > 0 else "short",
                "entry_time": day[fill_i]["time"].astimezone(NY).strftime("%Y-%m-%d %H:%M"),
                "exit_time": day[exit_i]["time"].astimezone(NY).strftime("%H:%M"),
                "entry": entry, "stop": c.stop, "target": round(target, 2), "exit": exit_px, "why": why,
                "points": round(points, 2), "r": round(points / risk, 2), "pnl": round(pnl, 2), "note": c.note})
        if n_trades:
            result.daily[day_key] = round(day_pnl, 2)
    result.topstep = topstep_check(result.daily, rules)
    return result


def _fill(c: Candidate, day, slip) -> tuple[int | None, float]:
    if c.limit is None:
        i = c.signal + 1
        if i >= len(day):
            return None, 0.0
        return i, day[i]["open"] + c.side * slip
    last = min(c.expire if c.expire is not None else len(day) - 1, len(day) - 1)
    for i in range(c.signal + 1, last + 1):
        b = day[i]
        if c.side > 0 and b["low"] <= c.limit:
            return i, min(c.limit, b["open"])          # gapped through: filled at the better open
        if c.side < 0 and b["high"] >= c.limit:
            return i, max(c.limit, b["open"])
    return None, 0.0


def _exit(side, day, i0, stop, target, slip, flat, limit_fill) -> tuple[int, float, str]:
    for i in range(i0, len(day)):
        b = day[i]
        if ny_hm(b) >= flat:
            return i, b["open"], "flat by close"
        hit_stop = b["low"] <= stop if side > 0 else b["high"] >= stop
        hit_target = b["high"] >= target if side > 0 else b["low"] <= target
        if i == i0 and limit_fill:
            hit_target = False            # same bar as a limit fill: only the stop is assumed reachable
        if hit_stop:                      # both on one bar: assume the stop came first (conservative)
            px = (min(stop, b["open"]) if side > 0 else max(stop, b["open"])) - side * slip
            return i, px, "stop"
        if hit_target:
            return i, target, "target"
    last = len(day) - 1
    return last, day[last]["close"], "end of data"


def topstep_check(daily: dict, rules: Rules) -> dict:
    """Walk the days like a Topstep Combine: the max loss limit trails the end-of-day balance high and
    stops trailing at the starting balance. Intraday open-trade drawdown isn't modeled (closed trades only)."""
    start = rules.account_size
    balance, high_eod = start, start
    floor = start - rules.max_loss_limit
    for n, (day, pnl) in enumerate(sorted(daily.items()), 1):
        balance += pnl
        if balance <= floor:
            return {"status": "failed", "day": day, "days": n, "balance": round(balance, 2),
                    "reason": f"balance hit the max loss limit (${floor:,.0f})"}
        high_eod = max(high_eod, balance)
        floor = min(start, high_eod - rules.max_loss_limit)
        profit = balance - start
        if profit >= rules.profit_target:
            best = max(daily[d] for d in sorted(daily)[:n])
            if rules.consistency_pct and best > profit * rules.consistency_pct / 100:
                continue                  # target hit but one day is too big a share: keep going
            return {"status": "passed", "day": day, "days": n, "balance": round(balance, 2)}
    return {"status": "not yet", "days": len(daily), "balance": round(balance, 2),
            "reason": f"${balance - start:,.0f} of the ${rules.profit_target:,.0f} target"}


def walk_forward(setup, bars, symbol="MNQ", rules=None, split: float = 0.7) -> tuple[FuturesResult, FuturesResult]:
    days = split_days(bars)
    cut = max(1, int(len(days) * split))
    flat = lambda ds: [b for d in ds for b in d]
    return run(setup, flat(days[:cut]), symbol, rules), run(setup, flat(days[cut:]), symbol, rules)


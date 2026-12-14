"""Strategies. Each returns a list of target positions (1 long, 0 flat, -1 short),
one per bar, decided on that bar's close. Each also knows how to write itself
as Pine Script so you can run the same rules in TradingView's Strategy Tester."""
from __future__ import annotations

from dataclasses import dataclass, field


def sma(values, n):
    out, total = [], 0.0
    for i, v in enumerate(values):
        total += v
        if i >= n:
            total -= values[i - n]
        out.append(total / n if i >= n - 1 else None)
    return out


def ema(values, n):
    out, k, prev = [], 2 / (n + 1), None
    for i, v in enumerate(values):
        if i < n - 1:
            out.append(None)
            continue
        prev = sum(values[i - n + 1:i + 1]) / n if prev is None else v * k + prev * (1 - k)
        out.append(prev)
    return out


def rsi(values, n=14):
    """Wilder's RSI, same as TradingView's ta.rsi."""
    out = [None] * len(values)
    gains = losses = 0.0
    for i in range(1, len(values)):
        change = values[i] - values[i - 1]
        gain, loss = max(change, 0), max(-change, 0)
        if i <= n:
            gains += gain
            losses += loss
            if i == n:
                gains, losses = gains / n, losses / n
            else:
                continue
        else:
            gains = (gains * (n - 1) + gain) / n
            losses = (losses * (n - 1) + loss) / n
        out[i] = 100.0 if losses == 0 else 100 - 100 / (1 + gains / losses)
    return out


@dataclass
class Strategy:
    name: str = "base"
    params: dict = field(default_factory=dict)
    allow_short: bool = False

    def positions(self, bars) -> list[int]:
        raise NotImplementedError

    def pine(self) -> str:
        raise NotImplementedError

    def _pine_header(self, title: str) -> str:
        return ("//@version=6\n"
                f'strategy("{title}", overlay=true, initial_capital=10000, '
                "default_qty_type=strategy.percent_of_equity, default_qty_value=100, "
                "commission_type=strategy.commission.percent, commission_value=0.05)\n")

    def _pine_orders(self, long_cond: str, exit_cond: str) -> str:
        if self.allow_short:
            return (f"if {long_cond}\n    strategy.entry(\"Long\", strategy.long)\n"
                    f"if {exit_cond}\n    strategy.entry(\"Short\", strategy.short)\n")
        return (f"if {long_cond}\n    strategy.entry(\"Long\", strategy.long)\n"
                f"if {exit_cond}\n    strategy.close(\"Long\")\n")

    def _hold(self, enter, leave, n) -> list[int]:
        pos, out = 0, []
        for i in range(n):
            if enter[i]:
                pos = 1
            elif leave[i]:
                pos = -1 if self.allow_short else 0
            out.append(pos)
        return out


class MACross(Strategy):
    """Fast moving average crosses the slow one."""

    def __init__(self, fast=20, slow=50, kind="ema", allow_short=False):
        super().__init__(f"{kind.upper()} cross {fast}/{slow}",
                         {"fast": fast, "slow": slow, "kind": kind}, allow_short)

    def positions(self, bars):
        closes = [b["close"] for b in bars]
        f = (ema if self.params["kind"] == "ema" else sma)
        fast, slow = f(closes, self.params["fast"]), f(closes, self.params["slow"])
        n = len(bars)
        up = [i > 0 and None not in (fast[i], slow[i], fast[i-1], slow[i-1])
              and fast[i-1] <= slow[i-1] and fast[i] > slow[i] for i in range(n)]
        dn = [i > 0 and None not in (fast[i], slow[i], fast[i-1], slow[i-1])
              and fast[i-1] >= slow[i-1] and fast[i] < slow[i] for i in range(n)]
        return self._hold(up, dn, n)

    def pine(self):
        p, fn = self.params, "ta." + self.params["kind"]
        return (self._pine_header(self.name)
                + f"fast = {fn}(close, {p['fast']})\nslow = {fn}(close, {p['slow']})\n"
                + "plot(fast, color=color.teal)\nplot(slow, color=color.orange)\n"
                + self._pine_orders("ta.crossover(fast, slow)", "ta.crossunder(fast, slow)"))


class RSIReversion(Strategy):
    """Buy when RSI dips below the oversold line, sell when it rises above overbought."""

    def __init__(self, length=14, oversold=30, overbought=70, allow_short=False):
        super().__init__(f"RSI {length} {oversold}/{overbought}",
                         {"length": length, "oversold": oversold, "overbought": overbought},
                         allow_short)

    def positions(self, bars):
        p = self.params
        r = rsi([b["close"] for b in bars], p["length"])
        n = len(bars)
        enter = [i > 0 and r[i] is not None and r[i-1] is not None
                 and r[i-1] >= p["oversold"] > r[i] for i in range(n)]
        leave = [i > 0 and r[i] is not None and r[i-1] is not None
                 and r[i-1] <= p["overbought"] < r[i] for i in range(n)]
        return self._hold(enter, leave, n)

    def pine(self):
        p = self.params
        return (self._pine_header(self.name)
                + f"r = ta.rsi(close, {p['length']})\n"
                + self._pine_orders(f"ta.crossunder(r, {p['oversold']})",
                                    f"ta.crossover(r, {p['overbought']})"))


class Breakout(Strategy):
    """Donchian channel breakout: buy a new N-bar high, exit on a new M-bar low."""

    def __init__(self, entry=20, exit=10, allow_short=False):
        super().__init__(f"Breakout {entry}/{exit}", {"entry": entry, "exit": exit}, allow_short)

    def positions(self, bars):
        e, x, n = self.params["entry"], self.params["exit"], len(bars)
        enter = [i >= e and bars[i]["close"] > max(b["high"] for b in bars[i-e:i]) for i in range(n)]
        leave = [i >= x and bars[i]["close"] < min(b["low"] for b in bars[i-x:i]) for i in range(n)]
        return self._hold(enter, leave, n)

    def pine(self):
        p = self.params
        return (self._pine_header(self.name)
                + f"hi = ta.highest(high, {p['entry']})[1]\nlo = ta.lowest(low, {p['exit']})[1]\n"
                + "plot(hi, color=color.green)\nplot(lo, color=color.red)\n"
                + self._pine_orders("close > hi", "close < lo"))


def default_lineup() -> list[Strategy]:
    return [
        MACross(9, 21), MACross(20, 50), MACross(50, 200, kind="sma"),
        RSIReversion(14, 30, 70), RSIReversion(2, 10, 90),
        Breakout(20, 10), Breakout(55, 20),
    ]

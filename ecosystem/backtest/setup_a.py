"""j's ICT playbook, Setup A (PB Trading's sweep-and-reverse "patty swing"), as mechanical rules on 1-minute bars.

Long version (shorts are the mirror):
1. Key levels: previous day's RTH high/low (PDH/PDL), Asia 20:00-00:00, London 02:00-05:00 and
   pre-market 07:00-09:00 New York highs/lows.
2. Inside the entry window (09:30-10:15 ET) a manipulation leg runs down and trades through one of the lows.
   The leg starts at the highest high of the hour before the leg low and is at most `max_leg_bars` bars long.
   It must be clean: at least `clean_min` of its bars close down.
3. Inversion: within `inversion_within` bars of the leg low, a candle closes up through a bearish FVG that
   formed inside the leg, with a body at least `disp_mult` x the average body of the previous 20 bars.
4. Entry at market on that close. Stop `stop_ticks` beyond the whole leg. Target `rr` x the risk (1:1).
   Breakeven once price is `be_at_r` R in favor. Fail exit: a body closes back through the CE (midpoint)
   of the inverted gap. Flat at 10:30 ET.
5. Size: 2 MNQ if the stop is <= 100 points ($400 cap), else 1 MNQ if it fits, else skip; it must also fit
   the room left before the -$400 daily stop. Daily: done once green, max 5 trades, stop at -$400.
   After a trade, only a new sweep + inversion that starts after it closed counts.

Not modeled (the playbook's discretionary parts): 5m/15m FVGs as levels, HTF bias, SMT, news blackout.
This module only computes signals and simulates trades; it cannot place orders.
"""
from __future__ import annotations

from dataclasses import dataclass
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
POINT_VALUE = {"MNQ": 2.0, "NQ": 20.0, "MES": 5.0, "ES": 50.0}
ROUND_TURN = {"MNQ": 1.24, "NQ": 4.20, "MES": 1.24, "ES": 4.20}


def hm(bar) -> tuple[int, int]:
    t = bar["time"].astimezone(NY)
    return t.hour, t.minute


def _hm(text: str) -> tuple[int, int]:
    h, m = text.split(":")
    return int(h), int(m)


def ny_date(bar) -> str:
    return str(bar["time"].astimezone(NY).date())


@dataclass
class Signal:
    index: int          # the inversion candle; entry at market on its close
    side: int           # +1 long, -1 short
    stop: float
    ce: float           # midpoint of the inverted gap (fail exit level)
    leg_index: int      # bar of the leg's extreme
    level: str          # which key level was swept
    note: str


class SetupA:
    name = "ICT Setup A (sweep + inversion)"

    def __init__(self, window=("09:30", "10:15"), flat_by="10:30", max_leg_bars=30, inversion_within=15,
                 disp_mult=2.0, clean_min=0.6, stop_ticks=2, tick=0.25, rr=1.0, be_at_r=1.0, fail_exit=True,
                 levels=("pdh", "pdl", "asia", "london", "premarket"), symbol="MNQ", max_contracts=2,
                 risk_cap=400.0, daily_stop=400.0, max_trades=5, stop_when_green=True, slippage_ticks=1):
        self.window = (_hm(window[0]), _hm(window[1]))
        self.flat_by = _hm(flat_by)
        self.max_leg, self.within, self.disp, self.clean = max_leg_bars, inversion_within, disp_mult, clean_min
        self.stop_off, self.tick, self.rr, self.be, self.fail_exit = stop_ticks * tick, tick, rr, be_at_r, fail_exit
        self.level_names = set(levels)
        self.symbol, self.max_contracts, self.risk_cap = symbol, max_contracts, risk_cap
        self.daily_stop, self.max_trades, self.stop_green = daily_stop, max_trades, stop_when_green
        self.slip = slippage_ticks * tick
        self.pv = POINT_VALUE.get(symbol, 2.0)
        self.fee = ROUND_TURN.get(symbol, 1.24)

    # ---------- levels ----------
    def levels(self, prev_day: list[dict], day: list[dict]) -> dict[str, tuple[float, int]]:
        """name -> (price, +1 for a high / -1 for a low). prev_day and day are NY-calendar-date bar lists."""
        out: dict[str, tuple[float, int]] = {}

        def hl(name, bars):
            if bars and (name.split("_")[0] in self.level_names or name[:3] in self.level_names):
                out[name + "_high"] = (max(b["high"] for b in bars), 1)
                out[name + "_low"] = (min(b["low"] for b in bars), -1)

        rth = [b for b in prev_day if (9, 30) <= hm(b) < (16, 0)]
        if rth:                                   # the latest earlier day that had an RTH session
            rth = [b for b in rth if ny_date(b) == ny_date(rth[-1])]
        if rth and {"pdh", "pdl"} & self.level_names:
            if "pdh" in self.level_names:
                out["pdh"] = (max(b["high"] for b in rth), 1)
            if "pdl" in self.level_names:
                out["pdl"] = (min(b["low"] for b in rth), -1)
        last = ny_date(prev_day[-1]) if prev_day else ""
        hl("asia", [b for b in prev_day if hm(b) >= (20, 0) and ny_date(b) == last])
        hl("london", [b for b in day if (2, 0) <= hm(b) < (5, 0)])
        hl("premarket", [b for b in day if (7, 0) <= hm(b) < (9, 0)])
        return out

    # ---------- signals ----------
    def signals(self, day: list[dict], levels: dict, start: int = 0, last: int | None = None) -> list[Signal]:
        """Every Setup A trigger in `day` whose leg starts at or after bar `start`, up to bar `last`."""
        last = len(day) - 1 if last is None else last
        out = []
        bodies = [abs(b["close"] - b["open"]) for b in day]
        for i in range(max(start, 2), last + 1):
            if not (self.window[0] <= hm(day[i]) < self.window[1]):
                continue
            for side in (1, -1):
                sig = self._at(day, i, side, levels, start, bodies)
                if sig:
                    out.append(sig)
        return out

    def _at(self, day, i, side, levels, start, bodies) -> Signal | None:
        lo = max(start, i - self.within)
        if lo >= i:
            return None
        # leg extreme: lowest low (long) / highest high (short) in the last `within` bars
        rng = range(lo, i)
        j = min(rng, key=lambda k: day[k]["low"]) if side > 0 else max(rng, key=lambda k: day[k]["high"])
        if hm(day[j]) < self.window[0]:
            return None
        ext = day[j]["low"] if side > 0 else day[j]["high"]
        # the sweep: the leg extreme traded through a key level on the matching side
        swept = [n for n, (px, kind) in levels.items() if kind == -side and (ext < px if side > 0 else ext > px)]
        if not swept:
            return None
        # leg start: the opposite extreme of the 60 bars before the leg extreme
        back = range(max(start, j - 60), j + 1)
        s = max(back, key=lambda k: day[k]["high"]) if side > 0 else min(back, key=lambda k: day[k]["low"])
        if j - s < 2 or j - s > self.max_leg:
            return None
        top = day[s]["high"] if side > 0 else day[s]["low"]
        # the leg must have come from the other side of the level (it ran into it)
        swept = [n for n in swept if (top > levels[n][0] if side > 0 else top < levels[n][0])]
        if not swept:
            return None
        leg = day[s + 1:j + 1]
        with_leg = sum(1 for b in leg if (b["close"] < b["open"]) == (side > 0) and b["close"] != b["open"])
        if with_leg / len(leg) < self.clean:
            return None
        # inversion: the bar closes through a gap that formed inside the leg, with displacement
        b = day[i]
        body = (b["close"] - b["open"]) * side
        prior = bodies[max(0, i - 20):i]
        avg = sum(prior) / len(prior) if prior else 0
        if body <= 0 or not avg or body < self.disp * avg:
            return None
        for k in range(j, s + 1, -1):     # newest gap first
            if side > 0 and day[k - 2]["low"] > day[k]["high"]:
                g_lo, g_hi = day[k]["high"], day[k - 2]["low"]
                edge = g_hi
            elif side < 0 and day[k]["low"] > day[k - 2]["high"]:
                g_lo, g_hi = day[k - 2]["high"], day[k]["low"]
                edge = g_lo
            else:
                continue
            closes = [day[x]["close"] for x in range(k + 1, i)]
            if any((c > edge) if side > 0 else (c < edge) for c in closes):
                continue                   # already inverted before this bar
            if (b["close"] > edge) if side > 0 else (b["close"] < edge):
                stop = ext - side * self.stop_off
                return Signal(i, side, stop, (g_lo + g_hi) / 2, j, swept[0],
                              f"swept {swept[0]} {levels[swept[0]][0]}, leg {j - s} bars, "
                              f"inverted {'bearish' if side > 0 else 'bullish'} FVG {g_lo}-{g_hi}")
            return None
        return None

    # ---------- sizing ----------
    def contracts(self, risk_points: float, day_pnl: float) -> int:
        room = min(self.risk_cap, self.daily_stop + day_pnl)
        for n in range(self.max_contracts, 0, -1):
            if risk_points * self.pv * n + self.fee * n <= room + 1e-9 and risk_points * self.pv * n <= self.risk_cap:
                return n
        return 0

    # ---------- backtest ----------
    def run_day(self, prev_day: list[dict], day: list[dict]) -> list[dict]:
        levels = self.levels(prev_day, day)
        trades, day_pnl, start = [], 0.0, 0
        while len(trades) < self.max_trades:
            sigs = self.signals(day, levels, start)
            if not sigs:
                break
            sig = sigs[0]
            e_i = sig.index + 1
            if e_i >= len(day) or hm(day[e_i]) >= self.flat_by:
                break
            entry = day[e_i]["open"] + sig.side * self.slip
            risk = (entry - sig.stop) * sig.side
            n = self.contracts(risk, day_pnl) if risk > 0 else 0
            if not n:
                start = sig.index + 1
                continue
            target = entry + sig.side * self.rr * risk
            x_i, x_px, why = self._manage(day, e_i, sig, entry, risk, target)
            pts = (x_px - entry) * sig.side
            pnl = round(pts * self.pv * n - self.fee * n, 2)
            day_pnl += pnl
            trades.append({"day": ny_date(day[0]), "side": "long" if sig.side > 0 else "short", "contracts": n,
                           "entry_time": day[e_i]["time"].astimezone(NY).strftime("%Y-%m-%d %H:%M"),
                           "exit_time": day[x_i]["time"].astimezone(NY).strftime("%Y-%m-%d %H:%M"),
                           "entry": round(entry, 2), "stop": sig.stop, "target": round(target, 2),
                           "exit": round(x_px, 2), "why": why, "r": round(pts / risk, 2), "pnl": pnl,
                           "still_open": why == "end of data", "note": sig.note})
            start = x_i + 1
            if (self.stop_green and day_pnl > 0) or day_pnl <= -self.daily_stop:
                break
        return trades

    def _manage(self, day, e_i, sig, entry, risk, target):
        stop, side = sig.stop, sig.side
        for x in range(e_i, len(day)):
            b = day[x]
            if hm(b) >= self.flat_by:
                return x, b["open"], "flat 10:30"
            if (b["low"] <= stop) if side > 0 else (b["high"] >= stop):
                px = (min(stop, b["open"]) if side > 0 else max(stop, b["open"])) - side * self.slip
                return x, px, "breakeven" if stop == entry else "stop"
            if (b["high"] >= target) if side > 0 else (b["low"] <= target):
                return x, target, "target"
            if self.fail_exit and ((b["close"] < sig.ce) if side > 0 else (b["close"] > sig.ce)):
                return x, b["close"] - side * self.slip, "fail exit (CE)"
            if self.be and ((b["high"] - entry) * side if side > 0 else (entry - b["low"])) >= self.be * risk:
                stop = entry
        return len(day) - 1, day[-1]["close"], "end of data"


def split_days(bars: list[dict]) -> list[list[dict]]:
    days, cur, key = [], [], None
    for b in bars:
        k = ny_date(b)
        if k != key and cur:
            days.append(cur)
            cur = []
        key = k
        cur.append(b)
    if cur:
        days.append(cur)
    return days


def backtest(bars: list[dict], setup: SetupA | None = None) -> list[dict]:
    setup = setup or SetupA()
    days = split_days(bars)
    out = []
    for k in range(1, len(days)):
        day = days[k]
        if not any((9, 30) <= hm(b) < (10, 30) for b in day):
            continue
        prev = [b for d in days[max(0, k - 3):k] for b in d]   # covers Sunday evenings and holidays
        out += setup.run_day(prev, day)
    return out

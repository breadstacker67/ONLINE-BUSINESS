"""ICT setups for the futures lab. Each setup turns one trading day of bars into trade Candidates;
futures.run() fills them with bracket orders and applies the daily and account rules."""
from __future__ import annotations

from .futures import Candidate, ny_hm


def _hm(text: str) -> tuple[int, int]:
    h, m = text.split(":")
    return int(h), int(m)


class SilverBullet:
    """ICT Silver Bullet, as coded here (same logic as pine/silver_bullet_mnq.pine):

    1. Liquidity: the high and low of the reference window (default 9:30-10:00 New York).
    2. In the Silver Bullet window (default 10:00-11:00), price sweeps one side: trades above the
       reference high (buy-side taken) or below the reference low (sell-side taken).
    3. After that sweep, a fair value gap forms in the opposite direction
       (bearish FVG: this bar's high < the low two bars back; bullish FVG: low > the high two bars back).
    4. Entry: limit at the near edge of the FVG, valid until the window ends.
       Stop: beyond the sweep's extreme plus a buffer. Target: `rr` times the risk.
    """
    name = "ICT Silver Bullet"

    def __init__(self, window=("10:00", "11:00"), ref=("09:30", "10:00"), rr: float = 2.0,
                 stop_buffer_ticks: int = 2, tick: float = 0.25, min_gap_ticks: int = 1,
                 max_risk_points: float = 0.0):
        self.window = (_hm(window[0]), _hm(window[1]))
        self.ref = (_hm(ref[0]), _hm(ref[1]))
        self.rr, self.tick = rr, tick
        self.buffer = stop_buffer_ticks * tick
        self.min_gap = min_gap_ticks * tick
        self.max_risk = max_risk_points
        self.params = {"window": window, "ref": ref, "rr": rr, "stop_buffer_ticks": stop_buffer_ticks,
                       "min_gap_ticks": min_gap_ticks, "max_risk_points": max_risk_points}

    def candidates(self, day: list[dict]) -> list[Candidate]:
        in_ref = [b for b in day if self.ref[0] <= ny_hm(b) < self.ref[1]]
        if not in_ref:
            return []
        ref_high = max(b["high"] for b in in_ref)
        ref_low = min(b["low"] for b in in_ref)
        idx = [i for i, b in enumerate(day) if self.window[0] <= ny_hm(b) < self.window[1]]
        if not idx:
            return []
        last = idx[-1]
        out: list[Candidate] = []
        swept_high = swept_low = None   # running extreme since the sweep
        for i in idx:
            b = day[i]
            if b["high"] > ref_high:
                swept_high = max(swept_high or b["high"], b["high"])
            if b["low"] < ref_low:
                swept_low = min(swept_low or b["low"], b["low"])
            if i < 2:
                continue
            # bearish FVG after buy-side liquidity was taken -> short
            if swept_high is not None and day[i - 2]["low"] - b["high"] >= self.min_gap:
                stop = swept_high + self.buffer
                if not self.max_risk or stop - b["high"] <= self.max_risk:
                    out.append(Candidate(signal=i, side=-1, limit=b["high"], stop=stop, rr=self.rr, expire=last,
                                         note=f"swept {ref_high} high, bearish FVG {b['high']}-{day[i - 2]['low']}"))
            # bullish FVG after sell-side liquidity was taken -> long
            if swept_low is not None and b["low"] - day[i - 2]["high"] >= self.min_gap:
                stop = swept_low - self.buffer
                if not self.max_risk or b["low"] - stop <= self.max_risk:
                    out.append(Candidate(signal=i, side=1, limit=b["low"], stop=stop, rr=self.rr, expire=last,
                                         note=f"swept {ref_low} low, bullish FVG {day[i - 2]['high']}-{b['low']}"))
        return out

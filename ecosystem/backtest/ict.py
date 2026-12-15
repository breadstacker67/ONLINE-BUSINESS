"""ICT setups for the futures lab. Each setup turns one trading day of bars into trade Candidates;
futures.run() fills them with bracket orders and applies the daily and account rules."""
from __future__ import annotations

from .futures import NY, Candidate, ny_hm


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

    Optional filters (all off by default; the paper trader turns on the ones research kept):
    - bias: higher-timeframe bias from the New York midnight open. Shorts only when the entry is above
      the midnight open (premium), longs only when it is below (discount).
    - entry_cutoff_min: only take signals whose bar opens in the first N minutes of the window.
    - skip_quiet_pct: skip the day when the reference range is in the quietest N% of the previous
      `quiet_lookback` days (needs at least 10 earlier days; days are remembered as candidates() sees them).
    """
    name = "ICT Silver Bullet"

    def __init__(self, window=("10:00", "11:00"), ref=("09:30", "10:00"), rr: float = 2.0,
                 stop_buffer_ticks: int = 2, tick: float = 0.25, min_gap_ticks: int = 1,
                 max_risk_points: float = 0.0, bias: bool = False, entry_cutoff_min: int = 0,
                 skip_quiet_pct: float = 0.0, quiet_lookback: int = 40):
        self.window = (_hm(window[0]), _hm(window[1]))
        self.ref = (_hm(ref[0]), _hm(ref[1]))
        self.rr, self.tick = rr, tick
        self.buffer = stop_buffer_ticks * tick
        self.min_gap = min_gap_ticks * tick
        self.max_risk = max_risk_points
        self.bias, self.cutoff = bias, entry_cutoff_min
        self.skip_quiet_pct, self.quiet_lookback = skip_quiet_pct, quiet_lookback
        self.ref_ranges: dict[str, float] = {}     # NY date -> reference range, for the quiet-day filter
        self.last_skip = ""                       # why the last day was skipped, for logs
        self.params = {"window": window, "ref": ref, "rr": rr, "stop_buffer_ticks": stop_buffer_ticks,
                       "min_gap_ticks": min_gap_ticks, "max_risk_points": max_risk_points, "bias": bias,
                       "entry_cutoff_min": entry_cutoff_min, "skip_quiet_pct": skip_quiet_pct}

    def quiet_cutoff(self, day_key: str) -> float | None:
        """Reference range at the skip_quiet_pct percentile of the earlier days, or None if too few."""
        prior = [v for k, v in sorted(self.ref_ranges.items()) if k < day_key][-self.quiet_lookback:]
        if not self.skip_quiet_pct or len(prior) < 10:
            return None
        prior.sort()
        return prior[min(len(prior) - 1, int(len(prior) * self.skip_quiet_pct / 100))]

    def candidates(self, day: list[dict]) -> list[Candidate]:
        self.last_skip = ""
        in_ref = [b for b in day if self.ref[0] <= ny_hm(b) < self.ref[1]]
        if not in_ref:
            return []
        ref_high = max(b["high"] for b in in_ref)
        ref_low = min(b["low"] for b in in_ref)
        day_key = str(day[0]["time"].astimezone(NY).date())
        if ny_hm(day[-1]) >= self.ref[1]:          # the reference window is complete
            self.ref_ranges[day_key] = ref_high - ref_low
            cut = self.quiet_cutoff(day_key)
            if cut is not None and ref_high - ref_low < cut:
                self.last_skip = (f"quiet day: {ref_high - ref_low:.2f} pt range is in the quietest "
                                  f"{self.skip_quiet_pct:.0f}% (under {cut:.2f})")
                return []
        mid = [b for b in day if ny_hm(b) >= (0, 0)]
        midnight_open = mid[0]["open"] if mid and ny_hm(mid[0]) < (0, 30) else None
        end_cut = self.window[0][0] * 60 + self.window[0][1] + self.cutoff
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
            h, m = ny_hm(b)
            if self.cutoff and h * 60 + m >= end_cut:
                continue
            # bearish FVG after buy-side liquidity was taken -> short
            if swept_high is not None and day[i - 2]["low"] - b["high"] >= self.min_gap:
                stop = swept_high + self.buffer
                if self.bias and (midnight_open is None or b["high"] <= midnight_open):
                    pass
                elif not self.max_risk or stop - b["high"] <= self.max_risk:
                    out.append(Candidate(signal=i, side=-1, limit=b["high"], stop=stop, rr=self.rr, expire=last,
                                         note=f"swept {ref_high} high, bearish FVG {b['high']}-{day[i - 2]['low']}"))
            # bullish FVG after sell-side liquidity was taken -> long
            if swept_low is not None and b["low"] - day[i - 2]["high"] >= self.min_gap:
                stop = swept_low - self.buffer
                if self.bias and (midnight_open is None or b["low"] >= midnight_open):
                    pass
                elif not self.max_risk or b["low"] - stop <= self.max_risk:
                    out.append(Candidate(signal=i, side=1, limit=b["low"], stop=stop, rr=self.rr, expire=last,
                                         note=f"swept {ref_low} low, bullish FVG {day[i - 2]['high']}-{b['low']}"))
        return out

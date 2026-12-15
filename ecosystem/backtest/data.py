"""Price data: TradingView CSV exports, Yahoo Finance download, or synthetic demo data."""
from __future__ import annotations

import csv
import json
import math
import random
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

Bar = dict  # {"time": datetime, "open", "high", "low", "close", "volume"}


def _parse_time(value: str) -> datetime:
    value = value.strip()
    if value.isdigit():  # unix seconds, TradingView's default export
        return datetime.fromtimestamp(int(value), tz=timezone.utc)
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def load_csv(path: str | Path) -> list[Bar]:
    """Reads a CSV with time/open/high/low/close[/volume] columns.
    Works with TradingView's "Export chart data" files."""
    bars = []
    with open(path, newline="") as fh:
        for row in csv.DictReader(fh):
            row = {k.strip().lower(): v for k, v in row.items() if k}
            when = row.get("time") or row.get("date") or row.get("datetime")
            if not when or not row.get("close"):
                continue
            bars.append({
                "time": _parse_time(when),
                "open": float(row["open"]),
                "high": float(row["high"]),
                "low": float(row["low"]),
                "close": float(row["close"]),
                "volume": float(row.get("volume") or 0),
            })
    bars.sort(key=lambda b: b["time"])
    return bars


def download_yahoo(symbol: str, period: str = "2y", interval: str = "1d") -> list[Bar]:
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
           f"?range={period}&interval={interval}")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        payload = json.load(resp)
    result = payload["chart"]["result"][0]
    quote = result["indicators"]["quote"][0]
    bars = []
    for i, ts in enumerate(result["timestamp"]):
        if quote["close"][i] is None:
            continue
        bars.append({
            "time": datetime.fromtimestamp(ts, tz=timezone.utc),
            "open": quote["open"][i], "high": quote["high"][i],
            "low": quote["low"][i], "close": quote["close"][i],
            "volume": quote["volume"][i] or 0,
        })
    return bars


def synthetic(n: int = 500, start: float = 100.0, seed: int = 7,
              drift: float = 0.0004, vol: float = 0.018) -> list[Bar]:
    """Random-walk daily bars so everything runs offline. Not real market data."""
    rng = random.Random(seed)
    price = start
    t0 = datetime(2024, 1, 1, tzinfo=timezone.utc)
    bars = []
    for i in range(n):
        open_ = price
        close = open_ * math.exp(drift + vol * rng.gauss(0, 1))
        high = max(open_, close) * (1 + abs(rng.gauss(0, vol / 3)))
        low = min(open_, close) * (1 - abs(rng.gauss(0, vol / 3)))
        bars.append({"time": t0 + timedelta(days=i), "open": open_, "high": high,
                     "low": low, "close": close, "volume": rng.randint(100_000, 1_000_000)})
        price = close
    return bars


YAHOO_INTRADAY_RANGE = {"1m": "7d", "2m": "60d", "5m": "60d", "15m": "60d", "30m": "60d", "60m": "730d", "1h": "730d"}


def synthetic_intraday(days: int = 60, start: float = 21000.0, seed: int = 11, minutes: int = 5) -> list[Bar]:
    """Random-walk 24h futures bars (Sun-Fri, 18:00-17:00 New York) so the futures lab runs offline.
    Not real market data: use it only to check the plumbing."""
    from zoneinfo import ZoneInfo
    ny = ZoneInfo("America/New_York")
    rng = random.Random(seed)
    price, bars = start, []
    day = datetime(2026, 9, 1)
    made = 0
    while made < days:
        day += timedelta(days=1)
        if day.weekday() >= 5:
            continue
        made += 1
        t = datetime(day.year, day.month, day.day, 18, 0, tzinfo=ny) - timedelta(days=1)
        end = datetime(day.year, day.month, day.day, 17, 0, tzinfo=ny)
        while t < end:
            hour = t.hour + t.minute / 60
            vol = 0.0011 if 9.5 <= hour < 11.5 else 0.0006 if 2 <= hour < 16 else 0.0003
            open_ = price
            close = open_ * math.exp(vol * rng.gauss(0, 1))
            high = max(open_, close) * (1 + abs(rng.gauss(0, vol / 2)))
            low = min(open_, close) * (1 - abs(rng.gauss(0, vol / 2)))
            r = lambda x: round(x * 4) / 4  # MNQ tick 0.25
            bars.append({"time": t.astimezone(timezone.utc), "open": r(open_), "high": r(high), "low": r(low),
                         "close": r(close), "volume": rng.randint(200, 5000)})
            price = close
            t += timedelta(minutes=minutes)
    return bars


def get_bars(source: str) -> tuple[list[Bar], str]:
    """source: path to a CSV, 'yahoo:SPY', 'yahoo:MNQ=F:5m' (intraday, last 60 days),
    'topstepx:MNQ:5m', 'demo', 'demo:SPY' or 'demo-intraday:MNQ'. Returns (bars, label)."""
    if source.startswith("demo-intraday"):
        name = source.split(":", 1)[1] if ":" in source else "MNQ"
        return synthetic_intraday(), f"{name} 5m (synthetic intraday demo data, not real)"
    if source.startswith("topstepx:"):
        from ..topstepx import TopstepX
        parts = source.split(":")
        symbol, tf = parts[1], (parts[2] if len(parts) > 2 else "5m")
        return TopstepX().bars(symbol, tf), f"{symbol} {tf} (TopstepX)"
    if source == "demo" or source.startswith("demo:"):
        name = source.split(":", 1)[1] if ":" in source else "DEMO"
        seed = sum(ord(c) * (i + 1) for i, c in enumerate(name))
        return synthetic(seed=seed), f"{name} (synthetic demo data)"
    if source.startswith("yahoo:"):
        parts = source.split(":")
        symbol = parts[1]
        if len(parts) > 2:  # intraday, e.g. yahoo:MNQ=F:5m
            tf = parts[2]
            return download_yahoo(symbol, YAHOO_INTRADAY_RANGE.get(tf, "60d"), tf), f"{symbol} {tf} (Yahoo)"
        return download_yahoo(symbol), symbol
    return load_csv(source), Path(source).stem

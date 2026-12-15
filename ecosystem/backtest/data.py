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


def get_bars(source: str) -> tuple[list[Bar], str]:
    """source: path to a CSV, 'yahoo:SPY', 'topstepx:MNQ:5m', 'demo' or 'demo:SPY'.
    Returns (bars, label)."""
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
        symbol = source.split(":", 1)[1]
        return download_yahoo(symbol), symbol
    return load_csv(source), Path(source).stem

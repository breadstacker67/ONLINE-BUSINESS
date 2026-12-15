"""Runs the futures setups for the Backtesting Lab (Bea) and `python run.py lab`. Research only."""
from __future__ import annotations

import csv
from pathlib import Path

from .. import config
from . import data, futures, ict

SETUPS = {"silver_bullet": ict.SilverBullet}
TV_FOLDER = config.ROOT / "inputs" / "tradingview"


def resolve_source(source: str) -> str:
    """'tradingview' means the newest CSV you exported from TradingView into inputs/tradingview/."""
    if source != "tradingview":
        return source
    files = sorted(TV_FOLDER.glob("*.csv"), key=lambda p: p.stat().st_mtime)
    if not files:
        raise FileNotFoundError("no TradingView export in inputs/tradingview/ (Export chart data → save the CSV there)")
    return str(files[-1])


def make_setup(name: str, cfg: dict):
    if name not in SETUPS:
        raise ValueError(f"unknown setup '{name}'. Choose from: {', '.join(SETUPS)}")
    return SETUPS[name](**cfg.get(name, {}))


def run_lab(cfg: dict, source: str | None = None, setups: list[str] | None = None, out: Path | None = None) -> list[dict]:
    src = resolve_source(source or cfg.get("source", "demo-intraday:MNQ"))
    bars, label = data.get_bars(src)
    rules = futures.Rules(**cfg.get("rules", {}))
    symbol = cfg.get("symbol", "MNQ")
    rows = []
    for name in setups or cfg.get("setups", ["silver_bullet"]):
        setup = make_setup(name, cfg)
        full = futures.run(setup, bars, symbol, rules)
        ins, oos = futures.walk_forward(setup, bars, symbol, rules)
        stats = full.stats()
        stats.update(data=label, bars=len(bars), params=setup.params,
                     in_sample=ins.stats(), out_of_sample=oos.stats(),
                     first_day=next(iter(sorted(full.daily)), None), last_day=next(iter(sorted(full.daily, reverse=True)), None))
        stats["in_sample"].pop("topstep", None)
        stats["out_of_sample"].pop("topstep", None)
        if out:
            out.mkdir(parents=True, exist_ok=True)
            path = out / f"{name}_trades.csv"
            with open(path, "w", newline="") as fh:
                cols = ["day", "side", "entry_time", "exit_time", "entry", "stop", "target", "exit", "why", "points", "r", "pnl", "note"]
                w = csv.DictWriter(fh, fieldnames=cols)
                w.writeheader()
                w.writerows(full.trades)
            stats["trades_csv"] = str(path.relative_to(config.ROOT))
        stats["pine"] = "pine/silver_bullet_mnq.pine" if name == "silver_bullet" else None
        rows.append(stats)
    return rows

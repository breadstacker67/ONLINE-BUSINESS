from __future__ import annotations

import json

from .. import config
from ..backtest import data, engine
from ..backtest.strategies import default_lineup
from .base import Agent


class BacktestAgent(Agent):
    """Tests every strategy on every watchlist symbol, checks it out-of-sample,
    and exports the winners as Pine Script for TradingView."""
    id = "backtester"
    name = "Bea"
    role = "Trading Department: strategy research & backtests"

    def run(self, settings: dict) -> dict:
        out = config.RUNTIME / "backtests"
        (out / "pine").mkdir(parents=True, exist_ok=True)
        approved, table = {}, []
        for symbol in settings["watchlist"]:
            source = f"{settings['data_source']}:{symbol}"
            try:
                bars, label = data.get_bars(source)
            except Exception as exc:
                self.log(f"{symbol}: no data ({exc})")
                continue
            results = []
            for strat in default_lineup():
                ins, oos = engine.walk_forward(strat, bars)
                full = engine.run(strat, bars)
                results.append((full, ins, oos, strat))
            ranked = engine.rank([r[0] for r in results])
            best = ranked[0]
            full, ins, oos, strat = next(r for r in results if r[0] is best)
            passed = oos.net_profit_pct > 0 and full.trades >= 5
            pine_path = out / "pine" / f"{symbol}_{strat.name.replace(' ', '_').replace('/', '-')}.pine"
            pine_path.write_text(strat.pine())
            row = {"symbol": symbol, "data": label, "best": best.summary(),
                   "in_sample_pct": round(ins.net_profit_pct, 2),
                   "out_of_sample_pct": round(oos.net_profit_pct, 2),
                   "approved_for_trading": passed,
                   "pine": str(pine_path.relative_to(config.ROOT))}
            table.append(row)
            if passed:
                approved[symbol] = {"class": type(strat).__name__, "params": strat.params}
            self.log(f"{symbol}: best {strat.name} {best.net_profit_pct:+.1f}% "
                     f"(OOS {oos.net_profit_pct:+.1f}%) {'approved' if passed else 'rejected'}")
        (out / "results.json").write_text(json.dumps(table, indent=2, default=str))
        (config.RUNTIME / "approved_strategies.json").write_text(json.dumps(approved, indent=2))
        self.report(status=f"{len(approved)}/{len(table)} approved", results=table)
        return {"results": table, "approved": approved}

from __future__ import annotations

import json

from .. import config, topstepx
from ..backtest import data, engine
from ..backtest.strategies import default_lineup
from .base import Agent


class BacktestAgent(Agent):
    """Tests every strategy on every watchlist symbol, checks it out-of-sample,
    and exports the winners as Pine Script for TradingView. When TopstepX is
    connected it also backtests your futures on TopstepX price data (research only:
    nothing is ever traded on TopstepX)."""
    id = "backtester"
    name = "Bea"
    role = "Backtesting Lab"

    def _test(self, symbol: str, source: str, venue: str, out) -> dict | None:
        try:
            bars, label = data.get_bars(source)
        except Exception as exc:
            self.log(f"{symbol}: no data from {venue} ({exc})")
            return None
        if len(bars) < 60:
            self.log(f"{symbol}: only {len(bars)} bars from {venue}, skipping")
            return None
        results = []
        for strat in default_lineup():
            ins, oos = engine.walk_forward(strat, bars)
            results.append((engine.run(strat, bars), ins, oos, strat))
        best = engine.rank([r[0] for r in results])[0]
        full, ins, oos, strat = next(r for r in results if r[0] is best)
        passed = oos.net_profit_pct > 0 and full.trades >= 5
        safe = f"{symbol}_{strat.name}".replace(" ", "_").replace("/", "-")
        pine_path = out / "pine" / f"{safe}.pine"
        pine_path.write_text(strat.pine())
        self.log(f"{symbol} [{venue}]: best {strat.name} {best.net_profit_pct:+.1f}% "
                 f"(OOS {oos.net_profit_pct:+.1f}%) {'passed' if passed else 'rejected'}")
        return {"symbol": symbol, "venue": venue, "data": label, "bars": len(bars),
                "best": best.summary(), "in_sample_pct": round(ins.net_profit_pct, 2),
                "out_of_sample_pct": round(oos.net_profit_pct, 2), "approved_for_trading": passed,
                "pine": str(pine_path.relative_to(config.ROOT)),
                "_spec": {"class": type(strat).__name__, "params": strat.params}}

    def run(self, settings: dict) -> dict:
        out = config.RUNTIME / "backtests"
        (out / "pine").mkdir(parents=True, exist_ok=True)
        approved, table = {}, []
        for symbol in settings["watchlist"]:
            row = self._test(symbol, f"{settings['data_source']}:{symbol}", settings["data_source"], out)
            if row:
                table.append(row)
                if row["approved_for_trading"]:
                    approved[symbol] = row["_spec"]  # Tess may paper/sim trade these

        tsx = settings.get("topstepx", {})
        accounts = []
        if topstepx.configured() and tsx.get("enabled", True):
            try:
                accounts = topstepx.TopstepX().accounts()
                self.log(f"Connected to TopstepX: {len(accounts)} account(s)")
            except Exception as exc:
                self.log(f"TopstepX login failed: {exc}")
            if accounts:
                for symbol in tsx.get("symbols", []):
                    row = self._test(symbol, f"topstepx:{symbol}:{tsx.get('timeframe', '5m')}", "TopstepX", out)
                    if row:
                        table.append(row)  # research only, never added to `approved`
        elif not topstepx.configured():
            self.log("TopstepX not connected (add PROJECTX_USERNAME / PROJECTX_API_KEY to .env)")

        futures_rows = []
        lab_cfg = settings.get("futures_lab")
        if lab_cfg:
            from ..backtest import lab
            for source in (lab_cfg.get("source"), lab_cfg.get("fallback_source")):
                if not source:
                    continue
                try:
                    futures_rows = lab.run_lab(lab_cfg, source=source, out=out / "futures")
                    break
                except Exception as exc:
                    self.log(f"Futures lab: {source} unavailable ({exc})")
            for r in futures_rows:
                self.log(f"{r['setup']} on {r['data']}: {r['trades']} trades, {r['win_rate']}% wins, "
                         f"net ${r['net']:,.0f}, Topstep check {r['topstep']['status']}")

        for row in table:
            row.pop("_spec", None)
        (out / "results.json").write_text(json.dumps(table, indent=2, default=str))
        (config.RUNTIME / "approved_strategies.json").write_text(json.dumps(approved, indent=2))
        self.report(status=f"{sum(r['approved_for_trading'] for r in table)}/{len(table)} passed",
                    results=table, futures=futures_rows,
                    topstepx={"connected": bool(accounts), "accounts": accounts})
        return {"results": table, "approved": approved, "topstepx_accounts": accounts, "futures": futures_rows}

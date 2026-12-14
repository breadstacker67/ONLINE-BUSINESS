from ecosystem.backtest import data, engine
from ecosystem.backtest.strategies import MACross, RSIReversion, Breakout, default_lineup, ema, rsi, sma


def bars_from(closes):
    return [{"time": i, "open": c, "high": c, "low": c, "close": c, "volume": 0} for i, c in enumerate(closes)]


def test_indicators():
    assert sma([1, 2, 3, 4], 2) == [None, 1.5, 2.5, 3.5]
    assert ema([2, 2, 2, 2], 3)[-1] == 2
    up = rsi(list(range(1, 30)), 14)
    assert up[13] is None and up[14] == 100.0


def test_fills_on_next_open():
    # rising then falling: a 2/3 MA cross should go long after the cross bar
    closes = [10, 9, 8, 9, 10, 11, 12, 13, 12, 11, 10, 9]
    strat = MACross(2, 3, kind="sma")
    res = engine.run(strat, bars_from(closes), commission_pct=0)
    assert res.trades >= 1
    first = res.trade_log[0]
    pos = strat.positions(bars_from(closes))
    entry_bar = pos.index(1) + 1
    assert first["entry"] == closes[entry_bar]


def test_buy_and_hold_matches_when_always_long():
    class AlwaysLong(MACross):
        def positions(self, bars):
            return [1] * len(bars)
    closes = [100, 110, 121]
    res = engine.run(AlwaysLong(), bars_from(closes), commission_pct=0)
    # enters at bar 1 open (110), exits at last close (121)
    assert round(res.net_profit_pct, 6) == round((121 / 110 - 1) * 100, 6)


def test_lineup_runs_and_exports_pine():
    bars, _ = data.get_bars("demo:SPY")
    for s in default_lineup():
        r = engine.run(s, bars)
        assert r.max_drawdown_pct >= 0
        pine = s.pine()
        assert pine.startswith("//@version=6") and "strategy(" in pine


def test_tradingview_csv(tmp_path):
    f = tmp_path / "BINANCE_BTCUSDT, 1D.csv"
    f.write_text("time,open,high,low,close,Volume\n1700000000,1,2,0.5,1.5,10\n1700086400,1.5,2,1,1.8,12\n")
    bars = data.load_csv(f)
    assert len(bars) == 2 and bars[1]["close"] == 1.8

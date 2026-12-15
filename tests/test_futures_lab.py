import csv
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from ecosystem.backtest import data, futures, ict, lab

NY = ZoneInfo("America/New_York")


def bar(t, o, h, l, c):
    return {"time": t.astimezone(timezone.utc), "open": o, "high": h, "low": l, "close": c, "volume": 1}


def scripted_day(day=datetime(2026, 3, 3), rally_after=True):
    """9:30-10:00 range 100-110; 10:05 sweeps 112 (buy-side); 10:15 bearish FVG; retrace fills; then target or stop."""
    t = lambda h, m: datetime(day.year, day.month, day.day, h, m, tzinfo=NY)
    bars = [bar(t(9, 30 + 5 * k), 105, 110, 100, 105) for k in range(6)]          # reference range
    bars += [bar(t(10, 0), 105, 109, 104, 108),
             bar(t(10, 5), 108, 112, 107, 109),     # sweeps 110 high -> extreme 112
             bar(t(10, 10), 109, 109.5, 103, 103.5),  # displacement down; low 103
             bar(t(10, 15), 103.5, 102, 96, 97),    # high 102 < low[2] 107 -> bearish FVG, limit 102
             bar(t(10, 20), 97, 102.5, 96.5, 101),  # retrace fills the short at 102
             ]
    if rally_after:
        bars.append(bar(t(10, 25), 101, 113, 100, 112.5))       # stop (112 + 0.5 buffer = 112.5) hit
    else:
        bars.append(bar(t(10, 25), 101, 101.5, 80, 81))          # target 102 - 2*10.5 = 81 hit
    bars += [bar(t(15, 55), 90, 90, 90, 90), bar(t(16, 0), 90, 90, 90, 90)]
    return bars


def test_silver_bullet_short_hits_target():
    r = futures.run(ict.SilverBullet(), scripted_day(rally_after=False), "MNQ", futures.Rules(slippage_ticks=0))
    assert len(r.trades) == 1
    t = r.trades[0]
    assert t["side"] == "short" and t["entry"] == 102 and t["stop"] == 112.5 and t["why"] == "target"
    assert t["r"] == 2.0 and t["pnl"] == round(21 * 2 - 1.24, 2)   # 21 points x $2 - commission


def test_stop_and_daily_rules():
    r = futures.run(ict.SilverBullet(), scripted_day(rally_after=True), "MNQ", futures.Rules(slippage_ticks=0))
    assert r.trades[0]["why"] == "stop" and r.trades[0]["r"] == -1.0


def test_topstep_trailing_drawdown():
    rules = futures.Rules()
    assert futures.topstep_check({"d1": 1500, "d2": -1000, "d3": -1600}, rules)["status"] == "failed"   # floor trails to 49,500
    ok = futures.topstep_check({"d1": 1000, "d2": 1100, "d3": 1000}, rules)
    assert ok["status"] == "passed" and ok["days"] == 3
    big = futures.topstep_check({"d1": 2900, "d2": 200}, rules)       # one day is >50% of profit
    assert big["status"] == "not yet"


def test_tradingview_csv_export(tmp_path, monkeypatch):
    bars = data.synthetic_intraday(days=12)
    folder = tmp_path / "tv"
    folder.mkdir()
    with open(folder / "CME_MINI_MNQ1!, 5.csv", "w", newline="") as fh:   # TradingView's export layout
        w = csv.writer(fh)
        w.writerow(["time", "open", "high", "low", "close", "Volume"])
        for b in bars:
            w.writerow([int(b["time"].timestamp()), b["open"], b["high"], b["low"], b["close"], b["volume"]])
    monkeypatch.setattr(lab, "TV_FOLDER", folder)
    monkeypatch.setattr(lab.config, "ROOT", tmp_path)
    rows = lab.run_lab({"source": "tradingview", "symbol": "MNQ"}, out=tmp_path / "out")
    assert rows[0]["days"] == 12 and rows[0]["bars"] == len(bars)
    assert (tmp_path / "out" / "silver_bullet_trades.csv").exists()
    assert rows[0]["topstep"]["status"] in ("passed", "failed", "not yet")

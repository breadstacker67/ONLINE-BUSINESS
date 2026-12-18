import json
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from ecosystem import papertrade
from ecosystem.backtest import setup_a

NY = ZoneInfo("America/New_York")


def bar(t, o, h, l, c):
    return {"time": t.astimezone(timezone.utc), "open": o, "high": h, "low": l, "close": c, "volume": 1}


def make_bars(after=None):
    """Dec 16 (prev day, RTH 104.5-105.5) + Dec 17: flat, a clean 10-bar leg from 106 down through PDL 104.5
    (09:41-09:50), then a big up candle at 09:51 that closes through the leg's newest bearish FVG."""
    out = []
    t = datetime(2026, 12, 16, 9, 30, tzinfo=NY)
    while t < datetime(2026, 12, 17, 9, 40, tzinfo=NY):
        if (9, 30) <= (t.hour, t.minute) < (16, 0) or t.hour >= 18 or t.hour < 9 or (t.hour, t.minute) >= (9, 30):
            out.append(bar(t, 105.0, 105.25 if t.day == 17 else 105.5, 104.75 if t.day == 17 else 104.5, 105.0))
        t += timedelta(minutes=1)
    out.append(bar(datetime(2026, 12, 17, 9, 40, tzinfo=NY), 105.75, 106.0, 105.5, 105.8))
    for k in range(1, 11):
        o = 105.8 - k
        out.append(bar(datetime(2026, 12, 17, 9, 40 + k, tzinfo=NY), o, o + 0.1, o - 1.1, o - 1.0))
    out.append(bar(datetime(2026, 12, 17, 9, 51, tzinfo=NY), 95.9, 104.1, 95.8, 104.0))
    for b in (after or [(104.0, 115.0, 103.9, 114.5)]):
        out.append(bar(out[-1]["time"].astimezone(NY) + timedelta(minutes=1), *b))
    return out


def test_signal_long_after_pdl_sweep_and_inversion():
    bars = make_bars()
    days = setup_a.split_days(bars)
    prev, day = [b for d in days[:-1] for b in d], days[-1]
    S = setup_a.SetupA()
    lv = S.levels(prev, day)
    assert lv["pdl"] == (104.5, -1)
    sigs = S.signals(day, lv)
    assert sigs and sigs[0].side == 1
    assert day[sigs[0].index]["time"].astimezone(NY).strftime("%H:%M") == "09:51"
    assert sigs[0].stop == pytest.approx(94.7 - 0.5)


NOFILTER = {"premarket_min": 0, "overnight_min": 0}


def test_backtest_half_off_then_target():
    t, = setup_a.backtest(make_bars(), setup_a.SetupA(**NOFILTER))
    # 10.05 pt risk = $20.10/MNQ -> 8 MNQ so 1R >= $150; 4 off at 0.5R, 4 at 1R
    assert t["side"] == "long" and t["contracts"] == 8 and t["why"] == "half at 0.5R, rest target"
    assert t["pnl"] == pytest.approx(4 * 5.025 * 2 + 4 * 10.05 * 2 - 8 * 1.24, abs=0.01)
    assert t["r"] == 0.75


def test_breakeven_after_half():
    after = [(104.0, 110.0, 103.9, 109.0), (109.0, 109.1, 104.0, 104.5)]   # 0.5R, then back to entry
    t, = setup_a.backtest(make_bars(after=after), setup_a.SetupA(**NOFILTER))
    assert t["why"] == "half at 0.5R, rest breakeven"
    assert t["pnl"] == pytest.approx(4 * 5.025 * 2 + 4 * -0.25 * 2 - 8 * 1.24, abs=0.01)


def test_choppy_leg_is_skipped():
    S = setup_a.SetupA(clean_min=1.01, **NOFILTER)
    assert setup_a.backtest(make_bars(), S) == []


def test_sizing():
    S = setup_a.SetupA()
    assert S.contracts(60, 0) == 2         # 1R = $240 already
    assert S.contracts(10, 0) == 8         # $20/MNQ -> 8 for 1R >= $150
    assert S.contracts(1, 0) == 20         # capped at max_contracts
    assert S.contracts(150, 0) == 1        # 2 MNQ would risk $600
    assert S.contracts(60, -200) == 1      # only $200 of room left today
    assert S.contracts(250, 0) == 0
    assert [S.partial_size(n) for n in (1, 2, 3, 4, 8)] == [0, 1, 2, 2, 4]


def test_day_filter():
    days = setup_a.split_days(make_bars())
    prev, day = [b for d in days[:-1] for b in d], days[-1]
    S = setup_a.SetupA()
    # pre-market range 0.5 pt, overnight ~1 pt
    assert S.day_filter(prev, day, 1.0) == ""
    assert "pre-market" in S.day_filter(prev, day, 10.0)
    assert "overnight" in setup_a.SetupA(premarket_min=0).day_filter(prev, day, 10.0)
    assert S.day_filter(prev, day, None)


# ---------- the live bot against a fake practice account ----------

@pytest.fixture
def files(tmp_path, monkeypatch):
    for name in ("KILL", "STATE", "TRADES", "EVENTS", "STATUS"):
        monkeypatch.setattr(papertrade, name, tmp_path / getattr(papertrade, name).name)
    monkeypatch.setattr(papertrade, "DIR", tmp_path)
    monkeypatch.setattr(papertrade.notify, "push", lambda *a, **k: False)
    monkeypatch.setattr(papertrade, "settings", lambda: json.loads(json.dumps(papertrade.DEFAULTS)))
    return tmp_path


class FakeBroker:
    def __init__(self):
        self.account = {"id": 9, "name": "PRAC-V2-1", "balance": 150000}
        self.orders_, self.pos, self.cancelled, self.closed, self.flattened, self.next_id = {}, {}, [], [], 0, 100

    def contract_id(self, symbol): return f"CON.{symbol}"

    def place(self, cid, side, kind, size=1, price=None, tag=None):
        self.next_id += 1
        self.orders_[self.next_id] = {"id": self.next_id, "side": side, "kind": kind, "size": size, "price": price,
                                      "status_name": "open"}
        return self.next_id

    def cancel(self, oid):
        self.cancelled.append(oid)
        self.orders_[oid]["status_name"] = "cancelled"

    def orders(self, since): return {k: dict(v) for k, v in self.orders_.items()}
    def positions(self): return self.pos
    def close(self, cid): self.closed.append(cid); self.pos.pop(cid, None)
    def trades(self, since): return []
    def flatten_all(self): self.flattened += 1; return []
    def fill(self, oid, px): self.orders_[oid].update(status_name="filled", filledPrice=px)


def cfg_nofilter():
    cfg = json.loads(json.dumps(papertrade.DEFAULTS))
    cfg["setup_a"].update(NOFILTER)
    return cfg


def run(bot, clock, t):
    clock["t"] = t
    bot.tick()


def test_practice_round_trip_half_off_then_target(files):
    broker, clock = FakeBroker(), {}
    bars = make_bars()
    bot = papertrade.SetupABot(cfg=cfg_nofilter(), broker=broker, clock=lambda: clock["t"], bars_fn=lambda s, h: bars)
    run(bot, clock, datetime(2026, 12, 17, 9, 52, 3, tzinfo=NY))       # 09:51 candle just closed
    (eid, e), = broker.orders_.items()
    assert e["kind"] == "market" and e["side"] == 1 and e["size"] == 8   # 9.8 pt est. risk -> 8 MNQ
    run(bot, clock, datetime(2026, 12, 17, 9, 52, 13, tzinfo=NY))      # no duplicate
    assert len(broker.orders_) == 1
    broker.fill(eid, 104.25)
    broker.pos["CON.MNQ"] = {"side": 1, "size": 8, "price": 104.25}
    run(bot, clock, datetime(2026, 12, 17, 9, 52, 23, tzinfo=NY))
    ex = [o for k, o in broker.orders_.items() if k != eid]
    stops = [o for o in ex if o["kind"] == "stop"]
    tps = sorted((o for o in ex if o["kind"] == "limit"), key=lambda o: o["price"])
    assert [(o["size"], o["price"]) for o in stops] == [(4, 94.25), (4, 94.25)]
    assert [(o["size"], o["price"]) for o in tps] == [(4, 109.25), (4, 114.25)]
    broker.fill(tps[0]["id"], 109.25)
    broker.pos["CON.MNQ"]["size"] = 4
    run(bot, clock, datetime(2026, 12, 17, 9, 52, 33, tzinfo=NY))
    assert all(o["id"] in broker.cancelled for o in stops)
    be = [o for o in broker.orders_.values() if o["kind"] == "stop" and o["status_name"] == "open"]
    assert [(o["size"], o["price"]) for o in be] == [(4, 104.25)]
    broker.fill(tps[1]["id"], 114.25)
    broker.pos.clear()
    run(bot, clock, datetime(2026, 12, 17, 9, 53, 3, tzinfo=NY))
    t, = papertrade.load_trades()
    assert t["status"] == "closed" and t["why"] == "half at 0.5R, rest target" and t["strategy"] == "setup_a"
    assert t["pnl"] == pytest.approx(4 * 5 * 2 + 4 * 10 * 2 - 8 * 1.24)
    assert be[0]["id"] in broker.cancelled
    assert bot.state["a"]["day_pnl"] > 0
    n = len(broker.orders_)
    run(bot, clock, datetime(2026, 12, 17, 10, 5, 3, tzinfo=NY))       # green: done for the day
    assert len(broker.orders_) == n


def test_filter_skips_quiet_day_live(files):
    broker, clock = FakeBroker(), {}
    bot = papertrade.SetupABot(broker=broker, clock=lambda: clock["t"], bars_fn=lambda s, h: make_bars())
    bot._avg_day, bot._avg_cache = "2026-12-17", {"2026-12-17": 300.0}
    run(bot, clock, datetime(2026, 12, 17, 9, 52, 3, tzinfo=NY))
    assert not broker.orders_ and "pre-market" in bot.state["a"]["filter"]


def test_fail_exit_on_close_through_ce(files):
    broker, clock = FakeBroker(), {}
    bars = make_bars(after=[(104.0, 104.1, 95.95, 96.0)])               # 09:52 closes back under the CE
    bot = papertrade.SetupABot(cfg=cfg_nofilter(), broker=broker, clock=lambda: clock["t"], bars_fn=lambda s, h: bars)
    run(bot, clock, datetime(2026, 12, 17, 9, 52, 3, tzinfo=NY))
    eid = next(iter(broker.orders_))
    broker.fill(eid, 104.25)
    broker.pos["CON.MNQ"] = {"side": 1, "size": 8, "price": 104.25}
    run(bot, clock, datetime(2026, 12, 17, 9, 52, 13, tzinfo=NY))
    run(bot, clock, datetime(2026, 12, 17, 9, 53, 3, tzinfo=NY))       # 09:52 candle closed at 96
    t, = papertrade.load_trades()
    assert t["why"] == "fail exit (CE)" and broker.closed == ["CON.MNQ"] and t["pnl"] < 0


def test_switch_from_silver_bullet_flattens_leftovers(files):
    papertrade._write(papertrade.STATE, {"day": "2026-12-17", "sessions": {"MNQ:london": {"position": {"x": 1}}}})
    broker, clock = FakeBroker(), {}
    bot = papertrade.SetupABot(cfg=cfg_nofilter(), broker=broker, clock=lambda: clock["t"], bars_fn=lambda s, h: make_bars())
    run(bot, clock, datetime(2026, 12, 17, 9, 0, tzinfo=NY))
    assert broker.flattened == 1
    run(bot, clock, datetime(2026, 12, 17, 9, 1, tzinfo=NY))
    assert broker.flattened == 1


def test_shadow_mode_logs_setup_a(files):
    bot = papertrade.SetupABot(cfg=cfg_nofilter(), clock=lambda: datetime(2026, 12, 17, 11, 0, tzinfo=NY), bars_fn=lambda s, h: make_bars())
    bot.state["shadow_since"] = "2026-12-01"
    bot.tick()
    t, = papertrade.load_trades()
    assert t["mode"] == "shadow" and t["strategy"] == "setup_a" and t["why"] == "half at 0.5R, rest target"
    assert papertrade.summary()["totals"]["shadow"]["trades"] == 1

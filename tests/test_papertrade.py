import json
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from ecosystem import papertrade, topstepx

NY = ZoneInfo("America/New_York")


# ---------- the practice-only lock ----------

@pytest.mark.parametrize("acct, ok", [
    ({"name": "PRAC-V2-12345-678", "simulated": True, "canTrade": True}, True),
    ({"name": "PRACTICE50K", "simulated": True, "canTrade": True}, True),
    ({"name": "50KTC-V2-12345-678", "simulated": True, "canTrade": True}, False),   # Combine
    ({"name": "EXPRESS-V2-12345", "simulated": True, "canTrade": True}, False),
    ({"name": "PRAC-XFA-1", "simulated": True, "canTrade": True}, False),
    ({"name": "PRAC-V2-1", "simulated": False, "canTrade": True}, False),         # not simulated = live
    ({"name": "PRAC-V2-1", "simulated": True, "canTrade": False}, False),
])
def test_practice_problem(acct, ok):
    assert (topstepx.practice_problem(acct) == "") is ok


class FakeResp:
    def __init__(self, payload): self.payload = payload
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def read(self, *a): return json.dumps(self.payload).encode()


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("PROJECTX_USERNAME", "me")
    monkeypatch.setenv("PROJECTX_API_KEY", "k")
    monkeypatch.delenv("PROJECTX_PRACTICE_ACCOUNT_ID", raising=False)
    sent = []
    accounts = [{"id": 7, "name": "50KTC-V2-1", "balance": 50000, "canTrade": True, "simulated": True},
                {"id": 9, "name": "PRAC-V2-1", "balance": 150000, "canTrade": True, "simulated": True}]

    def fake_urlopen(req, timeout=0):
        path = req.full_url.split("topstepx.com")[1]
        sent.append((path, json.loads(req.data)))
        if path == "/api/Auth/loginKey":
            return FakeResp({"success": True, "token": "T"})
        if path == "/api/Account/search":
            return FakeResp({"success": True, "accounts": accounts})
        if path == "/api/Order/place":
            return FakeResp({"success": True, "orderId": 55})
        return FakeResp({"success": True, "orders": [], "positions": [], "trades": []})

    monkeypatch.setattr(topstepx.urllib.request, "urlopen", fake_urlopen)
    return sent, accounts


def test_lock_picks_the_only_practice_account(api):
    tx = topstepx.PracticeTrader()
    assert tx.lock()["id"] == 9
    assert tx.place("CON.F.US.MNQ.H27", -1, "limit", 1, 21000.25) == 55
    path, body = api[0][-1]
    assert path == "/api/Order/place" and body["accountId"] == 9 and body["side"] == 1 and body["type"] == 1


def test_orders_need_a_lock_and_the_locked_id(api):
    tx = topstepx.PracticeTrader()
    with pytest.raises(topstepx.NotPracticeAccount):
        tx.place("CON.F.US.MNQ.H27", 1, "market")
    tx.lock()
    for bad in (7, 10):    # the Combine, an unknown account
        with pytest.raises(topstepx.NotPracticeAccount):
            tx._post("/api/Order/place", {"accountId": bad})
    with pytest.raises(topstepx.TopstepXError):
        tx._post("/api/Order/modify", {"accountId": 9})
    assert not any(p == "/api/Order/place" for p, _ in api[0])


def test_pinning_a_combine_is_refused(api, monkeypatch):
    monkeypatch.setenv("PROJECTX_PRACTICE_ACCOUNT_ID", "7")
    with pytest.raises(topstepx.NotPracticeAccount):
        topstepx.PracticeTrader().lock()


def test_two_practice_accounts_need_a_pin(api, monkeypatch):
    api[1].append({"id": 11, "name": "PRAC-V2-2", "balance": 1, "canTrade": True, "simulated": True})
    with pytest.raises(topstepx.NotPracticeAccount):
        topstepx.PracticeTrader().lock()
    monkeypatch.setenv("PROJECTX_PRACTICE_ACCOUNT_ID", "11")
    assert topstepx.PracticeTrader().lock()["id"] == 11


def test_read_only_client_still_refuses_orders(api):
    with pytest.raises(topstepx.TopstepXError):
        topstepx.TopstepX()._post("/api/Order/place", {"accountId": 9})


# ---------- the bot, against a fake practice account ----------

@pytest.fixture
def files(tmp_path, monkeypatch):
    for name in ("KILL", "STATE", "TRADES", "EVENTS", "STATUS"):
        monkeypatch.setattr(papertrade, name, tmp_path / getattr(papertrade, name).name)
    monkeypatch.setattr(papertrade, "DIR", tmp_path)
    monkeypatch.setattr(papertrade.notify, "push", lambda *a, **k: False)
    monkeypatch.setattr(papertrade, "settings", lambda: json.loads(json.dumps(papertrade.DEFAULTS)))
    return tmp_path


def day_bars():
    """Dec 15 2026: flat at 100 overnight, 9:30-10:00 range 100-104, 10:00 sweeps to 105, then a bearish FVG."""
    t0 = datetime(2026, 12, 15, 0, 0, tzinfo=NY)
    bars = []
    for i in range(12 * 11):
        t = t0 + timedelta(minutes=5 * i)
        o = h = l = c = 100.0
        if (9, 30) <= (t.hour, t.minute) < (10, 0):
            h, l, c = 104.0, 100.0, 102.0
        bars.append({"time": t.astimezone(timezone.utc), "open": o, "high": h, "low": l, "close": c, "volume": 1})
    at = {(b["time"].astimezone(NY).hour, b["time"].astimezone(NY).minute): b for b in bars}
    at[(10, 0)].update(open=103.75, high=105.0, low=103.5, close=104.0)
    at[(10, 5)].update(open=104.0, high=104.0, low=103.0, close=103.0)
    at[(10, 10)].update(open=102.0, high=102.0, low=101.0, close=101.5)   # bar high 102 < 103.5: bearish FVG
    for (h, m), b in at.items():
        if (h, m) >= (10, 15):
            b.update(open=101.5, high=101.75, low=101.25, close=101.5)
    at[(10, 15)].update(high=102.25)                                       # fills the 102 short limit
    return bars


class FakeBroker:
    def __init__(self):
        self.account = {"id": 9, "name": "PRAC-V2-1", "balance": 150000}
        self.orders_ = {}
        self.pos = {}
        self.cancelled, self.closed, self.flattened = [], [], 0
        self.next_id = 100

    def bars(self, symbol, tf, limit=0):
        return day_bars()

    def contract_id(self, symbol):
        return f"CON.{symbol}"

    def place(self, cid, side, kind, size=1, price=None, tag=None):
        self.next_id += 1
        self.orders_[self.next_id] = {"id": self.next_id, "cid": cid, "side": side, "kind": kind, "price": price,
                                      "status_name": "open"}
        return self.next_id

    def cancel(self, oid):
        self.cancelled.append(oid)
        self.orders_[oid]["status_name"] = "cancelled"

    def orders(self, since):
        return {k: dict(v) for k, v in self.orders_.items()}

    def open_orders(self):
        return [o for o in self.orders_.values() if o["status_name"] == "open"]

    def positions(self):
        return self.pos

    def close(self, cid):
        self.closed.append(cid)
        self.pos.pop(cid, None)

    def trades(self, since):
        return []

    def flatten_all(self):
        self.flattened += 1
        return []

    def fill(self, oid, px):
        self.orders_[oid].update(status_name="filled", filledPrice=px)


def test_practice_trade_round_trip(files):
    broker = FakeBroker()
    clock = {"t": datetime(2026, 12, 15, 10, 15, 5, tzinfo=NY)}
    cfg = json.loads(json.dumps(papertrade.DEFAULTS))
    cfg["symbols"] = ["MNQ"]
    bot = papertrade.Bot(cfg=cfg, broker=broker, clock=lambda: clock["t"])

    bot.tick()                                     # the 10:10 bar closed with a bearish FVG after the sweep
    (entry_id, entry), = broker.orders_.items()
    assert entry["side"] == -1 and entry["kind"] == "limit" and entry["price"] == 102.0
    bot.tick()                                     # same bar again: no duplicate order
    assert len(broker.orders_) == 1

    broker.fill(entry_id, 102.0)
    broker.pos["CON.MNQ"] = {"side": -1, "size": 1, "price": 102.0}
    clock["t"] += timedelta(minutes=1)
    bot.tick()
    exits = {o["kind"]: o for k, o in broker.orders_.items() if k != entry_id}
    assert exits["stop"]["price"] == 105.5 and exits["stop"]["side"] == 1
    assert exits["limit"]["price"] == 95.0         # 1:2 on a 3.5 point risk

    broker.fill(exits["limit"]["id"], 95.0)
    broker.pos.clear()
    clock["t"] += timedelta(minutes=30)
    bot.tick()
    assert exits["stop"]["id"] in broker.cancelled
    trade, = papertrade.load_trades()
    assert trade["status"] == "closed" and trade["why"] == "target" and trade["mode"] == "practice"
    assert trade["pnl"] == round(7 * 2.0 - 1.24, 2) and trade["r"] == 2.0
    assert bot.state["sessions"]["MNQ:ny"]["won"] is True


def test_unfilled_entry_is_cancelled_at_window_end(files):
    broker = FakeBroker()
    clock = {"t": datetime(2026, 12, 15, 10, 15, 5, tzinfo=NY)}
    cfg = json.loads(json.dumps(papertrade.DEFAULTS))
    cfg["symbols"] = ["MNQ"]
    bot = papertrade.Bot(cfg=cfg, broker=broker, clock=lambda: clock["t"])
    bot.tick()
    clock["t"] = datetime(2026, 12, 15, 11, 0, 30, tzinfo=NY)
    bot.tick()
    assert broker.cancelled and papertrade.load_trades()[0]["status"] == "cancelled"


def test_kill_switch_flattens_and_blocks_entries(files):
    broker = FakeBroker()
    clock = {"t": datetime(2026, 12, 15, 10, 15, 5, tzinfo=NY)}
    cfg = json.loads(json.dumps(papertrade.DEFAULTS))
    cfg["symbols"] = ["MNQ"]
    papertrade.kill(why="test", flatten_now=False)
    bot = papertrade.Bot(cfg=cfg, broker=broker, clock=lambda: clock["t"])
    bot.tick()
    bot.tick()
    assert broker.flattened == 1 and not broker.orders_
    assert papertrade.summary()["killed"]["why"] == "test"
    papertrade.resume()
    bot = papertrade.Bot(cfg=cfg, broker=broker, clock=lambda: clock["t"])
    bot.tick()
    assert len(broker.orders_) == 1


def test_shadow_mode_logs_backtest_trades(files):
    clock = datetime(2026, 12, 15, 12, 0, tzinfo=NY)
    cfg = json.loads(json.dumps(papertrade.DEFAULTS))
    cfg["symbols"] = ["MNQ"]
    bot = papertrade.Bot(cfg=cfg, clock=lambda: clock, bars_fn=lambda s, h: day_bars())
    bot.tick()
    trade, = papertrade.load_trades()
    assert trade["mode"] == "shadow" and trade["side"] == "short" and trade["status"] == "open"

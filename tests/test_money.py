from datetime import date

from ecosystem import firm, hq, money


class Offline:
    online = False


def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(firm, "STATE", tmp_path / "state")
    monkeypatch.setattr(money.config, "WEB", tmp_path / "web")


def test_seed_monthly_and_periods(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch)
    money.load()                                     # seeds Higgsfield $19 + Claude $20 (monthly, today)
    money.add("income", 500, "Client A", "marketing", "2026-10-03")
    money.add("cost", 19, "Higgsfield", "marketing", "2026-10-20", monthly=True)
    money.add("income", 100, "Topstep payout", "trading", "2026-12-15")
    s = money.summary(date(2026, 12, 15))
    # Higgsfield Oct 20 monthly -> Oct, Nov (Dec 20 not yet); seeds dated today (real today) may be in the future here
    assert s["by_department"]["marketing"]["all_time"]["revenue"] == 500
    assert s["by_department"]["marketing"]["all_time"]["costs"] >= 38
    assert s["by_department"]["trading"]["today"] == {"revenue": 100, "costs": 0, "profit": 100}
    assert s["totals"]["month"]["revenue"] == 100
    assert s["trading_practice"]["label"].startswith("sim")


def test_monthly_occurrences_clamp_to_month_end():
    row = {"date": "2026-01-31", "repeat": "monthly", "amount": 1}
    days = money._occurrences(row, date(2026, 4, 1))
    assert [str(d) for d in days] == ["2026-01-31", "2026-02-28", "2026-03-31"]


def test_max_logs_money_offline(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch)
    out = hq.chat("log income 250 from client X for marketing", llm=Offline())
    assert "Logged income $250.00 for marketing" in out["reply"]
    out = hq.chat("log cost 12 Canva monthly for marketing", llm=Offline())
    assert "every month" in out["reply"]
    rows = money.load()
    canva = [r for r in rows if r["description"] == "Canva"][0]
    assert canva["repeat"] == "monthly" and canva["department"] == "marketing"
    assert "profit" in hq.chat("how much profit did we make", llm=Offline())["reply"]


def test_bad_input_rejected(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch)
    for args in (("gift", 5, "x"), ("income", 0, "x"), ("income", 5, "x", "space")):
        try:
            money.add(*args)
        except ValueError:
            continue
        raise AssertionError(args)

import pytest

from ecosystem import broker, config


def test_default_is_sim(monkeypatch):
    monkeypatch.delenv("TRADING_MODE", raising=False)
    assert broker.resolve_mode() == "sim"


def test_live_needs_flag_and_phrase(monkeypatch):
    monkeypatch.setenv("TRADING_MODE", "live")
    monkeypatch.setenv("LIVE_TRADING_CONFIRM", "")
    with pytest.raises(broker.LiveTradingBlocked):
        broker.resolve_mode(cli_live_flag=False)
    with pytest.raises(broker.LiveTradingBlocked):
        broker.resolve_mode(cli_live_flag=True)
    monkeypatch.setenv("LIVE_TRADING_CONFIRM", config.LIVE_CONFIRM_PHRASE)
    with pytest.raises(broker.LiveTradingBlocked):
        broker.resolve_mode(cli_live_flag=False)
    assert broker.resolve_mode(cli_live_flag=True) == "live"


def test_sim_broker_persists(tmp_path):
    path = tmp_path / "acct.json"
    b = broker.SimBroker(path=path)
    b.submit("SPY", 10, "buy", 100)
    again = broker.SimBroker(path=path)
    assert again.positions == {"SPY": 10} and again.cash == 100_000 - 1000


def test_approval_queue_keeps_decisions(tmp_path, monkeypatch):
    from ecosystem import approvals
    monkeypatch.setattr(approvals, "PATH", tmp_path / "approvals.json")
    approvals.request("x:1", "marketing", "Publish", "drafted", "post it")
    approvals.decide("x:1", "held")
    again = approvals.request("x:1", "marketing", "Publish", "drafted", "post it")
    assert again["status"] == "held" and len(approvals.load()) == 1
    with pytest.raises(ValueError):
        approvals.decide("x:1", "posted")

import json
from datetime import datetime, timezone

import pytest

from ecosystem import topstepx


class FakeResp:
    def __init__(self, payload): self.payload = payload
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def read(self, *a): return json.dumps(self.payload).encode()


@pytest.fixture
def tx(monkeypatch):
    monkeypatch.setenv("PROJECTX_USERNAME", "me")
    monkeypatch.setenv("PROJECTX_API_KEY", "k")
    calls = []

    def fake_urlopen(req, timeout=0):
        path = req.full_url.split("topstepx.com")[1]
        body = json.loads(req.data)
        calls.append((path, body, req.headers.get("Authorization")))
        if path == "/api/Auth/loginKey":
            return FakeResp({"success": True, "token": "T"})
        if path == "/api/Contract/search":
            return FakeResp({"success": True, "contracts": [
                {"id": "CON.F.US.MNQ.Z26", "name": "MNQZ6", "activeContract": False},
                {"id": "CON.F.US.MNQ.H27", "name": "MNQH7", "activeContract": True}]})
        if path == "/api/History/retrieveBars":
            return FakeResp({"success": True, "bars": [
                {"t": "2026-12-14T15:05:00+00:00", "o": 2, "h": 3, "l": 1, "c": 2.5, "v": 10},
                {"t": "2026-12-14T15:00:00+00:00", "o": 1, "h": 2, "l": 1, "c": 2, "v": 5}]})
        if path == "/api/Account/search":
            return FakeResp({"success": True, "accounts": [
                {"id": 1, "name": "PRACTICE", "balance": 50000, "canTrade": True, "simulated": True}]})
        raise AssertionError(path)

    monkeypatch.setattr(topstepx.urllib.request, "urlopen", fake_urlopen)
    client = topstepx.TopstepX()
    client.calls = calls
    return client


def test_bars_use_active_contract_and_sort(tx):
    bars = tx.bars("MNQ", "5m", limit=10)
    assert [b["close"] for b in bars] == [2, 2.5]
    assert bars[0]["time"] == datetime(2026, 12, 14, 15, 0, tzinfo=timezone.utc)
    path, body, auth = tx.calls[-1]
    assert path == "/api/History/retrieveBars" and body["contractId"] == "CON.F.US.MNQ.H27"
    assert body["unit"] == 2 and body["unitNumber"] == 5 and auth == "Bearer T"


def test_accounts(tx):
    assert tx.accounts()[0]["name"] == "PRACTICE"


def test_order_endpoints_are_refused(tx):
    for path in ("/api/Order/place", "/api/Position/closeContract", "/api/Order/cancel"):
        with pytest.raises(topstepx.TopstepXError):
            tx._post(path, {})
    assert not any(c[0].startswith("/api/Order") for c in tx.calls)


def test_timeframes():
    assert topstepx.parse_timeframe("15m") == ("m", 15)
    assert topstepx.parse_timeframe("1h") == ("h", 1)
    with pytest.raises(ValueError):
        topstepx.parse_timeframe("5 minutes")


def test_needs_credentials(monkeypatch):
    monkeypatch.delenv("PROJECTX_USERNAME", raising=False)
    monkeypatch.delenv("PROJECTX_API_KEY", raising=False)
    with pytest.raises(topstepx.TopstepXError):
        topstepx.TopstepX()

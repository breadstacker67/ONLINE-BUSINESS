"""Order routing for the day trading bot.

Three modes:
  sim   - local simulator, no network, the default
  paper - Alpaca paper account (fake money, real market prices)
  live  - real money. Blocked unless ALL of these are true:
            TRADING_MODE=live, LIVE_TRADING_CONFIRM=<exact phrase>, and --live on the CLI.
"""
from __future__ import annotations

import json
import urllib.request
from datetime import datetime, timezone

from . import config


class LiveTradingBlocked(RuntimeError):
    pass


def resolve_mode(cli_live_flag: bool = False) -> str:
    mode = config.get("TRADING_MODE", "sim").lower()
    if mode not in ("sim", "paper", "live"):
        mode = "sim"
    if mode == "live":
        if not cli_live_flag:
            raise LiveTradingBlocked("TRADING_MODE=live but --live was not passed")
        if config.get("LIVE_TRADING_CONFIRM") != config.LIVE_CONFIRM_PHRASE:
            raise LiveTradingBlocked("LIVE_TRADING_CONFIRM does not match the required phrase")
    return mode


class SimBroker:
    """Fake-money account. Pass a path to keep the account between runs."""
    mode = "sim"

    def __init__(self, cash: float = 100_000, path=None):
        self.path = path
        self.cash = cash
        self.positions: dict[str, float] = {}
        self.orders: list[dict] = []
        if path and path.exists():
            saved = json.loads(path.read_text())
            self.cash, self.positions = saved["cash"], saved["positions"]

    def _save(self) -> None:
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps({"cash": self.cash, "positions": self.positions}))

    def account(self) -> dict:
        return {"mode": self.mode, "cash": round(self.cash, 2), "positions": dict(self.positions)}

    def submit(self, symbol: str, qty: float, side: str, price: float) -> dict:
        sign = 1 if side == "buy" else -1
        self.cash -= sign * qty * price
        self.positions[symbol] = self.positions.get(symbol, 0) + sign * qty
        if abs(self.positions[symbol]) < 1e-9:
            del self.positions[symbol]
        order = {"symbol": symbol, "qty": qty, "side": side, "price": round(price, 4),
                 "status": "filled", "time": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        self.orders.append(order)
        self._save()
        return order


class AlpacaBroker:
    """Alpaca REST v2. Uses the paper endpoint unless mode == 'live'."""

    def __init__(self, mode: str = "paper"):
        self.mode = mode
        self.base = ("https://api.alpaca.markets" if mode == "live"
                     else "https://paper-api.alpaca.markets")
        self.headers = {"APCA-API-KEY-ID": config.get("ALPACA_API_KEY"),
                        "APCA-API-SECRET-KEY": config.get("ALPACA_SECRET_KEY"),
                        "Content-Type": "application/json"}
        if not self.headers["APCA-API-KEY-ID"]:
            raise RuntimeError("ALPACA_API_KEY is not set")

    def _call(self, method: str, path: str, body: dict | None = None):
        req = urllib.request.Request(self.base + path, method=method, headers=self.headers,
                                     data=json.dumps(body).encode() if body else None)
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.load(resp)

    def account(self) -> dict:
        acct = self._call("GET", "/v2/account")
        positions = {p["symbol"]: float(p["qty"]) for p in self._call("GET", "/v2/positions")}
        return {"mode": self.mode, "cash": float(acct["cash"]),
                "equity": float(acct["equity"]), "positions": positions}

    def submit(self, symbol: str, qty: float, side: str, price: float | None = None) -> dict:
        return self._call("POST", "/v2/orders", {"symbol": symbol, "qty": str(qty), "side": side,
                                                 "type": "market", "time_in_force": "day"})


def make_broker(cli_live_flag: bool = False):
    mode = resolve_mode(cli_live_flag)
    return SimBroker(path=config.RUNTIME / "sim_account.json") if mode == "sim" else AlpacaBroker(mode)

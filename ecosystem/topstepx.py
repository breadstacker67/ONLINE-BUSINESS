"""Read-only TopstepX (ProjectX Gateway API) client for the Backtesting Lab.

It can log in, list your accounts, look up contracts and download price bars.
It cannot place, change, cancel or close anything: only the endpoints in READ_ONLY
are allowed, and every other path is refused before a request is made.

Uses the same credentials as projectx-mcp: PROJECTX_USERNAME and PROJECTX_API_KEY
(create a key at https://topstepx.com/settings?tab=api).
"""
from __future__ import annotations

import json
import re
import urllib.request
from datetime import datetime, timedelta, timezone

from . import config

READ_ONLY = {
    "/api/Auth/loginKey",
    "/api/Account/search",
    "/api/Contract/search",
    "/api/Contract/searchById",
    "/api/History/retrieveBars",
}
BAR_UNITS = {"s": 1, "m": 2, "h": 3, "d": 4, "w": 5, "mo": 6}
UNIT_SECONDS = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800, "mo": 2592000}


class TopstepXError(RuntimeError):
    pass


def configured() -> bool:
    return bool(config.get("PROJECTX_USERNAME") and config.get("PROJECTX_API_KEY"))


def parse_timeframe(tf: str) -> tuple[str, int]:
    """'5m' -> ('m', 5), '1h' -> ('h', 1), '1d' -> ('d', 1)."""
    m = re.fullmatch(r"(\d+)(mo|s|m|h|d|w)", tf.strip().lower())
    if not m:
        raise ValueError(f"bad timeframe {tf!r}, use e.g. 1m, 5m, 15m, 1h, 1d")
    return m.group(2), int(m.group(1))


class TopstepX:
    def __init__(self) -> None:
        if not configured():
            raise TopstepXError("Set PROJECTX_USERNAME and PROJECTX_API_KEY in .env "
                                "(the same values your projectx-mcp .env uses)")
        self.base = (config.get("PROJECTX_API_URL") or "https://api.topstepx.com").rstrip("/")
        self.token: str | None = None

    def _post(self, path: str, body: dict) -> dict:
        if path not in READ_ONLY:
            raise TopstepXError(f"{path} is not a read-only endpoint; the ecosystem never trades on TopstepX")
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        req = urllib.request.Request(self.base + path, data=json.dumps(body).encode(),
                                     headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.load(resp)
        if not data.get("success", False):
            raise TopstepXError(f"{path} failed (errorCode {data.get('errorCode')}): "
                                f"{data.get('errorMessage') or 'no message'}")
        return data

    def login(self) -> None:
        data = self._post("/api/Auth/loginKey", {"userName": config.get("PROJECTX_USERNAME"),
                                                  "apiKey": config.get("PROJECTX_API_KEY")})
        self.token = data["token"]

    def _authed(self, path: str, body: dict) -> dict:
        if not self.token:
            self.login()
        return self._post(path, body)

    def accounts(self, only_active: bool = True) -> list[dict]:
        rows = self._authed("/api/Account/search", {"onlyActiveAccounts": only_active})["accounts"]
        return [{"id": a.get("id"), "name": a.get("name"), "balance": a.get("balance"),
                 "canTrade": a.get("canTrade"), "simulated": a.get("simulated")} for a in rows]

    def contract_id(self, symbol: str) -> str:
        """'MNQ' -> the active front-month contract id, e.g. 'CON.F.US.MNQ.H27'."""
        if symbol.upper().startswith("CON."):
            return symbol
        rows = self._authed("/api/Contract/search", {"searchText": symbol, "live": False})["contracts"]
        if not rows:
            raise TopstepXError(f"no TopstepX contract found for {symbol}")
        active = [c for c in rows if c.get("activeContract")] or rows
        exact = [c for c in active if str(c.get("name", "")).upper().startswith(symbol.upper())]
        return (exact or active)[0]["id"]

    def bars(self, symbol: str, timeframe: str = "5m", limit: int = 3000,
             end: datetime | None = None) -> list[dict]:
        unit, n = parse_timeframe(timeframe)
        end = end or datetime.now(timezone.utc)
        # twice the span plus 4 days so weekends and overnight gaps still fill `limit` bars
        start = end - timedelta(seconds=UNIT_SECONDS[unit] * n * limit * 2) - timedelta(days=4)
        data = self._authed("/api/History/retrieveBars", {
            "contractId": self.contract_id(symbol), "live": False,
            "startTime": start.isoformat().replace("+00:00", "Z"),
            "endTime": end.isoformat().replace("+00:00", "Z"),
            "unit": BAR_UNITS[unit], "unitNumber": n, "limit": limit, "includePartialBar": False,
        })
        bars = [{"time": datetime.fromisoformat(b["t"].replace("Z", "+00:00")),
                 "open": float(b["o"]), "high": float(b["h"]), "low": float(b["l"]),
                 "close": float(b["c"]), "volume": float(b.get("v") or 0)} for b in data["bars"]]
        bars.sort(key=lambda b: b["time"])
        return bars

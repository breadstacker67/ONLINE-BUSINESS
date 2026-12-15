"""TopstepX (ProjectX Gateway API) clients.

TopstepX is read-only: it can log in, list your accounts, look up contracts and download price bars.
It cannot place, change, cancel or close anything: only the endpoints in READ_ONLY are allowed, and
every other path is refused before a request is made.

PracticeTrader (used only by the paper trader) can also place, cancel and close, but only on ONE
account that it has locked after checking it is a TopstepX Practice account: the name starts with
PRAC, it is simulated, and nothing in the name looks like a Combine, Express Funded or Live account.
Every order request is checked against that locked account id before it is sent.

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


# endpoints PracticeTrader may also call, always with the locked practice accountId
PRACTICE_TRADING = {
    "/api/Order/place",
    "/api/Order/cancel",
    "/api/Order/search",
    "/api/Order/searchOpen",
    "/api/Position/searchOpen",
    "/api/Position/closeContract",
    "/api/Trade/search",
}
NOT_PRACTICE = re.compile(r"TC|COMBINE|EVAL|EXPRESS|XFA|FUNDED|LIVE|LFA|\bEF\b|^EF")
ORDER_TYPE = {"limit": 1, "market": 2, "stop": 4}
ORDER_STATUS = {0: "none", 1: "open", 2: "filled", 3: "cancelled", 4: "expired", 5: "rejected", 6: "pending"}


class TopstepXError(RuntimeError):
    pass


class NotPracticeAccount(TopstepXError):
    pass


def practice_problem(account: dict) -> str:
    """Empty string if `account` is a TopstepX Practice account the bot may trade, else the reason not."""
    name = str(account.get("name") or "").upper()
    if not name.startswith("PRAC"):
        return f"{account.get('name')!r} is not a practice account (practice names start with PRAC)"
    if NOT_PRACTICE.search(name.replace("PRACTICE", "")):
        return f"{account.get('name')!r} looks like a Combine, funded or live account"
    if account.get("simulated") is not True:
        return f"{account.get('name')!r} is not marked simulated by TopstepX"
    if not account.get("canTrade"):
        return f"{account.get('name')!r} can't trade right now"
    return ""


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
        return self._send(path, body)

    def _send(self, path: str, body: dict) -> dict:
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


class PracticeTrader(TopstepX):
    """Places orders on one TopstepX Practice account and nowhere else. Call lock() first."""

    def __init__(self) -> None:
        super().__init__()
        self.account: dict | None = None

    def lock(self) -> dict:
        """Find the practice account and lock onto it. PROJECTX_PRACTICE_ACCOUNT_ID pins one by id;
        without it there must be exactly one practice account."""
        self.account = None
        accounts = self._authed("/api/Account/search", {"onlyActiveAccounts": True})["accounts"]
        want = config.get("PROJECTX_PRACTICE_ACCOUNT_ID").strip()
        if want:
            match = [a for a in accounts if str(a.get("id")) == want]
            if not match:
                raise NotPracticeAccount(f"account id {want} (PROJECTX_PRACTICE_ACCOUNT_ID) is not on this login")
            problem = practice_problem(match[0])
            if problem:
                raise NotPracticeAccount(f"refusing to trade: {problem}")
            self.account = match[0]
        else:
            ok = [a for a in accounts if not practice_problem(a)]
            if len(ok) != 1:
                names = ", ".join(f"{a.get('name')} (id {a.get('id')})" for a in ok) or "none"
                raise NotPracticeAccount(f"need exactly one practice account, found {len(ok)}: {names}. "
                                         "Set PROJECTX_PRACTICE_ACCOUNT_ID in .env to pick one")
            self.account = ok[0]
        return {k: self.account.get(k) for k in ("id", "name", "balance", "canTrade", "simulated")}

    def _post(self, path: str, body: dict) -> dict:
        if path in READ_ONLY:
            return self._send(path, body)
        if path not in PRACTICE_TRADING:
            raise TopstepXError(f"{path} is not allowed")
        if self.account is None or practice_problem(self.account):
            raise NotPracticeAccount("no practice account is locked; nothing was sent")
        if body.get("accountId") != self.account["id"]:
            raise NotPracticeAccount(f"refusing {path} for account {body.get('accountId')}: "
                                     f"only practice account {self.account['id']} is allowed")
        return self._send(path, body)

    @property
    def account_id(self) -> int:
        if self.account is None:
            raise NotPracticeAccount("no practice account is locked")
        return self.account["id"]

    def place(self, contract_id: str, side: int, kind: str, size: int = 1,
              price: float | None = None, tag: str | None = None) -> int:
        """side +1 buy / -1 sell; kind 'limit' (price = limit), 'stop' (price = stop) or 'market'."""
        body = {"accountId": self.account_id, "contractId": contract_id, "type": ORDER_TYPE[kind],
                "side": 0 if side > 0 else 1, "size": int(size), "limitPrice": None, "stopPrice": None,
                "customTag": tag}
        if kind == "limit":
            body["limitPrice"] = price
        elif kind == "stop":
            body["stopPrice"] = price
        return int(self._authed("/api/Order/place", body)["orderId"])

    def cancel(self, order_id: int) -> None:
        self._authed("/api/Order/cancel", {"accountId": self.account_id, "orderId": int(order_id)})

    def orders(self, since: datetime) -> dict[int, dict]:
        rows = self._authed("/api/Order/search", {"accountId": self.account_id,
                                                  "startTimestamp": since.astimezone(timezone.utc).isoformat()})["orders"]
        return {int(o["id"]): {**o, "status_name": ORDER_STATUS.get(o.get("status"), "?")} for o in rows}

    def open_orders(self) -> list[dict]:
        return self._authed("/api/Order/searchOpen", {"accountId": self.account_id})["orders"]

    def positions(self) -> dict[str, dict]:
        """contractId -> {"side": +1/-1, "size", "price"}."""
        rows = self._authed("/api/Position/searchOpen", {"accountId": self.account_id})["positions"]
        return {p["contractId"]: {"side": 1 if p.get("type") == 1 else -1, "size": p.get("size"),
                                  "price": p.get("averagePrice")} for p in rows if p.get("size")}

    def close(self, contract_id: str) -> None:
        self._authed("/api/Position/closeContract", {"accountId": self.account_id, "contractId": contract_id})

    def trades(self, since: datetime) -> list[dict]:
        rows = self._authed("/api/Trade/search", {"accountId": self.account_id,
                                                  "startTimestamp": since.astimezone(timezone.utc).isoformat()})["trades"]
        return [t for t in rows if not t.get("voided")]

    def flatten_all(self) -> list[str]:
        """Kill switch: cancel every open order and close every position on the practice account."""
        done = []
        for o in self.open_orders():
            try:
                self.cancel(o["id"])
                done.append(f"cancelled order {o['id']}")
            except TopstepXError as exc:
                done.append(f"could not cancel order {o['id']}: {exc}")
        for cid in self.positions():
            try:
                self.close(cid)
                done.append(f"closed {cid}")
            except TopstepXError as exc:
                done.append(f"could not close {cid}: {exc}")
        return done

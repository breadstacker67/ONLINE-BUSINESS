"""Paper trader for the Day Trading Department (Tess) on a TopstepX Practice account.

settings.json "papertrade.strategy" picks the strategy: "setup_a" (j's ICT playbook Setup A, the default
since Dec 18, see SetupABot and backtest/setup_a.py) or "silver_bullet" (the original, Bot below).

Two modes:
- practice: real orders on ONE TopstepX Practice account through topstepx.PracticeTrader, which locks
  onto an account only after checking it is a practice account and refuses every request for any other
  account id. Combine, Express Funded and Live accounts can never be traded from here.
- shadow: no TopstepX login yet (or the practice lock failed). It runs the same rules on Yahoo 5m data
  through the backtest engine and logs what it would have traded. Nothing is sent anywhere.

Strategy (from the Backtesting Lab research, see settings.json "papertrade"):
  ICT Silver Bullet, NY AM 10-11 ET and London 3-4 ET windows (reference range = the 30 min before),
  MNQ + MES, 1 micro each, 1:2 R:R, HTF bias from the NY midnight open, signals only in the first
  45 minutes of a window, and quiet days (reference range in the quietest 25%) skipped.

Safety: a kill switch (data/runtime/papertrade/kill.json, the dashboard button, or
`python run.py papertrade kill`) cancels every order and closes every position on the practice account
and blocks new entries until resumed. A daily loss cap stops new entries for the day.

Files (data/runtime/papertrade/): trades.json (the trade log the dashboard shows), events.jsonl,
state.json (orders the bot is managing) and status.json (written every poll).
"""
from __future__ import annotations

import json
import threading
import time
import traceback
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import config, notify, topstepx
from .backtest import data, futures
from .backtest.futures import SPECS, split_days
from .backtest.ict import SilverBullet
from .backtest.setup_a import SetupA
from .backtest.setup_a import backtest as setup_a_backtest
from .backtest.setup_a import avg_rth as setup_a_avg
from .backtest.setup_a import split_days as setup_a_split

NY = ZoneInfo("America/New_York")
DIR = config.RUNTIME / "papertrade"
KILL = DIR / "kill.json"
STATE = DIR / "state.json"
TRADES = DIR / "trades.json"
EVENTS = DIR / "events.jsonl"
STATUS = DIR / "status.json"
BAR = timedelta(minutes=5)
_lock = threading.Lock()

DEFAULTS = {
    "symbols": ["MNQ", "MES"],
    "contracts": 1,
    "sessions": {
        "london": {"label": "London 3-4 AM ET", "window": ["03:00", "04:00"], "ref": ["02:30", "03:00"]},
        "ny": {"label": "NY AM 10-11 ET", "window": ["10:00", "11:00"], "ref": ["09:30", "10:00"]},
    },
    "setup": {"rr": 2.0, "stop_buffer_ticks": 2, "min_gap_ticks": 1, "bias": True,
              "entry_cutoff_min": 45, "skip_quiet_pct": 25},
    "rules": {"max_trades_per_session": 2, "stop_after_first_win": True, "flat_by": "15:55",
              "max_daily_loss": 300},
    "poll_seconds": 15,
    "mode": "auto",
    "strategy": "setup_a",
    # j's ICT playbook Setup A (best out-of-sample config from the Dec 17 backtest on NQ 1m 2020-2026)
    "setup_a": {"symbol": "MNQ", "window": ["09:30", "10:15"], "flat_by": "10:30", "max_leg_bars": 30,
                "inversion_within": 15, "disp_mult": 2.0, "clean_min": 0.6, "stop_ticks": 2, "rr": 1.0,
                "partial_at_r": 0.5, "partial_frac": 0.5, "fail_exit": True, "min_contracts": 2,
                "max_contracts": 20, "target_dollars": 150.0, "risk_cap": 400.0, "daily_stop": 400.0,
                "premarket_min": 0.3, "overnight_min": 0.5, "range_days": 20,
                "max_trades": 5, "stop_when_green": True},
}


# ---------- settings, files ----------

def settings() -> dict:
    try:
        user = json.loads((config.DATA / "settings.json").read_text()).get("papertrade", {})
    except (OSError, json.JSONDecodeError):
        user = {}
    cfg = json.loads(json.dumps(DEFAULTS))
    for k, v in user.items():
        if isinstance(v, dict) and isinstance(cfg.get(k), dict) and k != "sessions":
            cfg[k].update(v)
        elif not k.startswith("_"):
            cfg[k] = v
    return cfg


def _read(path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return default


def _write(path, payload) -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, indent=1, default=str))
    tmp.replace(path)


def now_ny(clock=None) -> datetime:
    return (clock() if clock else datetime.now(timezone.utc)).astimezone(NY)


def log_event(kind: str, message: str, **extra) -> dict:
    row = {"time": datetime.now(NY).strftime("%Y-%m-%d %H:%M:%S"), "kind": kind, "message": message, **extra}
    DIR.mkdir(parents=True, exist_ok=True)
    with _lock, EVENTS.open("a") as fh:
        fh.write(json.dumps(row, default=str) + "\n")
    print(f"[papertrade] {row['time']} {kind}: {message}", flush=True)
    return row


def events(n: int = 40) -> list[dict]:
    try:
        lines = EVENTS.read_text().splitlines()[-n:]
    except OSError:
        return []
    return [json.loads(x) for x in reversed(lines) if x.strip()]


def load_trades() -> list[dict]:
    return _read(TRADES, [])


def upsert_trade(trade: dict) -> None:
    with _lock:
        rows = load_trades()
        for i, r in enumerate(rows):
            if r["id"] == trade["id"]:
                rows[i] = {**r, **trade}
                break
        else:
            rows.append(trade)
        rows.sort(key=lambda r: r.get("entry_time") or r.get("signal_time") or "")
        _write(TRADES, rows)


# ---------- kill switch ----------

def killed() -> dict | None:
    return _read(KILL, None)


def kill(why: str = "kill switch", by: str = "you", flatten_now: bool = True) -> dict:
    """Stop the paper trader: no new entries, and every order/position on the practice account is closed."""
    info = {"time": datetime.now(NY).strftime("%Y-%m-%d %H:%M:%S"), "why": why, "by": by}
    _write(KILL, info)
    log_event("kill", f"Kill switch ON ({why}, by {by}). No new trades until resumed.")
    if flatten_now and topstepx.configured():
        try:
            tx = topstepx.PracticeTrader()
            tx.lock()
            done = tx.flatten_all()
            info["flattened"] = done
            log_event("kill", "Flattened the practice account: " + ("; ".join(done) or "nothing was open"))
        except Exception as exc:   # the running bot retries the flatten on its next poll
            log_event("error", f"Kill switch could not flatten right away ({exc}); the bot retries on its next poll.")
    return info


def resume(by: str = "you") -> None:
    try:
        KILL.unlink()
    except FileNotFoundError:
        pass
    st = _read(STATE, {})
    st.pop("kill_done", None)
    _write(STATE, st)
    log_event("resume", f"Kill switch OFF (by {by}). The paper trader may trade again.")


# ---------- summary for the dashboard ----------

def summary() -> dict:
    trades = load_trades()
    closed = [t for t in trades if t.get("status") == "closed"]
    status = _read(STATUS, {})
    today = datetime.now(NY).strftime("%Y-%m-%d")

    def stats(rows):
        wins = [t for t in rows if (t.get("pnl") or 0) > 0]
        eq = peak = dd = 0.0
        for t in rows:
            eq += t.get("pnl") or 0
            peak = max(peak, eq)
            dd = max(dd, peak - eq)
        return {"trades": len(rows), "wins": len(wins),
                "win_rate": round(100 * len(wins) / len(rows), 1) if rows else 0.0,
                "net": round(sum(t.get("pnl") or 0 for t in rows), 2), "max_drawdown": round(dd, 2)}

    strategy = settings().get("strategy", "silver_bullet")
    closed = [t for t in closed if (t.get("strategy") or "silver_bullet") == strategy]   # tiles: current strategy
    by_mode = {m: stats([t for t in closed if t.get("mode") == m]) for m in ("practice", "shadow")}
    alive = False
    if status.get("updated"):
        try:
            age = datetime.now(timezone.utc) - datetime.fromisoformat(status["updated"])
            alive = age < timedelta(minutes=3)
        except ValueError:
            pass
    cfg = settings()
    if cfg.get("strategy") == "setup_a":
        a = cfg["setup_a"]
        rules = (f"ICT Setup A (your playbook) · {a['symbol']} · entries {a['window'][0]}-{a['window'][1]} ET "
                 f"(6:30-7:15 AM PT) · sweep of PDH/PDL, Asia, London or pre-market, leg ≤{a['max_leg_bars']} bars, "
                 f"inversion with a body ≥{a['disp_mult']:g}x average · only when pre-market ≥{a['premarket_min']:g}x and "
                 f"overnight ≥{a['overnight_min']:g}x the 20-day RTH range · stop beyond the leg · half off at "
                 f"{a['partial_at_r']:g}R, stop to breakeven, rest at {a['rr']:g}R · size so 1R ≥ ${a['target_dollars']:.0f} "
                 f"(min {a['min_contracts']} MNQ, risk ≤ ${a['risk_cap']:.0f}) · flat {a['flat_by']} ET · done once green, "
                 f"max {a['max_trades']} trades, -${a['daily_stop']:.0f}/day")
        title = "ICT Setup A"
    else:
        rules, title = "", "Silver Bullet"
    return {
        "strategy": cfg.get("strategy", "silver_bullet"), "title": title, "rules_text": rules,
        "status": status, "running": alive, "killed": killed(),
        "today": stats([t for t in closed if t.get("day") == today]),
        "totals": by_mode,
        "open": [t for t in trades if t.get("status") in ("working", "open")],
        "trades": list(reversed(trades))[:100],
        "events": events(40),
        "settings": settings(),
    }


# ---------- the bot ----------

def _hm(text: str) -> tuple[int, int]:
    h, m = text.split(":")
    return int(h), int(m)


def _at(day: datetime, hm: str) -> datetime:
    h, m = _hm(hm)
    return day.replace(hour=h, minute=m, second=0, microsecond=0)


def _round_tick(px: float, tick: float = 0.25) -> float:
    return round(round(px / tick) * tick, 2)


class Bot:
    def __init__(self, cfg: dict | None = None, broker=None, clock=None, bars_fn=None):
        self.cfg = cfg or settings()
        self.broker = broker          # a locked topstepx.PracticeTrader, or None for shadow mode
        self.clock = clock
        self.bars_fn = bars_fn        # (symbol, history: bool) -> bars; tests pass a fake
        self.mode = "practice" if broker else "shadow"
        self.state = _read(STATE, {})
        self.cache: dict[str, list] = {}
        self.cache_at: dict[str, datetime] = {}
        self.primed_day = ""
        self.contracts: dict[str, str] = {}
        self.setups = {s: {k: self._setup(k) for k in self.cfg["sessions"]} for s in self.cfg["symbols"]}
        self.message = ""

    def _setup(self, sess: str) -> SilverBullet:
        sc = self.cfg["sessions"][sess]
        return SilverBullet(window=tuple(sc["window"]), ref=tuple(sc["ref"]), **self.cfg["setup"])

    def _rules(self) -> futures.Rules:
        r = self.cfg["rules"]
        return futures.Rules(contracts=self.cfg["contracts"], stop_after_first_win=r["stop_after_first_win"],
                             max_trades_per_day=r["max_trades_per_session"], flat_by=r["flat_by"])

    # ----- data -----
    def bars(self, symbol: str, max_age: timedelta) -> list[dict]:
        now = now_ny(self.clock)
        if symbol in self.cache and now - self.cache_at[symbol] < max_age:
            return self.cache[symbol]
        if self.bars_fn:
            rows = self.bars_fn(symbol, symbol not in self.cache)
        elif self.broker:
            fresh = self.broker.bars(symbol, "5m", limit=17000 if symbol not in self.cache else 300)
            old = {b["time"]: b for b in self.cache.get(symbol, [])}
            old.update({b["time"]: b for b in fresh})
            rows = [old[k] for k in sorted(old)]
        else:
            rows = data.download_yahoo(f"{symbol}=F", "60d", "5m")
        closed = [b for b in rows if b["time"] + BAR <= now]    # only finished bars
        self.cache[symbol], self.cache_at[symbol] = closed, now
        return closed

    # ----- state -----
    def _day_state(self) -> dict:
        today = now_ny(self.clock).strftime("%Y-%m-%d")
        if self.state.get("day") != today:
            carry = {k: self.state[k] for k in ("kill_done", "shadow_since") if k in self.state}
            # keep anything still being managed (e.g. a position from yesterday) so it gets cleaned up
            keep = {k: v for k, v in self.state.get("sessions", {}).items() if v.get("entry") or v.get("position")}
            self.state = {"day": today, "sessions": keep, "daily_loss_hit": False, **carry}
        self.state.setdefault("sessions", {})
        return self.state

    def _sess(self, symbol: str, sess: str) -> dict:
        key = f"{symbol}:{sess}"
        return self.state["sessions"].setdefault(key, {"trades": 0, "won": False, "last_signal": ""})

    def save(self) -> None:
        _write(STATE, self.state)

    # ----- one poll -----
    def tick(self) -> None:
        st = self._day_state()
        if self.mode == "shadow":
            self._shadow()
        else:
            if killed():
                if not st.get("kill_done"):
                    done = self.broker.flatten_all()
                    for k, s in st["sessions"].items():
                        self._close_record(s, "kill switch", None)
                        s["entry"] = s["position"] = None
                    st["kill_done"] = True
                    log_event("kill", "Practice account flattened: " + ("; ".join(done) or "nothing was open"))
                self.message = "Kill switch is ON: not trading."
            else:
                for symbol in self.cfg["symbols"]:
                    self._practice(symbol)
        self.save()

    # ----- shadow mode: the backtest engine on live Yahoo bars -----
    def _shadow(self) -> None:
        now = now_ny(self.clock)
        since = self.state.setdefault("shadow_since", now.strftime("%Y-%m-%d"))
        if killed():
            self.message = "Kill switch is ON: shadow log paused."
            return
        for symbol in self.cfg["symbols"]:
            bars = self.bars(symbol, timedelta(minutes=4))
            for sess in self.cfg["sessions"]:
                res = futures.run(self._setup(sess), bars, symbol, self._rules())
                for t in res.trades:
                    if t["day"] < since:
                        continue
                    still_open = t["why"] == "end of data"
                    upsert_trade({
                        "id": f"shadow-{symbol}-{sess}-{t['entry_time']}", "mode": "shadow", "day": t["day"],
                        "symbol": symbol, "session": sess, "side": t["side"], "contracts": self.cfg["contracts"],
                        "entry_time": t["entry_time"], "entry": t["entry"], "stop": t["stop"], "target": t["target"],
                        "exit_time": None if still_open else f"{t['day']} {t['exit_time']}",
                        "exit": None if still_open else t["exit"], "why": "open" if still_open else t["why"],
                        "r": None if still_open else t["r"], "pnl": None if still_open else t["pnl"],
                        "status": "open" if still_open else "closed", "note": t["note"]})
        self.message = ("Shadow mode: no orders are sent. Same rules on Yahoo 5m data (about 10 min delayed). "
                        "Add TopstepX keys to trade the practice account.")

    # ----- practice mode: real orders on the locked practice account -----
    def _contract(self, symbol: str) -> str:
        if symbol not in self.contracts:
            self.contracts[symbol] = self.broker.contract_id(symbol)
        return self.contracts[symbol]

    def _practice(self, symbol: str) -> None:
        now = now_ny(self.clock)
        sessions = {k: self._sess(symbol, k) for k in self.cfg["sessions"]}
        busy = any(s.get("entry") or s.get("position") for s in sessions.values())
        windows = [(_at(now, sc["ref"][0]), _at(now, sc["window"][1])) for sc in self.cfg["sessions"].values()]
        active = any(a <= now <= b + BAR for a, b in windows)
        if not busy and not active:
            return
        bars = self.bars(symbol, timedelta(seconds=max(10, self.cfg["poll_seconds"] - 2)))
        days = split_days(bars)
        today = now.strftime("%Y-%m-%d")
        if self.primed_day != today:
            for d in days:
                if str(d[0]["time"].astimezone(NY).date()) < today:
                    for setup in self.setups[symbol].values():
                        setup.candidates(d)
            self.primed_day = today
        day = days[-1] if days and str(days[-1][0]["time"].astimezone(NY).date()) == today else []
        orders = self.broker.orders(now - timedelta(days=2)) if busy else {}
        for sess, s in sessions.items():
            if s.get("entry") or s.get("position"):
                self._manage(symbol, sess, s, orders, day, now)
        for sess, s in sessions.items():
            self._look(symbol, sess, s, sessions, day, now)

    def _look(self, symbol, sess, s, sessions, day, now) -> None:
        sc, rules = self.cfg["sessions"][sess], self.cfg["rules"]
        start, end = _at(now, sc["window"][0]), _at(now, sc["window"][1])
        if not day or not (start <= now < end) or s.get("entry") or s.get("position"):
            return
        if s["trades"] >= rules["max_trades_per_session"] or (rules["stop_after_first_win"] and s["won"]):
            return
        setup = self.setups[symbol][sess]
        cands = setup.candidates(day)
        if setup.last_skip:
            if not s.get("skip_logged"):
                s["skip_logged"] = True
                log_event("skip", f"{symbol} {sc['label']}: {setup.last_skip}. No trades this window.")
            return
        last = len(day) - 1
        sig_time = day[last]["time"].astimezone(NY).strftime("%Y-%m-%d %H:%M")
        fresh = [c for c in cands if c.signal == last and sig_time > s["last_signal"]]
        if not fresh:
            return
        c = fresh[0]
        s["last_signal"] = sig_time
        if self._daily_loss_hit():
            return
        other = [k for k, v in sessions.items() if k != sess and (v.get("entry") or v.get("position"))]
        if other:
            log_event("skip", f"{symbol} {sc['label']}: signal at {sig_time} skipped, the "
                              f"{self.cfg['sessions'][other[0]]['label']} trade is still open.")
            return
        side, limit = c.side, _round_tick(c.limit)
        last_close = day[last]["close"]
        if side * (last_close - limit) < 0:   # limit must be on the far side: below price for longs, above for shorts
            log_event("skip", f"{symbol} {sc['label']}: price {last_close} already through the entry {limit}.")
            return
        stop = _round_tick(c.stop)
        try:
            oid = self.broker.place(self._contract(symbol), side, "limit", self.cfg["contracts"], limit,
                                    tag=f"sb-{symbol}-{sess}-{int(time.time())}")
        except topstepx.TopstepXError as exc:
            log_event("error", f"{symbol} entry order refused: {exc}")
            return
        trade = {"id": f"practice-{oid}", "mode": "practice", "day": now.strftime("%Y-%m-%d"), "symbol": symbol,
                 "session": sess, "side": "long" if side > 0 else "short", "contracts": self.cfg["contracts"],
                 "signal_time": sig_time, "entry_time": None, "limit": limit, "entry": None, "stop": stop,
                 "target": _round_tick(limit + side * c.rr * abs(limit - stop)), "status": "working",
                 "note": c.note, "account": self.broker.account.get("name"), "entry_order": oid}
        s["entry"] = {"trade": trade["id"], "symbol": symbol, "order": oid, "side": side, "limit": limit, "stop": stop, "rr": c.rr,
                      "expire": end.isoformat()}
        upsert_trade(trade)
        msg = (f"{symbol} {sc['label']}: {trade['side']} limit {limit}, stop {stop}, "
               f"target {trade['target']} ({self.cfg['contracts']} micro, practice account)")
        log_event("order", msg)
        notify.push("Paper trade: order placed", msg)

    def _manage(self, symbol, sess, s, orders, day, now) -> None:
        sc, cid = self.cfg["sessions"][sess], self._contract(symbol)
        e = s.get("entry")
        if e:
            o = orders.get(e["order"], {})
            status = o.get("status_name", "open")
            if status == "filled":
                entry = float(o.get("filledPrice") or e["limit"])
                risk = abs(entry - e["stop"])
                target = _round_tick(entry + e["side"] * e["rr"] * risk)
                stop_id = tp_id = None
                try:
                    stop_id = self.broker.place(cid, -e["side"], "stop", self.cfg["contracts"], e["stop"])
                    tp_id = self.broker.place(cid, -e["side"], "limit", self.cfg["contracts"], target)
                except topstepx.TopstepXError as exc:
                    log_event("error", f"{symbol}: could not place the stop/target ({exc}). Closing the position.")
                    for oid in (stop_id, tp_id):
                        if oid:
                            self._try_cancel(oid)
                    self._try_close(cid)
                s["position"] = {"trade": e["trade"], "symbol": symbol, "side": e["side"], "entry": entry, "stop": e["stop"],
                                 "target": target, "risk": risk, "stop_order": stop_id, "tp_order": tp_id,
                                 "since": now.isoformat(), "entry_order": e["order"]}
                s["entry"] = None
                upsert_trade({"id": e["trade"], "status": "open", "entry": entry, "target": target,
                              "entry_time": now.strftime("%Y-%m-%d %H:%M")})
                msg = f"{symbol} {sc['label']}: filled {'long' if e['side'] > 0 else 'short'} at {entry}, stop {e['stop']}, target {target}"
                log_event("fill", msg)
                notify.push("Paper trade: filled", msg)
                if not (stop_id and tp_id):
                    s["position"]["orphan"] = True
            elif status in ("cancelled", "expired", "rejected"):
                upsert_trade({"id": e["trade"], "status": "cancelled", "why": f"entry {status}"})
                log_event("order", f"{symbol} {sc['label']}: entry order {status}.")
                s["entry"] = None
            elif now >= datetime.fromisoformat(e["expire"]):
                self._try_cancel(e["order"])
                upsert_trade({"id": e["trade"], "status": "cancelled", "why": "not filled before the window ended"})
                log_event("order", f"{symbol} {sc['label']}: entry not filled by the end of the window, cancelled.")
                s["entry"] = None
        p = s.get("position")
        if not p:
            return
        last_px = day[-1]["close"] if day else None
        if p.get("orphan"):
            self._close_record(s, "closed: stop/target could not be placed", last_px)
            return
        stop_o, tp_o = orders.get(p["stop_order"], {}), orders.get(p["tp_order"], {})
        if stop_o.get("status_name") == "filled":
            self._try_cancel(p["tp_order"])
            self._close_record(s, "stop", float(stop_o.get("filledPrice") or p["stop"]))
        elif tp_o.get("status_name") == "filled":
            self._try_cancel(p["stop_order"])
            self._close_record(s, "target", float(tp_o.get("filledPrice") or p["target"]))
        elif now >= _at(now, self.cfg["rules"]["flat_by"]) or p.get("since", "")[:10] < now.strftime("%Y-%m-%d"):
            self._try_cancel(p["stop_order"])
            self._try_cancel(p["tp_order"])
            self._try_close(cid)
            self._close_record(s, "flat by close", last_px)
        elif cid not in self.broker.positions():
            self._try_cancel(p["stop_order"])
            self._try_cancel(p["tp_order"])
            self._close_record(s, "closed outside the bot", last_px)

    def _try_cancel(self, oid) -> None:
        if not oid:
            return
        try:
            self.broker.cancel(oid)
        except topstepx.TopstepXError as exc:
            if "not allowed" in str(exc) or isinstance(exc, topstepx.NotPracticeAccount):
                raise
            pass   # already filled or cancelled

    def _try_close(self, cid) -> None:
        try:
            self.broker.close(cid)
        except topstepx.NotPracticeAccount:
            raise
        except topstepx.TopstepXError as exc:
            log_event("error", f"could not close {cid}: {exc}")

    def _close_record(self, s: dict, why: str, exit_px) -> None:
        p, e = s.get("position"), s.get("entry")
        if e and not p:
            if why == "kill switch":
                upsert_trade({"id": e["trade"], "status": "cancelled", "why": why})
            return
        if not p:
            return
        symbol = p.get("symbol", "MNQ")
        spec = SPECS.get(symbol, SPECS["MNQ"])
        n = self.cfg["contracts"]
        pts = (exit_px - p["entry"]) * p["side"] if exit_px is not None else None
        pnl = round(pts * spec["point_value"] * n - spec["round_turn"] * n, 2) if pts is not None else None
        now = now_ny(self.clock)
        upsert_trade({"id": p["trade"], "status": "closed", "exit": exit_px, "why": why,
                      "exit_time": now.strftime("%Y-%m-%d %H:%M"),
                      "r": round(pts / p["risk"], 2) if pts is not None and p["risk"] else None, "pnl": pnl,
                      "pnl_note": "estimate (fees ~$1.24/micro round turn)"})
        self._reconcile(p, symbol)
        s["position"] = None
        s["trades"] += 1
        s["won"] = s["won"] or (pnl or 0) > 0
        msg = f"{symbol}: {why} at {exit_px}. P&L {'${:,.2f}'.format(pnl) if pnl is not None else 'unknown'}"
        log_event("exit", msg)
        notify.push("Paper trade: closed", msg)

    def _reconcile(self, p: dict, symbol: str) -> None:
        """Replace the estimate with TopstepX's own realized P&L for the exit orders, when it has them."""
        try:
            since = datetime.fromisoformat(p["since"]) - timedelta(minutes=1)
            ids = {p.get("stop_order"), p.get("tp_order")}
            rows = [t for t in self.broker.trades(since) if t.get("orderId") in ids and t.get("profitAndLoss") is not None]
            if rows:
                pnl = sum(t["profitAndLoss"] for t in rows) - sum(t.get("fees") or 0 for t in self.broker.trades(since)
                                                                   if t.get("orderId") in ids | {p.get("entry_order")})
                upsert_trade({"id": p["trade"], "pnl": round(pnl, 2), "pnl_note": "from TopstepX"})
        except Exception:
            pass

    def _daily_loss_hit(self) -> bool:
        cap = self.cfg["rules"].get("max_daily_loss") or 0
        today = now_ny(self.clock).strftime("%Y-%m-%d")
        lost = sum(t.get("pnl") or 0 for t in load_trades()
                   if t.get("day") == today and t.get("mode") == "practice" and t.get("status") == "closed")
        if cap and lost <= -cap:
            if not self.state.get("daily_loss_hit"):
                self.state["daily_loss_hit"] = True
                log_event("risk", f"Daily loss cap hit (${lost:,.2f} today, cap ${cap:,.0f}). No new trades today.")
            return True
        return False

    def status(self, extra: dict | None = None) -> dict:
        acct = self.broker.account if self.broker else None
        return {"updated": datetime.now(timezone.utc).isoformat(), "mode": self.mode, "message": self.message,
                "account": {k: acct.get(k) for k in ("id", "name", "balance")} if acct else None,
                "symbols": self.cfg["symbols"], "sessions": {k: v["label"] for k, v in self.cfg["sessions"].items()},
                "managing": {k: {"entry": v.get("entry"), "position": v.get("position"), "trades": v.get("trades"),
                                 "won": v.get("won")} for k, v in self.state.get("sessions", {}).items()},
                **(extra or {})}


def connect() -> tuple[object | None, str]:
    """(locked PracticeTrader, '') or (None, why we are in shadow mode)."""
    if settings().get("mode") == "shadow":
        return None, "mode is set to shadow in settings.json"
    if not topstepx.configured():
        return None, "no TopstepX keys in .env yet (PROJECTX_USERNAME, PROJECTX_API_KEY)"
    try:
        tx = topstepx.PracticeTrader()
        acct = tx.lock()
        return tx, f"locked to practice account {acct['name']} (id {acct['id']})"
    except topstepx.NotPracticeAccount as exc:
        return None, f"practice lock refused: {exc}"
    except Exception as exc:
        return None, f"could not log in to TopstepX: {exc}"


def run_forever() -> None:
    """The loop the LaunchAgent runs. Re-checks the practice lock every 30 minutes."""
    broker, why = connect()
    log_event("start", f"Paper trader started in {'practice' if broker else 'shadow'} mode: {why}")
    bot = make_bot(broker)
    checked = time.time()
    fails = 0
    while True:
        try:
            bot.tick()
            fails = 0
            _write(STATUS, bot.status({"connection": why}))
        except topstepx.NotPracticeAccount as exc:
            log_event("error", f"Practice lock tripped, switching to shadow mode: {exc}")
            bot = make_bot(None)
            why = f"practice lock tripped: {exc}"
        except Exception as exc:
            fails += 1
            if fails in (1, 5) or fails % 40 == 0:
                log_event("error", f"poll failed ({fails}x): {exc}", trace=traceback.format_exc()[-800:])
            _write(STATUS, bot.status({"connection": why, "error": str(exc)}))
        if time.time() - checked > 1800:
            checked = time.time()
            new, new_why = connect()
            if bool(new) != bool(broker) or (new and broker and new.account["id"] != broker.account["id"]):
                log_event("start", f"Connection changed: {new_why}")
                if broker and not new:
                    try:
                        broker.flatten_all()   # losing the lock never leaves a position unmanaged
                    except Exception:
                        pass
                broker, why = new, new_why
                bot = make_bot(broker)
            elif new:
                broker.account = new.account
        time.sleep(bot.cfg["poll_seconds"] if bot.mode == "practice" else 60)


# ---------- ICT Setup A (j's playbook) ----------

class SetupABot(Bot):
    """j's ICT Setup A on MNQ: sweep of a key level, fast inversion, market entry, 1:1 target,
    breakeven at 1R, fail exit through the gap CE, flat 10:30 ET, done once green / 5 trades / -$400."""

    def __init__(self, cfg: dict | None = None, broker=None, clock=None, bars_fn=None):
        super().__init__(cfg=cfg, broker=broker, clock=clock, bars_fn=bars_fn)
        a = self.cfg["setup_a"]
        self.symbol = a.get("symbol", "MNQ")
        self.setup = SetupA(**{k: v for k, v in a.items() if not k.startswith("_")})

    def _day_state(self) -> dict:
        today = now_ny(self.clock).strftime("%Y-%m-%d")
        old = self.state
        if old.get("strategy") != "setup_a" or old.get("day") != today:
            carry = {k: old[k] for k in ("kill_done", "shadow_since") if k in old}
            keep = old.get("a") if old.get("strategy") == "setup_a" and (old.get("a") or {}).get("position") else None
            leftovers = [k for k, v in old.get("sessions", {}).items() if v.get("entry") or v.get("position")]
            self.state = {"strategy": "setup_a", "day": today, **carry,
                          "a": keep or {"trades": 0, "day_pnl": 0.0, "after": "", "acted": ""},
                          "leftovers": leftovers if old.get("strategy") != "setup_a" else []}
        return self.state

    def tick(self) -> None:
        st = self._day_state()
        if self.mode == "shadow":
            self._shadow_a()
        elif killed():
            if not st.get("kill_done"):
                done = self.broker.flatten_all()
                a = st["a"]
                if a.get("position"):
                    self._close_a(a, "kill switch", None)
                a["entry"] = None
                st["kill_done"] = True
                log_event("kill", "Practice account flattened: " + ("; ".join(done) or "nothing was open"))
            self.message = "Kill switch is ON: not trading."
        else:
            if st.get("leftovers"):    # orders left by the previous strategy (Silver Bullet): close them
                done = self.broker.flatten_all()
                log_event("order", "Switched to ICT Setup A; closed what the old strategy left open: "
                          + ("; ".join(done) or "nothing was open"))
                st["leftovers"] = []
            self._practice_a()
            self.message = f"Practice account: {self.setup.name} on {self.symbol}, 09:30-10:15 ET entries."
        self.save()

    # ----- the 20-day average RTH range for the pre-market / overnight filter -----
    def _avg_by_day(self, now) -> dict[str, float]:
        """NY date -> average 09:30-16:00 range of the 20 regular sessions before it (refreshed daily)."""
        key = now.strftime("%Y-%m-%d")
        if getattr(self, "_avg_day", None) == key:
            return self._avg_cache
        if self.bars_fn:
            rows = self.bars_fn(self.symbol, True)
        elif self.broker:
            rows = self.broker.bars(self.symbol, "5m", limit=9000)
        else:
            rows = data.download_yahoo(f"{self.symbol}=F", "60d", "5m")
        days = setup_a_split(rows)
        out = {}
        for k, d in enumerate(days):
            avg = setup_a_avg(days[:k], self.setup.range_days)
            if avg:
                out[str(d[0]["time"].astimezone(NY).date())] = avg
        if key not in out:       # today has no bars in this history yet
            prior = [d for d in days if str(d[0]["time"].astimezone(NY).date()) < key]
            avg = setup_a_avg(prior, self.setup.range_days)
            if avg:
                out[key] = avg
        self._avg_day, self._avg_cache = key, out
        return out

    # ----- shadow: the backtest on delayed Yahoo 1m bars -----
    def _shadow_a(self) -> None:
        now = now_ny(self.clock)
        since = self.state.setdefault("shadow_since", now.strftime("%Y-%m-%d"))
        if killed():
            self.message = "Kill switch is ON: shadow log paused."
            return
        if self.bars_fn:
            bars = self.bars_fn(self.symbol, True)
        else:
            if self.symbol not in self.cache or now - self.cache_at[self.symbol] > timedelta(minutes=2):
                rows = data.download_yahoo(f"{self.symbol}=F", "7d", "1m")
                self.cache[self.symbol] = [b for b in rows if b["time"] + timedelta(minutes=1) <= now]
                self.cache_at[self.symbol] = now
            bars = self.cache[self.symbol]
        for t in setup_a_backtest(bars, self.setup, self._avg_by_day(now)):
            if t["day"] < since:
                continue
            still = t["still_open"]
            upsert_trade({"id": f"shadow-a-{t['entry_time']}", "mode": "shadow", "strategy": "setup_a",
                          "day": t["day"], "symbol": self.symbol, "session": "ny_am", "side": t["side"],
                          "contracts": t["contracts"], "entry_time": t["entry_time"], "entry": t["entry"],
                          "stop": t["stop"], "target": t["target"],
                          "exit_time": None if still else t["exit_time"], "exit": None if still else t["exit"],
                          "why": "open" if still else t["why"], "r": None if still else t["r"],
                          "pnl": None if still else t["pnl"], "status": "open" if still else "closed",
                          "note": t["note"]})
        self.message = (f"Shadow mode: no orders are sent. {self.setup.name} on Yahoo 1m data "
                        "(delayed). Add TopstepX keys to trade the practice account.")

    # ----- practice -----
    def _practice_a(self) -> None:
        now, a, S = now_ny(self.clock), self.state["a"], self.setup
        busy = bool(a.get("entry") or a.get("position"))
        start = now.replace(hour=9, minute=25, second=0, microsecond=0)
        end = now.replace(hour=S.flat_by[0], minute=S.flat_by[1], second=59, microsecond=0)
        if not busy and not (start <= now <= end):
            return
        bars = self._bars_1m(now)
        days = setup_a_split(bars)
        today = now.strftime("%Y-%m-%d")
        day = days[-1] if days and days[-1][0]["time"].astimezone(NY).strftime("%Y-%m-%d") == today else []
        prev = [b for d in days[:-1][-3:] for b in d] if day else [b for d in days[-3:] for b in d]
        if busy:
            self._manage_a(a, day, now, self.broker.orders(now - timedelta(days=1)))
        if not (a.get("entry") or a.get("position")):
            self._look_a(a, prev, day, now)

    def _bars_1m(self, now) -> list[dict]:
        if self.bars_fn:
            rows = self.bars_fn(self.symbol, True)
        else:
            first = self.symbol not in self.cache
            fresh = self.broker.bars(self.symbol, "1m", limit=6000 if first else 120)
            old = {b["time"]: b for b in self.cache.get(self.symbol, [])}
            old.update({b["time"]: b for b in fresh})
            rows = [old[k] for k in sorted(old)]
            self.cache[self.symbol] = rows
        return [b for b in rows if b["time"] + timedelta(minutes=1) <= now]

    def _look_a(self, a, prev, day, now) -> None:
        S = self.setup
        if not day or not (S.window[0] <= (now.hour, now.minute) < S.window[1]):
            return
        if a["trades"] >= S.max_trades or (S.stop_green and a["day_pnl"] > 0) or a["day_pnl"] <= -S.daily_stop:
            if not a.get("done_logged"):
                a["done_logged"] = True
                log_event("risk", f"Done for today: {a['trades']} trades, day P&L ${a['day_pnl']:,.2f}.")
            return
        if "filter" not in a:
            a["filter"] = S.day_filter(prev, day, self._avg_by_day(now).get(now.strftime("%Y-%m-%d")))
            log_event("skip" if a["filter"] else "plan", f"{self.symbol} Setup A: "
                      + (f"no trades today ({a['filter']})." if a["filter"] else
                         "pre-market and overnight ranges pass the filter; watching 9:30-10:15 ET."))
        if a["filter"]:
            return
        levels = S.levels(prev, day)
        after = a.get("after") or ""
        start = next((i for i, b in enumerate(day) if b["time"].astimezone(NY).isoformat() > after), len(day))
        last = len(day) - 1
        sig = next((x for x in S.signals(day, levels, start) if x.index == last), None)
        sig_time = day[last]["time"].astimezone(NY).strftime("%Y-%m-%d %H:%M")
        if not sig or sig_time <= a.get("acted", ""):
            return
        a["acted"] = sig_time
        est = day[last]["close"]
        risk = (est - sig.stop) * sig.side
        n = S.contracts(risk, a["day_pnl"]) if risk > 0 else 0
        if not n:
            log_event("skip", f"{self.symbol} Setup A at {sig_time}: {risk:.2f} pt stop doesn't fit the $"
                              f"{S.risk_cap:.0f} cap or the day's room. {sig.note}")
            return
        try:
            oid = self.broker.place(self._contract(self.symbol), sig.side, "market", n,
                                    tag=f"setupa-{int(time.time())}")
        except topstepx.TopstepXError as exc:
            log_event("error", f"{self.symbol} Setup A entry refused: {exc}")
            return
        tid = f"practice-{oid}"
        a["entry"] = {"trade": tid, "order": oid, "side": sig.side, "stop": _round_tick(sig.stop), "ce": sig.ce,
                      "n": n, "placed": now.isoformat()}
        upsert_trade({"id": tid, "mode": "practice", "strategy": "setup_a", "day": now.strftime("%Y-%m-%d"),
                      "symbol": self.symbol, "session": "ny_am", "side": "long" if sig.side > 0 else "short",
                      "contracts": n, "signal_time": sig_time, "entry_time": None, "entry": None,
                      "stop": _round_tick(sig.stop), "target": None, "status": "working", "note": sig.note,
                      "account": self.broker.account.get("name"), "entry_order": oid})
        msg = (f"{self.symbol} Setup A: market {'buy' if sig.side > 0 else 'sell'} {n} at ~{est}, stop "
               f"{_round_tick(sig.stop)} ({sig.note}). Practice account.")
        log_event("order", msg)
        notify.push("Paper trade: Setup A entry", msg)

    def _place_exits(self, cid, side, n, half, stop, tp1, target) -> dict:
        """Two stops (one per leg) so a partial fill never leaves an oversized stop, plus the two targets."""
        ids = {"stop_a": None, "stop_b": None, "tp1": None, "tp2": None}
        if half:
            ids["stop_a"] = self.broker.place(cid, -side, "stop", half, stop)
            ids["tp1"] = self.broker.place(cid, -side, "limit", half, tp1)
        ids["stop_b"] = self.broker.place(cid, -side, "stop", n - half, stop)
        ids["tp2"] = self.broker.place(cid, -side, "limit", n - half, target)
        return ids

    def _cancel_exits(self, p) -> None:
        for k in ("stop_a", "stop_b", "tp1", "tp2"):
            self._try_cancel(p.get(k))

    def _manage_a(self, a, day, now, orders) -> None:
        S, cid = self.setup, self._contract(self.symbol)
        e = a.get("entry")
        if e:
            o = orders.get(e["order"], {})
            st = o.get("status_name", "open")
            if st == "filled":
                entry = float(o.get("filledPrice"))
                risk = (entry - e["stop"]) * e["side"]
                if risk <= 0:
                    self._try_close(cid)
                    upsert_trade({"id": e["trade"], "status": "cancelled", "why": "filled past the stop, closed"})
                    log_event("error", f"{self.symbol}: filled at {entry}, already past the stop. Closed.")
                    a["entry"] = None
                    return
                n, half = e["n"], S.partial_size(e["n"])
                target = _round_tick(entry + e["side"] * S.rr * risk)
                tp1 = _round_tick(entry + e["side"] * S.partial_r * risk) if S.partial_r else None
                ids, orphan = {}, False
                try:
                    ids = self._place_exits(cid, e["side"], n, half, e["stop"], tp1, target)
                except topstepx.TopstepXError as exc:
                    log_event("error", f"{self.symbol}: could not place stop/targets ({exc}). Closing.")
                    orphan = True
                a["position"] = {"trade": e["trade"], "side": e["side"], "entry": entry, "stop": e["stop"],
                                 "target": target, "tp1_px": tp1, "risk": risk, "ce": e["ce"], "n": n, "half": half,
                                 "left": n, "legs": [], **{k: ids.get(k) for k in ("stop_a", "stop_b", "tp1", "tp2")},
                                 "since": now.isoformat(), "entry_order": e["order"], "be": False, "orphan": orphan}
                a["entry"] = None
                upsert_trade({"id": e["trade"], "status": "open", "entry": entry, "target": target,
                              "entry_time": now.strftime("%Y-%m-%d %H:%M")})
                msg = (f"{self.symbol}: filled {n} at {entry}, stop {e['stop']}"
                       + (f", {half} off at {tp1} (0.5R)" if half else "") + f", target {target} (1R)")
                log_event("fill", msg)
                notify.push("Paper trade: filled", msg)
            elif st in ("cancelled", "expired", "rejected"):
                upsert_trade({"id": e["trade"], "status": "cancelled", "why": f"entry {st}"})
                log_event("order", f"{self.symbol}: entry order {st}.")
                a["entry"] = None
            elif now - datetime.fromisoformat(e["placed"]) > timedelta(seconds=60):
                self._try_cancel(e["order"])
                upsert_trade({"id": e["trade"], "status": "cancelled", "why": "market order not filled in 60s"})
                a["entry"] = None
            return
        p = a.get("position")
        if not p:
            return
        last = day[-1] if day else None
        if p.get("orphan"):
            self._cancel_exits(p)
            self._try_close(cid)
            return self._close_a(a, "closed: stop/target could not be placed", last and last["close"])
        filled = lambda k: p.get(k) and orders.get(p[k], {}).get("status_name") == "filled"
        px = lambda k, d: float(orders[p[k]].get("filledPrice") or d)
        if filled("stop_a") or filled("stop_b"):
            k = "stop_b" if filled("stop_b") else "stop_a"
            self._cancel_exits(p)
            self._try_close(cid)            # whatever is left (normally nothing)
            return self._close_a(a, "breakeven" if p["be"] else "stop", px(k, p["stop"]))
        if p["half"] and not p["be"] and filled("tp1"):
            p["legs"].append([p["half"], px("tp1", p["tp1_px"])])
            p["left"] = p["n"] - p["half"]
            self._try_cancel(p["stop_a"])
            self._try_cancel(p["stop_b"])
            p["stop_a"] = None
            try:
                p["stop_b"] = self.broker.place(cid, -p["side"], "stop", p["left"], _round_tick(p["entry"]))
                p.update(stop=_round_tick(p["entry"]), be=True)
                log_event("order", f"{self.symbol}: {p['half']} off at {p['legs'][0][1]} (0.5R), "
                                   f"stop on the last {p['left']} moved to breakeven {p['entry']}.")
            except topstepx.TopstepXError as exc:
                log_event("error", f"could not move the stop to breakeven ({exc}); closing the rest.")
                self._try_cancel(p["tp2"])
                self._try_close(cid)
                return self._close_a(a, "half at 0.5R, rest closed (stop move failed)", last and last["close"])
            upsert_trade({"id": p["trade"], "stop": p["stop"], "why": "half off at 0.5R"})
        if filled("tp2"):
            self._cancel_exits(p)
            self._try_close(cid)
            return self._close_a(a, ("half at 0.5R, rest " if p["legs"] else "") + "target", px("tp2", p["target"]))
        flat = now >= now.replace(hour=S.flat_by[0], minute=S.flat_by[1], second=0, microsecond=0)
        since = datetime.fromisoformat(p["since"])
        closed_after = [b for b in day if b["time"] >= since.replace(second=0, microsecond=0)]
        fail = S.fail_exit and closed_after and (
            closed_after[-1]["close"] < p["ce"] if p["side"] > 0 else closed_after[-1]["close"] > p["ce"])
        pre = "half at 0.5R, rest " if p["legs"] else ""
        if flat or fail or p["since"][:10] < now.strftime("%Y-%m-%d"):
            self._cancel_exits(p)
            self._try_close(cid)
            return self._close_a(a, pre + ("fail exit (CE)" if fail and not flat else "flat 10:30"), last and last["close"])
        if cid not in self.broker.positions():
            self._cancel_exits(p)
            return self._close_a(a, pre + "closed outside the bot", last and last["close"])
        # 1 contract (no partial): stop to breakeven once price reaches the partial level
        if not p["half"] and S.partial_r and not p["be"] and closed_after:
            fav = max((b["high"] - p["entry"]) if p["side"] > 0 else (p["entry"] - b["low"]) for b in closed_after)
            if fav >= S.partial_r * p["risk"]:
                try:
                    new_id = self.broker.place(cid, -p["side"], "stop", p["left"], _round_tick(p["entry"]))
                    self._try_cancel(p["stop_b"])
                    p.update(stop_b=new_id, stop=_round_tick(p["entry"]), be=True)
                    log_event("order", f"{self.symbol}: stop moved to breakeven {p['entry']}.")
                except topstepx.TopstepXError as exc:
                    log_event("error", f"could not move the stop to breakeven: {exc}")

    def _close_a(self, a, why, exit_px) -> None:
        p = a.get("position")
        if not p:
            return
        S = self.setup
        legs = [tuple(x) for x in p.get("legs", [])]
        if exit_px is not None:
            legs.append((p.get("left", p["n"]), exit_px))
        known = exit_px is not None
        pts_total = sum((px - p["entry"]) * p["side"] * q for q, px in legs) if known else None
        pnl = round(pts_total * S.pv - S.fee * p["n"], 2) if known else None
        now = now_ny(self.clock)
        upsert_trade({"id": p["trade"], "status": "closed", "exit": exit_px, "why": why,
                      "exit_time": now.strftime("%Y-%m-%d %H:%M"),
                      "r": round(pts_total / p["n"] / p["risk"], 2) if known and p["risk"] else None, "pnl": pnl,
                      "pnl_note": f"estimate (fees ~${S.fee}/micro round turn)"})
        p["stop_order"], p["tp_order"] = p.get("stop_b"), p.get("tp2")
        self._reconcile_a(p)
        real = next((t.get("pnl") for t in load_trades() if t["id"] == p["trade"]), pnl)
        a["position"] = None
        a["trades"] += 1
        a["day_pnl"] = round(a["day_pnl"] + (real or 0), 2)
        a["after"] = now.isoformat()
        msg = f"{self.symbol}: {why} at {exit_px}. P&L {'${:,.2f}'.format(real) if real is not None else 'unknown'}"
        log_event("exit", msg)
        notify.push("Paper trade: closed", msg)

    def _reconcile_a(self, p) -> None:
        """Use TopstepX's realized P&L (all fills on the contract since entry) when it reports it."""
        try:
            since = datetime.fromisoformat(p["since"]) - timedelta(minutes=1)
            rows = [t for t in self.broker.trades(since) if str(t.get("contractId", "")) == self._contract(self.symbol)]
            closing = [t for t in rows if t.get("profitAndLoss") is not None]
            if closing:
                pnl = sum(t["profitAndLoss"] for t in closing) - sum(t.get("fees") or 0 for t in rows)
                upsert_trade({"id": p["trade"], "pnl": round(pnl, 2), "pnl_note": "from TopstepX"})
        except Exception:
            pass

    def status(self, extra: dict | None = None) -> dict:
        acct = self.broker.account if self.broker else None
        a = self.state.get("a", {})
        return {"updated": datetime.now(timezone.utc).isoformat(), "mode": self.mode, "message": self.message,
                "strategy": "setup_a",
                "account": {k: acct.get(k) for k in ("id", "name", "balance")} if acct else None,
                "symbols": [self.symbol], "sessions": {"ny_am": "NY AM 09:30-10:15 ET"},
                "managing": {"setup_a": {"entry": a.get("entry"), "position": a.get("position"),
                                         "trades": a.get("trades"), "day_pnl": a.get("day_pnl")}},
                **(extra or {})}


def make_bot(broker=None):
    return SetupABot(broker=broker) if settings().get("strategy") == "setup_a" else Bot(broker=broker)

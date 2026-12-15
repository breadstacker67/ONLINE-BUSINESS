#!/usr/bin/env python3
"""AI ecosystem command line.

  python run.py cycle            run every agent once, update the 3D world, send the morning plan
  python run.py serve            open the 3D world at http://localhost:8000
  python run.py serve --lan      also open it to your phone on the same Wi-Fi (PIN from DASHBOARD_PIN in .env)
  python run.py serve --tunnel   a link that works on cellular (cloudflared + DASHBOARD_PASSPHRASE in .env)
  python run.py backtest --source yahoo:SPY   backtest every strategy on one market
  python run.py loop --minutes 15             keep cycling (trading hours etc.)
  python run.py topstepx         check the read-only TopstepX connection
  python run.py backtest --source topstepx:MNQ:5m   backtest on TopstepX futures data
  python run.py lab              ICT Silver Bullet on MNQ from your newest TradingView export (+ Topstep check)
  python run.py money            revenue / costs / profit  (money add cost 19 Higgsfield --dept marketing --monthly)
  python run.py chat maya       chat with any manager (max, maya, felix, bea, tess)
  python run.py propfarm         list your TopstepX evals and funded accounts (read-only; 3D farm at /propfarm.html)
  python run.py max              chat with Max at Headquarters (or: python run.py max "add a Thumbnail agent to marketing")
"""
from __future__ import annotations

import argparse
import http.server
import json
import sys
import threading
import time

from ecosystem import approvals
from ecosystem import broker as brokers
from ecosystem import config
from ecosystem.agents.backtester import BacktestAgent
from ecosystem.agents.finance import FinanceAgent
from ecosystem.agents.manager import ManagerAgent
from ecosystem.agents.marketing import MarketingAgent
from ecosystem.agents.trader import TraderAgent
from ecosystem.backtest import data, engine
from ecosystem.backtest.strategies import default_lineup
from ecosystem.llm import LLM
from ecosystem.state import World


def load_settings() -> dict:
    return json.loads((config.DATA / "settings.json").read_text())


def cycle(live: bool = False, send_plan: bool = True) -> dict:
    settings = load_settings()
    world, llm = World(), LLM()
    if not llm.online:
        world.log("manager", f"Claude offline, using placeholder text ({llm.offline_reason[:80]})")
    reports = {}
    reports["backtester"] = BacktestAgent(world, llm).run(settings)
    world.save()
    trader = TraderAgent(world, llm, brokers.make_broker(live))
    reports["trader"] = trader.run(settings)
    world.save()
    reports["marketing"] = MarketingAgent(world, llm).run()
    world.save()
    acct = reports["trader"]["account"]
    reports["finance"] = FinanceAgent(world, llm).run(
        trading_pnl=acct["equity"] - 100_000 if acct["mode"] == "sim" else 0)
    world.save()
    if send_plan:
        reports["manager"] = ManagerAgent(world, llm).run(settings, reports)
    world.save()
    return reports


def cmd_backtest(args) -> None:
    bars, label = data.get_bars(args.source)
    print(f"{label}: {len(bars)} bars, {bars[0]['time']:%Y-%m-%d} to {bars[-1]['time']:%Y-%m-%d}\n")
    results = engine.rank([engine.run(s, bars) for s in default_lineup()])
    print(f"{'strategy':<22}{'net %':>9}{'B&H %':>9}{'trades':>8}{'win %':>8}{'PF':>7}{'maxDD %':>9}{'sharpe':>8}")
    for r in results:
        print(f"{r.strategy:<22}{r.net_profit_pct:>9.1f}{r.buy_hold_pct:>9.1f}{r.trades:>8}"
              f"{r.win_rate:>8.1f}{r.profit_factor:>7.2f}{r.max_drawdown_pct:>9.1f}{r.sharpe:>8.2f}")
    best = next(s for s in default_lineup() if s.name == results[0].strategy)
    print(f"\nPine Script for the top strategy (paste into TradingView > Pine Editor):\n\n{best.pine()}")


def cmd_money(args) -> None:
    from ecosystem import money
    if args.action == "add":
        try:
            row = money.add(args.kind, args.amount, " ".join(args.description), args.dept, args.date, args.monthly)
        except (ValueError, TypeError) as exc:
            sys.exit(f"Couldn't log that: {exc}")
        print(f"Logged {row['kind']} ${row['amount']:,.2f} for {row['department']}: {row['description']}"
              + (" (every month)" if row["repeat"] else ""))
    s = money.summary()
    print(f"\n{'':<20}{'revenue':>12}{'costs':>12}{'profit':>12}")
    for label, key in (("Today", "today"), ("This month", "month"), ("All time", "all_time")):
        t = s["totals"][key]
        print(f"{label:<20}{t['revenue']:>12,.2f}{t['costs']:>12,.2f}{t['profit']:>12,.2f}")
    print("\nThis month by department:")
    for d in s["by_department"].values():
        m = d["month"]
        print(f"  {d['name']:<18}{m['revenue']:>12,.2f}{m['costs']:>12,.2f}{m['profit']:>12,.2f}")
    tp = s["trading_practice"]
    if tp.get("sim_pnl") is not None:
        print(f"\nTrading sim P&L ${tp['sim_pnl']:,.2f} ({tp['label']})")
    print(f"\nLedger: {money.path()}")


def cmd_lab(args) -> None:
    from ecosystem.backtest import lab
    cfg = load_settings().get("futures_lab", {})
    try:
        rows = lab.run_lab(cfg, source=args.source, setups=[args.setup] if args.setup else None,
                           out=config.RUNTIME / "backtests" / "futures")
    except FileNotFoundError as exc:
        sys.exit(f"{exc}\nOr try it on fake data first: python run.py lab --source demo-intraday:MNQ")
    for r in rows:
        ts = r["topstep"]
        print(f"\n{r['setup']} on {r['data']}  ({r['days']} days, {r['first_day']} to {r['last_day']})")
        print(f"  trades {r['trades']}  win rate {r['win_rate']}%  avg R {r['avg_r']}  net ${r['net']:,.2f}  "
              f"expectancy ${r['expectancy']:,.2f}/trade  PF {r['profit_factor']}  max DD ${r['max_drawdown']:,.2f}")
        o = r["out_of_sample"]
        print(f"  out-of-sample (last 30% of days): trades {o['trades']}  win rate {o['win_rate']}%  net ${o['net']:,.2f}")
        print(f"  Topstep check: {ts['status'].upper()}" + (f" on {ts['day']} (day {ts['days']})" if ts.get("day") else "")
              + (f" · {ts['reason']}" if ts.get("reason") else ""))
        if r.get("trades_csv"):
            print(f"  every trade: {r['trades_csv']}")
        if r.get("pine"):
            print(f"  same rules for TradingView's Strategy Tester: {r['pine']}")
    print("\nResearch only. Nothing was traded.")


def cmd_topstepx(args) -> None:
    from ecosystem.topstepx import TopstepX, TopstepXError
    try:
        tx = TopstepX()
        accounts = tx.accounts()
        print(f"Logged in to TopstepX. {len(accounts)} active account(s):")
        for a in accounts:
            print(f"  {a['name']:<28} balance ${a['balance']:,.2f}  canTrade={a['canTrade']}  simulated={a['simulated']}")
        bars = tx.bars(args.symbol, args.timeframe, limit=200)
        print(f"\n{args.symbol} {args.timeframe}: {len(bars)} bars, last close {bars[-1]['close']} at {bars[-1]['time']:%Y-%m-%d %H:%M} UTC")
        print("\nRead-only connection works. Backtest it with:")
        print(f"  python run.py backtest --source topstepx:{args.symbol}:{args.timeframe}")
    except TopstepXError as exc:
        sys.exit(f"TopstepX: {exc}")


class Handler(http.server.SimpleHTTPRequestHandler):
    """Serves web/ plus a tiny API: GET /api/org, GET /api/tasks, GET/POST /api/approvals, GET/POST /api/max."""

    auth = None  # set by `serve --lan`: then other devices need the PIN for everything

    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(config.WEB), **kw)

    def _cookie(self) -> str | None:
        from http.cookies import CookieError, SimpleCookie
        from ecosystem import lan
        try:
            c = SimpleCookie(self.headers.get("Cookie", ""))
        except CookieError:
            return None
        return c[lan.COOKIE].value if lan.COOKIE in c else None

    def _send_html(self, html: str, status=200, headers=()):
        body = html.encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _redirect(self, where: str, headers=()):
        self.send_response(303)
        self.send_header("Location", where)
        self.send_header("Content-Length", "0")
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()

    def _gate(self) -> bool:
        """True if the request may go on. Handles /login and /logout itself."""
        if self.auth is None:
            return True
        from ecosystem import lan
        ip = self.auth.visitor(self.client_address[0], self.headers)
        path = self.path.split("?")[0]
        if path == "/login":
            if self.command == "POST":
                from urllib.parse import parse_qs
                length = min(int(self.headers.get("Content-Length", 0) or 0), 1000)
                pin = parse_qs(self.rfile.read(length).decode(errors="ignore")).get("pin", [""])[0]
                wait = self.auth.locked(ip)
                token = None if wait else self.auth.login(ip, pin)
                if token:
                    cookie = (f"{lan.COOKIE}={token}; HttpOnly; SameSite=Strict; Path=/; "
                              f"Max-Age={self.auth.session_days * 86400}" + ("; Secure" if self.auth.tunnel else ""))
                    self._redirect("/", [("Set-Cookie", cookie)])
                else:
                    wait = self.auth.locked(ip)
                    wrong = "Wrong passphrase." if self.auth.tunnel else "Wrong PIN."
                    msg = f"Too many tries. Wait {wait // 60 + 1} min." if wait else wrong
                    self._send_html(lan.login_page(self.auth, msg), 401)
            else:
                self._send_html(lan.login_page(self.auth))
            return False
        if path == "/logout":
            self.auth.logout(self._cookie())
            self._redirect("/login", [("Set-Cookie", f"{lan.COOKIE}=; Path=/; Max-Age=0")])
            return False
        if self.auth.is_local(self.client_address[0], self.headers) or self.auth.valid(self._cookie()):
            return True
        if path.startswith("/api/"):
            self._json({"error": "sign in first"}, 401)
        else:
            self._redirect("/login")
        return False

    def do_HEAD(self):
        if self._gate():
            super().do_HEAD()

    def _json(self, payload, status=200):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self._gate():
            return
        if self.path.startswith("/api/org"):
            return self._json(json.loads((config.DATA / "org.json").read_text()))
        if self.path.startswith("/api/approvals"):
            return self._json(approvals.load())
        if self.path.startswith("/api/max") or self.path.startswith("/api/chat"):
            from urllib.parse import parse_qs, urlparse
            from ecosystem import hq
            who = parse_qs(urlparse(self.path).query).get("manager", ["max"])[0]
            if who not in hq.MANAGERS:
                return self._json({"error": f"unknown manager {who}"}, 404)
            return self._json({"manager": who, "history": hq.history(who)[-40:],
                               "managers": {k: {"name": v["name"], "title": v["title"]} for k, v in hq.MANAGERS.items()}})
        if self.path.startswith("/api/money"):
            from ecosystem import money
            return self._json(money.summary())
        if self.path.startswith("/api/propfarm"):
            from ecosystem import propfarm
            return self._json(propfarm.load())
        if self.path.startswith("/api/papertrade"):
            from ecosystem import papertrade
            return self._json(papertrade.summary())
        if self.path.startswith("/api/tasks"):
            from ecosystem import firm
            brief = firm.STATE / "brief.md"
            return self._json({**firm.load_tasks(), "plans_drafted": firm.plans_drafted(),
                               "brief": brief.read_text() if brief.exists() else "",
                               "clients": [{k: c[k] for k in ("slug", "name", "status")} for c in firm.clients(True)]})
        return super().do_GET()

    def do_POST(self):
        if not self._gate():
            return
        if self.path.startswith("/api/money"):
            from ecosystem import money
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                row = money.add(body["kind"], body["amount"], body.get("description", ""),
                                body.get("department", "hq"), body.get("date") or None, bool(body.get("monthly")))
            except (KeyError, ValueError, TypeError, json.JSONDecodeError) as exc:
                return self._json({"error": str(exc)}, 400)
            return self._json({"row": row, "summary": money.summary()})
        if self.path.startswith("/api/papertrade"):
            from ecosystem import papertrade
            try:
                action = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))["action"]
            except (KeyError, ValueError, TypeError, json.JSONDecodeError) as exc:
                return self._json({"error": str(exc)}, 400)
            if action == "kill":   # flattening talks to TopstepX, so don't hold the page while it runs
                threading.Thread(target=papertrade.kill, kwargs={"why": "dashboard button", "by": "dashboard"},
                                 daemon=True).start()
            elif action == "resume":
                papertrade.resume(by="dashboard")
            else:
                return self._json({"error": "action must be kill or resume"}, 400)
            time.sleep(0.2)
            return self._json(papertrade.summary())
        if self.path.startswith("/api/max") or self.path.startswith("/api/chat"):
            from ecosystem import hq
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                message = str(body["message"]).strip()[:4000]
                who = str(body.get("manager") or "max").lower()
                if who not in hq.MANAGERS:
                    raise ValueError(f"unknown manager {who}")
            except (KeyError, ValueError, json.JSONDecodeError) as exc:
                return self._json({"error": str(exc)}, 400)
            if not message:
                return self._json({"error": "empty message"}, 400)
            return self._json(hq.chat(message, manager=who))
        if not self.path.startswith("/api/approvals"):
            return self._json({"error": "not found"}, 404)
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            item = approvals.decide(body["id"], body["decision"])
        except (KeyError, ValueError, json.JSONDecodeError) as exc:
            return self._json({"error": str(exc)}, 400)
        return self._json(item)


def cmd_max(args, who: str = "max") -> None:
    from ecosystem import hq
    if who not in hq.MANAGERS:
        sys.exit(f"Pick a manager: {', '.join(hq.MANAGERS)}")
    name = hq.MANAGERS[who]["name"]
    if args.message:
        print(hq.chat(" ".join(args.message), manager=who)["reply"])
        return
    print(f"Chat with {name} ({hq.MANAGERS[who]['title']}). Type an order, or 'quit' to leave.")
    while True:
        try:
            msg = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if msg.lower() in ("quit", "exit", "q"):
            return
        if msg:
            print(f"{who}>", hq.chat(msg, manager=who)["reply"])


def cmd_serve(args) -> None:
    handler = Handler
    host = "127.0.0.1"
    if args.lan:
        from ecosystem import lan
        try:
            Handler.auth = lan.from_env()
        except ValueError as exc:
            sys.exit(f"Phone mode is off: {exc}\n  e.g. add a line DASHBOARD_PIN=482916 to .env (pick your own)")
        host = "0.0.0.0"
        print(f"Phone mode ON. On your phone (same Wi-Fi) open:  http://{lan.local_ip()}:{args.port}")
        print("  It asks for your DASHBOARD_PIN once, then remembers this phone for 30 days.")
        print("  Home Wi-Fi only: don't use phone mode on public Wi-Fi.")
    tunnel = None
    if args.tunnel:
        from ecosystem import lan
        if args.lan:
            sys.exit("Pick one: --lan (home Wi-Fi) or --tunnel (anywhere).")
        try:
            Handler.auth = lan.from_env(tunnel=True)
        except ValueError as exc:
            sys.exit(f"Cellular link is off: {exc}\n  e.g. add a line DASHBOARD_PASSPHRASE=<12+ characters, "
                     "not a word you use elsewhere> to .env")
        host = "127.0.0.1"   # only cloudflared reaches it; every request still needs the passphrase
    srv = http.server.ThreadingHTTPServer((host, args.port), handler)
    print(f"3D world at http://localhost:{args.port}  (Ctrl+C to stop)")
    if args.tunnel:
        tunnel, url = lan.start_tunnel(args.port)
        if tunnel is None:
            print(f"No cellular link: {url}.")
            print(f"  Or run it yourself in another window: cloudflared tunnel --url http://127.0.0.1:{args.port}")
        else:
            print(f"Cellular link ON. Open on your phone (any network):  {url}")
        print("  Everyone (this Mac too) needs your DASHBOARD_PASSPHRASE. Sign-in lasts 7 days.")
        print("  The link changes every time you restart. Ctrl+C turns it off.")
    try:
        srv.serve_forever()
    finally:
        if tunnel is not None:
            tunnel.terminate()


def cmd_papertrade(args) -> None:
    from ecosystem import papertrade
    if args.action == "run":
        return papertrade.run_forever()
    if args.action == "kill":
        papertrade.kill(why="command line", by="terminal")
    elif args.action == "resume":
        papertrade.resume(by="terminal")
    elif args.action == "check":
        broker, why = papertrade.connect()
        print(("PRACTICE mode: " if broker else "SHADOW mode (no orders): ") + why)
        if broker:
            print("Open positions:", broker.positions() or "none", " Open orders:", len(broker.open_orders()))
        return
    s = papertrade.summary()
    st = s["status"]
    print(f"Paper trader: {'running' if s['running'] else 'NOT running'}, {st.get('mode', '?')} mode"
          + (f", account {st['account']['name']}" if st.get("account") else "")
          + ("  ** KILL SWITCH ON **" if s["killed"] else ""))
    if st.get("connection"):
        print("  " + st["connection"])
    for mode, t in s["totals"].items():
        if t["trades"]:
            print(f"  {mode}: {t['trades']} trades, {t['win_rate']}% win, net ${t['net']:,.2f}, max DD ${t['max_drawdown']:,.2f}")
    for t in s["trades"][:15]:
        pnl = "" if t.get("pnl") is None else f"{t['pnl']:+,.2f}"
        print(f"  {t.get('entry_time') or t.get('signal_time') or '':<17} {t['mode']:<8} {t['symbol']} {t['session']:<6} "
              f"{t['side']:<5} {t.get('status'):<9} {t.get('why') or '':<22} {pnl}")


def cmd_propfarm(args) -> None:
    from ecosystem import propfarm
    farm = propfarm.load()
    print(f"PROP FARM ({farm['source']}): {farm['note']}\n")
    print(f"{'plot':<8}{'account':<26}{'type':<17}{'balance':>12}{'P&L':>11}{'today':>10}  status")
    for a in farm["accounts"]:
        print(f"{a['plot']:<8}{a['name'][:25]:<26}{a['type_label']:<17}{a['balance']:>12,.2f}{a['pnl']:>+11,.2f}{a['today']:>+10,.2f}  {a['status']}")
    t = farm["totals"]
    print(f"\n{t['evals']} evals, {t['funded']} funded, {t['passed']} passed, {t['blown']} blown. Total P&L {t['pnl']:+,.2f}. Read-only: nothing was traded.")


def main() -> None:
    config.load_env()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("cycle")
    c.add_argument("--live", action="store_true", help="allow real-money trading (also needs .env lock)")
    c.add_argument("--no-plan", action="store_true")
    b = sub.add_parser("backtest")
    b.add_argument("--source", default="demo", help="CSV path, yahoo:SYMBOL, or demo")
    s = sub.add_parser("serve")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument("--lan", action="store_true", help="open it to your phone on the same Wi-Fi (needs DASHBOARD_PIN in .env)")
    s.add_argument("--tunnel", action="store_true",
                   help="HTTPS link that works on cellular via cloudflared (needs DASHBOARD_PASSPHRASE in .env)")
    tx = sub.add_parser("topstepx", help="check the TopstepX connection (read-only)")
    tx.add_argument("--symbol", default="MNQ")
    tx.add_argument("--timeframe", default="5m")
    mo = sub.add_parser("money", help="revenue, costs and profit; log income or costs")
    mo.add_argument("action", nargs="?", choices=["show", "add"], default="show")
    mo.add_argument("kind", nargs="?", help="income or cost")
    mo.add_argument("amount", nargs="?", type=float)
    mo.add_argument("description", nargs="*")
    mo.add_argument("--dept", default="hq", help="marketing, trading, finance or hq")
    mo.add_argument("--monthly", action="store_true", help="repeats every month (subscriptions)")
    mo.add_argument("--date", help="YYYY-MM-DD (default today)")
    lb = sub.add_parser("lab", help="futures backtests (ICT Silver Bullet) on TradingView exports")
    lb.add_argument("--source", help="CSV path, 'tradingview' (newest in inputs/tradingview/), yahoo:MNQ=F:5m, demo-intraday:MNQ")
    lb.add_argument("--setup", help="silver_bullet")
    pt = sub.add_parser("papertrade", help="Silver Bullet paper trader on a TopstepX PRACTICE account")
    pt.add_argument("action", nargs="?", choices=["status", "run", "check", "kill", "resume"], default="status")
    sub.add_parser("propfarm", help="your TopstepX evals and funded accounts (read-only)")
    mx = sub.add_parser("max", help="chat with Max at Headquarters")
    mx.add_argument("message", nargs="*")
    ch = sub.add_parser("chat", help="chat with a manager: max, maya, felix, bea or tess")
    ch.add_argument("manager")
    ch.add_argument("message", nargs="*")
    lp = sub.add_parser("loop")
    lp.add_argument("--minutes", type=float, default=15)
    lp.add_argument("--live", action="store_true")
    args = p.parse_args()

    try:
        if args.cmd == "cycle":
            cycle(args.live, not args.no_plan)
        elif args.cmd == "backtest":
            cmd_backtest(args)
        elif args.cmd == "topstepx":
            cmd_topstepx(args)
        elif args.cmd == "money":
            if args.action == "add" and (not args.kind or args.amount is None):
                sys.exit('usage: python run.py money add income 250 "Client payment" --dept marketing')
            cmd_money(args)
        elif args.cmd == "lab":
            cmd_lab(args)
        elif args.cmd == "papertrade":
            cmd_papertrade(args)
        elif args.cmd == "propfarm":
            cmd_propfarm(args)
        elif args.cmd == "max":
            cmd_max(args)
        elif args.cmd == "chat":
            cmd_max(args, args.manager.lower())
        elif args.cmd == "serve":
            cmd_serve(args)
        elif args.cmd == "loop":
            first = True
            while True:
                cycle(args.live, send_plan=first)
                first = False
                time.sleep(args.minutes * 60)
    except brokers.LiveTradingBlocked as exc:
        sys.exit(f"Live trading is locked: {exc}")


if __name__ == "__main__":
    main()

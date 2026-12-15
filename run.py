#!/usr/bin/env python3
"""AI ecosystem command line.

  python run.py cycle            run every agent once, update the 3D world, send the morning plan
  python run.py serve            open the 3D world at http://localhost:8000
  python run.py backtest --source yahoo:SPY   backtest every strategy on one market
  python run.py loop --minutes 15             keep cycling (trading hours etc.)
  python run.py topstepx         check the read-only TopstepX connection
  python run.py backtest --source topstepx:MNQ:5m   backtest on TopstepX futures data
  python run.py lab              ICT Silver Bullet on MNQ from your newest TradingView export (+ Topstep check)
  python run.py max              chat with Max at Headquarters (or: python run.py max "add a Thumbnail agent to marketing")
"""
from __future__ import annotations

import argparse
import http.server
import json
import sys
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

    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(config.WEB), **kw)

    def _json(self, payload, status=200):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/api/org"):
            return self._json(json.loads((config.DATA / "org.json").read_text()))
        if self.path.startswith("/api/approvals"):
            return self._json(approvals.load())
        if self.path.startswith("/api/max"):
            from ecosystem import hq
            return self._json({"history": hq.history()[-40:]})
        if self.path.startswith("/api/tasks"):
            from ecosystem import firm
            brief = firm.STATE / "brief.md"
            return self._json({**firm.load_tasks(), "plans_drafted": firm.plans_drafted(),
                               "brief": brief.read_text() if brief.exists() else "",
                               "clients": [{k: c[k] for k in ("slug", "name", "status")} for c in firm.clients(True)]})
        return super().do_GET()

    def do_POST(self):
        if self.path.startswith("/api/max"):
            from ecosystem import hq
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                message = str(body["message"]).strip()[:4000]
            except (KeyError, ValueError, json.JSONDecodeError) as exc:
                return self._json({"error": str(exc)}, 400)
            if not message:
                return self._json({"error": "empty message"}, 400)
            return self._json(hq.chat(message))
        if not self.path.startswith("/api/approvals"):
            return self._json({"error": "not found"}, 404)
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            item = approvals.decide(body["id"], body["decision"])
        except (KeyError, ValueError, json.JSONDecodeError) as exc:
            return self._json({"error": str(exc)}, 400)
        return self._json(item)


def cmd_max(args) -> None:
    from ecosystem import hq
    if args.message:
        print(hq.chat(" ".join(args.message))["reply"])
        return
    print("Chat with Max at Headquarters. Type an order, or 'quit' to leave.")
    while True:
        try:
            msg = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if msg.lower() in ("quit", "exit", "q"):
            return
        if msg:
            print("max>", hq.chat(msg)["reply"])


def cmd_serve(args) -> None:
    handler = Handler
    print(f"3D world at http://localhost:{args.port}  (Ctrl+C to stop)")
    http.server.ThreadingHTTPServer(("127.0.0.1", args.port), handler).serve_forever()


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
    tx = sub.add_parser("topstepx", help="check the TopstepX connection (read-only)")
    tx.add_argument("--symbol", default="MNQ")
    tx.add_argument("--timeframe", default="5m")
    lb = sub.add_parser("lab", help="futures backtests (ICT Silver Bullet) on TradingView exports")
    lb.add_argument("--source", help="CSV path, 'tradingview' (newest in inputs/tradingview/), yahoo:MNQ=F:5m, demo-intraday:MNQ")
    lb.add_argument("--setup", help="silver_bullet")
    mx = sub.add_parser("max", help="chat with Max at Headquarters")
    mx.add_argument("message", nargs="*")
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
        elif args.cmd == "lab":
            cmd_lab(args)
        elif args.cmd == "max":
            cmd_max(args)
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

# AI Ecosystem

A team of AI agents that live on a floating 3D island. Each building is a department,
each little robot is an agent, and data packets flow from every department to HQ.
The Day Trading Department houses both trading agents: Bea researches and backtests strategies in the
Backtesting Lab, and approved strategies cross the skybridge to Tess on the trading floor.

| Agent | Building | What it does |
|---|---|---|
| **Max** | HQ tower | Manager. Reads every report plus `data/notes.md`, writes your morning plan, pushes it to your phone. |
| **Maya** | AI Marketing Firm | Head of a team of 8 (Scout, Writer, Designer, Clipper, Editor, Publisher, Community, Analyst) that works every client each cycle. Drafts only; posting and replies wait for your OK. |
| **Felix** | Bank | Reads `data/finance/transactions.csv`, sums income/spend by category, tracks sim trading P&L, suggests 3 money moves. |
| **Bea** | Day Trading Department (Backtesting Lab) | Runs 7 TradingView-style strategies on every watchlist symbol, checks them out-of-sample, approves only the ones that hold up, and exports each winner as Pine Script v6. |
| **Tess** | Day Trading Department (Trading Floor) | Day trading bot. Trades only Bea's approved strategies, sizes every position by your risk rules. Simulated money by default. |


![3D world](docs/world.png)

## Inside each building

Click any building (or its name in the left menu) to step inside its office: every agent in that
department at a desk with what it's working on, stats for the department, a **Needs your OK**
approval queue with Approve / Hold buttons, and a live activity feed. Press Esc or *Back to island* to leave.

![Office view](docs/office-marketing.png)

### The AI Marketing Firm team (YouTube, Shorts, TikTok, Instagram, X)

Every cycle Maya runs her 8 agents in order for each client in `data/marketing/clients.json`, each building on the last:

| Agent | Does | Reads |
|---|---|---|
| Scout | 5 topics and hooks for the week | the client's audience and channels |
| Writer | 3 short-video scripts + captions | Scout's topics |
| Designer | thumbnail briefs + AI image prompts | Writer's scripts |
| Clipper | best moments to cut into clips | transcripts in `data/marketing/videos/*.txt` |
| Editor | edit plan, on-screen captions, pacing | scripts + clips |
| Publisher | 7-day posting schedule → **Needs your OK** | scripts |
| Community | reply drafts → **Needs your OK** | `data/marketing/inbox.json` |
| Analyst | weekly report + 3 decisions | `data/marketing/metrics.csv` |

Their work lands in `data/runtime/marketing/<client>/<date>/<agent>.md`. Nothing is posted or sent.

### Add an agent to a department

Open `data/org.json` and add an entry to that department's `workers` list:

```json
{ "id": "researcher", "name": "Riley", "role": "Research", "task": "Waiting for a task",
  "color": "#7cf0c8", "look": { "hair": "#2a1b12", "acc": "glasses", "screen": "bars" } }
```

`acc` can be `glasses`, `headset`, `cap`, `visor` or `none`; `screen` can be `chart`, `bars`, `chat`,
`coins`, `brief` or `lines`. Reload the page and the agent gets a desk and a robot on the island.

### Approvals

Agents never post, send, spend or trade real money on their own. They file the request in
`data/runtime/approvals.json`, it shows up under **Needs your OK**, and your Approve / Hold choice is saved there.
The buttons need the site to be running through `python run.py serve`.

## Quick start

```bash
pip install -r requirements.txt
cp .env.example .env              # fill in what you want, everything is optional
python run.py cycle               # run the whole team once
python run.py serve               # open http://localhost:8000
```

It works with nothing configured: Claude text is replaced by placeholders, prices are
synthetic demo data, trades go to a local simulator, and the plan prints to the terminal.
Turn things on one at a time:

1. **Claude** – run `ant auth login` (or set `ANTHROPIC_API_KEY` in `.env`). Uses `claude-opus-5-5`.
2. **Phone notifications** – install the free **ntfy** app, subscribe to a long random topic
   name, and put the same name in `NTFY_TOPIC`.
3. **Real prices** – in `data/settings.json` change `"data_source": "demo"` to `"yahoo"`.
4. **Paper trading** – make a free Alpaca paper account, put its keys in `.env`, set `TRADING_MODE=paper`.

## Backtesting with TradingView

TradingView has no public API for running its Strategy Tester, so Bea backtests in Python with
the same rules TradingView uses by default (signal on bar close, fill at next bar open,
100% of equity, 0.05% commission) and then hands you the Pine Script to confirm there.

```bash
python run.py backtest --source yahoo:SPY
python run.py backtest --source "BINANCE_BTCUSDT, 1D.csv"   # TradingView "Export chart data" file
```

Pine files land in `data/runtime/backtests/pine/`. Open TradingView → Pine Editor → paste → *Add to chart* → *Strategy Tester*.

A strategy is approved for trading only if it made money on the last 30% of the data it was
**not** tuned on and took at least 5 trades. Past results do not guarantee future ones.

## TopstepX in the Backtesting Lab

Bea can pull futures prices and your account list from TopstepX (ProjectX API). The connection
is **read-only**: the client only allows login, account search, contract search and price history,
and refuses order and position endpoints before any request is sent. Nothing is ever traded on TopstepX.

1. Copy `PROJECTX_USERNAME` and `PROJECTX_API_KEY` from your projectx-mcp `.env` into this repo's `.env`
   (or make a key at topstepx.com → Settings → API).
2. Check it: `python run.py topstepx` lists your accounts and fetches a few MNQ bars.
3. Pick the futures and bar size in `data/settings.json` → `"topstepx": {"symbols": ["MNQ", "MES"], "timeframe": "5m"}`.
4. Every `python run.py cycle` now backtests those on TopstepX data. Results show in the Day Trading office
   with a TSX tag; they are research only and are never handed to Tess to trade.

One-off test: `python run.py backtest --source topstepx:MNQ:5m`

## Trading safety

* `sim` (default): local fake account in `data/runtime/sim_account.json`.
* `paper`: Alpaca paper account, fake money with real prices.
* `live`: **real money**. It is locked unless all three are true: `TRADING_MODE=live`,
  `LIVE_TRADING_CONFIRM="I accept the risk of live trading"` in `.env`, and `--live` on the command line.
* Risk rules in `data/settings.json`: max % of equity per position, daily loss limit, max trades per day.

## Run it every morning

* **Mac/Linux** – `crontab -e`, then `0 7 * * 1-5 cd /path/to/ONLINE-BUSINESS && python3 run.py cycle`
* **Windows** – Task Scheduler → Create Basic Task → daily 7:00 → program `python`, arguments `run.py cycle`, start in the repo folder.
* During market hours: `python run.py loop --minutes 15`.

## Layout

```
run.py                 command line
ecosystem/agents/      manager, marketing, finance, trader, backtester
ecosystem/backtest/    engine, strategies (+ Pine export), data loaders
ecosystem/broker.py    sim / Alpaca paper / locked live
web/index.html         the 3D world (Three.js), reads web/state.json
data/                  your settings, notes, clients and transactions
tests/                 python -m pytest
```

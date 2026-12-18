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

## Open it on your phone

On your home Wi-Fi, the dashboard works on your phone too (island, offices, manager chats, money).

1. Add a PIN to `.env` (at least 6 characters, pick your own): `DASHBOARD_PIN=482916`
2. Start it in phone mode: `python run.py serve --lan`. It prints the address, like `http://192.168.1.23:8000`.
3. Open that address on your phone (same Wi-Fi), type the PIN once. The phone stays signed in for 30 days.
   Tip: Safari → Share → *Add to Home Screen* makes it open like an app.

Every page and every action (chats, approvals, money) needs the PIN from other devices; 5 wrong tries locks that
device out for 10 minutes. Your Mac itself never needs the PIN. It's plain HTTP on your own network, so use it on
home Wi-Fi, not public Wi-Fi. Without `--lan` nothing changes: the site only listens on your Mac.

### On cellular (away from home)

1. Install Cloudflare's tunnel tool once: `brew install cloudflared`
2. Add a long passphrase to `.env` (12+ characters, not one you use elsewhere): `DASHBOARD_PASSPHRASE=...`
3. Run `python run.py serve --tunnel`. It prints an `https://<random>.trycloudflare.com` link: open it on your phone
   on any network and type the passphrase. Sign-in lasts 7 days.

In this mode nothing is trusted by default, not even the Mac: every page and API call needs the passphrase.
5 wrong tries lock that visitor out for 10 minutes, and 20 wrong tries from anywhere lock all sign-ins for 10 minutes.
The link changes each time you restart and stops working when you press Ctrl+C.

## Revenue and profit

The top-right panel on the island shows **revenue, costs and profit** for today, this month and all time, split by
department (AI Marketing Firm, Day Trading, Finance, Headquarters). Trading sim/practice P&L and backtests are shown
underneath, labeled as not real money, and never counted as revenue.

Log money three ways (it's bookkeeping only; nothing moves money):

* **On the page:** *+ Log income / cost* (tick *Every month* for subscriptions). Needs `python run.py serve`.
* **Terminal:** `python run.py money add income 250 "Client payment" --dept marketing`,
  `python run.py money add cost 19 Higgsfield --dept marketing --monthly`, or `python run.py money` to see the totals.
* **Max:** "log income 250 from client X for marketing", "log cost 19 Higgsfield monthly for marketing", "how much profit?"

The books live in `state/ledger.csv` on your computer (not committed). It starts with Higgsfield ($19/mo) and a
Claude subscription ($20/mo placeholder): edit those amounts to match your plans.

## Talk to Max (Headquarters)

All five managers sit at Headquarters: **Max** (runs everything), **Maya** (AI Marketing Firm), **Felix** (Finance),
**Bea** (Backtesting Lab) and **Tess** (Trading Floor). Each has a chat in the **Managers sidebar** on the left of the
dashboard (reachable from every view; click a face, or a manager's desk in the Headquarters office). Each manager only
acts inside their own department; Max can do everything. From the terminal: `python run.py chat maya "status"`.

Max runs the whole company for you, from the sidebar, the terminal or Claude Code:

```bash
python run.py max                                   # chat in the terminal
python run.py max "add a Thumbnail Designer agent to marketing"
```
```
/max assign Scout: find 10 space what-ifs           # inside Claude Code
```

Things you can tell him: hire an agent into any department (named by role; in marketing he also writes its
`.claude/agents/` file), change an agent, assign a task (it lands in `state/tasks.json` for the next cycle), add,
pause or reactivate a client, run the marketing cycle or every department, and "status".
With Claude credentials he understands any wording; without them he still handles those simple orders.

Max can't post, send, spend or trade: he has no tools for it. Removing an agent goes to **Needs your OK** first,
and he does it once you approve. Trading cycles he starts are sim/paper only.

## Inside each building

Click any building (or its name in the left menu) to step inside its office: every agent in that
department at a desk with what it's working on, stats for the department, a **Needs your OK**
approval queue with Approve / Hold buttons, and a live activity feed. Press Esc or *Back to island* to leave.

![Office view](docs/office-marketing.png)

### The AI Marketing Firm team (YouTube, Shorts, TikTok, Instagram, X)

Each member of the firm is a Claude Code subagent in `.claude/agents/<name>.md`, with only the tools it needs.
Their desks on the dashboard show each agent's live status from `state/tasks.json`.

| Agent | Does | Reads |
|---|---|---|
| Maya (Manager) | plans the cycle, reviews everything, writes `state/brief.md` | every agent's output |
| Analyst | weekly report + what to change | `inputs/metrics/<client>/*.csv` |
| Scout | trending topics, sounds and hooks | the client brief, the web |
| Writer | scripts, hooks and captions | Scout's topics |
| Clipper | cuts long footage into clips with ffmpeg | `inputs/footage/<client>/` (shows *Waiting for input* when empty) |
| Editor | captions, pacing, final cuts | scripts + clips |
| Designer | thumbnails, covers, AI image prompts | scripts + the brand |
| Publisher | posting calendar → **Needs your OK** | finished pieces |
| Community | reply drafts → **Needs your OK** | `inputs/comments/<client>/` |

**Handoff order** (`/run-cycle`): Analyst → Maya (plan) → Scout → Writer → Clipper → Editor + Designer → Publisher → Community → Maya (review + brief).

Every agent reads `clients/<client>/brief.md` first, updates its status in `state/tasks.json`,
saves work to `outputs/<agent>/`, and appends one line per action to `state/log.jsonl`
(schemas in `state/README.md`). **No agent posts, publishes, sends DMs or emails, or contacts anyone.**
Anything external goes to `state/approvals.json` and waits for you.

#### Run a cycle

In Claude Code, from the repo folder:

```
/run-cycle               # every client whose brief says "Status: active"
/run-cycle ai-what-if    # one client
```

Run it unattended (shown here, not installed for you):

```bash
claude -p "/run-cycle"
# daily at 7 AM with cron (crontab -e):
# 0 7 * * * cd ~/Documents/ONLINE-BUSINESS && claude -p "/run-cycle" >> state/cron.log 2>&1
```

No Claude Code? `python run.py cycle` runs a simpler built-in version of the same handoff order.

#### Making the videos with Higgsfield

Higgsfield has no API (and its terms don't allow automating it), so you generate the clips and the agents do the rest:

1. After a cycle, open `outputs/designer/<client>-<date>-<video-slug>-higgsfield.md`: one copy-paste prompt per scene,
   with the character reference, duration and 9:16 aspect ratio.
2. Generate each scene in Higgsfield and save them to `inputs/footage/<client>/<video-slug>/scene-01.mp4`, `scene-02.mp4`, …
3. Run `/run-cycle` again: Clipper checks every scene is there and joins them, Editor adds the HUD, captions and audio,
   and Publisher queues it for your OK.

#### Add a client

Copy `clients/example/brief.md` to `clients/<client-name>/brief.md`, fill it in, and set `Status: active`.
Drop raw footage in `inputs/footage/<client-name>/`, comment exports in `inputs/comments/<client-name>/`
and metrics CSVs in `inputs/metrics/<client-name>/`. The first client is `clients/ai-what-if/`.

#### Add an agent to the firm

Add `.claude/agents/<name>.md` (copy one of the others and keep the shared rules block), give it a place in
`.claude/commands/run-cycle.md`, and add a desk for it in `data/org.json` (below) with id `mkt-<name>`.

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
`state/approvals.json`, it shows up under **Needs your OK**, and your Approve / Hold choice is saved there.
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

### Futures lab: ICT Silver Bullet on MNQ (TradingView)

The Backtesting Lab tests the ICT Silver Bullet on MNQ with your Topstep rules: $2 a point, commissions, a bracket
(stop + target) on every trade, stop after the first win of the day, flat by 3:55 PM ET, and a Topstep-style
account check (trailing max loss limit, profit target, consistency). Research only: nothing is ever traded.

**In TradingView (most history):** open `pine/silver_bullet_mnq.pine`, paste it into the Pine Editor, *Add to chart*
on an **MNQ1! 5-minute** chart, then open the **Strategy Tester**. The table on the chart shows trades, win rate,
net, drawdown and the Topstep pass/fail. Every rule is an input you can change in the strategy settings.

**In Python (same rules, plus every trade in a CSV):** in TradingView use *Export chart data…* on that MNQ1! 5-minute
chart and save the CSV in `inputs/tradingview/`, then:

```bash
python run.py lab                                # newest export in inputs/tradingview/
python run.py lab --source demo-intraday:MNQ     # fake data, just to see it work
python run.py lab --source yahoo:MNQ=F:5m        # free Yahoo data, last ~60 days
```

Rules and the account size live in `data/settings.json` → `futures_lab`. Results show in the Day Trading office.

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

### Prop farm

Every TopstepX Trading Combine (eval) and Express Funded account is a crop plot on a 3D night farm:
open the Day Trading office and click **Open the Prop Farm**, or go to `http://localhost:8000/propfarm.html`.
Evals are signed `E01`, `E02`…, funded accounts `FUND-1`, `FUND-2`…. An eval's crop grows from green
to gold as it gets closer to its profit target; funded plots are a full golden harvest; a blown account is bare dirt.
Click a plot for its balance, P&L, today's P&L, progress to target and room above the loss limit.

* Read-only: the page only reads `GET /api/propfarm`, which only calls TopstepX's account search. It never trades.
* Without keys in `.env` it shows the sample accounts in `data/propfarm_sample.json` and says so.
* The type and size come from the account name. If one is wrong, pin it in `data/settings.json`:
  `"propfarm": {"types": {"<account name>": "express"}, "sizes": {"<account name>": 100000}}`.
* Terminal version: `python run.py propfarm`.

## Paper trading on a TopstepX practice account

Tess's paper trader runs **ICT Setup A** from j's playbook (since Dec 18) on a TopstepX **Practice** account:
MNQ, entries 9:30-10:15 ET (6:30-7:15 AM PT) after a sweep of PDH/PDL, Asia, London or pre-market, a clean leg of
at most 30 one-minute bars and an inversion candle with a body at least 2x the average. It only trades when the
pre-market range (4:00-6:29 AM PT) is at least 0.3x and the overnight range (3 PM PT the day before to 6:29 AM)
at least 0.5x the 20-day average 6:30 AM-1 PM PT range. Market entry on the inversion close, stop beyond the
whole leg, half off at 0.5R and the stop to breakeven, the rest at 1R, fail exit when a body closes back through
the gap's midpoint, flat at 10:30 ET. Size: enough MNQ that 1R is at least $150, at least 2, risk capped at $400
(1 MNQ only when 2 would break it). Done for the day once green, after 5 trades or at -$400. The rules and
backtest live in `ecosystem/backtest/setup_a.py`; set `"strategy": "silver_bullet"` to go back to the old
Silver Bullet (MNQ + MES, London + NY AM).
Settings are in `data/settings.json` → `papertrade`.

- **Practice only, hard lock.** It locks onto one account only if the name starts with `PRAC`, TopstepX
  marks it simulated, and nothing in the name looks like a Combine, Express Funded or Live account. Every
  order request is checked against that account id before it's sent. If you have more than one practice
  account, pin one with `PROJECTX_PRACTICE_ACCOUNT_ID=<id>` in `.env`.
- **Shadow mode.** Without TopstepX keys (or if the lock refuses), it runs the same rules on Yahoo 5m data
  and logs what it would have traded. Nothing is sent.
- **Kill switch.** The red button on `papertrade.html` (also from your phone), or `python run.py papertrade kill`,
  cancels every order and closes every position on the practice account and blocks new trades until you resume.
- **Trade log.** `localhost:8000/papertrade.html`, the "Paper trader" card in the Day Trading office, or
  `python run.py papertrade`.

TopstepX needs ProjectX API access (ProjectX Dashboard → Subscriptions, $14.50/mo with code `topstep`)
and an API key (TopstepX → Settings → API). Put `PROJECTX_USERNAME` and `PROJECTX_API_KEY` in `.env`.
Topstep doesn't allow order automation from a VPS or remote server, so it runs on the Mac:

```bash
scripts/install_papertrader.sh                 # LaunchAgent, starts at login, keeps the Mac awake on power
python run.py papertrade check                 # practice or shadow, and why
launchctl kickstart -k gui/$(id -u)/com.onlinebusiness.papertrader   # after a git pull or .env change
```

The Mac must be awake 6:25-7:30 AM Pacific for Setup A.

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

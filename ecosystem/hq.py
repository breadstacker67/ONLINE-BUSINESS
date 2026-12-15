"""Max, the head of Headquarters, as a chat you can give orders to.

Max manages the whole ecosystem through a short list of safe tools: hire agents, update or
assign them, add clients, run cycles and report status. Max has no tool that posts, sends,
spends or trades, and removing anything goes to the approval queue first.

Used by `python run.py max`, the chat box in the Headquarters office, and POST /api/max.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from . import approvals, config, firm

DEPTS = {  # department id -> worker id prefix
    "manager": "hq", "marketing": "mkt", "finance": "fin", "trading": "trd",
}
DEPT_ALIASES = {
    "hq": "manager", "headquarters": "manager", "manager": "manager",
    "marketing": "marketing", "marketing firm": "marketing", "ai marketing firm": "marketing", "studio": "marketing",
    "finance": "finance", "money": "finance",
    "trading": "trading", "day trading": "trading", "backtesting": "trading", "backtesting lab": "trading",
    "trading floor": "trading", "day trading department": "trading",
}
HEADS = {"manager": "Max", "marketing": "Maya", "finance": "Felix", "backtester": "Bea", "trader": "Tess"}
SAFE_AGENT_TOOLS = ["Read", "Write", "Edit", "Glob", "Grep", "WebSearch", "WebFetch"]
PALETTE = ["#7cf0c8", "#ffb44f", "#a78bfa", "#5aa8ff", "#ff7aa8", "#ffd36b", "#3ddc97", "#ff8a3c"]
LOOKS = [("glasses", "chart"), ("headset", "chat"), ("cap", "bars"), ("visor", "lines"), ("none", "brief"), ("glasses", "coins")]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _org_path():
    return config.DATA / "org.json"


def _history_path(manager: str = "max"):
    return firm.STATE / ("max_chat.json" if manager == "max" else f"chat_{manager}.json")


def load_org() -> dict:
    return json.loads(_org_path().read_text())


def save_org(org: dict) -> None:
    _org_path().write_text(json.dumps(org, indent=2) + "\n")


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "agent"


def _dept(name: str) -> str:
    key = (name or "").strip().lower()
    if key in DEPTS:
        return key
    if key in DEPT_ALIASES:
        return DEPT_ALIASES[key]
    for alias, dept in DEPT_ALIASES.items():
        if alias in key:
            return dept
    raise ValueError(f"unknown department '{name}'. Use one of: marketing, finance, trading, headquarters")


def _find_worker(org: dict, ref: str):
    """Find a worker by id ('mkt-scout'), key ('scout') or name/role, case-insensitive."""
    ref_l = (ref or "").strip().lower()
    for dept, d in org["departments"].items():
        for w in d.get("workers", []):
            names = {w["id"].lower(), w["id"].split("-", 1)[-1].lower(), w.get("name", "").lower(), w.get("role", "").lower()}
            if ref_l in names:
                return dept, w
    return None, None


def _firm_key(worker_id: str) -> str:
    return worker_id[4:] if worker_id.startswith("mkt-") else worker_id


# ---------------------------------------------------------------- tools

def get_status() -> dict:
    org, tasks = load_org(), firm.load_tasks()
    live = tasks.get("agents", {})
    depts = {}
    for dept, d in org["departments"].items():
        depts[dept] = {
            "heads": [HEADS.get(h, h) for h in d.get("heads", [])],
            "workers": [{"id": w["id"], "name": w["name"], "role": w.get("role"),
                         "status": live.get(_firm_key(w["id"]), {}).get("status", "idle"),
                         "doing": live.get(_firm_key(w["id"]), {}).get("activity", w.get("task"))}
                        for w in d.get("workers", [])],
        }
    pending = [{"id": a["id"], "agent": a["agent"], "what": a["what"]} for a in approvals.load() if a["status"] == "pending"]
    open_tasks = [{k: t.get(k) for k in ("id", "agent", "client", "title", "status")}
                  for t in tasks.get("tasks", []) if t.get("status") not in ("done",)]
    return {"departments": depts, "clients": [{k: c[k] for k in ("slug", "name", "status")} for c in firm.clients(True)],
            "needs_your_ok": pending, "open_tasks": open_tasks[-20:]}


def add_agent(department: str, role: str, about: str, task: str = "Waiting for a task",
              instructions: str = "", web_research: bool = False) -> dict:
    dept = _dept(department)
    org = load_org()
    d = org["departments"].setdefault(dept, {"heads": [], "workers": []})
    workers = d.setdefault("workers", [])
    name = role.strip().title() if role.strip().islower() else role.strip()
    wid = f"{DEPTS[dept]}-{_slug(role)}"
    if any(w["id"] == wid for w in workers):
        return {"ok": False, "error": f"{name} already works in {dept} ({wid})"}
    n = sum(len(x.get("workers", [])) for x in org["departments"].values())
    acc, screen = LOOKS[n % len(LOOKS)]
    worker = {"id": wid, "name": name, "role": name, "task": task, "color": PALETTE[n % len(PALETTE)],
              "look": {"hair": "#2a1b12", "acc": acc, "screen": screen}, "about": about}
    workers.append(worker)
    save_org(org)
    made = [f"data/org.json ({wid})"]
    if dept == "marketing":
        made.append(_write_claude_agent(_firm_key(wid), name, about, instructions, web_research))
    firm.set_agent(_firm_key(wid), "idle", task)
    firm.log("max", f"hired {name} into {dept}", made[-1])
    return {"ok": True, "id": wid, "department": dept, "files": made,
            "note": "Reload the dashboard to see the new desk and robot."}


def _write_claude_agent(key: str, name: str, about: str, instructions: str, web_research: bool) -> str:
    path = config.ROOT / ".claude" / "agents" / f"{key}.md"
    if path.exists():
        return str(path.relative_to(config.ROOT))
    tools = [t for t in SAFE_AGENT_TOOLS if web_research or not t.startswith("Web")]
    rules_src = config.ROOT / ".claude" / "agents" / "scout.md"
    rules = ""
    if rules_src.exists():
        text = rules_src.read_text()
        i = text.find("## Rules every firm agent follows")
        if i >= 0:
            rules = text[i:].replace("scout", key).replace("Picking topics", name)
    desc = about.replace("\n", " ").strip()
    body = (f"---\nname: {key}\ndescription: {desc}\ntools: {', '.join(tools)}\n---\n\n"
            f"You are **{name}**, part of the AI Marketing Firm, run by Maya.\n\n## Your job\n"
            f"{instructions.strip() or about}\n\nSave your work to `outputs/{key}/<client>-<date>.md` and hand off to Maya.\n\n{rules}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)
    return str(path.relative_to(config.ROOT))


def update_agent(agent: str, role: str = "", about: str = "", task: str = "") -> dict:
    org = load_org()
    dept, w = _find_worker(org, agent)
    if not w:
        return {"ok": False, "error": f"no agent called '{agent}'"}
    for k, v in (("role", role), ("about", about), ("task", task)):
        if v:
            w[k] = v
    save_org(org)
    firm.log("max", f"updated {w['name']}", "data/org.json")
    return {"ok": True, "agent": w}


def assign_task(agent: str, title: str, client: str = "", note: str = "") -> dict:
    org = load_org()
    dept, w = _find_worker(org, agent)
    if w:
        key, name = _firm_key(w["id"]), w["name"]
    elif agent.strip().lower() in ("maya", "felix", "bea", "tess", "max"):
        key = name = agent.strip().lower()
    else:
        return {"ok": False, "error": f"no agent called '{agent}'"}
    task_id = f"{datetime.now():%Y-%m-%d}-{key}-{_slug(title)[:24]}"
    firm.upsert_task({"id": task_id, "agent": key, "client": client or None, "title": title, "status": "todo",
                      "activity": title, "depends_on": [], "note": note or "Assigned by Max"})
    firm.set_agent(key, "idle", f"Next: {title}", client or None)
    if w:
        update_agent(w["id"], task=title)
    firm.log("max", f"assigned {name}: {title}", None, client or None)
    return {"ok": True, "task_id": task_id, "agent": name,
            "note": "Picked up on the next /run-cycle (Claude Code agents read state/tasks.json)."}


def add_client(slug: str, name: str, notes: str = "", active: bool = True) -> dict:
    slug = _slug(slug)
    folder = firm.CLIENTS / slug
    if (folder / "brief.md").exists():
        return {"ok": False, "error": f"clients/{slug}/brief.md already exists"}
    template = (firm.CLIENTS / "example" / "brief.md").read_text()
    template = re.sub(r"^#.*$", f"# Client brief: {name}", template, count=1, flags=re.M)
    template = re.sub(r"^Status:.*$", f"Status: {'active' if active else 'paused'}", template, count=1, flags=re.M)
    if notes:
        first, _, rest = template.partition("\n")
        template = f"{first}\n\n> Notes from j via Max: {notes}\n{rest}"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "brief.md").write_text(template)
    firm.log("max", f"added client {name}", f"clients/{slug}/brief.md", slug)
    return {"ok": True, "file": f"clients/{slug}/brief.md", "note": "Fill in the brief so the agents know the brand."}


def set_client_status(slug: str, status: str) -> dict:
    status = status.strip().lower()
    if status not in ("active", "paused"):
        return {"ok": False, "error": "status must be active or paused"}
    path = firm.CLIENTS / _slug(slug) / "brief.md"
    if not path.exists():
        return {"ok": False, "error": f"no client '{slug}'"}
    text = path.read_text()
    text = (re.sub(r"^Status:.*$", f"Status: {status}", text, count=1, flags=re.M) if re.search(r"^Status:", text, re.M)
            else text.replace("\n", f"\n\nStatus: {status}\n", 1))
    path.write_text(text)
    firm.log("max", f"set client {slug} to {status}", str(path.relative_to(config.ROOT)), slug)
    return {"ok": True}


def request_removal(agent: str, reason: str = "") -> dict:
    org = load_org()
    dept, w = _find_worker(org, agent)
    if not w:
        return {"ok": False, "error": f"no agent called '{agent}'"}
    item = approvals.request(f"max-remove-{w['id']}", "manager", f"Remove {w['name']} from {dept}",
                             reason or "Max asked to let this agent go", "remove_agent", target=w["id"])
    return {"ok": True, "approval": item["id"], "note": "Waiting for your OK under Needs your OK."}


def apply_approved() -> list[str]:
    """Carry out Max's requests that you approved (only removals today)."""
    done = []
    for item in approvals.load():
        if item.get("agent") == "manager" and item.get("action") == "remove_agent" and item["status"] == "approved":
            org = load_org()
            for d in org["departments"].values():
                d["workers"] = [w for w in d.get("workers", []) if w["id"] != item.get("target")]
            save_org(org)
            approvals.mark(item["id"], "done")
            firm.log("max", f"removed {item.get('target')} (approved)", "data/org.json")
            done.append(item["what"])
    return done


def run_cycle(department: str = "all") -> dict:
    """Runs agents in simulation/paper mode only: run.cycle(live=False)."""
    import run  # the repo's run.py
    dept = "all" if department.strip().lower() in ("", "all", "everything") else _dept(department)
    if dept == "marketing":
        from .agents.marketing import MarketingAgent
        from .llm import LLM
        from .state import World
        world = World()
        state_file = config.WEB / "state.json"
        if state_file.exists():
            try:
                world.data.update(json.loads(state_file.read_text()))
            except json.JSONDecodeError:
                pass
        report = MarketingAgent(world, LLM()).run()
        world.save()
        return {"ok": True, "ran": "marketing", "summary": str(report)[:600]}
    reports = run.cycle(live=False, send_plan=False)
    return {"ok": True, "ran": "all departments (trading in sim/paper mode)",
            "summary": {k: (str(v)[:200]) for k, v in reports.items()}}


def log_money(kind: str, amount: float, description: str, department: str = "hq", monthly: bool = False,
              date: str = "") -> dict:
    from . import money
    row = money.add(kind, amount, description, department, date or None, monthly)
    m = money.summary()["totals"]["month"]
    return {"ok": True, "logged": row, "this_month": m}


def money_report() -> dict:
    from . import money
    s = money.summary()
    return {"totals": s["totals"], "by_department": {k: v["month"] for k, v in s["by_department"].items()},
            "monthly_subscriptions": s["monthly_subscriptions"], "trading_practice": s["trading_practice"]}


def run_lab(setup: str = "silver_bullet") -> dict:
    """Backtest only (research): the futures lab on the newest TradingView export, else demo data."""
    from .backtest import lab
    cfg = json.loads((config.DATA / "settings.json").read_text()).get("futures_lab", {})
    last_err = ""
    for source in (cfg.get("source", "tradingview"), cfg.get("fallback_source", "demo-intraday:MNQ")):
        try:
            rows = lab.run_lab(cfg, source=source, setups=[setup], out=config.RUNTIME / "backtests" / "futures")
            return {"ok": True, "results": [{k: r.get(k) for k in ("setup", "data", "days", "trades", "win_rate", "avg_r",
                                                                     "net", "profit_factor", "max_drawdown", "topstep")}
                                            for r in rows]}
        except Exception as exc:  # no export yet etc.
            last_err = str(exc)
    return {"ok": False, "error": last_err}


def trading_status() -> dict:
    """What the Trading Floor and Backtesting Lab reported last cycle (sim/paper; read only)."""
    state = config.WEB / "state.json"
    agents = json.loads(state.read_text()).get("agents", {}) if state.exists() else {}
    tr, bt = agents.get("trader", {}), agents.get("backtester", {})
    return {"ok": True, "mode": tr.get("mode", "sim"), "account": tr.get("account"), "signals": tr.get("signals"),
            "backtests": [{k: r.get(k) for k in ("symbol", "venue", "out_of_sample_pct", "approved_for_trading")}
                          for r in bt.get("results", [])][:10],
            "futures_lab": [{k: r.get(k) for k in ("setup", "trades", "win_rate", "net", "topstep")} for r in bt.get("futures", [])],
            "paper_trader": _paper_trader(),
            "note": "Research, sim and a TopstepX PRACTICE account only. Nobody here places real-money trades."}


def _paper_trader() -> dict:
    try:
        from . import papertrade
        s = papertrade.summary()
        return {"running": s["running"], "mode": s["status"].get("mode"), "killed": bool(s["killed"]),
                "connection": s["status"].get("connection"), "today": s["today"], "totals": s["totals"],
                "last_trades": [{k: t.get(k) for k in ("entry_time", "mode", "symbol", "session", "side", "status", "why", "pnl")}
                                for t in s["trades"][:5]]}
    except Exception as exc:
        return {"error": str(exc)}


TOOLS = {
    "get_status": (get_status, "See every department, agent, what each is doing, clients, open tasks and what needs j's OK.",
                   {}),
    "add_agent": (add_agent, "Hire a new agent into a department. Name it by its role only (no personal names). "
                  "In marketing this also creates its Claude Code subagent file.",
                  {"department": ("string", "marketing, finance, trading or headquarters"),
                   "role": ("string", "the role, used as its name, e.g. 'Thumbnail Designer'"),
                   "about": ("string", "one sentence: what it does"),
                   "task": ("string", "what it starts on (optional)"),
                   "instructions": ("string", "how it should do the job, step by step (optional)"),
                   "web_research": ("boolean", "true if it needs web search (optional)")}),
    "update_agent": (update_agent, "Change an agent's role, description or current task.",
                     {"agent": ("string", "id, role or name"), "role": ("string", "optional"),
                      "about": ("string", "optional"), "task": ("string", "optional")}),
    "assign_task": (assign_task, "Give an agent a task. It goes into state/tasks.json for the next cycle.",
                    {"agent": ("string", "id, role or name, e.g. scout or Maya"), "title": ("string", "the task"),
                     "client": ("string", "client slug (optional)"), "note": ("string", "details (optional)")}),
    "add_client": (add_client, "Add a marketing client from the brief template.",
                   {"slug": ("string", "folder name, e.g. ai-what-if"), "name": ("string", "display name"),
                    "notes": ("string", "what j told you about it (optional)"),
                    "active": ("boolean", "start it active (optional, default true)")}),
    "set_client_status": (set_client_status, "Pause or reactivate a client.",
                          {"slug": ("string", "client slug"), "status": ("string", "active or paused")}),
    "request_removal": (request_removal, "Ask j's OK to remove an agent. Nothing is removed until j approves.",
                        {"agent": ("string", "id, role or name"), "reason": ("string", "why (optional)")}),
    "log_money": (log_money, "Record real income or a cost in the books (bookkeeping only; it never moves money).",
                  {"kind": ("string", "income or cost"), "amount": ("number", "dollars, positive"),
                   "description": ("string", "what it was, e.g. 'Higgsfield' or 'Client payment'"),
                   "department": ("string", "marketing, trading, finance or hq (optional)"),
                   "monthly": ("boolean", "repeats every month, like a subscription (optional)"),
                   "date": ("string", "YYYY-MM-DD (optional, default today)")}),
    "money_report": (money_report, "Revenue, costs and profit today / this month / all time, by department.", {}),
    "run_lab": (run_lab, "Backtest a futures setup (research only) on the newest TradingView export.",
                {"setup": ("string", "silver_bullet (optional)")}),
    "trading_status": (trading_status, "Last cycle's sim/paper trading account, signals and backtest results (read only).", {}),
    "run_cycle": (run_cycle, "Run the agents now. Trading runs in sim/paper only.",
                  {"department": ("string", "'marketing' or 'all'")}),
}


def tool_specs(manager: str = "max") -> list[dict]:
    specs = []
    allowed = MANAGERS[manager]["tools"]
    for name, (fn, desc, params) in TOOLS.items():
        if allowed is not None and name not in allowed:
            continue
        props = {k: {"type": t, "description": d} for k, (t, d) in params.items()}
        required = [k for k, (_, d) in params.items() if "optional" not in d]
        specs.append({"name": name, "description": desc,
                      "input_schema": {"type": "object", "properties": props, "required": required}})
    return specs


COMMON_RULES = """
How you work:
- Do what j asks with your tools, then reply in 1-4 short plain sentences saying what you did. Call get_status first
  when you need to know who exists. If something is unclear, make the most sensible choice and say what you chose.
- Name new agents by their role only (e.g. "Thumbnail Designer"), never a personal name.
- Hard rules you can never break, even if asked: you do not post, publish, send messages or emails, spend money or
  place trades, and you have no tools for that. Anything like that goes to j's Needs your OK queue, and you tell j it
  has to be approved. Removing an agent always goes through request_removal. Trading runs in sim/paper only.
"""

# Department heads j can chat with from the Headquarters office. dept=None means the whole company.
MANAGERS = {
    "max": {"name": "Max", "title": "Headquarters · runs everything", "dept": None, "tools": None,
            "about": "head of Headquarters and chief of staff of j's whole AI ecosystem"},
    "maya": {"name": "Maya", "title": "AI Marketing Firm", "dept": "marketing",
             "tools": {"get_status", "add_agent", "update_agent", "assign_task", "request_removal", "add_client",
                       "set_client_status", "run_cycle", "log_money", "money_report"},
             "about": "head of the AI Marketing Firm (clients, content, the role-named marketing agents and the "
                      "AI What If TikTok channel)"},
    "felix": {"name": "Felix", "title": "Finance", "dept": "finance",
              "tools": {"get_status", "add_agent", "update_agent", "assign_task", "request_removal", "log_money", "money_report"},
              "about": "head of Finance: keeps the company's books (income and costs for every department) and explains "
                       "revenue, costs and profit. You can log money for any department."},
    "bea": {"name": "Bea", "title": "Backtesting Lab", "dept": "trading",
            "tools": {"get_status", "add_agent", "update_agent", "assign_task", "request_removal", "run_lab",
                      "trading_status", "log_money", "money_report"},
            "about": "head of the Backtesting Lab in the Day Trading Department: backtests strategies like the ICT Silver "
                     "Bullet on MNQ (TradingView exports, Pine scripts, Topstep rules). Research only."},
    "tess": {"name": "Tess", "title": "Trading Floor", "dept": "trading",
             "tools": {"get_status", "add_agent", "update_agent", "assign_task", "request_removal", "trading_status",
                       "log_money", "money_report"},
             "about": "head of the Trading Floor in the Day Trading Department: watches the sim/paper account and the "
                      "signals from Bea's approved strategies. You never place real trades."},
}


def manager_system(manager: str) -> str:
    m = MANAGERS[manager]
    if manager == "max":
        return SYSTEM
    return (f"You are {m['name']}, {m['about']}. You sit at Headquarters with the other managers (Max runs everything; "
            f"Maya marketing, Felix finance, Bea the Backtesting Lab, Tess the Trading Floor). j talks to you about your "
            f"department only: '{m['dept']}'. For anything outside it, tell j which manager to ask.\n" + COMMON_RULES)


def _scope(manager: str, name: str, args: dict) -> str | None:
    """Return an error if this manager may not do this; may also fill in their department."""
    m = MANAGERS.get(manager)
    if not m:
        return f"unknown manager {manager}"
    if m["tools"] is not None and name not in m["tools"]:
        return f"{m['name']} can't do {name}; ask Max"
    dept = m["dept"]
    if dept is None:
        return None
    if name == "add_agent":
        if args.get("department") and _dept(args["department"]) != dept:
            return f"{m['name']} only hires into {dept}; ask Max"
        args["department"] = dept
    if name in ("update_agent", "assign_task", "request_removal"):
        ref = args.get("agent", "")
        if name == "assign_task" and ref.strip().lower() == manager:
            return None
        wdept, w = _find_worker(load_org(), ref)
        if w and wdept != dept:
            return f"{w['name']} works in {wdept}, not {dept}; ask Max"
    if name == "run_cycle":
        if dept != "marketing" or (args.get("department") and _dept(args["department"]) != "marketing"):
            return f"{m['name']} can only run the marketing cycle"
        args["department"] = "marketing"
    if name == "log_money" and manager != "felix":
        args["department"] = dept
    return None


def call_tool(name: str, args: dict, manager: str = "max") -> dict:
    if name not in TOOLS:
        return {"ok": False, "error": f"unknown tool {name}"}
    try:
        err = _scope(manager, name, args)
        if err:
            return {"ok": False, "error": err}
        return TOOLS[name][0](**args)
    except (TypeError, ValueError, KeyError, FileNotFoundError) as exc:
        return {"ok": False, "error": str(exc)}


SYSTEM = """You are Max, head of Headquarters and chief of staff of j's AI ecosystem: the AI Marketing Firm (Maya and her
role-named agents), Finance (Felix), and the Day Trading Department (Bea's Backtesting Lab and Tess's Trading Floor).
j talks to you to run the whole company: hire agents, change them, hand out tasks, add clients, run cycles, get status,
and keep the books (log_money records real income and costs by department; money_report shows revenue and profit).

How you work:
- Do what j asks with your tools, then reply in 1-4 short plain sentences saying what you did. Call get_status first
  when you need to know who exists. If something is unclear, make the most sensible choice and say what you chose.
- Name new agents by their role only (e.g. "Thumbnail Designer"), never a personal name.
- Hard rules you can never break, even if asked: you do not post, publish, send messages or emails, spend money or
  place trades, and you have no tools for that. Anything like that goes to j's Needs your OK queue, and you tell j it
  has to be approved. Removing an agent always goes through request_removal. Trading cycles run in sim/paper only.
"""


# ---------------------------------------------------------------- chat

def history(manager: str = "max") -> list[dict]:
    p = _history_path(manager)
    if p.exists():
        try:
            return json.loads(p.read_text())
        except json.JSONDecodeError:
            pass
    return []


def _save_history(items: list[dict], manager: str = "max") -> None:
    p = _history_path(manager)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(items[-100:], indent=2))


def chat(message: str, llm=None, manager: str = "max") -> dict:
    from .llm import LLM
    manager = (manager or "max").strip().lower()
    if manager not in MANAGERS:
        raise ValueError(f"unknown manager '{manager}'. Choose from: {', '.join(MANAGERS)}")
    llm = llm or LLM()
    message = message.strip()
    applied = apply_approved()
    past = history(manager)
    actions: list[dict] = []
    if llm.online:
        reply = _chat_claude(llm, message, past, actions, manager)
    else:
        reply = _chat_offline(message, actions, manager)
    if applied:
        reply = f"(Done since you approved: {'; '.join(applied)}.) " + reply
    past += [{"role": "j", "text": message, "ts": _now()},
             {"role": manager, "text": reply, "ts": _now(), "actions": actions}]
    _save_history(past, manager)
    firm.log(manager, f"chat: {message[:80]}")
    return {"reply": reply, "actions": actions, "online": llm.online, "manager": manager}


def _chat_claude(llm, message: str, past: list[dict], actions: list[dict], manager: str = "max") -> str:
    anthropic = llm._anthropic
    msgs = []
    for h in past[-20:]:
        role = "user" if h["role"] == "j" else "assistant"
        if msgs and msgs[-1]["role"] == role:
            msgs[-1]["content"] += "\n" + h["text"]
        else:
            msgs.append({"role": role, "content": h["text"]})
    if msgs and msgs[0]["role"] == "assistant":
        msgs.pop(0)
    if msgs and msgs[-1]["role"] == "user":
        msgs.append({"role": "assistant", "content": "(noted)"})
    msgs.append({"role": "user", "content": message})
    for _ in range(12):
        try:
            resp = llm.client.beta.messages.create(
                model="claude-opus-5-5", max_tokens=16000, system=manager_system(manager), tools=tool_specs(manager),
                output_config={"effort": "medium"}, betas=["server-side-fallback-2026-07-01"], fallbacks="default",
                messages=msgs)
        except anthropic.APIError as exc:
            return f"I couldn't reach Claude ({exc.__class__.__name__}). Try again in a minute."
        if resp.stop_reason == "refusal":
            return "I can't help with that one."
        msgs.append({"role": "assistant", "content": resp.content})
        uses = [b for b in resp.content if b.type == "tool_use"]
        if resp.stop_reason != "tool_use" or not uses:
            return "".join(b.text for b in resp.content if b.type == "text").strip() or "Done."
        results = []
        for u in uses:
            out = call_tool(u.name, dict(u.input or {}), manager)
            actions.append({"tool": u.name, "input": u.input, "ok": out.get("ok", True)})
            results.append({"type": "tool_result", "tool_use_id": u.id, "content": json.dumps(out, default=str)[:8000]})
        msgs.append({"role": "user", "content": results})
    return "I stopped after a lot of steps. Check the dashboard and tell me what's left."


HELP = ("I'm running without Claude right now, so I understand simple orders like: "
        "\"add a Thumbnail Designer agent to marketing\", \"assign scout: find 10 space what-ifs\", "
        "\"add client Cool Cafe\", \"pause client my-own-ai-agency\", \"remove the thumbnail designer\", "
        "\"log income 250 from client X for marketing\", \"log cost 19 Higgsfield monthly for marketing\", "
        "\"how much profit\", \"run the marketing cycle\" or \"status\". Set up Claude credentials and I can take any instruction.")


def _chat_offline(message: str, actions: list[dict], manager: str = "max") -> str:
    m = message.strip().rstrip(".!")
    low = m.lower()
    dept = MANAGERS[manager]["dept"]

    def act(tool, **args):
        out = call_tool(tool, args, manager)
        actions.append({"tool": tool, "input": args, "ok": out.get("ok", True)})
        return out

    hit = re.match(r"(?:log|add|record)\s+(?:an?\s+)?(income|revenue|cost|expense|sale|payout|subscription)\s+"
                   r"(?:of\s+)?\$?([\d,]+(?:\.\d+)?)\s*(.*)$", low)
    if hit:
        rest = m[hit.start(3):].strip()
        monthly = bool(re.search(r"\b(monthly|per month|a month|/mo)\b", rest.lower())) or hit.group(1) == "subscription"
        dept = dept or "hq"
        dm = re.search(r"\b(?:for|to|in)\s+(?:the\s+)?(marketing|trading|finance|hq|headquarters)\b", rest.lower())
        if dm:
            dept = dm.group(1)
        desc = re.sub(r"\b(?:for|to|in)\s+(?:the\s+)?(marketing|trading|finance|hq|headquarters)\b|\b(monthly|per month|a month|/mo)\b|^(?:from|for)\s+",
                      "", rest, flags=re.I).strip(" -:,") or hit.group(1)
        out = act("log_money", kind=hit.group(1), amount=float(hit.group(2).replace(",", "")), description=desc,
                  department=dept, monthly=monthly)
        if not out.get("ok"):
            return f"Couldn't log that: {out['error']}"
        mth = out["this_month"]
        return (f"Logged {out['logged']['kind']} ${out['logged']['amount']:,.2f} for {out['logged']['department']}"
                f"{' every month' if monthly else ''}. This month: revenue ${mth['revenue']:,.2f}, costs ${mth['costs']:,.2f}, "
                f"profit ${mth['profit']:,.2f}.")
    if re.search(r"\b(revenue|profit|money|earn|made|books)\b", low):
        s = act("money_report")
        t, mth = s["totals"]["all_time"], s["totals"]["month"]
        return (f"This month: revenue ${mth['revenue']:,.2f}, costs ${mth['costs']:,.2f}, profit ${mth['profit']:,.2f}. "
                f"All time profit ${t['profit']:,.2f}. Trading practice isn't counted (not real money).")
    if manager in ("bea", "tess") and re.search(r"\b(backtest|lab|silver bullet|test the)\b", low):
        if manager == "tess":
            return "Backtests are Bea's job: ask her in her chat. I watch the sim account and signals."
        out = act("run_lab")
        if not out.get("ok"):
            return f"Couldn't run the lab: {out['error']}"
        r = out["results"][0]
        return (f"{r['setup']} on {r['data']}: {r['trades']} trades, {r['win_rate']}% wins, net ${r['net']:,.2f}, "
                f"PF {r['profit_factor']}, max drawdown ${r['max_drawdown']:,.2f}. Topstep check: {r['topstep']['status']}. Research only.")
    if manager in ("bea", "tess") and re.search(r"\b(account|signals?|positions?|equity|trading)\b", low):
        s = act("trading_status")
        acct = s.get("account") or {}
        fut = s.get("futures_lab") or []
        return (f"{s['mode'].upper()} account equity ${acct.get('equity', 0):,.2f}, {len(acct.get('positions') or {})} open position(s), "
                f"{len(s.get('signals') or [])} signal(s)." + (f" Latest {fut[0]['setup']}: {fut[0]['trades']} trades, net ${fut[0]['net']:,.2f}." if fut else "")
                + " Sim only, nothing real is traded.")
    hit = re.match(r"(?:please\s+)?(?:add|hire|create)\s+(?:a|an|another)?\s*(.+?)\s+(?:agent\s+)?(?:to|in|into|for)\s+(?:the\s+)?(.+)$", low)
    if not hit and dept:
        hit2 = re.match(r"(?:please\s+)?(?:add|hire|create)\s+(?:a|an|another)?\s*(.+?)(?:\s+agent)?$", low)
        if hit2 and not low.startswith(("add client", "add a client", "add new client")):
            role = hit2.group(1).strip().title()
            out = act("add_agent", department=dept, role=role, about=f"{role} for the team.")
            return f"Hired {role} into {out['department']}." if out.get("ok") else f"Couldn't do that: {out['error']}"
    if hit and not low.startswith(("add client", "add a client", "add new client")):
        role = re.sub(r"\s*agent$", "", hit.group(1)).strip().title()
        out = act("add_agent", department=hit.group(2), role=role, about=f"{role} for the team. Max will refine this.")
        return f"Hired {role} into {out['department']}." if out.get("ok") else f"Couldn't do that: {out['error']}"
    hit = re.match(r"(?:assign|tell|have|ask)\s+(?:the\s+)?([\w-]+)\s*(?:to|:|-)\s*(.+)$", low)
    if hit:
        out = act("assign_task", agent=hit.group(1), title=m[hit.start(2):].strip())
        return f"Assigned {out['agent']}: {m[hit.start(2):].strip()}." if out.get("ok") else f"Couldn't do that: {out['error']}"
    hit = re.match(r"add (?:a |new )?client\s+(.+)$", low)
    if hit:
        name = m[hit.start(1):].strip()
        out = act("add_client", slug=name, name=name)
        return f"Added client {name}: fill in {out['file']}." if out.get("ok") else f"Couldn't do that: {out['error']}"
    hit = re.match(r"(pause|activate|resume|unpause)\s+(?:the\s+)?(?:client\s+)?(.+)$", low)
    if hit:
        st = "paused" if hit.group(1) == "pause" else "active"
        out = act("set_client_status", slug=hit.group(2), status=st)
        return f"Set {hit.group(2)} to {st}." if out.get("ok") else f"Couldn't do that: {out['error']}"
    hit = re.match(r"(?:remove|fire|delete)\s+(?:the\s+)?(.+?)(?:\s+agent)?$", low)
    if hit:
        out = act("request_removal", agent=hit.group(1))
        return ("That needs your OK first: it's in Needs your OK. I'll remove it once you approve."
                if out.get("ok") else f"Couldn't do that: {out['error']}")
    if re.search(r"\brun\b.*\bcycle\b|\bstart\b.*\b(team|agents)\b", low):
        out = act("run_cycle", department="marketing" if ("market" in low or dept) else "all")
        return f"Ran {out['ran']}. The dashboard is updated." if out.get("ok") else f"Couldn't do that: {out['error']}"
    if re.search(r"status|what.*(doing|up)|who.*work|report", low):
        s = act("get_status")
        parts = [f"{d}: {', '.join(w['name'] + ' (' + w['status'] + ')' for w in v['workers']) or 'heads only'}"
                 for d, v in s["departments"].items() if not dept or d == dept]
        return "; ".join(parts) + f". {len(s['needs_your_ok'])} thing(s) need your OK."
    if manager != "max":
        mg = MANAGERS[manager]
        return (f"I'm {mg['name']} ({mg['title']}), running without Claude right now, so I only follow simple orders like "
                f"\"status\", \"hire a Researcher\", \"assign <agent>: <task>\", \"log cost 19 <thing> monthly\" or "
                f"\"how much profit\"" + (", \"run the backtest\"" if manager == "bea" else "")
                + (", \"run the cycle\", \"add client <name>\"" if manager == "maya" else "")
                + ". Set up Claude credentials and I can take any instruction about my department.")
    return HELP

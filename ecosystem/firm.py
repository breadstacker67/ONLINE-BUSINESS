"""Shared firm state (state/tasks.json, state/log.jsonl) and client briefs (clients/<slug>/brief.md).
The Claude Code subagents in .claude/agents/ and the Python fallback team both use these files."""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timezone

from . import config

STATE = config.ROOT / "state"
OUTPUTS = config.ROOT / "outputs"
CLIENTS = config.ROOT / "clients"
INPUTS = config.ROOT / "inputs"


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _tasks_path():
    return STATE / "tasks.json"


def load_tasks() -> dict:
    p = _tasks_path()
    if p.exists():
        try:
            return json.loads(p.read_text())
        except json.JSONDecodeError:
            pass
    return {"cycle": str(date.today()), "agents": {}, "tasks": []}


def save_tasks(data: dict) -> None:
    STATE.mkdir(parents=True, exist_ok=True)
    _tasks_path().write_text(json.dumps(data, indent=2))


def set_agent(key: str, status: str, activity: str, client: str | None = None) -> None:
    data = load_tasks()
    data.setdefault("agents", {})[key] = {"status": status, "activity": activity,
                                          "client": client, "updated": now()}
    save_tasks(data)


def upsert_task(task: dict) -> None:
    data = load_tasks()
    tasks = data.setdefault("tasks", [])
    for t in tasks:
        if t["id"] == task["id"]:
            t.update(task, updated=now())
            break
    else:
        tasks.append({"created": now(), "updated": now(), **task})
    save_tasks(data)


def start_cycle() -> None:
    data = load_tasks()
    data["cycle"] = str(date.today())
    for a in data.get("agents", {}).values():
        a.update(status="idle", activity="Waiting for a task")
    data["tasks"] = [t for t in data.get("tasks", []) if t.get("status") not in ("done",)][-50:]
    save_tasks(data)


def log(agent: str, action: str, file: str | None = None, client: str | None = None) -> None:
    STATE.mkdir(parents=True, exist_ok=True)
    with open(STATE / "log.jsonl", "a") as fh:
        fh.write(json.dumps({"ts": now(), "agent": agent, "client": client,
                             "action": action, "file": file}) + "\n")


def clients(include_paused: bool = False) -> list[dict]:
    out = []
    for d in sorted(p for p in CLIENTS.glob("*") if p.is_dir() and p.name != "example"):
        brief = d / "brief.md"
        if not brief.exists():
            continue
        text = brief.read_text()
        m = re.search(r"^Status:\s*(\w+)", text, re.M)
        status = (m.group(1).lower() if m else "active")
        if status != "active" and not include_paused:
            continue
        title = re.search(r"^#\s*(?:Client brief:\s*)?(.+)$", text, re.M)
        out.append({"slug": d.name, "name": title.group(1).strip() if title else d.name,
                    "brief": text, "status": status})
    return out


def plans_drafted() -> int:
    return len(list((OUTPUTS / "maya").glob("*-plan-*.md")))

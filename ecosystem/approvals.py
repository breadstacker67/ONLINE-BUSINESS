"""The approval queue. Agents never act externally on their own: anything that would
publish, post, send, spend or trade real money is filed here and waits for you."""
from __future__ import annotations

import json
from datetime import datetime, timezone

from . import config

PATH = config.ROOT / "state" / "approvals.json"  # shared with the Claude Code agents
DECISIONS = ("pending", "approved", "held")


def load() -> list[dict]:
    return json.loads(PATH.read_text()) if PATH.exists() else []


def _save(items: list[dict]) -> None:
    PATH.parent.mkdir(parents=True, exist_ok=True)
    PATH.write_text(json.dumps(items, indent=2))


def request(item_id: str, agent: str, what: str, why: str, action: str, **extra) -> dict:
    """File an item. Re-filing the same id keeps your earlier decision."""
    items = load()
    for item in items:
        if item["id"] == item_id:
            return item
    item = {"id": item_id, "agent": agent, "what": what, "why": why, "action": action,
            **extra, "status": "pending", "created": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    items.insert(0, item)
    _save(items)
    return item


def decide(item_id: str, decision: str) -> dict:
    if decision not in DECISIONS:
        raise ValueError(f"decision must be one of {DECISIONS}")
    items = load()
    for item in items:
        if item["id"] == item_id:
            item["status"] = decision
            item["decided"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            _save(items)
            return item
    raise KeyError(item_id)


def mark(item_id: str, status: str) -> None:
    """Internal status changes by agents (e.g. approved -> ready_to_post)."""
    items = load()
    for item in items:
        if item["id"] == item_id:
            item["status"] = status
    _save(items)

"""Shared world state. Every agent reports here; the 3D world reads web/state.json."""
from __future__ import annotations

import json
from datetime import datetime, timezone

from . import config


class World:
    def __init__(self) -> None:
        self.data: dict = {"updated": None, "agents": {}, "feed": []}

    def report(self, agent_id: str, **fields) -> None:
        self.data["agents"].setdefault(agent_id, {}).update(fields)

    def log(self, agent_id: str, text: str) -> None:
        stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.data["feed"].insert(0, {"t": stamp, "agent": agent_id, "text": text})
        del self.data["feed"][60:]
        print(f"[{agent_id}] {text}")

    def save(self) -> None:
        from . import approvals
        self.data["approvals"] = approvals.load()
        try:
            from . import money
            self.data["money"] = money.summary()
        except Exception as exc:  # never let the books break a cycle
            self.data["money"] = {"error": str(exc)}
        self.data["updated"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        config.WEB.mkdir(exist_ok=True)
        (config.WEB / "state.json").write_text(json.dumps(self.data, indent=2, default=str))

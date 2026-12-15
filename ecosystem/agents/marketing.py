from __future__ import annotations

import json

from .. import config
from .base import Agent
from .content_team import TEAM, run_team


class MarketingAgent(Agent):
    """Maya, head of the Marketing Firm. For every client she runs her team of 8:
    Scout → Writer → Designer → Clipper → Editor → Publisher → Community → Analyst."""
    id = "marketing"
    name = "Maya"
    role = "AI Marketing Firm"

    def run(self) -> dict:
        clients = json.loads((config.DATA / "marketing" / "clients.json").read_text())
        plans = []
        for client in clients:
            self.report(status=f"running the team for {client['name']}")
            self.log(f"Briefing the team on {client['name']}")
            files = run_team(self.world, self.llm, client)
            plans.append({"client": client["name"], "file": files["publisher"], "files": files})
        self.log(f"Team finished {len(plans)} client(s). Drafts only; posting waits for your OK.")
        self.report(status="drafts ready", clients=len(clients), plans=plans, team=[c.key for c in TEAM])
        return {"plans": plans}

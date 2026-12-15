from __future__ import annotations

from .. import firm
from .base import Agent
from .content_team import TEAM, run_team


class MarketingAgent(Agent):
    """Maya, head of the AI Marketing Firm. Python fallback for Claude Code's /run-cycle:
    runs the team for every active client in clients/ in the same handoff order."""
    id = "marketing"
    name = "Maya"
    role = "AI Marketing Firm"

    def run(self) -> dict:
        firm.start_cycle()
        firm.log("run-cycle", "cycle started (python)")
        clients = firm.clients()
        plans = []
        for i, client in enumerate(clients):
            self.log(f"Briefing the team on {client['name']}")
            files = run_team(self.world, self.llm, client, first=(i == 0))
            plans.append({"client": client["name"], "slug": client["slug"], "file": files.get("mayaplan"), "files": files})
        if not clients:
            self.log("No active clients. Copy clients/example/ to clients/<name>/ and fill in brief.md.")
        firm.log("run-cycle", "cycle finished (python)")
        self.log(f"Team finished {len(plans)} client(s). Drafts only; posting waits for your OK.")
        self.report(status="drafts ready", clients=len(clients), plans=plans, team=[c.key for c in TEAM],
                    plans_drafted=firm.plans_drafted(), task="Reviewing + brief ✓")
        return {"plans": plans}

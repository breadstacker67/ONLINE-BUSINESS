from __future__ import annotations

import json
from datetime import date

from .. import approvals, config
from .base import Agent

SYSTEM = ("You are the marketing director of a small AI-run marketing firm. "
          "Write practical, specific content plans. Never invent results or testimonials.")


class MarketingAgent(Agent):
    id = "marketing"
    name = "Maya"
    role = "Marketing firm"

    def run(self) -> dict:
        clients = json.loads((config.DATA / "marketing" / "clients.json").read_text())
        out_dir = config.RUNTIME / "marketing"
        out_dir.mkdir(parents=True, exist_ok=True)
        plans = []
        for client in clients:
            self.log(f"Planning this week's content for {client['name']}")
            plan = self.llm.ask(SYSTEM, (
                f"Client: {json.dumps(client)}\n"
                "Write a 7-day content calendar (one line per day: channel, hook, format) "
                "and then 3 ready-to-post captions. Keep it under 350 words."))
            path = out_dir / f"{date.today()}-{client['name'].replace(' ', '_')}.md"
            path.write_text(f"# {client['name']} — week of {date.today()}\n\n{plan}\n")
            rel = str(path.relative_to(config.ROOT))
            plans.append({"client": client["name"], "file": rel})
            approvals.request(f"marketing:{rel}", self.id,
                              what=f"Publish this week's content for {client['name']}",
                              why="Maya drafted a 7-day calendar and 3 captions",
                              action=f"Post the captions in {rel} on {', '.join(client['channels'])}")
        self.log(f"Drafted {len(plans)} content plan(s). Drafts only, nothing posted.")
        self.report(status="drafts ready", clients=len(clients), plans=plans)
        return {"plans": plans}

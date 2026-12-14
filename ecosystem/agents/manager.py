from __future__ import annotations

import json
from datetime import date

from .. import config, notify
from .base import Agent

SYSTEM = ("You are the chief of staff for a student who runs an AI marketing business, "
          "researches trading, and goes to school. Write a short, motivating, concrete "
          "morning plan. Use plain text, no markdown tables.")


class ManagerAgent(Agent):
    id = "manager"
    name = "Max"
    role = "Manager / chief of staff"

    def run(self, settings: dict, reports: dict) -> dict:
        self.log("Collecting reports from the team")
        brief = {
            "marketing": reports.get("marketing", {}).get("plans"),
            "finance": {k: v for k, v in reports.get("finance", {}).items() if k != "tips"},
            "backtests": [{"symbol": r["symbol"], "best": r["best"]["strategy"],
                           "oos_pct": r["out_of_sample_pct"], "approved": r["approved_for_trading"]}
                          for r in reports.get("backtester", {}).get("results", [])],
            "trading": reports.get("trader", {}).get("signals"),
        }
        notes_path = config.DATA / "notes.md"
        notes = notes_path.read_text() if notes_path.exists() else "(no personal notes yet)"
        plan = self.llm.ask(SYSTEM, (
            f"Today is {date.today():%A %B %d}.\nTeam reports: {json.dumps(brief, default=str)}\n"
            f"My notes and priorities:\n{notes}\n\n"
            f"Write the plan with one section per area: {', '.join(settings['morning_plan_areas'])}. "
            "Max 3 tasks per section, then one line on the agent team's status. Under 220 words."))
        out = config.RUNTIME / "plans"
        out.mkdir(parents=True, exist_ok=True)
        (out / f"{date.today()}.md").write_text(plan)
        sent = notify.push("Morning plan", plan)
        self.log("Morning plan written" + (" and sent to your phone" if sent else ""))
        self.report(status="plan sent" if sent else "plan written", plan=plan)
        return {"plan": plan, "notified": sent}

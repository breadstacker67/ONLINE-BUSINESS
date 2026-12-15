"""The Marketing Firm's 8 worker agents. Maya (the head) runs them in order for every
client, each one building on the earlier ones' work.

Every agent only drafts. Anything that would leave the building (posting, sending a reply)
is filed in the approval queue and waits for your OK.
"""
from __future__ import annotations

import csv
import json
import re
from datetime import date

from .. import approvals, config
from ..llm import LLM
from ..state import World

HOUSE_RULES = ("You work inside a small AI-run marketing firm. Be specific and practical. "
               "Never invent results, numbers, testimonials or client facts you weren't given. "
               "You only write drafts; a human approves anything before it is published or sent.")


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "client"


class Worker:
    key = ""          # matches the id suffix in data/org.json (mkt-<key>)
    name = ""
    active = ""       # what the desk bubble says while it works
    system = ""

    def __init__(self, world: World, llm: LLM, dept: str = "mkt"):
        self.world, self.llm = world, llm
        self.id = f"{dept}-{self.key}"

    def log(self, text: str) -> None:
        self.world.log(self.id, text)

    def report(self, **fields) -> None:
        self.world.report(self.id, name=self.name, **fields)

    def prompt(self, client: dict, work: dict) -> str | None:
        raise NotImplementedError

    def run(self, client: dict, work: dict, out_dir) -> str:
        self.report(status="working", task=self.active, client=client["name"])
        prompt = self.prompt(client, work)
        if prompt is None:
            text = work.get(f"_{self.key}_skip", "Nothing to do this cycle.")
        else:
            text = self.llm.ask(HOUSE_RULES + " " + self.system, prompt)
        path = out_dir / f"{self.key}.md"
        path.write_text(f"# {self.name} — {client['name']} — {date.today()}\n\n{text}\n")
        rel = str(path.relative_to(config.ROOT))
        work[self.key] = text
        if prompt is None:
            self.log(f"{client['name']}: {text}")
            self.report(status="waiting", task="Waiting for input", last_output=rel)
            return rel
        self.after(client, work, rel)
        self.report(status="done", task=f"{self.active} ✓", last_output=rel)
        return rel

    def after(self, client: dict, work: dict, rel: str) -> None:
        self.log(f"{self.active} for {client['name']} → {rel}")


class Scout(Worker):
    key, name, active = "scout", "Scout", "Picking topics"
    system = "You are Scout, the trend researcher."

    def prompt(self, client, work):
        return (f"Client: {json.dumps(client)}\nList 5 content topics for this week that fit the client's "
                "audience and channels. For each: the topic, the hook angle, why it should work now, and "
                "the best channel. Number them. Under 250 words.")


class Writer(Worker):
    key, name, active = "writer", "Writer", "Writing scripts"
    system = "You are Writer, the scriptwriter and copywriter."

    def prompt(self, client, work):
        return (f"Client: {json.dumps(client)}\nScout's topics:\n{work.get('scout', '')}\n\n"
                "Pick the 3 strongest topics. For each write a 30-45 second short-video script "
                "(HOOK in the first 2 seconds, BODY, CTA toward the client's goal) and a caption with "
                "3-5 hashtags. Label them Video 1-3.")


class Designer(Worker):
    key, name, active = "designer", "Designer", "Making thumbnails"
    system = "You are Designer, the visual designer."

    def prompt(self, client, work):
        return (f"Client: {json.dumps(client)}\nScripts:\n{work.get('writer', '')}\n\n"
                "For each video write a thumbnail/cover brief: 3-5 word on-screen text, layout, colors, "
                "and a ready-to-paste prompt for an AI image generator. Keep the client's brand consistent.")


class Clipper(Worker):
    key, name, active = "clipper", "Clipper", "Cutting clips"
    system = "You are Clipper. You find the most shareable moments in long videos."

    def prompt(self, client, work):
        folder = config.DATA / "marketing" / "videos"
        transcripts = [p for p in sorted(folder.glob("*.txt"))
                       if client["name"].lower() in p.read_text()[:200].lower()]
        if not transcripts:
            work["_clipper_skip"] = ("No long video for this client yet. Drop a transcript in "
                                     "data/marketing/videos/ (client name on the first line).")
            return None
        text = transcripts[-1].read_text()[:12000]
        return (f"Client: {client['name']}\nTranscript of a long video:\n{text}\n\n"
                "Pick the 3-5 best moments for short clips. For each: the quote to start and end on, why "
                "it hooks, a title, and which channel it suits.")


class Editor(Worker):
    key, name, active = "editor", "Editor", "Captions + pacing"
    system = "You are Editor. You make videos tight and easy to watch with the sound off."

    def prompt(self, client, work):
        return (f"Scripts:\n{work.get('writer', '')}\n\nClips plan:\n{work.get('clipper', '')}\n\n"
                "For each script: an edit plan with cut points every 2-3 seconds, on-screen caption "
                "lines (max 6 words each), b-roll ideas, music mood, and target length.")


class Publisher(Worker):
    key, name, active = "publisher", "Publisher", "Scheduling posts"
    system = "You are Publisher. You plan when and where content goes out."

    def prompt(self, client, work):
        return (f"Client: {json.dumps(client)}\nScripts and captions:\n{work.get('writer', '')}\n\n"
                "Make a 7-day posting schedule: day, time (with time zone guess marked as a guess), "
                "channel, which video or caption. Then a one-line checklist of what must be ready.")

    def after(self, client, work, rel):
        approvals.request(f"{self.id}:{rel}", self.id,
                          what=f"Publish this week's posts for {client['name']}",
                          why="Publisher scheduled the week from Writer's scripts",
                          action=f"Post on {', '.join(client['channels'])} following {rel}")
        self.log(f"Scheduled the week for {client['name']} → waiting for your OK")


class Community(Worker):
    key, name, active = "community", "Community", "Answering DMs"
    system = "You are Community. You reply to comments and DMs in the client's voice: warm, short, helpful."

    def prompt(self, client, work):
        path = config.DATA / "marketing" / "inbox.json"
        msgs = [m for m in (json.loads(path.read_text()) if path.exists() else [])
                if m.get("client") == client["name"]]
        work["_community_count"] = len(msgs)
        if not msgs:
            work["_community_skip"] = "No new comments or DMs in data/marketing/inbox.json."
            return None
        return (f"Client: {json.dumps(client)}\nNew comments/DMs:\n{json.dumps(msgs, indent=1)}\n\n"
                "Draft a reply to each (max 2 sentences, move warm leads toward the client's goal). "
                "Format: platform · from → reply.")

    def after(self, client, work, rel):
        n = work.get("_community_count", 0)
        if n:
            approvals.request(f"{self.id}:{rel}", self.id,
                              what=f"Send {n} replies for {client['name']}",
                              why="Community drafted replies to new comments and DMs",
                              action=f"Send the replies in {rel}")
        self.log(f"Drafted {n} replies for {client['name']}" + (" → waiting for your OK" if n else ""))


class Analyst(Worker):
    key, name, active = "analyst", "Analyst", "Tracking growth"
    system = "You are Analyst. You turn numbers into 3 clear decisions."

    def prompt(self, client, work):
        path = config.DATA / "marketing" / "metrics.csv"
        rows = []
        if path.exists():
            with open(path, newline="") as fh:
                rows = [r for r in csv.DictReader(fh) if r.get("client") == client["name"]]
        if not rows:
            work["_analyst_skip"] = "No numbers yet. Add rows to data/marketing/metrics.csv."
            return None
        return (f"Client: {client['name']} (goal: {client.get('goal')})\nMetrics:\n{json.dumps(rows, indent=1)}\n\n"
                "Write the weekly report: what grew, what didn't, best channel, and 3 decisions for next week. "
                "Only use the numbers given.")


TEAM = [Scout, Writer, Designer, Clipper, Editor, Publisher, Community, Analyst]


def run_team(world: World, llm: LLM, client: dict) -> dict:
    out_dir = config.RUNTIME / "marketing" / slug(client["name"]) / str(date.today())
    out_dir.mkdir(parents=True, exist_ok=True)
    work: dict = {}
    files = {}
    for cls in TEAM:
        files[cls.key] = cls(world, llm).run(client, work, out_dir)
        world.save()  # the 3D office updates desk by desk
    return files

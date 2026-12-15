"""Python fallback for the AI Marketing Firm, for when you run `python run.py cycle` instead of
Claude Code's `/run-cycle`. Same agents, same handoff order, same files:
reads clients/<slug>/brief.md and inputs/, writes outputs/<agent>/, state/tasks.json,
state/log.jsonl and state/approvals.json.

It only drafts text (the Claude Code agents also cut video with ffmpeg and render images).
Nothing is ever posted or sent: anything external goes to the approval queue.
"""
from __future__ import annotations

import csv
import json
import re
from datetime import date

from .. import approvals, firm
from ..llm import LLM
from ..state import World

HOUSE_RULES = ("You work inside a small AI-run marketing firm. Follow the client brief exactly (voice, "
               "audience, goals, platforms). Never invent facts, numbers, results or testimonials. "
               "You only write drafts; a human approves anything before it is published or sent.")


class Worker:
    key = ""          # agent name: matches .claude/agents/<key>.md and state/tasks.json
    name = ""
    active = ""       # what the desk bubble says while it works
    system = ""
    needs: tuple = ()  # earlier agents whose output this one builds on

    def __init__(self, world: World, llm: LLM):
        self.world, self.llm = world, llm
        self.ui_id = "marketing" if self.key == "maya" else f"mkt-{self.key}"

    def status(self, status: str, activity: str, client: dict) -> None:
        firm.set_agent(self.key, status, activity, client["slug"])
        self.world.report(self.ui_id, name=self.name, status=status, task=activity)

    def prompt(self, client: dict, work: dict) -> str | None:
        raise NotImplementedError

    def run(self, client: dict, work: dict) -> str:
        today = str(date.today())
        task_id = f"{today}-{self.key}-{client['slug']}"
        firm.upsert_task({"id": task_id, "agent": self.key, "client": client["slug"], "title": self.active,
                          "status": "in_progress", "activity": self.active,
                          "depends_on": [f"{today}-{n}-{client['slug']}" for n in self.needs]})
        missing = [n for n in self.needs if not work.get(n)]
        prompt = None if missing else self.prompt(client, work)
        out_dir = firm.OUTPUTS / self.key
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"{client['slug']}-{self.filename_suffix()}{today}.md"
        rel = str(path.relative_to(firm.config.ROOT))
        if prompt is None:
            why = work.get(f"_{self.key}_skip") or f"Waiting for {', '.join(missing)}"
            self.status("waiting", "Waiting for input", client)
            firm.upsert_task({"id": task_id, "status": "waiting", "note": why})
            firm.log(self.key, f"waiting: {why}", None, client["slug"])
            self.world.log(self.ui_id, f"{client['name']}: {why}")
            work[self.key] = ""
            return ""
        self.status("working", self.active, client)
        text = self.llm.ask(HOUSE_RULES + " " + self.system, f"CLIENT BRIEF:\n{client['brief']}\n\n{prompt}")
        path.write_text(f"# {self.name} · {client['name']} · {today}\n\n{text}\n")
        work[self.key] = text
        self.after(client, work, rel)
        firm.upsert_task({"id": task_id, "status": "done", "result": rel})
        firm.log(self.key, self.active.lower(), rel, client["slug"])
        self.status("done", f"{self.active} ✓", client)
        self.world.report(self.ui_id, last_output=rel)
        return rel

    def filename_suffix(self) -> str:
        return ""

    def after(self, client: dict, work: dict, rel: str) -> None:
        self.world.log(self.ui_id, f"{self.active} for {client['name']} → {rel}")


def _scene_folders(client: dict) -> dict:
    """inputs/footage/<client>/<video-slug>/scene-NN.mp4 -> {video-slug: [file names]}"""
    root = firm.INPUTS / "footage" / client["slug"]
    if not root.exists():
        return {}
    return {d.name: sorted(f.name for f in d.glob("scene-*.*")) for d in sorted(root.iterdir())
            if d.is_dir() and any(d.glob("scene-*.*"))}


def _inputs(kind: str, client: dict, patterns: tuple) -> list:
    folder = firm.INPUTS / kind / client["slug"]
    return sorted(p for pat in patterns for p in folder.glob(pat)) if folder.exists() else []


class Analyst(Worker):
    key, name, active = "analyst", "Analyst", "Tracking growth"
    system = "You are Analyst. You turn platform numbers into clear decisions."

    def prompt(self, client, work):
        files = _inputs("metrics", client, ("*.csv",))
        if not files:
            work["_analyst_skip"] = f"Needs analytics CSVs in inputs/metrics/{client['slug']}/"
            return None
        rows = []
        for f in files:
            with open(f, newline="") as fh:
                rows += list(csv.DictReader(fh))
        return (f"Metrics:\n{json.dumps(rows[-200:], indent=1)}\n\nWrite the weekly report: top 3 and bottom 3 "
                "posts and why, which hooks/formats/times performed best, follower growth and watch time by "
                "platform, and 3 concrete recommendations. Only use these numbers. End with 'For Maya' and 'For Scout'.")


class MayaPlan(Worker):
    key, name, active = "maya", "Maya", "Planning the week"
    system = "You are Maya, manager of the firm."

    def filename_suffix(self):
        return "plan-"

    def prompt(self, client, work):
        return (f"Analyst's report:\n{work.get('analyst') or '(none yet)'}\n\nWrite this week's content plan: goals, "
                "content mix per platform (YouTube, Shorts/TikTok, Instagram, X) following the brief's posting "
                "plan, themes, and one concrete task for each of Scout, Writer, Clipper, Editor, Designer, "
                "Publisher and Community.")


class Scout(Worker):
    key, name, active = "scout", "Scout", "Picking topics"
    system = "You are Scout, the trend researcher."
    needs = ("maya",)

    def prompt(self, client, work):
        research = firm.CLIENTS / client["slug"] / "research.md"
        notes = research.read_text()[:12000] if research.exists() else ""
        return ((f"Trend research already gathered:\n{notes}\n\n" if notes else "") +
                f"Maya's plan:\n{work['maya']}\n\nAnalyst:\n{work.get('analyst') or '(none)'}\n\n"
                "Give a ranked list of 7 content ideas. For each: title, hook angle, best platform(s), format, "
                "why it will work now, effort S/M/L. Put the top 3 under 'Hand to Writer' at the top. "
                "(You can't browse in this mode: base trends on the brief and say so.)"
                + ("\n\nThis client is a 'What if' channel: make it 10 original 'What if' ideas, ranked. For each give "
                   "the on-screen lowercase question, the HUD counter label with start and end values, the escalating "
                   "timeline beats, and the real facts it uses. Learn from the style guide's reference accounts but never "
                   "copy their questions, scripts or mascot." if client["slug"] == "ai-what-if" else ""))


class Writer(Worker):
    key, name, active = "writer", "Writer", "Writing scripts"
    system = "You are Writer, the scriptwriter and copywriter."
    needs = ("scout",)

    def prompt(self, client, work):
        return (f"Scout's ideas:\n{work['scout']}\n\nFor the top 3 picks write, as the brief's platforms call for: "
                "a 30-60s Shorts/TikTok script (hook in the first 2 seconds, beats, on-screen text, CTA), an "
                "Instagram caption, an X post, and for the best one a YouTube outline. Give 2-3 hook variations per "
                "piece. For every short video also give a video-slug and a '### Scenes' table for AI video generation "
                "(Higgsfield): scene 01, 02..., duration 5s or 10s (10-14 scenes for 60-90s), what we see (action, "
                "setting, camera move; never text or numbers in the picture), VO line, on-screen text (HUD value, "
                "caption). End with 'Hand to Clipper' and 'Hand to Designer'.")


class Clipper(Worker):
    key, name, active = "clipper", "Clipper", "Cutting clips"
    system = "You are Clipper. You find the most shareable moments in long videos."
    needs = ("writer",)

    def prompt(self, client, work):
        scenes = _scene_folders(client)
        if scenes:
            listing = "\n".join(f"- {slug}: {', '.join(names)}" for slug, names in scenes.items())
            return (f"Generated scene clips from Higgsfield, per video folder:\n{listing}\n\nDesigner's notes:\n"
                    f"{(work.get('designer') or '')[:3000]}\n\nFor each video: which scenes are present, which are "
                    "missing (compare with the scene list), and the ffmpeg concat plan for the rough cut "
                    "(1080x1920, 30fps, scene order). (The Claude Code Clipper runs ffmpeg; here write the plan.) "
                    "End with 'Hand to Editor'.")
        files = _inputs("footage", client, ("*.txt", "*.srt", "*.vtt"))
        if not files:
            work["_clipper_skip"] = f"Needs footage or a transcript in inputs/footage/{client['slug']}/"
            return None
        text = files[-1].read_text()[:12000]
        return (f"Transcript:\n{text}\n\nWriter's notes:\n{work['writer'][:3000]}\n\nPick 3-5 clip-worthy segments: "
                "start/end timestamps, why each works, a hook line. End with 'Hand to Editor'.")


class Editor(Worker):
    key, name, active = "editor", "Editor", "Captions + pacing"
    system = "You are Editor. You make videos tight and readable with the sound off."
    needs = ("clipper",)

    def prompt(self, client, work):
        return (f"Clips:\n{work['clipper']}\n\nFor each clip: where to cut dead air, burned-in caption lines (max 6 "
                "words), 9:16 / 1:1 / 16:9 versions needed per platform, audio notes. (Video files are cut by the "
                "Claude Code agents with ffmpeg; here write the edit plan.) End with 'Hand to Publisher'.")


class Designer(Worker):
    key, name, active = "designer", "Designer", "Making thumbnails"
    system = "You are Designer, the visual designer."
    needs = ("writer",)

    def prompt(self, client, work):
        return (f"Scripts:\n{work['writer']}\n\nFor each piece: cover image brief; for YouTube 2 thumbnail options "
                "(A/B). On-image text 4 words or fewer, in the brief's colors and fonts. Add a ready-to-paste AI "
                "image prompt for each. Then, for every video with a '### Scenes' table, write its Higgsfield prompt "
                "file, starting with a line '# Higgsfield prompts · <video-slug>': settings (9:16, durations), the "
                "brief's character reference and style line word for word, the folder to save clips to "
                "(inputs/footage/<client>/<video-slug>/scene-NN.mp4), then one '## Scene NN · <time> · <duration> · 9:16' "
                "section per scene with a self-contained copy-paste prompt in a code block (character reference + "
                "action + setting + camera + style line, no text in the picture) and what Editor adds later. "
                "End with 'Hand to Publisher'.")

    def after(self, client, work, rel):
        """Split each '# Higgsfield prompts · <slug>' section into its own copy-paste file."""
        parts = re.split(r"(?m)^# Higgsfield prompts · ", work.get(self.key) or "")
        today = str(date.today())
        for part in parts[1:]:
            slug = re.sub(r"[^a-z0-9]+", "-", part.splitlines()[0].lower()).strip("-")[:40] or "video"
            out = firm.OUTPUTS / self.key / f"{client['slug']}-{today}-{slug}-higgsfield.md"
            out.write_text("# Higgsfield prompts · " + part.strip() + "\n")
            firm.log(self.key, f"higgsfield prompts for {slug}", str(out.relative_to(firm.config.ROOT)), client["slug"])
        super().after(client, work, rel)


class Publisher(Worker):
    key, name, active = "publisher", "Publisher", "Scheduling posts"
    system = "You are Publisher. You plan when and where content goes out. You never post."
    needs = ("writer",)

    def filename_suffix(self):
        return "calendar-"

    def prompt(self, client, work):
        return (f"Scripts and captions:\n{work['writer']}\n\nDesigns:\n{work.get('designer') or '(none)'}\n\n"
                "Make the weekly calendar: a table Mon-Sun with platform, time (mark guesses), piece, caption, "
                "hashtags. Then list what must be ready before each post.")

    def after(self, client, work, rel):
        for item in approvals.load():  # approval only unlocks "ready to post"; still never posts
            if item.get("status") == "approved" and item.get("client") == client["slug"]:
                approvals.mark(item["id"], "ready_to_post")
        approvals.request(f"publisher:{rel}", self.key, client=client["slug"],
                          what=f"Post this week's {client['name']} schedule",
                          why="Publisher packaged Writer's scripts and captions into the week's calendar",
                          action=f"Post following {rel}", files=[rel])
        self.world.log(self.ui_id, f"Scheduled the week for {client['name']} → waiting for your OK")


class Community(Worker):
    key, name, active = "community", "Community", "Answering DMs"
    system = "You are Community. You reply in the client's voice: warm, short, helpful. You never send anything."

    def prompt(self, client, work):
        files = _inputs("comments", client, ("*.json", "*.csv", "*.txt"))
        if not files:
            work["_community_skip"] = f"Needs exported comments/DMs in inputs/comments/{client['slug']}/"
            return None
        blob = "\n\n".join(f.read_text()[:6000] for f in files[-3:])
        return (f"Comments/DMs:\n{blob}\n\nSort each (question, lead, collab, spam, complaint) and draft a reply "
                "(max 2-3 sentences; skip spam). Table: message | category | reply. Then list LEADS and SENSITIVE "
                "items separately, then 'Questions people keep asking' for Scout.")

    def after(self, client, work, rel):
        approvals.request(f"community:{rel}", self.key, client=client["slug"],
                          what=f"Send drafted replies for {client['name']}",
                          why="Community sorted new comments/DMs and drafted replies (leads flagged inside)",
                          action=f"Send the replies in {rel}", files=[rel])
        self.world.log(self.ui_id, f"Drafted replies for {client['name']} → waiting for your OK")


class MayaReview(Worker):
    key, name, active = "maya", "Maya", "Reviewing + brief"
    system = "You are Maya, manager of the firm, doing the end-of-cycle quality review."

    def filename_suffix(self):
        return "review-"

    def prompt(self, client, work):
        done = {k: v[:1500] for k, v in work.items() if not k.startswith("_") and v}
        waiting = [k for k, v in work.items() if not k.startswith("_") and not v]
        pend = [a["what"] for a in approvals.load() if a.get("status") == "pending" and a.get("client") == client["slug"]]
        return (f"Work this cycle:\n{json.dumps(done, indent=1)}\nWaiting: {waiting}\nPending approvals: {pend}\n\n"
                "Check quality against the brief (voice, no invented claims, hook in 2s, CTA, thumbnail text <=4 "
                "words). Then write the brief with sections: Done this cycle, Needs your OK, Next up, and "
                "'Blocked' listing exactly what the owner must provide.")

    def after(self, client, work, rel):
        firm.STATE.mkdir(parents=True, exist_ok=True)
        brief = firm.STATE / "brief.md"
        prev = brief.read_text() if brief.exists() and work.get("_first_client") is False else ""
        brief.write_text(prev + f"# Brief · {client['name']} · {date.today()}\n\n{work['maya']}\n\n")
        self.world.log(self.ui_id, f"Reviewed the cycle for {client['name']} → state/brief.md")


# Handoff order (same as .claude/commands/run-cycle.md)
ORDER = [Analyst, MayaPlan, Scout, Writer, Clipper, Editor, Designer, Publisher, Community, MayaReview]
TEAM = [Scout, Writer, Clipper, Editor, Designer, Publisher, Community, Analyst]


def run_team(world: World, llm: LLM, client: dict, first: bool = True) -> dict:
    work: dict = {"_first_client": first}
    files = {}
    for cls in ORDER:
        worker = cls(world, llm)
        rel = worker.run(client, work)
        if cls is MayaPlan:
            work["maya_plan"] = work["maya"]
        files[cls.__name__.lower()] = rel
        world.save()  # the office updates desk by desk
    return files

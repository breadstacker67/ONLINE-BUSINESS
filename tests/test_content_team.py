import json

from ecosystem import approvals, firm
from ecosystem.agents import content_team
from ecosystem.state import World


class EchoLLM:
    online = True
    def __init__(self): self.prompts = []
    def ask(self, system, prompt, **kw):
        self.prompts.append((system, prompt))
        return f"OUT[{system.split('You are ')[-1][:12]}]"


def setup(tmp_path, monkeypatch):
    for name in ("STATE", "OUTPUTS", "CLIENTS", "INPUTS"):
        monkeypatch.setattr(firm, name, tmp_path / name.lower())
    monkeypatch.setattr(firm.config, "ROOT", tmp_path)
    monkeypatch.setattr(firm.config, "WEB", tmp_path / "web")
    monkeypatch.setattr(approvals, "PATH", tmp_path / "state" / "approvals.json")
    (tmp_path / "clients" / "acme").mkdir(parents=True)
    (tmp_path / "clients" / "acme" / "brief.md").write_text("# Client brief: Acme\n\nStatus: active\n\nVoice: fun")
    (tmp_path / "clients" / "old").mkdir()
    (tmp_path / "clients" / "old" / "brief.md").write_text("# Client brief: Old\n\nStatus: paused\n")


def test_handoff_order_state_and_approvals(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch)
    (tmp_path / "inputs" / "comments" / "acme").mkdir(parents=True)
    (tmp_path / "inputs" / "comments" / "acme" / "c.json").write_text('[{"text": "price?"}]')
    clients = firm.clients()
    assert [c["slug"] for c in clients] == ["acme"]          # paused client skipped
    world, llm = World(), EchoLLM()
    content_team.run_team(world, llm, clients[0])
    systems = [s for s, _ in llm.prompts]
    order = [s.split("You are ")[-1].split(",")[0].split(".")[0] for s in systems]
    assert order == ["Maya", "Scout", "Writer", "Designer", "Publisher", "Community", "Maya"]
    assert all("Voice: fun" in p for _, p in llm.prompts)      # every agent reads the brief
    tasks = json.loads((tmp_path / "state" / "tasks.json").read_text())
    assert tasks["agents"]["clipper"]["activity"] == "Waiting for input"   # no footage
    assert tasks["agents"]["editor"]["status"] == "waiting"                # waits on clipper
    assert tasks["agents"]["writer"]["status"] == "done"
    log = [json.loads(l) for l in (tmp_path / "state" / "log.jsonl").read_text().splitlines()]
    assert {l["agent"] for l in log} >= {"analyst", "maya", "scout", "writer", "publisher", "community"}
    items = approvals.load()
    assert {a["agent"] for a in items} == {"publisher", "community"}
    assert all(a["status"] == "pending" for a in items)
    assert (tmp_path / "state" / "brief.md").exists() and firm.plans_drafted() == 1


def test_approved_items_become_ready_to_post_never_posted(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch)
    approvals.request("x", "publisher", "Post", "why", "post it", client="acme")
    approvals.decide("x", "approved")
    content_team.run_team(World(), EchoLLM(), firm.clients()[0])
    assert next(a for a in approvals.load() if a["id"] == "x")["status"] == "ready_to_post"

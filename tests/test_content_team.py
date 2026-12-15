import json

from ecosystem import approvals, config
from ecosystem.agents import content_team
from ecosystem.state import World


class EchoLLM:
    online = True
    def __init__(self): self.prompts = []
    def ask(self, system, prompt, **kw):
        self.prompts.append((system, prompt))
        return f"OUT[{system.split('You are ')[-1][:12]}]"


def test_team_chains_and_files_approvals(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RUNTIME", tmp_path / "runtime")
    monkeypatch.setattr(approvals, "PATH", tmp_path / "approvals.json")
    monkeypatch.setattr(content_team.config, "ROOT", tmp_path)
    monkeypatch.setattr(content_team.config, "DATA", tmp_path / "data")
    (tmp_path / "data" / "marketing" / "videos").mkdir(parents=True)
    (tmp_path / "data" / "marketing" / "inbox.json").write_text(json.dumps(
        [{"client": "Acme", "platform": "IG", "from": "@a", "text": "price?"}]))
    world, llm = World(), EchoLLM()
    client = {"name": "Acme", "channels": ["TikTok"], "goal": "calls"}
    files = content_team.run_team(world, llm, client)
    assert set(files) == {c.key for c in content_team.TEAM}
    # Writer saw Scout's work; Designer saw Writer's
    writer_prompt = next(p for s, p in llm.prompts if "Writer" in s)
    assert "OUT[Scout" in writer_prompt
    # no transcript and no metrics: Clipper and Analyst wait instead of calling Claude
    assert not any("Clipper" in s or "Analyst" in s for s, _ in llm.prompts)
    whats = [a["what"] for a in approvals.load()]
    assert any("Publish" in w for w in whats) and any("Send 1 replies" in w for w in whats)
    assert all(a["status"] == "pending" for a in approvals.load())
    assert world.data["agents"]["mkt-publisher"]["status"] == "done"

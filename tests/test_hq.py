import json
import shutil
from pathlib import Path

from ecosystem import approvals, config, firm, hq

REPO = Path(__file__).resolve().parents[1]


class Offline:
    online = False


def setup(tmp_path, monkeypatch):
    for name in ("STATE", "OUTPUTS", "CLIENTS", "INPUTS"):
        monkeypatch.setattr(firm, name, tmp_path / name.lower())
    monkeypatch.setattr(config, "ROOT", tmp_path)
    monkeypatch.setattr(config, "DATA", tmp_path / "data")
    monkeypatch.setattr(config, "WEB", tmp_path / "web")
    monkeypatch.setattr(approvals, "PATH", tmp_path / "state" / "approvals.json")
    (tmp_path / "data").mkdir()
    shutil.copy(REPO / "data" / "org.json", tmp_path / "data" / "org.json")
    shutil.copytree(REPO / "clients" / "example", tmp_path / "clients" / "example")
    (tmp_path / ".claude" / "agents").mkdir(parents=True)
    shutil.copy(REPO / ".claude" / "agents" / "scout.md", tmp_path / ".claude" / "agents" / "scout.md")


def workers(tmp_path, dept):
    return {w["id"]: w for w in json.loads((tmp_path / "data" / "org.json").read_text())["departments"][dept]["workers"]}


def test_offline_orders_hire_assign_and_add_client(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch)
    out = hq.chat("add a Thumbnail Designer agent to marketing", llm=Offline())
    assert "Hired Thumbnail Designer" in out["reply"]
    w = workers(tmp_path, "marketing")["mkt-thumbnail-designer"]
    assert w["name"] == "Thumbnail Designer"
    agent_md = (tmp_path / ".claude" / "agents" / "thumbnail-designer.md").read_text()
    assert "name: thumbnail-designer" in agent_md and "Bash" not in agent_md.split("---")[1]
    assert "Never post, publish" in agent_md

    hq.chat("add a Bookkeeper agent to finance", llm=Offline())
    assert "fin-bookkeeper" in workers(tmp_path, "finance")

    out = hq.chat("assign scout: find 10 space what-ifs", llm=Offline())
    assert out["actions"][0]["ok"]
    tasks = json.loads((tmp_path / "state" / "tasks.json").read_text())
    assert any(t["agent"] == "scout" and t["title"] == "find 10 space what-ifs" and t["status"] == "todo" for t in tasks["tasks"])
    assert tasks["agents"]["scout"]["activity"] == "Next: find 10 space what-ifs"

    hq.chat("add client Cool Cafe", llm=Offline())
    brief = (tmp_path / "clients" / "cool-cafe" / "brief.md").read_text()
    assert brief.startswith("# Client brief: Cool Cafe") and "Status: active" in brief
    hq.chat("pause client cool-cafe", llm=Offline())
    assert "Status: paused" in (tmp_path / "clients" / "cool-cafe" / "brief.md").read_text()
    assert len(hq.history()) == 10


def test_removal_waits_for_approval(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch)
    out = hq.chat("remove the clipper", llm=Offline())
    assert "needs your OK" in out["reply"]
    assert "mkt-clipper" in workers(tmp_path, "marketing")          # not removed yet
    item = approvals.load()[0]
    assert item["status"] == "pending" and item["target"] == "mkt-clipper"
    approvals.decide(item["id"], "approved")
    out = hq.chat("status", llm=Offline())
    assert "mkt-clipper" not in workers(tmp_path, "marketing")
    assert approvals.load()[0]["status"] == "done"


def test_max_has_no_tools_to_post_spend_or_trade():
    names = " ".join(hq.TOOLS)
    for bad in ("post", "publish", "send", "email", "trade", "order", "buy", "sell", "spend", "pay"):
        assert bad not in names


def test_department_managers_are_scoped(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch)
    out = hq.chat("hire a Trend Researcher", llm=Offline(), manager="maya")
    assert "Hired Trend Researcher into marketing" in out["reply"]
    out = hq.chat("add a Bookkeeper agent to finance", llm=Offline(), manager="maya")
    assert "only hires into marketing" in out["reply"]
    out = hq.chat("assign clipper: cut the moon video", llm=Offline(), manager="felix")
    assert "works in marketing" in out["reply"]
    assert "can't do run_lab" in hq.call_tool("run_lab", {}, "maya")["error"]
    out = hq.chat("log cost 30 data feed monthly", llm=Offline(), manager="bea")
    from ecosystem import money
    assert [r for r in money.load() if r["description"] == "data feed"][0]["department"] == "trading"
    assert hq.history("maya") and hq.history("bea") and not hq.history("tess")
    names = {s["name"] for s in hq.tool_specs("tess")}
    assert "run_cycle" not in names and "add_client" not in names and "trading_status" in names

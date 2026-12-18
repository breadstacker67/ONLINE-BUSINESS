from ecosystem import propfarm, topstepx


def test_classify_and_size():
    assert propfarm.classify("50KTC-V2-123-456") == "eval"
    assert propfarm.classify("EXPRESS-V2-123") == "express"
    assert propfarm.classify("PRAC-V2-1") == "practice"
    assert propfarm.size_from_name("150KTC-V2") == 150_000
    assert propfarm.size_from_name("whatever") == 50_000


def test_enrich_eval_progress_and_status():
    r = propfarm.enrich({"id": 1, "name": "50KTC-1", "balance": 51500, "canTrade": True})
    assert r["type"] == "eval" and r["pnl"] == 1500 and r["to_target"] == 1500 and r["target_pct"] == 50
    assert r["buffer"] == 3500 and r["status"] == "active"
    assert propfarm.enrich({"name": "50KTC-2", "balance": 53100, "canTrade": True})["status"] == "passed"
    assert propfarm.enrich({"name": "50KTC-3", "balance": 48300, "canTrade": True})["status"] == "danger"
    assert propfarm.enrich({"name": "50KTC-4", "balance": 47900, "canTrade": False})["status"] == "blown"


def test_overrides_win():
    r = propfarm.enrich({"name": "ODDNAME", "balance": 100000}, {"types": {"ODDNAME": "express"}, "sizes": {"ODDNAME": 100000}})
    assert r["type"] == "express" and r["size"] == 100000 and "target" not in r


def test_load_uses_sample_without_keys(monkeypatch, tmp_path):
    monkeypatch.setattr(propfarm, "MANUAL", tmp_path / "none.json")
    monkeypatch.delenv("PROJECTX_USERNAME", raising=False)
    monkeypatch.delenv("PROJECTX_API_KEY", raising=False)
    farm = propfarm.load()
    assert farm["source"] == "sample" and farm["accounts"]
    assert farm["totals"]["evals"] >= 1 and farm["totals"]["funded"] >= 1
    assert farm["accounts"][0]["type"] == "express"  # funded accounts first


def test_load_live_is_read_only(monkeypatch, tmp_path):
    monkeypatch.setattr(propfarm, "MANUAL", tmp_path / "none.json")
    monkeypatch.setattr(topstepx, "configured", lambda: True)
    seen = []

    class Fake:
        def accounts(self, only_active=True):
            seen.append(only_active)
            return [{"id": 5, "name": "EXPRESS-1", "balance": 50500, "canTrade": True}]
    monkeypatch.setattr(topstepx, "TopstepX", Fake)
    farm = propfarm.load()
    assert farm["source"] == "topstepx" and farm["accounts"][0]["name"] == "EXPRESS-1"
    assert "/api/Order/place" not in topstepx.READ_ONLY


def test_plots_and_today_pnl(monkeypatch, tmp_path):
    monkeypatch.setattr(propfarm, "MANUAL", tmp_path / "none.json")
    monkeypatch.delenv("PROJECTX_USERNAME", raising=False)
    monkeypatch.delenv("PROJECTX_API_KEY", raising=False)
    monkeypatch.setattr(propfarm, "DAY_FILE", tmp_path / "day.json")
    farm = propfarm.load()
    plots = [a["plot"] for a in farm["accounts"]]
    assert plots[0] == "FUND-1" and "E01" in plots
    assert farm["totals"]["today"] == 0 and farm["totals"]["next_up"]["plot"].startswith("E")
    propfarm._today_pnl([{"id": 1, "balance": 50000.0}], "sample")
    rows = [{"id": 1, "balance": 50100.0}]
    propfarm._today_pnl(rows, "sample")
    assert rows[0]["today"] == 100.0  # vs the first balance seen today


def test_manual_numbers_beat_live_feed(monkeypatch, tmp_path):
    monkeypatch.setattr(topstepx, "configured", lambda: True)
    monkeypatch.setattr(propfarm, "DAY_FILE", tmp_path / "day.json")
    f = tmp_path / "manual.json"
    f.write_text('{"counts": {"passed": 3, "blown": 0}, "accounts": [{"id": 1, "name": "EXPRESS-50K-1", "balance": 54761.74}, {"id": 2, "name": "50KTC-1", "balance": 50582.42}]}')
    monkeypatch.setattr(propfarm, "MANUAL", f)
    farm = propfarm.load()
    assert farm["source"] == "manual" and farm["totals"]["funded"] == 1
    assert [a["pnl"] for a in farm["accounts"]] == [4761.74, 582.42]
    assert farm["totals"]["passed"] == 3 and farm["totals"]["blown"] == 0

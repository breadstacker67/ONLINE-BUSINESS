"""Prop farm: every TopstepX Trading Combine (eval) and Express Funded account in one list.

Read-only. Accounts come from TopstepX's /api/Account/search through ecosystem.topstepx,
which refuses every order endpoint. Until PROJECTX_USERNAME / PROJECTX_API_KEY are in .env,
the farm shows the sample accounts in data/propfarm_sample.json, clearly marked as sample.

TopstepX only returns id, name, balance, canTrade and simulated per account, so the account
type (eval / express funded / practice) and size (50K / 100K / 150K) are read from the name.
If a name is guessed wrong, pin it in data/settings.json:
    "propfarm": {"types": {"<account name>": "express"}, "sizes": {"<account name>": 50000}}
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from . import config, topstepx

# Topstep's published Combine rules per size: profit target and maximum loss limit (MLL).
RULES = {
    50_000: {"target": 3_000, "mll": 2_000},
    100_000: {"target": 6_000, "mll": 3_000},
    150_000: {"target": 9_000, "mll": 4_500},
}
TYPE_LABEL = {"eval": "Trading Combine", "express": "Express Funded", "live": "Live Funded", "practice": "Practice"}
SAMPLE = config.DATA / "propfarm_sample.json"
# Hand-entered balances. While this file exists they replace the live TopstepX feed; delete it to go back.
MANUAL = config.DATA / "propfarm_manual.json"
DAY_FILE = config.RUNTIME / "propfarm_day.json"
ET = ZoneInfo("America/New_York")


def _today_pnl(rows: list[dict], source: str, now: datetime | None = None) -> None:
    """Today's P&L per account = balance now minus the first balance seen today (ET trading day).

    The accounts endpoint has no daily P&L, so the farm remembers the first balance it sees each day.
    """
    day = (now or datetime.now(ET)).strftime("%Y-%m-%d")
    try:
        seen = json.loads(DAY_FILE.read_text())
    except (OSError, json.JSONDecodeError):
        seen = {}
    if seen.get("day") != day or seen.get("source") != source:
        seen = {"day": day, "source": source, "open": {}}
    for r in rows:
        key = str(r["id"])
        seen["open"].setdefault(key, r["balance"])
        r["today"] = round(r["balance"] - seen["open"][key], 2)
    try:
        DAY_FILE.parent.mkdir(parents=True, exist_ok=True)
        DAY_FILE.write_text(json.dumps(seen))
    except OSError:
        pass


def classify(name: str) -> str:
    n = (name or "").upper()
    if "PRAC" in n:
        return "practice"
    if re.search(r"EXPRESS|XFA|FUNDED|\bEF\b|^EF", n):
        return "express"
    if re.search(r"LIVE|\bLFA\b", n):
        return "live"
    if re.search(r"TC|COMBINE|EVAL", n):
        return "eval"
    return "eval"


def size_from_name(name: str) -> int:
    m = re.search(r"(50|100|150)K", (name or "").upper())
    return int(m.group(1)) * 1000 if m else 50_000


def _settings() -> dict:
    try:
        return json.loads((config.DATA / "settings.json").read_text()).get("propfarm", {})
    except (OSError, json.JSONDecodeError):
        return {}


def enrich(acct: dict, overrides: dict | None = None) -> dict:
    """Adds type, size, P&L and how far the account is from its target and its loss limit.

    The MLL here is measured from the starting balance. Topstep's real MLL trails your highest
    end-of-day balance, which the API doesn't return, so the buffer is an upper bound.
    """
    overrides = overrides or {}
    name = acct.get("name") or str(acct.get("id"))
    kind = overrides.get("types", {}).get(name) or acct.get("type") or classify(name)
    size = int(overrides.get("sizes", {}).get(name) or acct.get("size") or size_from_name(name))
    rule = RULES.get(size, RULES[50_000])
    balance = float(acct.get("balance") or 0)
    pnl = balance - size
    floor = size - rule["mll"]
    row = {
        "id": acct.get("id"), "name": name, "type": kind, "type_label": TYPE_LABEL.get(kind, kind),
        "size": size, "balance": round(balance, 2), "pnl": round(pnl, 2),
        "can_trade": bool(acct.get("canTrade", True)), "simulated": acct.get("simulated"),
        "mll": rule["mll"], "loss_floor": floor, "buffer": round(balance - floor, 2),
        "buffer_pct": round(max(0.0, min(1.0, (balance - floor) / rule["mll"])) * 100, 1),
    }
    if kind == "eval":
        row["target"] = rule["target"]
        row["to_target"] = round(max(0.0, rule["target"] - pnl), 2)
        row["target_pct"] = round(max(0.0, min(1.0, pnl / rule["target"])) * 100, 1)
    if not row["can_trade"]:
        row["status"] = "blown" if balance <= floor else "locked"
    elif kind == "eval" and pnl >= rule["target"]:
        row["status"] = "passed"
    elif row["buffer"] < rule["mll"] * 0.25:
        row["status"] = "danger"
    else:
        row["status"] = "active"
    return row


def load() -> dict:
    """{'source': 'topstepx'|'manual'|'sample', 'note': ..., 'accounts': [...], 'totals': {...}}"""
    overrides = _settings()
    source, note = "sample", "Sample accounts. Add PROJECTX_USERNAME and PROJECTX_API_KEY to .env to see your real ones."
    raw: list[dict] = []
    counts: dict = {}
    if MANUAL.exists():  # hand-entered numbers win over the live feed while the file exists
        manual = json.loads(MANUAL.read_text())
        raw, source = manual["accounts"], "manual"
        note = manual.get("note") or "Balances entered by hand, not synced from TopstepX."
        counts = {k: int(v) for k, v in manual.get("counts", {}).items() if k in ("passed", "blown")}
    elif topstepx.configured():
        try:
            raw = topstepx.TopstepX().accounts(only_active=not overrides.get("include_inactive", False))
            source, note = "topstepx", "Live from TopstepX, read-only."
        except Exception as exc:  # noqa: BLE001 - show the reason in the office instead of crashing
            note = f"TopstepX error, showing sample accounts: {exc}"[:200]
    if source == "sample":
        raw = json.loads(SAMPLE.read_text())["accounts"]
    rows = [enrich(a, overrides) for a in raw]
    rows = [r for r in rows if r["type"] != "practice" or overrides.get("show_practice")]
    order = {"express": 0, "live": 0, "eval": 1}
    rows.sort(key=lambda r: (order.get(r["type"], 2), str(r["id"])))
    n = {"eval": 0, "funded": 0}
    for r in rows:  # plot signs: E01, E02 ... for evals, FUND-1, FUND-2 ... for funded
        if r["type"] == "eval":
            n["eval"] += 1
            r["plot"] = f"E{n['eval']:02d}"
        else:
            n["funded"] += 1
            r["plot"] = f"FUND-{n['funded']}"
    _today_pnl(rows, source)
    live = [r for r in rows if r["type"] == "eval" and r["status"] in ("active", "danger")]
    nxt = min(live, key=lambda r: r["to_target"], default=None)
    totals = {
        "evals": sum(r["type"] == "eval" for r in rows),
        "funded": sum(r["type"] in ("express", "live") for r in rows),
        "active": sum(r["status"] in ("active", "danger", "passed") for r in rows),
        "passed": sum(r["status"] == "passed" for r in rows),
        "blown": sum(r["status"] == "blown" for r in rows),
        "capital": sum(r["size"] for r in rows if r["status"] != "blown"),
        "pnl": round(sum(r["pnl"] for r in rows), 2),
        "funded_pnl": round(sum(r["pnl"] for r in rows if r["type"] in ("express", "live")), 2),
        "today": round(sum(r["today"] for r in rows), 2),
        "next_up": {"plot": nxt["plot"], "to_target": nxt["to_target"]} if nxt else None,
    }
    totals.update(counts)  # hand-entered lifetime passed/blown counts, manual mode only
    return {"source": source, "note": note, "accounts": rows, "totals": totals}

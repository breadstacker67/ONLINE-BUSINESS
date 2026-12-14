"""Loads settings from the environment and an optional .env file."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
RUNTIME = DATA / "runtime"
WEB = ROOT / "web"

LIVE_CONFIRM_PHRASE = "I accept the risk of live trading"


def load_env(path: Path = ROOT / ".env") -> None:
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


def get(key: str, default: str = "") -> str:
    return os.environ.get(key, default)

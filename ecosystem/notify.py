"""Phone push notifications through ntfy.sh (free app for iOS and Android)."""
from __future__ import annotations

import urllib.request

from . import config


def push(title: str, message: str, priority: str = "default") -> bool:
    topic = config.get("NTFY_TOPIC")
    if not topic:
        print(f"[notify] (no NTFY_TOPIC set) {title}: {message[:200]}")
        return False
    req = urllib.request.Request(
        f"https://ntfy.sh/{topic}",
        data=message.encode("utf-8")[:4000],
        headers={"Title": title.encode("ascii", "ignore").decode(), "Priority": priority},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10):
            return True
    except Exception as exc:
        print(f"[notify] failed: {exc}")
        return False

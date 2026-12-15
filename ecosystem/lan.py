"""Phone access on your home Wi-Fi: `python run.py serve --lan`.

Everything (pages, data and every write: chats, approvals, money) needs a PIN login when the request comes
from another device. The PIN lives in .env as DASHBOARD_PIN. Requests from this computer itself skip the PIN.
Plain HTTP on your own network: don't use it on public Wi-Fi.
"""
from __future__ import annotations

import hmac
import os
import secrets
import socket
import threading
import time

MIN_PIN = 6
MAX_FAILS = 5
LOCK_SECONDS = 600
COOKIE = "eco_session"
SESSION_DAYS = 30


class Auth:
    def __init__(self, pin: str):
        pin = (pin or "").strip()
        if len(pin) < MIN_PIN:
            raise ValueError(f"set DASHBOARD_PIN in .env to at least {MIN_PIN} characters before using --lan")
        self.pin = pin
        self.sessions: dict[str, float] = {}       # token -> expiry
        self.fails: dict[str, list[float]] = {}    # ip -> recent failure times
        self.lock = threading.Lock()

    def locked(self, ip: str) -> int:
        """Seconds left on a lockout for this IP (0 = not locked)."""
        now = time.time()
        with self.lock:
            recent = [t for t in self.fails.get(ip, []) if now - t < LOCK_SECONDS]
            self.fails[ip] = recent
            return int(LOCK_SECONDS - (now - recent[0])) if len(recent) >= MAX_FAILS else 0

    def login(self, ip: str, pin: str) -> str | None:
        if self.locked(ip):
            return None
        if hmac.compare_digest((pin or "").strip().encode(), self.pin.encode()):
            token = secrets.token_urlsafe(32)
            with self.lock:
                self.sessions[token] = time.time() + SESSION_DAYS * 86400
                self.fails.pop(ip, None)
            return token
        with self.lock:
            self.fails.setdefault(ip, []).append(time.time())
        return None

    def valid(self, token: str | None) -> bool:
        if not token:
            return False
        with self.lock:
            exp = self.sessions.get(token)
            if exp and exp > time.time():
                return True
            self.sessions.pop(token, None)
        return False

    def logout(self, token: str | None) -> None:
        with self.lock:
            self.sessions.pop(token or "", None)


def from_env() -> Auth:
    return Auth(os.environ.get("DASHBOARD_PIN", ""))


def local_ip() -> str:
    """This computer's address on the Wi-Fi (no traffic is sent)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def is_local(ip: str) -> bool:
    return ip in ("127.0.0.1", "::1", "::ffff:127.0.0.1")


LOGIN_PAGE = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes"><meta name="theme-color" content="#0b0820">
<title>AI Ecosystem · sign in</title><style>
body{margin:0;min-height:100vh;display:grid;place-items:center;background:radial-gradient(900px 600px at 50% 20%,#2a1660,#07061a);
color:#f2efff;font:16px/1.4 -apple-system,system-ui,sans-serif}
form{width:min(340px,88vw);background:rgba(20,14,52,.85);border:1px solid rgba(160,140,255,.25);border-radius:18px;padding:26px}
h1{margin:0 0 4px;font-size:20px;letter-spacing:.04em}p{margin:0 0 18px;color:#a9a3d6;font-size:14px}
input{width:100%;box-sizing:border-box;font-size:24px;letter-spacing:.3em;text-align:center;padding:12px;border-radius:12px;
border:1px solid rgba(160,140,255,.4);background:rgba(0,0,0,.35);color:#fff}
button{margin-top:14px;width:100%;padding:13px;border:0;border-radius:12px;background:#7c9cff;color:#0b0820;font-size:16px;font-weight:700}
.err{color:#ff8fa3;margin-top:12px;font-size:14px;min-height:1em}</style></head><body>
<form method="post" action="/login"><h1>AI ECOSYSTEM</h1><p>Enter your PIN to open the dashboard.</p>
<input name="pin" type="password" inputmode="numeric" autocomplete="current-password" autofocus required>
<button>Open</button><div class="err">{error}</div></form></body></html>"""

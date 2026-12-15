"""Phone access on your home Wi-Fi: `python run.py serve --lan`.

Everything (pages, data and every write: chats, approvals, money) needs a PIN login when the request comes
from another device. The PIN lives in .env as DASHBOARD_PIN. Requests from this computer itself skip the PIN.
Plain HTTP on your own network: don't use it on public Wi-Fi.

`python run.py serve --tunnel` gives a link that works on cellular (Cloudflare quick tunnel, HTTPS). Then
NOTHING counts as local (tunnel traffic arrives from 127.0.0.1), the secret must be a 12+ character
DASHBOARD_PASSPHRASE, lockouts are keyed on the visitor's real IP, and a global cap stops guessing from many IPs.
"""
from __future__ import annotations

import hmac
import os
import re
import secrets
import shutil
import socket
import subprocess
import threading
import time

MIN_PIN = 6
MIN_PASSPHRASE = 12
MAX_FAILS = 5            # per visitor, per LOCK_SECONDS
GLOBAL_MAX_FAILS = 20    # all visitors together, per LOCK_SECONDS: then every login waits
LOCK_SECONDS = 600
COOKIE = "eco_session"
SESSION_DAYS = 30
TUNNEL_SESSION_DAYS = 7
PROXY_HEADERS = ("CF-Connecting-IP", "X-Forwarded-For", "X-Real-IP", "Forwarded", "True-Client-IP")


class Auth:
    def __init__(self, pin: str, tunnel: bool = False):
        pin = (pin or "").strip()
        need, name = (MIN_PASSPHRASE, "DASHBOARD_PASSPHRASE") if tunnel else (MIN_PIN, "DASHBOARD_PIN")
        if len(pin) < need:
            flag = "--tunnel" if tunnel else "--lan"
            raise ValueError(f"set {name} in .env to at least {need} characters before using {flag}")
        self.pin = pin
        self.tunnel = tunnel
        self.session_days = TUNNEL_SESSION_DAYS if tunnel else SESSION_DAYS
        self.sessions: dict[str, float] = {}       # token -> expiry
        self.fails: dict[str, list[float]] = {}    # visitor -> recent failure times
        self.all_fails: list[float] = []           # every failure, for the global cap
        self.lock = threading.Lock()

    def locked(self, ip: str) -> int:
        """Seconds left on a lockout for this visitor, or for everyone (0 = not locked)."""
        now = time.time()
        with self.lock:
            recent = [t for t in self.fails.get(ip, []) if now - t < LOCK_SECONDS]
            self.fails[ip] = recent
            self.all_fails = [t for t in self.all_fails if now - t < LOCK_SECONDS]
            waits = [0]
            if len(recent) >= MAX_FAILS:
                waits.append(int(LOCK_SECONDS - (now - recent[0])))
            if len(self.all_fails) >= GLOBAL_MAX_FAILS:
                waits.append(int(LOCK_SECONDS - (now - self.all_fails[0])))
            return max(waits)

    def is_local(self, ip: str, headers) -> bool:
        """Only a direct request from this computer, never anything that came through a tunnel or proxy."""
        if self.tunnel:
            return False
        if any(headers.get(h) for h in PROXY_HEADERS):
            return False
        return is_local(ip)

    def visitor(self, ip: str, headers) -> str:
        """Key for lockouts: Cloudflare's real visitor IP in tunnel mode, else the socket address."""
        if self.tunnel:
            cf = (headers.get("CF-Connecting-IP") or "").strip()
            return cf[:64] if cf else "tunnel:" + ip
        return ip

    def login(self, ip: str, pin: str) -> str | None:
        if self.locked(ip):
            return None
        if hmac.compare_digest((pin or "").strip().encode(), self.pin.encode()):
            token = secrets.token_urlsafe(32)
            with self.lock:
                self.sessions[token] = time.time() + self.session_days * 86400
                self.fails.pop(ip, None)
            return token
        with self.lock:
            now = time.time()
            self.fails.setdefault(ip, []).append(now)
            self.all_fails.append(now)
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


def from_env(tunnel: bool = False) -> Auth:
    if tunnel:
        return Auth(os.environ.get("DASHBOARD_PASSPHRASE", ""), tunnel=True)
    return Auth(os.environ.get("DASHBOARD_PIN", ""))


TUNNEL_URL = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")


def start_tunnel(port: int, timeout: float = 40.0):
    """Start a Cloudflare quick tunnel to localhost:port. Returns (process, url) or (None, reason)."""
    exe = shutil.which("cloudflared")
    if not exe:
        return None, "cloudflared isn't installed (on a Mac: brew install cloudflared)"
    proc = subprocess.Popen([exe, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port}"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    found: list[str] = []
    ready = threading.Event()

    def watch():
        for line in proc.stderr:
            m = TUNNEL_URL.search(line)
            if m and not found:
                found.append(m.group(0))
                ready.set()
        ready.set()

    threading.Thread(target=watch, daemon=True).start()
    ready.wait(timeout)
    if found:
        return proc, found[0]
    proc.terminate()
    return None, "cloudflared started but gave no link (check your internet)"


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
input{width:100%;box-sizing:border-box;font-size:24px;letter-spacing:.12em;text-align:center;padding:12px;border-radius:12px;
border:1px solid rgba(160,140,255,.4);background:rgba(0,0,0,.35);color:#fff}
button{margin-top:14px;width:100%;padding:13px;border:0;border-radius:12px;background:#7c9cff;color:#0b0820;font-size:16px;font-weight:700}
.err{color:#ff8fa3;margin-top:12px;font-size:14px;min-height:1em}</style></head><body>
<form method="post" action="/login"><h1>AI ECOSYSTEM</h1><p>Enter your {what} to open the dashboard.</p>
<input name="pin" type="password" {mode} autocomplete="current-password" autofocus required>
<button>Open</button><div class="err">{error}</div></form></body></html>"""


def login_page(auth: Auth, error: str = "") -> str:
    what, mode = ("passphrase", 'autocapitalize="off"') if auth.tunnel else ("PIN", 'inputmode="numeric"')
    return LOGIN_PAGE.replace("{what}", what).replace("{mode}", mode).replace("{error}", error)

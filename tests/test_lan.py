import http.server
import json
import threading
import urllib.error
import urllib.parse
import urllib.request

import pytest

import run
from ecosystem import lan


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setattr(lan, "is_local", lambda ip: False)       # pretend every request is from a phone
    monkeypatch.setattr(run.Handler, "auth", lan.Auth("482916"))
    monkeypatch.setattr(run.Handler, "log_message", lambda *a: None)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), run.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


def call(url, data=None, cookie=None, method=None):
    req = urllib.request.Request(url, data=data, method=method)
    if cookie:
        req.add_header("Cookie", cookie)
    try:
        r = urllib.request.build_opener(NoRedirect).open(req)
        return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def test_pin_required_for_pages_and_api(server):
    code, headers, _ = call(server + "/")
    assert code == 303 and headers["Location"] == "/login"
    assert call(server + "/api/money")[0] == 401
    assert call(server + "/api/chat", json.dumps({"message": "status"}).encode())[0] == 401
    assert call(server + "/api/approvals", b'{"id":"x","decision":"approved"}')[0] == 401
    assert call(server + "/state.json")[0] == 303
    assert b"Enter your PIN" in call(server + "/login")[2]


def test_login_then_access_and_lockout(server):
    code, _, body = call(server + "/login", b"pin=000000")
    assert code == 401 and b"Wrong PIN" in body
    code, headers, _ = call(server + "/login", b"pin=482916")
    assert code == 303 and "HttpOnly" in headers["Set-Cookie"] and "SameSite=Strict" in headers["Set-Cookie"]
    cookie = headers["Set-Cookie"].split(";")[0]
    assert call(server + "/api/org", cookie=cookie)[0] == 200
    assert call(server + "/api/org", cookie="eco_session=forged")[0] == 401
    for _ in range(5):
        call(server + "/login", b"pin=111111")
    code, _, body = call(server + "/login", b"pin=482916")            # right PIN, but locked out now
    assert code == 401 and b"Too many tries" in body


def test_short_pin_refused():
    with pytest.raises(ValueError):
        lan.Auth("1234")


@pytest.fixture
def tunnel_server(monkeypatch):
    monkeypatch.setattr(run.Handler, "auth", lan.Auth("correct horse battery", tunnel=True))
    monkeypatch.setattr(run.Handler, "log_message", lambda *a: None)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), run.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def login(url, secret, ip=None):
    req = urllib.request.Request(url + "/login", data=urllib.parse.urlencode({"pin": secret}).encode())
    if ip:
        req.add_header("CF-Connecting-IP", ip)
    try:
        r = urllib.request.build_opener(NoRedirect).open(req)
        return r.status, dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers)


def test_tunnel_needs_long_passphrase():
    with pytest.raises(ValueError):
        lan.Auth("482916", tunnel=True)
    with pytest.raises(ValueError):
        lan.Auth("elevenchars", tunnel=True)
    lan.Auth("twelve chars", tunnel=True)


def test_tunnel_never_trusts_loopback(tunnel_server):
    # real loopback request (how cloudflared connects) still needs the passphrase
    code, headers, _ = call(tunnel_server + "/")
    assert code == 303 and headers["Location"] == "/login"
    for path in ("/api/money", "/api/org", "/api/tasks", "/api/approvals", "/api/chat?manager=max"):
        assert call(tunnel_server + path)[0] == 401, path
    assert call(tunnel_server + "/api/chat", b'{"message":"status"}')[0] == 401
    assert call(tunnel_server + "/state.json")[0] == 303
    assert b"passphrase" in call(tunnel_server + "/login")[2]


def test_tunnel_login_sets_secure_cookie(tunnel_server):
    code, headers = login(tunnel_server, "correct horse battery", "203.0.113.9")
    assert code == 303 and "Secure" in headers["Set-Cookie"] and "HttpOnly" in headers["Set-Cookie"]
    cookie = headers["Set-Cookie"].split(";")[0]
    assert call(tunnel_server + "/api/money", cookie=cookie)[0] == 200


def test_tunnel_lockout_per_visitor_and_global(tunnel_server):
    for _ in range(lan.MAX_FAILS):
        assert login(tunnel_server, "wrong guess!!", "198.51.100.1")[0] == 401
    assert login(tunnel_server, "correct horse battery", "198.51.100.1")[0] == 401   # that visitor is locked
    assert login(tunnel_server, "correct horse battery", "198.51.100.2")[0] == 303   # someone else isn't
    for i in range(lan.GLOBAL_MAX_FAILS):                                            # spread guesses over many IPs
        login(tunnel_server, "wrong guess!!", f"192.0.2.{i}")
    assert login(tunnel_server, "correct horse battery", "198.51.100.3")[0] == 401   # global cap holds everyone


def test_lan_mode_ignores_forwarded_loopback():
    auth = lan.Auth("482916")
    assert auth.is_local("127.0.0.1", {})
    assert not auth.is_local("127.0.0.1", {"CF-Connecting-IP": "203.0.113.9"})
    assert not auth.is_local("127.0.0.1", {"X-Forwarded-For": "203.0.113.9"})
    assert not lan.Auth("twelve chars", tunnel=True).is_local("127.0.0.1", {})

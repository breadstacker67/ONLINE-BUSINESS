import http.server
import json
import threading
import urllib.error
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

"""Parity G1: signing in to the Pacenote account with Google on Windows, as the Mac does it
(PacenoteAccount.startSignIn, finishSignIn, linkGoogle; GoogleScopes.signIn).

The Google half is `livetips_m0.gcal.id_token_signin` (the browser, a one-shot listener on 127.0.0.1, PKCE, only
`openid email profile`, no refresh token); the Pacenote half is `pn_account` ops google and google_link against a fake
server on 127.0.0.1 that answers like server 0.24 (POST /v1/auth/google, 409 link_required, /v1/auth/google/link).
Nothing reaches Google or a real server. Example people: Mike and Emily.
"""
import base64
import io
import json
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from livetips_m0 import gcal as G
from livetips_m0 import pn_account as A

USER = "a" * 32
DEVICE = "b" * 32


def b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def id_token(email: str) -> str:
    return b64(b'{"alg":"RS256"}') + "." + b64(json.dumps({"email": email, "sub": "g-1"}).encode()) + ".sig"


def access_token() -> str:
    return "pna_" + b64("{}|{}|{}".format(USER, DEVICE, int(time.time()) + 900).encode()) + ".sig"


class Fake:
    def __init__(self):
        self.seen = []
        self.platforms = {"macos", "web"}       # the Dev server 0.24.2 does not know "windows" yet
        self.outcome = "ok"                      # ok, link_required, email_taken, refused
        self.sessions = 0

    def answer(self, method, path, body):
        self.seen.append((method, path, body))
        pair = {"access_token": access_token(), "refresh_token": "pnr_g" + str(self.sessions + 1),
                "access_expires_in": 900, "refresh_expires_in": 5184000}
        if path in ("/v1/auth/google", "/v1/auth/google/link"):
            if body["device"]["platform"] not in self.platforms:
                return 422, {"title": "Invalid", "status": 422, "detail": "invalid fields: body.device.platform"}
        if path == "/v1/auth/google":
            if self.outcome == "refused":
                return 401, {"type": "about:blank", "status": 401}
            if self.outcome == "link_required":
                return 409, {"type": "link_required", "status": 409, "link_id": "lk-1", "expires_in": 600}
            if self.outcome == "email_taken":
                return 409, {"type": "email_taken", "status": 409}
            self.sessions += 1
            return 200, pair
        if path == "/v1/auth/google/link":
            if body["link_id"] != "lk-1":
                return 410, {"type": "link_expired", "status": 410}
            if body["password"] != "correct horse battery":
                return 401, {"type": "invalid_credentials", "status": 401}
            self.sessions += 1
            return 200, pair
        if path == "/v1/me":
            return 200, {"user": {"id": USER, "email": "mike@example.com", "name": "Mike"}, "default_org_id": "",
                         "organizations": []}
        return 404, {}


@pytest.fixture
def server():
    fake = Fake()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def handle_one(self, method):
            n = int(self.headers.get("content-length") or 0)
            body = json.loads(self.rfile.read(n)) if n else None
            st, o = fake.answer(method, self.path, body)
            raw = b"" if o is None else json.dumps(o).encode()
            self.send_response(st)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            self.handle_one("GET")

        def do_POST(self):
            self.handle_one("POST")

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    fake.api = "http://127.0.0.1:{}".format(srv.server_address[1])
    yield fake
    srv.shutdown()


def run(fake, tmp_path, **req):
    return A.run(req, fake.api, {}, tmp_path, "0.1.0")


# ---------------------------------------------------------------- Google half (gcal)

def test_the_account_sign_in_asks_only_for_openid_email_profile_and_no_offline_access():
    u = G.auth_url("cid", "http://127.0.0.1:5000", "st", "ch", hint="mike@example.com", scopes=G.SIGN_IN)
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(u).query)
    assert q["scope"] == ["openid email profile"]
    assert "access_type" not in q and "include_granted_scopes" not in q
    assert q["prompt"] == ["select_account"] and q["code_challenge_method"] == ["S256"]
    assert q["login_hint"] == ["mike@example.com"]
    # the calendar's consent is untouched: offline, its own scopes
    c = urllib.parse.parse_qs(urllib.parse.urlsplit(G.auth_url("cid", "http://127.0.0.1:5000", "st", "ch")).query)
    assert c["access_type"] == ["offline"] and "calendar.events.readonly" in c["scope"][0]
    # C9: the Meet record is asked only in its own consent, never by the account sign-in or the plain calendar one
    m = urllib.parse.parse_qs(urllib.parse.urlsplit(G.auth_url("cid", "http://127.0.0.1:5000", "st", "ch", extra=["meet"])).query)
    assert "meetings.space.readonly" in m["scope"][0] and m["include_granted_scopes"] == ["true"]
    assert "meetings.space" not in q["scope"][0] and "meetings.space" not in c["scope"][0]


def test_a_whole_account_sign_in_gives_the_id_token_and_keeps_no_refresh_token():
    said, ready = [], threading.Event()

    def say(o):
        said.append(o)
        ready.set()

    def post(url, form):
        assert url == G.TOKEN and form["code"] == "c-9" and form["code_verifier"] and form["grant_type"] == "authorization_code"
        return {"id_token": id_token("Emily@Example.com"), "access_token": "ya29.not-kept", "refresh_token": "never-asked"}

    result = {}
    t = threading.Thread(target=lambda: result.update(
        G.id_token_signin({"client_id": "cid", "client_secret": "s"}, None, say, 10, post=post)))
    t.start()
    assert ready.wait(5)
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(said[0]["open"]).query)
    assert q["scope"] == ["openid email profile"]
    with urllib.request.urlopen(f"{q['redirect_uri'][0]}/?state={q['state'][0]}&code=c-9", timeout=5) as r:
        assert "signed in to Pacenote" in r.read().decode()
    t.join(5)
    assert result == {"ok": True, "id_token": id_token("Emily@Example.com"), "email": "emily@example.com"}
    assert "never-asked" not in json.dumps(result) and "ya29" not in json.dumps(result)


@pytest.mark.parametrize("query,want", [("state=other&code=c", "bad_callback"), ("state={s}&error=access_denied", "denied")])
def test_a_wrong_state_or_a_denial_never_exchanges_a_code(query, want):
    said, ready, calls, result = [], threading.Event(), [], {}

    def say(o):
        said.append(o)
        ready.set()

    t = threading.Thread(target=lambda: result.update(
        G.id_token_signin({"client_id": "cid"}, None, say, 10, post=lambda u, f: calls.append(f))))
    t.start()
    assert ready.wait(5)
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(said[0]["open"]).query)
    urllib.request.urlopen(f"{q['redirect_uri'][0]}/?" + query.format(s=q["state"][0]), timeout=5).read()
    t.join(5)
    assert result == {"ok": False, "error": want} and calls == []


# ---------------------------------------------------------------- Pacenote half (pn_account)

def test_google_signs_in_with_web_on_a_server_without_windows_and_keeps_no_id_token(server, tmp_path):
    tok = id_token("Mike@Example.com")
    out = run(server, tmp_path, op="google", id_token=tok, device_name="MIKE-PC")
    assert out["ok"] and out["session"]["refresh_token"] == "pnr_g1" and out["account"]["email"] == "mike@example.com"
    sent = [b for m, p, b in server.seen if p == "/v1/auth/google"]
    assert [b["device"]["platform"] for b in sent] == ["windows", "web"]
    assert sent[-1] == {"id_token": tok, "device": {"name": "MIKE-PC", "platform": "web", "app_version": "0.1.0"}}
    assert tok not in json.dumps(out)


def test_a_password_account_asks_for_its_password_and_the_link_signs_in(server, tmp_path):
    server.outcome = "link_required"
    out = run(server, tmp_path, op="google", id_token=id_token("mike@example.com"))
    assert out == {"ok": True, "link": {"id": "lk-1", "email": "mike@example.com", "expires_in": 600}}
    bad = run(server, tmp_path, op="google_link", link_id="lk-1", email="mike@example.com", password="wrong password!!")
    assert bad["error"]["key"] == "account.err.credentials" and "session" not in bad
    good = run(server, tmp_path, op="google_link", link_id="lk-1", email="mike@example.com", password="correct horse battery")
    assert good["ok"] and good["session"]["refresh_token"].startswith("pnr_g")
    link = [b for m, p, b in server.seen if p == "/v1/auth/google/link"][-1]
    assert link["link_id"] == "lk-1" and set(link) == {"link_id", "password", "device"}
    assert "correct horse" not in json.dumps(good)
    gone = run(server, tmp_path, op="google_link", link_id="old", email="mike@example.com", password="correct horse battery")
    assert gone["error"]["key"] == "account.err.linkExpired"
    assert run(server, tmp_path, op="google_link", email="mike@example.com", password="x")["error"]["key"] == "account.err.linkExpired"


def test_google_failures_have_their_own_words(server, tmp_path):
    server.outcome = "email_taken"
    assert run(server, tmp_path, op="google", id_token=id_token("mike@example.com"))["error"]["key"] == "account.err.googleEmailTaken"
    server.outcome = "refused"
    assert run(server, tmp_path, op="google", id_token=id_token("mike@example.com"))["error"]["key"] == "account.err.googleRefused"
    n = len(server.seen)
    for bad in ("", "abc", "a.b", "x.y." + "z" * 5000):
        assert run(server, tmp_path, op="google", id_token=bad)["error"]["key"] == "account.err.badRequest"
    assert len(server.seen) == n, "a malformed token never reaches the server"


def test_main_takes_the_id_token_only_on_stdin(server, tmp_path, monkeypatch, capsys):
    tok = id_token("mike@example.com")
    monkeypatch.setenv("LT_SUPPORT_DIR", str(tmp_path))
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(json.dumps({"op": "google", "id_token": tok}).encode())))
    assert A.main(["--api", server.api]) == 0
    printed = capsys.readouterr().out
    assert json.loads(printed)["ok"] and tok not in printed

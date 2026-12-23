"""shell_access: a core step under the Windows shell asks it for access tokens and never refreshes by itself."""
import io
import json

import pytest

from livetips_m0 import analytics, call_sync, notion_link, pn_account, server_step, shell_access, sx3_drive

S = {"email": "mike@example.com", "user_id": "u-1", "device_id": "d-1", "access": "shell"}
ME = {"user": {"id": "u-1", "email": "mike@example.com", "name": "Mike"}, "organizations": []}


@pytest.fixture
def shell(monkeypatch):
    """The shell's end of the pipes: queued answers in, the step's lines out."""
    out = io.StringIO()
    monkeypatch.setattr("sys.__stdout__", out)

    def start(*answers, req=None):
        text = json.dumps(req or {"session": S}) + "\n" + "".join(json.dumps(a) + "\n" for a in answers)
        got = shell_access.read_request(io.BytesIO(text.encode()))
        return got, lambda: [json.loads(x) for x in out.getvalue().splitlines()]
    yield start
    shell_access._source = shell_access._token = None


class Server:
    """/v1/me takes only `good`; a refresh here is a bug."""

    def __init__(self, good):
        self.good, self.seen = good, []

    def __call__(self, method, url, body, headers):
        assert "/v1/auth/refresh" not in url
        tok = (headers.get("Authorization") or "").replace("Bearer ", "")
        self.seen.append(tok)
        return (200, json.dumps(ME).encode(), {}) if tok == self.good else (401, b"{}", {})


def step(srv, req):
    return server_step.run_step(req, "https://example.com", "1", lambda api, r: {"ok": True, "me": bool(server_step.get_json(api, "/v1/me"))}, http=srv)


def test_a_step_asks_once_and_again_after_a_401(shell):
    req, asked = shell({"access_token": "A1", "for": 800}, {"access_token": "A2", "for": 800})
    srv = Server("A2")
    out = step(srv, req)
    assert out == {"ok": True, "me": True}             # no session goes back
    assert srv.seen == ["A1", "A2"]
    assert asked() == [{"need": "access", "stale": False}, {"need": "access", "stale": True}]


@pytest.mark.parametrize("answer, want", [
    ({"offline": "no route"}, {"ok": False, "error": "offline", "offline": True}),
    ({"signed_in": False}, {"ok": False, "error": "not signed in", "signed_in": False}),
    ({"ended": True}, {"ok": False, "error": "not signed in", "signed_in": False, "ended": True}),
])
def test_no_token_is_said_in_the_step_s_own_words(shell, answer, want):
    req, _ = shell(answer)
    srv = Server("A1")
    assert step(srv, req) == want
    assert srv.seen == []


def test_a_server_error_of_the_refresh_keeps_its_code(shell):
    req, _ = shell({"answer": {"ok": False, "error": {"key": "x", "status": 503}}})
    assert step(Server("A1"), req)["code"] == 503


def test_a_shell_that_is_gone_is_offline(shell):
    req, _ = shell()
    assert step(Server("A1"), req)["offline"] is True


def test_a_token_past_its_time_is_asked_again_before_the_request(shell):
    req, asked = shell({"access_token": "A1", "for": 0}, {"access_token": "A2", "for": 800})
    api = call_sync.Api("https://example.com", req["session"], Server("A2"), "1")
    assert (api.token(), api.token(), api.token()) == ("A1", "A2", "A2")
    assert [a["stale"] for a in asked()] == [False, False]


def test_the_storage_worker_gets_the_next_token_from_the_shell(shell, tmp_path):
    req, asked = shell({"access_token": "A1", "for": 800}, {"access_token": "A2", "for": 800})
    api = call_sync.Api("https://example.com", req["session"], Server("A2"), "1")
    host = sx3_drive.Host(api, tmp_path, "acme", lambda e: None)
    assert api.token() == "A1"
    host.on_event({"event": "need_token"})
    assert json.loads(host.lines.get_nowait()) == {"op": "token", "token": "A2"}
    assert asked()[-1]["stale"] is True


def account(monkeypatch, good, calls):
    def call(self, method, path, body=None, token="", headers=None):
        calls.append((path, token))
        assert path != "/v1/auth/refresh"
        return (200, ME, {}) if token == good else (401, {}, {})
    monkeypatch.setattr(pn_account.Server, "call", call)


def test_the_account_ops_ask_the_shell(shell, monkeypatch, tmp_path):
    calls = []
    account(monkeypatch, "A2", calls)
    req, _ = shell({"access_token": "A1", "for": 800}, {"access_token": "A2", "for": 800})
    srv = pn_account.Server("https://example.com")
    s, r, early = pn_account.authed(srv, req["session"], 0.0, "GET", "/v1/me")
    assert early is None and r[0] == 200 and "refresh_token" not in s
    assert [t for _, t in calls] == ["A1", "A2"]


def test_status_offline_and_ended(shell, tmp_path):
    req, _ = shell({"offline": "x"}, {"ended": True})
    cache = pn_account.cache_path(tmp_path)
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text("{}", encoding="utf-8")
    run = lambda: pn_account.run({"op": "status", "session": S}, "https://example.com", {}, tmp_path, "1", 0.0)
    a = run()
    assert a["offline"] and a["signed_in"] and a["account"]["email"] == "mike@example.com" and cache.exists()
    assert run() == {"ok": True, "signed_in": False, "ended": True} and not cache.exists()


def test_the_refresh_op_is_the_only_one_that_spends_the_token(monkeypatch, tmp_path):
    answers = [(200, {"access_token": "A2", "refresh_token": "R2", "access_expires_in": 900}, {}), (401, {}, {}), (503, {}, {})]
    monkeypatch.setattr(pn_account.Server, "call", lambda self, m, p, body=None, **k: answers.pop(0))
    run = lambda: pn_account.run({"op": "refresh", "session": {"refresh_token": "R1", "email": "mike@example.com"}}, "https://example.com", {}, tmp_path, "1", 0.0)
    a = run()
    assert (a["session"]["refresh_token"], a["access_token"], a["for"], a["session"]["email"]) == ("R2", "A2", 840, "mike@example.com")
    assert run()["ended"] is True
    b = run()
    assert b["ok"] is False and not b.get("ended") and b["error"]["status"] == 503

    def off(*a, **k):
        raise pn_account.Offline("no route")
    monkeypatch.setattr(pn_account.Server, "call", off)
    assert run() == {"ok": False, "offline": "no route"}


def test_analytics_waits_for_a_sign_in_when_the_session_moved_on(shell):
    req, _ = shell({"signed_in": False})
    a = analytics._Account("https://example.com", "1", req["session"], 0.0)
    assert a.signed_in() and a.post({}) == 0
    assert not a.signed_in() and not a.ended


def test_notion_asks_the_shell(shell):
    req, _ = shell({"access_token": "A1", "for": 800}, {"ended": True})
    srv = pn_account.Server("https://example.com")
    assert notion_link._access(srv, req["session"], 0.0)[0] == "A1"
    assert notion_link._access(srv, req["session"], 0.0, stale=True) == (None, {"ended": True})


def test_a_request_over_several_lines_and_an_empty_one():
    assert shell_access.read_request(io.StringIO('{\n "a": 1\n}\n')) == {"a": 1}
    assert shell_access.read_request(io.StringIO("")) == {}
    with pytest.raises(ValueError):
        shell_access.read_request(io.StringIO("nope"))
    shell_access._source = None

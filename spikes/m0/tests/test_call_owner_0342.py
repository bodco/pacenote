"""0.34.2: a call is synced only by the account it belongs to (call_sync, the Windows twin of CallOwner.swift).

The server keeps a call per owner and client call id. A second account on the same computer used to send the first
one's calls again as its own. Fake server, no network. Example people: Mike and Emily.
"""
import json

import pytest

from livetips_m0 import call_sync as S
from test_call_sync_w15 import API, NOW, PERSONAL, PROJECT, SESSION, USER, Fake, call, sync  # noqa: F401 (call: a fixture)

EMILY = "cccccccc-cccc-cccc-cccc-cccccccccccc"


class Server(Fake):
    """Knows who is signed in and whose the call is: another account gets 404 for it, as on the server."""

    def __init__(self, user=USER, owner=None):
        super().__init__()
        self.user, self.owner, self.get_status = user, owner, 200

    def __call__(self, method, url, body, headers):
        path = url[len(API):]
        if path == "/v1/me":
            self.requests.append({"method": method, "path": path, "body": body, "headers": dict(headers)})
            return 200, json.dumps({"user": {"id": self.user, "email": "x@example.com", "name": "X"},
                                    "organizations": [{"id": PERSONAL, "kind": "personal", "name": "X"}],
                                    "default_org_id": PERSONAL}).encode(), {}
        if method == "GET" and path.startswith("/v1/calls/"):
            self.requests.append({"method": method, "path": path, "body": body, "headers": dict(headers)})
            if self.get_status != 200:
                return self.get_status, b"{}", {}
            return (200, json.dumps({"id": "call-1", "owner_id": self.owner}).encode(), {}) if self.owner else (404, b"{}", {})
        code, d, h = super().__call__(method, url, body, headers)
        if method == "PUT" and path.count("/") == 4 and self.owner and not S.same_account(self.owner, self.user):
            return 404, b'{"title":"not found"}', {}
        return code, d, h


def sync_as(t, server, tmp_path):
    s = dict(SESSION, email="x@example.com", user_id=server.user.replace("-", ""))
    return S.sync_call(str(t), dict(PROJECT), s, API, http=server, data=tmp_path / "data", device="pc123456", now=NOW)


def legacy(t):
    """The state as a build before 0.34.2 left it: no owner."""
    p = S.state_path(str(t))
    st = json.loads(p.read_text(encoding="utf-8"))
    st.pop("ownerID", None)
    p.write_text(json.dumps(st), encoding="utf-8")


def test_another_account_never_sends_the_call(call, tmp_path):
    assert sync(call, Fake(), tmp_path)["state"]["ownerID"] == USER
    before = S.state_path(str(call)).read_bytes()
    from livetips_m0 import call_lists
    call_lists.notes_path(call).write_text("## Meeting notes\n\n### TL;DR\nChanged\n", encoding="utf-8")
    emily = Server(EMILY, owner=USER)
    for _ in range(2):              # the old code forgot the server copy on the first try and made a new call on the second
        r = sync_as(call, emily, tmp_path)
        assert r["outcome"] == "other_account" and r["ok"] is False and r["status"]["kind"] == "failed"
    assert emily.puts() == [] and S.state_path(str(call)).read_bytes() == before


def test_a_state_from_before_asks_the_server_and_keeps_the_owner(call, tmp_path):
    sync(call, Fake(), tmp_path)
    legacy(call)
    emily = Server(EMILY, owner=USER)
    assert sync_as(call, emily, tmp_path)["outcome"] == "other_account" and emily.puts() == []
    assert S.load_state(S.state_path(str(call)))["ownerID"] == USER
    mike = Server(USER, owner=USER)
    assert sync_as(call, mike, tmp_path)["ok"] and not [r for r in mike.requests if r["method"] == "GET" and "/calls/" in r["path"]]


def test_the_owner_goes_on_from_a_state_from_before(call, tmp_path):
    sync(call, Fake(), tmp_path)
    legacy(call)
    mike = Server(USER, owner="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")      # the server writes the id with dashes
    r = sync_as(call, mike, tmp_path)
    assert r["ok"] and mike.puts() == [] and S.same_account(r["state"]["ownerID"], USER)


@pytest.mark.parametrize("code", [500, 503, 429])
def test_an_answer_that_does_not_tell_waits(call, tmp_path, code):
    sync(call, Fake(), tmp_path)
    legacy(call)
    s = Server(EMILY, owner=USER)
    s.get_status = code
    r = sync_as(call, s, tmp_path)
    assert r["outcome"] == "owner_later" and not r["ok"] and s.puts() == []
    assert S.load_state(S.state_path(str(call)))["ownerID"] == ""


def test_remove_is_refused_for_another_accounts_call(call, tmp_path):
    sync(call, Fake(), tmp_path)
    s = Server(EMILY, owner=USER)
    r = S.remove_call(str(call), dict(SESSION, user_id=EMILY), API, http=s, now=NOW)
    assert r["error"] == "other_account" and not [x for x in s.requests if x["method"] == "DELETE"]


def test_the_text_is_the_macs():
    from pathlib import Path
    en = json.loads((Path(__file__).resolve().parents[3] / "app/Resources/i18n/en.json").read_text(encoding="utf-8"))
    assert S.TEXTS["owner_other"] == en["sync.owner.other"]


def test_the_call_keeps_who_ended_it_when_the_sync_does_not_get_through(call, tmp_path):
    """Mike's call ends while the server fails; Emily signs in and presses Sync now: it is still Mike's."""
    mike = Server(USER)
    real = mike.__call__
    down = lambda method, url, body, headers: real(method, url, body, headers) if url.endswith("/v1/me") else (503, b"{}", {})  # noqa: E731
    s = dict(SESSION, user_id=USER)
    S.sync_call(str(call), dict(PROJECT), s, API, http=down, data=tmp_path / "data", device="pc123456", now=NOW, meta={"kind": "client"})
    assert S.same_account(S.load_state(S.state_path(str(call)))["ownerID"], USER)
    emily = Server(EMILY)
    assert sync_as(call, emily, tmp_path)["outcome"] == "other_account" and emily.puts() == []

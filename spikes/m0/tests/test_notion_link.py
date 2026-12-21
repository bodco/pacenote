"""livetips_m0.notion_link: Connect with Notion through the Pacenote server and the pasted key (parity F2, C8)."""
import json
import threading
import urllib.parse
import urllib.request

from livetips_m0 import notion_link as nl

PAIR = {"access_token": "ntn_access_1", "refresh_token": "nrt_1", "workspace_id": "ws1", "workspace_name": "Acme",
        "bot_id": "b1"}
SESSION = {"refresh_token": "pnr_1", "email": "mike@example.com"}


class FakeServer:
    """The Pacenote server: auth refresh (rotates the session), Notion start, claim and refresh."""

    def __init__(self, start=200, claim=200, refresh=(200, None)):
        self.calls, self.start, self.claim, self.refresh = [], start, claim, refresh
        self.port = None

    def call(self, method, path, body=None, token="", headers=None):
        self.calls.append((path, body, token))
        if path == "/v1/auth/refresh":
            return 200, {"access_token": "pna_x", "refresh_token": "pnr_2", "expires_in": 900}, {}
        assert token == "pna_x", "every Notion route goes with the fresh Pacenote access token"
        if path == nl.START:
            self.port = body["port"]
            return self.start, ({"authorize_url": "https://api.notion.com/v1/oauth/authorize?x=1"} if self.start == 200 else {}), {}
        if path == nl.CLAIM:
            return self.claim, (PAIR if self.claim == 200 else {}), {}
        if path == nl.REFRESH:
            st, o = self.refresh
            return st, (o if o is not None else dict(PAIR, access_token="ntn_access_2", refresh_token="nrt_2")), {}
        raise AssertionError(path)


class FakeNotion:
    def __init__(self, root_found=None, under=None, me_status=200):
        self.calls, self.root_found, self.under, self.me_status = [], root_found, under or {}, me_status

    def __call__(self, method, path, token, body=None):
        self.calls.append((method, path, token, body))
        if path == "/users/me":
            if self.me_status != 200:
                raise nl.NotionError(self.me_status)
            return {"bot": {"workspace_name": "Acme"}}
        if path == "/search":
            if (body.get("filter") or {}).get("value") == "data_source":
                return {"results": [{"id": "ds9", "title": [{"plain_text": "Calls"}]}], "has_more": False}
            res = [{"object": "page", "id": self.root_found, "parent": {"type": "workspace"},
                    "properties": {"title": {"type": "title", "title": [{"plain_text": "Pacenote"}]}}}] if self.root_found else []
            return {"results": res}
        if path == "/pages":
            return {"id": "root-new"}
        if path.startswith("/blocks/"):
            return {"results": [{"type": "child_database", "id": i, "child_database": {"title": t}} for t, i in self.under.items()]}
        if path.startswith("/databases/"):
            return {"data_sources": [{"id": "ds-existing"}]}
        if path == "/databases":
            assert body["parent"]["page_id"] in ("root-new", "root-old")
            assert set(body["initial_data_source"]["properties"]) == {"Meeting Name", "Date", "Summary", "Project"}
            return {"data_sources": [{"id": "ds-made"}]}
        if path.startswith("/pages/"):
            return {"id": path.rsplit("/", 1)[1]}
        raise AssertionError(path)


def test_loopback_answers_and_only_notion_pages_open():
    assert nl.loopback("/notion?handoff=" + "h" * 30) == ("handoff", "h" * 30)
    assert nl.loopback("/notion?error=access_denied") == ("denied", "")
    assert nl.loopback("/notion?error=exchange_failed") == ("failed", "exchange_failed")
    assert nl.loopback("/favicon.ico")[0] == "bad" and nl.loopback("/notion?handoff=short")[0] == "bad"
    assert nl.authorize_url({"authorize_url": "https://api.notion.com/v1/oauth/authorize?a=1"})
    assert nl.authorize_url({"authorize_url": "http://api.notion.com/x"}) is None
    assert nl.authorize_url({"authorize_url": "https://evil.example.com/notion.com"}) is None


def test_record_keeps_the_root_of_the_same_workspace_only():
    old = {"workspace_id": "ws1", "root_page_id": "r1", "connected": "2026-12-01T00:00:00Z"}
    r = nl.record_from(PAIR, old)
    assert r["root_page_id"] == "r1" and r["connected"] == old["connected"]
    assert "root_page_id" not in nl.record_from(dict(PAIR, workspace_id="ws2"), old)
    assert nl.record_from({"access_token": "a"}) is None
    assert nl.reconnect_needed(409, {"type": "https://pacenote/notion_reconnect"})
    assert not nl.reconnect_needed(400, {"type": "notion_reconnect"})


def test_keys_are_checked_by_shape():
    assert nl.clean_key('  "ntn_' + "a" * 30 + '" ') == "ntn_" + "a" * 30
    assert nl.clean_key("hello") is None and nl.clean_key("ntn_ab cd") is None


def test_setup_makes_root_and_meetings_once_and_reuses_what_is_there():
    n = FakeNotion()
    out = nl.setup("t", None, call=n)
    assert out == {"root": "root-new", "meetings_db": "ds-made", "meetings_name": "Meetings", "made": True}
    n = FakeNotion(root_found="root-old", under={"Meetings": "db1"})
    out = nl.setup("t", None, call=n)
    assert out["root"] == "root-old" and out["meetings_db"] == "ds-existing" and not out["made"]
    assert not any(c[1] in ("/pages", "/databases") for c in n.calls)
    # a database already chosen is never replaced
    out = nl.setup("t", "root-old", meetings_db="chosen", call=FakeNotion())
    assert out["meetings_db"] == "chosen"


def _browser(srv, path):
    def go():
        for _ in range(200):
            if srv.port:
                break
            threading.Event().wait(0.02)
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{srv.port}{path}", timeout=5).read()
        except Exception:
            pass
    t = threading.Thread(target=go, daemon=True)
    t.start()
    return t


def test_connect_end_to_end_through_the_loopback():
    srv, n, said = FakeServer(), FakeNotion(), []
    t = _browser(srv, "/notion?" + urllib.parse.urlencode({"handoff": "sealed-" + "x" * 30}))
    out = nl.connect({"session": SESSION}, srv, said.append, wait=10, call=n)
    t.join(2)
    assert said == [{"open": "https://api.notion.com/v1/oauth/authorize?x=1"}]
    assert out["ok"] and out["workspace"] == "Acme" and out["meetings_db"] == "ds-made"
    assert out["record"]["access_token"] == "ntn_access_1" and out["record"]["root_page_id"] == "root-new"
    assert out["session"]["refresh_token"] == "pnr_2", "the rotated Pacenote session goes back to the shell"
    assert [c[0] for c in srv.calls] == ["/v1/auth/refresh", nl.START, nl.CLAIM]
    assert srv.calls[2][1] == {"handoff": "sealed-" + "x" * 30}


def test_connect_failures_name_the_reason():
    assert nl.connect({}, FakeServer(), print)["error"] == "sign_in"
    assert nl.connect({"session": SESSION}, FakeServer(start=503), print)["error"] == "server_off"
    srv = FakeServer()
    t = _browser(srv, "/notion?error=access_denied")
    assert nl.connect({"session": SESSION}, srv, lambda o: None, wait=10, call=FakeNotion())["error"] == "denied"
    t.join(2)
    out = nl.connect({"session": SESSION}, FakeServer(), lambda o: None, wait=0.3, call=FakeNotion())
    assert out["error"] == "timeout" and out["session"]["refresh_token"] == "pnr_2"


def test_token_checks_refreshes_and_falls_back_to_the_pasted_key():
    rec = nl.record_from(PAIR)
    out = nl.token({"record": rec}, FakeServer(), call=FakeNotion())
    assert out == {"ok": True, "token": "ntn_access_1", "source": "oauth"}
    out = nl.token({"record": rec, "session": SESSION}, FakeServer(), call=FakeNotion(me_status=401))
    assert out["ok"] and out["token"] == "ntn_access_2" and out["record"]["refresh_token"] == "nrt_2"
    assert out["session"]["refresh_token"] == "pnr_2"
    out = nl.token({"record": rec, "session": SESSION}, FakeServer(refresh=(409, {"type": "x/notion_reconnect"})),
                   call=FakeNotion(me_status=401))
    assert out["error"] == "reconnect"
    key = "ntn_" + "k" * 30
    assert nl.token({"manual": key}, FakeServer())["token"] == key
    assert nl.token({}, FakeServer())["error"] == "not_connected"


def test_key_check_and_database_list():
    assert nl.check_key("t", call=FakeNotion()) == {"ok": True, "workspace": "Acme"}
    assert nl.check_key("t", call=FakeNotion(me_status=401))["error"] == "bad_key"
    assert nl.databases("t", call=FakeNotion()) == {"ok": True, "databases": [{"id": "ds9", "title": "Calls"}]}


def test_the_answer_never_prints_the_pasted_key(capsys, monkeypatch):
    import io
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"token": "nope"})))
    assert nl.main(["key"]) == 0
    assert json.loads(capsys.readouterr().out) == {"ok": False, "error": "bad_format"}

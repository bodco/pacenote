"""G8 QA: a read-only look at what the Pacenote server still keeps of a project (op `server_objects` of sx3_drive).

Delete everywhere claims every object of the call is gone on the server; nothing on Windows could show that. The op
lists the project's live objects (GET /v1/objects, which never lists a deleted one) and groups those of the calls named
by their file name. It only reads: no POST of an unregistered project (it says `not_on_server`), no other method, and
the answer has object id prefixes, kinds and counts, never a token, a key or another call's file name. Example: Mike.
"""
import json
from urllib.parse import parse_qs, urlparse

import pytest

from livetips_m0 import call_sync as CS
from livetips_m0 import sx3_drive as D

B = "2026-12-23-1100-delete-test-b"
A = "2026-12-23-1000-delete-test-a"


class Api:
    def __init__(self, pages):
        self.pages, self.seen = pages, []

    def call(self, method, path, body=None, **kw):
        self.seen.append((method, path))
        assert method == "GET", (method, path)
        q = parse_qs(urlparse(path).query)
        assert q["project_id"] == ["sid-1"] and q["current_only"] == ["false"]
        page = self.pages[int((q.get("cursor") or ["0"])[0])]
        return 200, json.dumps(page).encode()


def obj(i, rel, kind="transcript", call=None):
    return {"object_id": "%08d-aaaa-bbbb" % i, "kind": kind, "rel_path": rel, "call_id": call, "current": True,
            "hmac_plain": "secret-ish", "wrapped_key": "never"}


def test_the_objects_of_the_calls_named_and_a_count_of_the_rest(monkeypatch):
    pages = [{"items": [obj(1, f"live/2026-12-23-delete-test-a/{A}.app.work.zip", "work_archive"),
                        obj(2, f"live/x/{A}.app.md")], "next_cursor": "1"},
             {"items": [obj(3, "live/2026-12-24-other/2026-12-24-0900-other.app.md"), obj(4, "notes/plan.md", "project_file")],
              "next_cursor": None}]
    api = Api(pages)
    monkeypatch.setattr(D, "context", lambda a, d, slug, register=True: (assert_no_register(register), {}, "", "sid-1"))
    out = D.step(api, {"op": "server_objects", "slug": "pn-qa-delete", "args": {"calls": [A, B]}}, "https://x")
    assert out["ok"] and out["objects"] == 4 and out["others"] == 2
    assert out["calls"][A] == [{"id": "00000001", "kind": "work_archive"}, {"id": "00000002", "kind": "transcript"}]
    assert out["calls"][B] == []
    text = json.dumps(out)
    assert "other.app.md" not in text and "plan.md" not in text and "secret" not in text and "never" not in text
    assert all(m == "GET" for m, _ in api.seen)


def assert_no_register(register):
    assert register is False, "the check must never register the project on the server"


def test_a_project_the_server_does_not_know_asks_nothing_more(monkeypatch):
    api = Api([])
    monkeypatch.setattr(D, "context", lambda a, d, slug, register=True: ({}, {}, "", ""))
    assert D.step(api, {"op": "server_objects", "slug": "x", "args": {"calls": [B]}}, "https://x") == \
        {"ok": False, "error": "not_on_server"}
    assert api.seen == []


def test_without_names_every_call_that_still_has_objects_is_listed(monkeypatch):
    pages = [{"items": [obj(1, f"live/2026-12-23-delete-test-a/{A}.app.work.zip", "work_archive"),
                        obj(2, f"live/x/{A}.app.notes.md", "notes"), obj(3, "notes/plan.md", "project_file")], "next_cursor": None}]
    monkeypatch.setattr(D, "context", lambda a, d, slug, register=True: ({}, {}, "", "sid-1"))
    out = D.step(Api(pages), {"op": "server_objects", "slug": "x", "args": {}}, "https://x")
    assert out["ok"] and list(out["calls"]) == [A] and len(out["calls"][A]) == 2 and out["others"] == 1


def test_bad_call_names_are_refused(monkeypatch):
    monkeypatch.setattr(D, "context", lambda a, d, slug, register=True: ({}, {}, "", "sid-1"))
    out = D.step(Api([]), {"op": "server_objects", "slug": "x", "args": {"calls": ["../etc", ""]}}, "https://x")
    assert out == {"ok": False, "error": "bad_calls"}


def test_the_project_id_is_never_registered_by_a_read(tmp_path):
    class Post:
        session = {"email": "mike@example.com"}

        def call(self, *a, **k):
            raise AssertionError("no request")
    c = CS.Ctx("", {"slug": "orbit", "name": "Orbit"}, Post(), tmp_path, "abcdef12", "", "", "", True, 0.0)
    assert CS.project_id(c, "", True, register=False) == ""

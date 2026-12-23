"""G8 (Windows, M2 server only): an own call whose files left this PC after a verified upload stays in the list, the
list is rebuilt from the server when the index is lost, and the call's text comes back from the server for its page.
Against the in-memory fake server of the SX3 engine tests: synthetic data, no network, no key."""
import json

import pytest

import test_workspace_m2_g8 as T
from fake_objects_server import TOKEN
from livetips_m0 import call_history as CH
from livetips_m0 import call_sync as CS
from livetips_m0 import m2_calls as M
from livetips_m0 import workspace_m2 as W
from livetips_m0.sx3 import api as A
from livetips_m0.sx3.transfer import RetryPolicy, Transfer


class Api:
    """The core's server API (call -> (status, body)) over the fake; `down` is no network, `status` a refusal."""

    def __init__(self, fake, down=False, status=None):
        self.fake, self.down, self.status, self.paths = fake, down, status, []

    def call(self, method, path, body=None, headers=None):
        self.paths.append((method, path))
        if self.down:
            raise CS.Offline("no network")
        if self.status:
            return self.status, b'{"error":"nope"}'
        r = self.fake.request(method, self.fake.api + path, headers={"Authorization": "Bearer " + TOKEN, "Pacenote-Problems": "2"}, body=body)
        return r.status, r.body


def fetch_of(fake):
    """The real download (purpose `open`) over the fake, as remote_open.core_fetch does over the network."""
    def fetch(items, st):
        class Mem(dict):
            def update(self, k, **f):
                self.setdefault(k, {}).update(f)
        sapi = A.SX3Api(fake.api, fake, lambda: TOKEN)
        tr = Transfer(sapi, Mem(), retry=RetryPolicy(attempts=1, base_delay=0, max_delay=0))
        out = []
        for it in items:
            o = tr.download(it["id"], st, it["file"], purpose="open")
            out.append({"id": it["id"], "ok": o.state == "downloaded", "reason": o.reason})
        return out
    return fetch


@pytest.fixture
def gone(tmp_path, monkeypatch):
    """A call recorded, synced, uploaded, read back by the server and removed from this PC."""
    data, fake, s = T.setup(tmp_path)
    md = T.record(data, fake)
    W.register(data, md, 0)
    W.known(data)                                    # the after-call pass: the index learns the server call id
    T.a_pass(data, s)
    fake.verify_all()
    T.a_pass(data, s)
    assert not md.exists()
    monkeypatch.setattr(M, "server_project", lambda api, d, slug: T.PID)
    return data, fake, md


def removed(data):
    return {r["id"]: r for r in W.read_index(data)["calls"].values() if r.get("removed")}


def test_a_removed_call_stays_in_the_index_with_its_server_call(gone):
    data, fake, md = gone
    row = removed(data)[md.name]
    assert row["slug"] == "orbit" and row["title"] == "Weekly sync" and row["date"] == "2026-12-23"
    on_server = {o.get("call_id") for o in fake.objects.values() if (o.get("rel_path") or "").endswith(md.name)}
    assert row["call"] and on_server == {row["call"]}


def test_a_lost_or_broken_index_is_rebuilt_from_the_server(gone):
    data, fake, md = gone
    call = removed(data)[md.name]["call"]
    for broken in (None, "{not json"):
        p = data / "state" / W.INDEX
        if broken is None:
            p.unlink()
        else:
            p.write_text(broken, encoding="utf-8")
        assert removed(data) == {}
        r = M.step(Api(fake), {"op": "rebuild", "args": {"slug": "orbit"}}, "https://api", data=data)
        assert r == {"ok": True, "down": False, "added": 1}
        row = removed(data)[md.name]
        assert row["call"] == call and row["slug"] == "orbit"
    again = M.step(Api(fake), {"op": "rebuild", "args": {"slug": "orbit"}}, "https://api", data=data)
    assert again["added"] == 0                                     # a second rebuild adds nothing twice


def test_a_rebuild_without_network_or_refused_changes_nothing(gone):
    data, fake, md = gone
    before = (data / "state" / W.INDEX).read_bytes()
    assert M.step(Api(fake, down=True), {"op": "rebuild", "args": {"slug": "orbit"}}, "https://api", data=data) == {"ok": True, "down": True}
    r = M.step(Api(fake, status=403), {"op": "rebuild", "args": {"slug": "orbit"}}, "https://api", data=data)
    assert r["ok"] is False and r["code"] == 403
    assert (data / "state" / W.INDEX).read_bytes() == before


def test_a_call_still_on_this_pc_is_not_marked_removed_by_a_rebuild(tmp_path, monkeypatch):
    data, fake, s = T.setup(tmp_path)
    md = T.record(data, fake)
    W.register(data, md, 0)
    fake.verify_later = True
    T.a_pass(data, s)                                              # uploaded, not read back yet: it stays here
    (data / "state" / W.INDEX).unlink()
    monkeypatch.setattr(M, "server_project", lambda api, d, slug: T.PID)
    assert M.rebuild(Api(fake), data, "orbit")["added"] == 1
    assert md.exists() and removed(data) == {}


def test_open_brings_the_text_back_as_downloaded(gone):
    data, fake, md = gone
    r = M.step(Api(fake), {"op": "open", "args": {"slug": "orbit", "id": md.name, "session": "own"}}, "https://api", data=data,
               fetch=fetch_of(fake))
    assert r["ok"] and not r["down"]
    p = (data / "workspace" / ".open").joinpath(*r["path"].replace("\\", "/").split("/.open/")[1].split("/"))
    assert p.read_bytes().startswith(b"# Live transcript: Weekly sync")
    assert (p.parent / (T.STEM + ".notes.md")).read_bytes() == b"# Notes\n"       # the page's notes are next to it
    assert not any(n.endswith(".mp4") for n in (x.name for x in p.parent.iterdir()))  # the recording is not fetched
    e = T.entries(data)
    assert all(v["state"] == "downloaded" for k, v in e.items() if k.startswith(".open/"))
    # the wiped call's own index row stays removed: opening is a copy for reading, not the call coming back
    assert md.name in removed(data) and not md.exists()


def test_open_without_network_or_refused_leaves_nothing(gone):
    data, fake, md = gone
    for api in (Api(fake, down=True), Api(fake, status=503)):
        r = M.step(api, {"op": "open", "args": {"slug": "orbit", "id": md.name, "session": "own"}}, "https://api", data=data,
                   fetch=fetch_of(fake))
        assert r.get("down") is True
    assert not (data / "workspace" / ".open").exists() or not any((data / "workspace" / ".open").rglob("*.md"))
    r = M.step(Api(fake, status=403), {"op": "open", "args": {"slug": "orbit", "id": md.name, "session": "own"}}, "https://api",
               data=data, fetch=fetch_of(fake))
    assert r["ok"] is False and r["code"] == 403


def test_open_refuses_names_that_are_not_a_transcript(gone):
    data, fake, md = gone
    for bad in ("../x.md", "a\\b.md", md.name.replace(".md", ".json"), ""):
        r = M.step(Api(fake), {"op": "open", "args": {"slug": "orbit", "id": bad, "session": "own"}}, "https://api", data=data)
        assert r == {"ok": False, "error": "bad_id"}
    r = M.step(Api(fake), {"op": "open", "args": {"slug": "orbit", "id": md.name, "session": "../s"}}, "https://api", data=data)
    assert r["error"] == "bad_id"
    r = M.step(Api(fake), {"op": "open", "args": {"slug": "nope", "id": md.name, "session": "own"}}, "https://api", data=data)
    assert r["error"] == "unknown_project"


def test_open_of_a_call_the_server_does_not_have(gone):
    data, fake, md = gone
    r = M.step(Api(fake), {"op": "open", "args": {"slug": "orbit", "id": "2026-12-01-0900-other.app.md", "session": "own"}},
               "https://api", data=data, fetch=fetch_of(fake))
    assert r == {"ok": False, "error": "not_on_server"}


def test_search_reads_the_workspace_of_the_project(tmp_path):
    data, fake, s = T.setup(tmp_path)
    md = T.record(data, fake)
    hits = CH.search(tmp_path / "proj", "hello", also=[W.project_dir(data, {"slug": "orbit"})])["hits"]
    assert [h["id"] for h in hits] == [md.name]
    assert CH.search(tmp_path / "proj", "hello")["hits"] == []

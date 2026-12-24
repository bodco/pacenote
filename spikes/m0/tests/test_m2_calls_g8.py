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
        assert (r["ok"], r["down"], r["added"], r["transcripts"]) == (True, False, 1, 1)
        row = removed(data)[md.name]
        assert row["call"] == call and row["slug"] == "orbit"
    again = M.step(Api(fake), {"op": "rebuild", "args": {"slug": "orbit"}}, "https://api", data=data)
    assert again["added"] == 0                                     # a second rebuild adds nothing twice


def test_a_rebuild_without_network_or_refused_changes_nothing(gone):
    data, fake, md = gone
    before = (data / "state" / W.INDEX).read_bytes()
    assert M.step(Api(fake, down=True), {"op": "rebuild", "args": {"slug": "orbit"}}, "https://api", data=data) == \
        {"ok": True, "down": True, "stage": "list"}
    r = M.step(Api(fake, status=403), {"op": "rebuild", "args": {"slug": "orbit"}}, "https://api", data=data)
    assert r["ok"] is False and r["code"] == 403 and r["stage"] == "list"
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
    assert (p.parent / (T.STEM + ".app.notes.md")).read_bytes() == b"# Notes\n"       # the page's notes are next to it
    assert not any(n.endswith(".mp4") for n in (x.name for x in p.parent.iterdir()))  # the recording is not fetched
    e = T.entries(data)
    assert all(v["state"] == "downloaded" for k, v in e.items() if k.startswith(".open/"))
    # the wiped call's own index row stays removed: opening is a copy for reading, not the call coming back
    assert md.name in removed(data) and not md.exists()


def test_a_rebuilt_row_gets_its_title_when_the_call_is_opened(gone):
    data, fake, md = gone
    idx = data / "state" / "m2-calls.json"
    doc = json.loads(idx.read_text(encoding="utf-8"))
    for row in doc["calls"].values():
        row["title"] = ""                                             # as the rebuild adds it (QA live: "m2 call 1")
    idx.write_text(json.dumps(doc), encoding="utf-8")
    r = M.step(Api(fake), {"op": "open", "args": {"slug": "orbit", "id": md.name, "session": "own"}}, "https://api", data=data,
               fetch=fetch_of(fake))
    assert r["ok"]
    rows = json.loads(idx.read_text(encoding="utf-8"))["calls"].values()
    assert [x["title"] for x in rows if x["id"] == md.name] == ["Weekly sync"]
    assert [x["notes"] for x in rows if x["id"] == md.name] == [True]      # QA live: Home's tag follows the notes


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
        assert r == {"ok": False, "error": "bad_id", "stage": "open"}
    r = M.step(Api(fake), {"op": "open", "args": {"slug": "orbit", "id": md.name, "session": "../s"}}, "https://api", data=data)
    assert r["error"] == "bad_id"
    r = M.step(Api(fake), {"op": "open", "args": {"slug": "nope", "id": md.name, "session": "own"}}, "https://api", data=data)
    assert r["error"] == "unknown_project"


def test_open_of_a_call_the_server_does_not_have(gone):
    data, fake, md = gone
    r = M.step(Api(fake), {"op": "open", "args": {"slug": "orbit", "id": "2026-12-01-0900-other.app.md", "session": "own"}},
               "https://api", data=data, fetch=fetch_of(fake))
    assert r == {"ok": False, "error": "not_on_server", "stage": "index", "row": False}


# ---- QA of 7736983c: both ops failed on the live server and nothing said where ---------------------------------

def test_every_failure_names_its_stage_with_codes_and_counts_only(gone, monkeypatch):
    from livetips_m0 import server_step as SS
    data, fake, md = gone
    req = {"op": "open", "args": {"slug": "orbit", "id": md.name, "session": "own"}}

    def refused(api, d, slug):
        raise SS.StepError(403, "Forbidden")
    monkeypatch.setattr(M, "server_project", refused)
    for op in ("open", "rebuild"):
        r = M.step(Api(fake), {**req, "op": op}, "https://api", data=data)
        assert (r["ok"], r["stage"], r["code"]) == (False, "context", 403)
    monkeypatch.setattr(M, "server_project", lambda api, d, slug: "")
    assert M.step(Api(fake), req, "https://api", data=data)["error"] == "no_project_id"
    monkeypatch.setattr(M, "server_project", lambda api, d, slug: T.PID)
    class NoPaths(Api):                                          # the server cannot read the paths back
        def call(self, method, path, body=None, headers=None):
            code, b = super().call(method, path, body, headers)
            if method == "GET" and path.startswith("/v1/objects?"):
                o = json.loads(b)
                for it in o.get("items") or []:
                    it["rel_path"] = None
                b = json.dumps(o).encode()
            return code, b
    r = M.step(NoPaths(fake), req, "https://api", data=data, fetch=fetch_of(fake))
    assert r["stage"] == "pick" and r["objects"] >= 2 and r["named"] == 0 and "rel_path" not in str(r)


def test_open_names_the_reasons_of_a_failed_download(gone):
    data, fake, md = gone
    r = M.step(Api(fake), {"op": "open", "args": {"slug": "orbit", "id": md.name, "session": "own"}}, "https://api", data=data,
               fetch=lambda items, st: [{"id": it["id"], "ok": False, "reason": "http_403"} for it in items])
    assert (r["ok"], r["stage"], r["reasons"]) == (False, "fetch", ["http_403"])


def test_a_rebuild_against_the_server_runs_the_real_context(gone, monkeypatch):
    """The fixture stubs server_project; here the project id comes from GET /v1/me and this PC's project ids, as on the
    live server, so a key that does not match what the upload registered would show."""
    data, fake, md = gone
    monkeypatch.undo()
    from livetips_m0 import call_sync as CS2
    p = next(x for x in __import__("livetips_m0.projects", fromlist=["Registry"]).Registry(data).projects if x["slug"] == "orbit")
    session = {"email": "mike@example.invalid", "access": "shell"}

    class Me(Api):
        session = None

    api = Me(fake)
    api.session = session
    c = CS2.Ctx("", p, api, data, CS2.device_key(data), "", "", "", True, 0.0)
    ids = CS2._read_project_ids(data)
    ids[CS2.project_key("mike@example.invalid", "", True, p["slug"], "")] = T.PID
    CS2._write_project_ids(data, ids)
    (data / "state" / W.INDEX).unlink()
    r = M.step(api, {"op": "rebuild", "args": {"slug": "orbit"}}, "https://api", data=data)
    assert r["ok"] and r["added"] == 1 and r["transcripts"] == 1, r


def test_search_reads_the_workspace_of_the_project(tmp_path):
    data, fake, s = T.setup(tmp_path)
    md = T.record(data, fake)
    hits = CH.search(tmp_path / "proj", "hello", also=[W.project_dir(data, {"slug": "orbit"})])["hits"]
    assert [h["id"] for h in hits] == [md.name]
    assert CH.search(tmp_path / "proj", "hello")["hits"] == []


# ---- QA live (53ddc1eb): a deleted call stayed in the list ---------------------------------------------------------

def _row(data, slug, name, removed, call="c-1"):
    doc = W.read_index(data)
    doc["calls"][f"{slug}/live/x/{name}"] = {"slug": slug, "id": name, "title": "T", "date": name[:10], "removed": removed, "call": call}
    W.write_index(data, doc)


def test_a_deleted_call_leaves_the_list_and_another_project_keeps_its_own(tmp_path):
    n = "2026-12-23-2341-call-a.app.md"
    _row(tmp_path, "one", n, "2026-12-24T08:00:00Z")
    _row(tmp_path, "two", n, "2026-12-24T08:00:00Z")
    assert W.forget_call(tmp_path, "one", n) and not W.forget_call(tmp_path, "one", n)
    assert [r["slug"] for r in W.read_index(tmp_path)["calls"].values()] == ["two"]


def test_the_rebuild_drops_only_what_the_server_no_longer_has(tmp_path):
    old, now = "2026-12-24T08:00:00Z", "2026-12-24T09:00:00Z"
    _row(tmp_path, "one", "2026-12-23-1000-gone.app.md", old, "c-gone")
    _row(tmp_path, "one", "2026-12-23-1100-there.app.md", old, "c-there")
    _row(tmp_path, "one", "2026-12-23-1200-unreadable-path.app.md", old, "c-nopath")
    _row(tmp_path, "one", "2026-12-23-1300-just-left.app.md", now, "c-new")
    _row(tmp_path, "one", "2026-12-23-1400-on-this-pc.app.md", None, "c-here")
    _row(tmp_path, "two", "2026-12-23-1500-other.app.md", old, "c-other")
    items = [{"rel_path": "live/x/2026-12-23-1100-there.app.md", "call_id": "c-there"}, {"rel_path": None, "call_id": "c-nopath"}]
    assert M.prune(tmp_path, "one", items, M.transcript_rows(items), now) == 1
    assert not any("gone" in k for k in W.read_index(tmp_path)["calls"]) and len(W.read_index(tmp_path)["calls"]) == 5


def test_a_listing_cut_at_the_page_limit_is_not_whole(monkeypatch):
    class Pages:
        def call(self, method, path, body=None, headers=None):
            return 200, json.dumps({"items": [], "next_cursor": "more"}).encode()
    monkeypatch.setattr(M, "MAX_PAGES", 2)
    r = M.server_objects(Pages(), "11111111-1111-4111-8111-111111111111")
    assert r["ok"] and r["whole"] is False

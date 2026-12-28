"""The pull (C10): changes made on the phone or by a colleague show on this computer. A fake server keeps the items and the
phone's notes the way calls.py and pwa_write.py do (server 0.25.1)."""
import json
import os
import stat
import uuid
from pathlib import Path

import pytest

from livetips_m0 import call_layout, call_lists, call_page_edit, call_pull as P, call_sync as S, commitments, phone_notes
from test_call_sync_w15 import API, NOW, PERSONAL, SESSION, USER, RevFake, call  # noqa: F401 (fixture)

ORG = str(uuid.UUID(int=323, version=4))
KNOWN = "/v1/calls/call-1"


class Phone(RevFake):
    """RevFake plus /v1/sync and the phone's notes; `edit` is what a tap on the phone does."""

    def __init__(self):
        super().__init__()
        self.changed, self.notes, self.taken, self.sync_status = {"": []}, [], [], 200
        self.owner, self.orgs, self.note_status, self.on_read = USER, [], 200, None
        self.claims, self.fail, self.on_claim = {}, "", None

    def edit(self, part, was, org="", **new):
        row = next(r for r in self.items[part].values() if r["text"] == was)
        row.update(new, rev=row["rev"] + 1)
        self.touch(org)
        return row

    def touch(self, org="", cid="call-1"):
        self.changed.setdefault(org, []).append({"id": cid, "owner_id": self.owner})

    def note(self, nid, text):
        self.notes.append({"id": nid, "text": text, "created_at": "2026-12-22T09:30:00+00:00"})
        self.touch()

    def __call__(self, method, url, body, headers):
        path, _, q = url[len(API):].partition("?")
        if path == "/v1/me" and self.orgs:
            code, d, h = super().__call__(method, url, body, headers)
            o = json.loads(d)
            o["organizations"] += [{"id": x, "kind": "team", "name": "Orbit"} for x in self.orgs]
            return code, json.dumps(o).encode(), h
        if path == "/v1/sync":
            self.requests.append({"method": method, "path": path + "?" + q, "body": body, "headers": dict(headers)})
            args = dict(x.split("=") for x in q.split("&") if x)
            rows, at = self.changed.get(args.get("org_id", ""), []), int(args.get("since") or 0)
            return self.sync_status, json.dumps({"changed": rows[at:], "deleted": [], "cursor": str(len(rows)), "more": False}).encode(), {}
        if path == KNOWN and self.on_read:
            self.on_read()
        if path.startswith(KNOWN + "/phone-notes"):
            self.requests.append({"method": method, "path": path, "body": body, "headers": dict(headers)})
            step = path[len(KNOWN + "/phone-notes"):]
            if step == "":
                me = dict(x.split("=") for x in q.split("&") if x)["device"]
                rows = [n for n in self.notes if self.claims.get(n["id"], me) == me]
                return self.note_status, json.dumps({"call_id": "call-1", "notes": rows}).encode(), {}
            b = json.loads(body)
            if step == self.fail:
                return 500, b"{}", {}
            if step == "/claim":
                if self.on_claim:
                    self.on_claim()
                got = [i for i in b["ids"] if self.claims.setdefault(i, b["device"]) == b["device"]]
                return 200, json.dumps({"claimed": got}).encode(), {}
            assert step == "/confirm" and set(b) == {"ids", "device"}
            self.taken += b["ids"]
            self.notes = [n for n in self.notes if n["id"] not in b["ids"]]
            return 200, b"{}", {}
        return super().__call__(method, url, body, headers)


@pytest.fixture
def here(call, tmp_path):  # noqa: F811
    """A call on the server with two tasks of its own in the register."""
    data = tmp_path / "data"
    data.mkdir()
    live = call_layout.live_folder(call)
    (data / "projects.json").write_text(json.dumps({"projects": [
        {"name": "Orbit", "slug": "orbit", "root": str(live.parent), "serverSync": True}]}), encoding="utf-8")
    commitments.append(live, [{"op": "add", "id": "c-1", "text": "Send the plan", "owner": "me", "call": call.name,
                               "created": "2026-12-21T10:00:00+02:00", "due": "", "by": "app"},
                              {"op": "add", "id": "c-2", "text": "Book the room", "owner": "Emily", "call": call.name,
                               "created": "2026-12-21T10:00:00+02:00", "due": "2026-12-28", "by": "app"}])
    f = Phone()
    f.data, f.t, f.live = data, call, live
    send(f)
    return f


def send(f, **project):
    return S.sync_call(str(f.t), dict({"name": "Orbit", "slug": "orbit", "serverSync": True}, **project), dict(SESSION), API,
                       http=f, data=f.data, device="pc123456", now=NOW)


def pull(f, **kw):
    f.clear()
    return P.pull(f.data, dict(SESSION), API, http=f, now=NOW, device="pc123456", **kw)


def reg(f):
    return {i["id"]: i for i in commitments.load(f.live)}


def notes_of(f):
    return Path(call_lists.notes_path(f.t)).read_text(encoding="utf-8")


def test_a_tick_an_edit_and_a_day_from_the_phone_reach_the_register(here):
    pull(here)
    here.edit("tasks", "Send the plan", status="done")
    here.edit("tasks", "Book the room", text="Book the big room", due_date="2026-12-30", assignee="Mike")
    r = pull(here)
    assert (r["ok"], r["merged"], r["files"]) == (True, 2, [str(here.t)])
    items = reg(here)
    assert (items["c-1"]["status"], items["c-1"]["done_source"]) == ("done", "server")
    assert (items["c-2"]["text"], items["c-2"]["due"], items["c-2"]["owner"]) == ("Book the big room", "2026-12-30", "me")
    before = json.dumps(here.items["tasks"], sort_keys=True)
    send(here)                                               # the same items, nothing made twice, nothing changed back
    assert json.dumps(here.items["tasks"], sort_keys=True) == before


def test_a_pull_again_changes_nothing(here):
    here.edit("tasks", "Send the plan", status="done")
    here.edit("risks", "Budget may slip", text="The budget may slip in May")
    here.note("n1", "Ask about the venue")
    assert pull(here)["merged"] == 3
    here.touch()                                             # the server lists the call again
    events, notes = commitments.read_events(here.live), notes_of(here)
    r = pull(here)
    assert (r["ok"], r["merged"], r["files"]) == (True, 0, [])
    assert commitments.read_events(here.live) == events and notes_of(here) == notes
    assert pull(here)["merged"] == 0 and here.requests[-1]["path"].startswith("/v1/sync?since=")


def test_a_decision_and_a_risk_edited_on_the_phone_keep_their_id(here):
    old = S.load_state(S.state_path(str(here.t)))["items"]
    d, k = next(iter(here.items["decisions"].values()))["text"], "Budget may slip"
    here.edit("decisions", d, text="We start in **March**")
    here.edit("risks", k, text="The budget may slip in May", status="closed")
    assert pull(here)["merged"] == 2
    lists = call_lists.read(here.t)
    assert "We start in March" in lists["decisions"] and d not in lists["decisions"]
    assert "The budget may slip in May" in lists["risks"] and k not in lists["risks"]
    new = S.load_state(S.state_path(str(here.t)))["items"]
    assert new["risks"]["the budget may slip in may"]["id"] == old["risks"][S.item_key(k)]["id"]
    count = len(here.items["risks"])
    send(here)
    assert len(here.items["risks"]) == count
    assert {r["status"] for r in here.items["risks"].values() if "in May" in r["text"]} == {"closed"}


def test_the_same_item_changed_here_and_on_the_phone_takes_the_newer_server_item(here):
    commitments.mark(here.live, "c-2", "done")               # another item, ticked here and not sent yet: stays
    here.edit("tasks", "Send the plan", due_date="2026-12-31")
    commitments.append(here.live, [{"op": "edit", "id": "c-1", "due": "2026-12-29", "at": "2026-12-22T10:00:00+02:00"}])
    pull(here)
    assert (reg(here)["c-1"]["due"], reg(here)["c-2"]["status"]) == ("2026-12-31", "done")


def test_a_text_changed_here_meanwhile_is_not_lost(here):
    here.edit("risks", "Budget may slip", text="The budget may slip in May")
    call_page_edit.save(here.t, "risks", [{"text": "Budget is fixed now"}])
    assert pull(here)["ok"]
    assert call_lists.read(here.t)["risks"] == ["Budget is fixed now"]


def test_a_send_that_meets_a_phone_change_takes_it_at_once(here):
    here.edit("tasks", "Send the plan", status="done")
    commitments.mark(here.live, "c-2", "done")
    assert send(here)["pulled"] is True
    assert reg(here)["c-1"]["status"] == "done"
    assert here.items["tasks"] and all(r["status"] == "done" for r in here.items["tasks"].values())


def test_the_phone_s_note_goes_into_the_notes_once_and_to_the_server(here):
    here.note("n1", "Ask about the venue\n# not a heading")
    before = notes_of(here)
    r = pull(here)
    text = notes_of(here)
    assert r["merged"] == 1 and here.taken == ["n1"] and here.notes == []
    assert text.startswith(before.rstrip("\n")) and text.count("Ask about the venue") == 1
    assert "## From your phone, 2026-12-2" in text and "\\# not a heading" in text
    here.note("n1", "Ask about the venue")                   # the confirm was lost: only confirmed again
    assert pull(here)["merged"] == 0 and here.taken == ["n1", "n1"] and notes_of(here) == text


def test_an_unknown_shape_of_the_notes_never_holds_the_ticks(here, monkeypatch):
    here.note("n1", "Ask about the venue")
    here.edit("tasks", "Send the plan", status="done")
    parse = phone_notes.parse
    monkeypatch.setattr(phone_notes, "parse", lambda o: None)
    r = pull(here)
    assert (r["ok"], r["merged"], here.taken) == (True, 1, [])
    monkeypatch.setattr(phone_notes, "parse", parse)
    assert pull(here)["merged"] == 1 and here.taken == ["n1"]            # the call was kept to be read again


def test_a_note_another_computer_claimed_is_left_to_it(here):
    here.note("n1", "Ask about the venue")
    here.note("n2", "Bring the badge")
    here.claims["n1"] = "mac00001"
    assert pull(here)["merged"] == 1 and here.taken == ["n2"]
    here.note("n3", "Call Emily")
    here.on_claim = lambda: here.claims.setdefault("n3", "mac00001")     # it wins between our list and our claim
    r = pull(here)
    assert (r["ok"], r["merged"], here.taken) == (True, 0, ["n2"])
    assert "venue" not in notes_of(here) and "Call Emily" not in notes_of(here)


def test_a_step_that_fails_never_doubles_a_note(here, monkeypatch):
    before = notes_of(here)
    here.note("n1", "Ask about the venue")
    here.fail = "/claim"                                     # nothing is written before the claim
    assert not pull(here)["ok"] and notes_of(here) == before
    here.fail = ""
    real = phone_notes.add_ledger
    monkeypatch.setattr(phone_notes, "add_ledger", lambda *a: (_ for _ in ()).throw(OSError("stopped here")))
    assert not pull(here)["ok"] and here.taken == [] and notes_of(here).count("Ask about the venue") == 1
    monkeypatch.setattr(phone_notes, "add_ledger", real)
    here.fail = "/confirm"
    pull(here)
    assert here.taken == [] and notes_of(here).count("Ask about the venue") == 1
    here.fail = ""
    assert pull(here)["ok"] and here.taken == ["n1"] and notes_of(here).count("Ask about the venue") == 1


def test_a_note_waits_for_the_call_s_notes(here):
    p = Path(call_lists.notes_path(here.t))
    was = p.read_bytes()
    p.unlink()
    here.note("n1", "Ask about the venue")
    assert pull(here)["ok"] and not p.exists() and here.taken == []
    p.write_bytes(was)
    assert pull(here, in_work=[str(here.t)])["merged"] == 0 and here.taken == []
    assert pull(here)["merged"] == 1 and here.taken == ["n1"]


def test_a_read_only_copy_of_the_notes_is_left_alone(here):
    p = Path(call_lists.notes_path(here.t))
    was = p.read_bytes()
    here.note("n1", "Ask about the venue")
    os.chmod(p, stat.S_IREAD)
    try:
        if os.access(p, os.W_OK):
            pytest.skip("this user may write read-only files")
        assert pull(here)["ok"] and p.read_bytes() == was and here.taken == []
    finally:
        os.chmod(p, stat.S_IREAD | stat.S_IWRITE)
    assert pull(here)["merged"] == 1


def test_the_read_only_copy_takes_a_decision_and_a_task_waits(here):
    """M3: the tips file is the app's own, the register is the server's copy and is never written."""
    tips, register = call_page_edit.tips_file(here.t), commitments.path_for(here.live)
    was = register.read_bytes()
    here.edit("tasks", "Send the plan", status="done")
    here.edit("risks", "Budget may slip", text="The budget may slip in May")
    for p in (tips, register):
        os.chmod(p, stat.S_IREAD)
    try:
        if os.access(register, os.W_OK):
            pytest.skip("this user may write read-only files")
        r = pull(here)
        assert (r["ok"], r["merged"]) == (True, 1) and register.read_bytes() == was
        assert "The budget may slip in May" in call_lists.read(here.t)["risks"]
        assert not list(tips.parent.glob("*.tmp"))
        assert pull(here)["merged"] == 0
    finally:
        for p in (tips, register):
            os.chmod(p, stat.S_IREAD | stat.S_IWRITE)
    assert pull(here)["merged"] == 1 and reg(here)["c-1"]["status"] == "done"


def test_notes_written_again_keep_the_phone_s_notes(here):
    here.note("n1", "Ask about the venue")
    here.note("n2", "Deleted by hand")
    pull(here)
    p = Path(call_lists.notes_path(here.t))
    p.write_text(notes_of(here).replace(phone_notes.marker("n2"), ""), encoding="utf-8", newline="")
    kept = phone_notes.Kept(here.t)
    here.note("n3", "Taken meanwhile")
    pull(here)
    p.write_text("# New notes\n", encoding="utf-8", newline="")
    assert kept.put_back("uk") == 2 and kept.put_back("uk") == 0
    assert "Ask about the venue" in notes_of(here) and "Taken meanwhile" in notes_of(here)
    assert "Deleted by hand" not in notes_of(here) and "## З вашого телефона, 2026" in notes_of(here)


def test_a_deleted_call_is_not_made_again(here):
    here.edit("tasks", "Send the plan", status="done")
    state = S.state_path(str(here.t))

    def delete():
        here.t.unlink(missing_ok=True)
        Path(state).unlink(missing_ok=True)
    here.on_read = delete
    r = pull(here)
    assert r["merged"] == 0 and not Path(state).exists() and reg(here)["c-1"]["status"] == "open"
    here.on_read = None
    here.touch()
    assert pull(here)["merged"] == 0 and KNOWN not in [x["path"] for x in here.requests]


def test_a_call_deleted_from_the_server_is_not_read(here):
    S.update(S.state_path(str(here.t)), lambda s: s.update(removed=True))
    here.edit("tasks", "Send the plan", status="done")
    assert pull(here)["merged"] == 0 and reg(here)["c-1"]["status"] == "open"


def test_offline_keeps_the_place_and_the_next_pull_takes_it(here):
    pull(here)
    where = (here.data / P.CURSORS).read_text(encoding="utf-8")
    here.edit("tasks", "Send the plan", status="done")
    here.read_status = 503
    assert not pull(here)["ok"] and (here.data / P.CURSORS).read_text(encoding="utf-8") == where
    here.read_status, here.sync_status = 200, 503
    assert not pull(here)["ok"] and (here.data / P.CURSORS).read_text(encoding="utf-8") == where

    def down(*a):
        raise S.Offline("offline")
    assert P.pull(here.data, dict(SESSION), API, http=down, now=NOW)["error"] == "offline"
    here.sync_status = 200
    assert pull(here)["merged"] == 1


def test_every_organization_is_read_and_a_colleague_s_call_is_not(here):
    here.orgs = [ORG]
    here.edit("tasks", "Send the plan", org=ORG, status="done")
    here.owner = "someone-else"
    here.touch()
    assert pull(here)["merged"] == 1
    paths = [r["path"] for r in here.requests if r["path"].startswith("/v1/sync")]
    assert paths == ["/v1/sync?", "/v1/sync?org_id=" + ORG]
    marks = json.loads((here.data / P.CURSORS).read_text(encoding="utf-8"))
    assert marks == {"mike@example.com|" + PERSONAL: "1", "mike@example.com|" + ORG: "1"}


def test_a_call_not_here_yet_is_read_once_it_is(here):
    state = Path(S.state_path(str(here.t)))
    was = state.read_bytes()
    here.edit("tasks", "Send the plan", status="done")
    state.unlink()
    assert pull(here)["merged"] == 0
    assert json.loads((here.data / P.PENDING).read_text(encoding="utf-8")) == {"call-1": ""}
    state.write_bytes(was)
    assert pull(here)["merged"] == 1 and json.loads((here.data / P.PENDING).read_text(encoding="utf-8")) == {}


@pytest.mark.parametrize("storage", ["server", "server_copy"])
def test_a_project_kept_on_the_server_is_pulled_too(here, storage):
    p = json.loads((here.data / "projects.json").read_text(encoding="utf-8"))
    p["projects"][0].update(storage_mode=storage, serverSync=False)
    (here.data / "projects.json").write_text(json.dumps(p), encoding="utf-8")
    here.edit("tasks", "Send the plan", status="done")
    here.note("n1", "Ask about the venue")
    assert pull(here, sx3=True)["merged"] == 2
    assert "summary" in here.parts()                         # the notes with the phone's words went back


def test_a_call_in_the_workspace_of_a_server_only_project(here, monkeypatch):
    """M2: the call's files are in <data>/workspace/<projectID>, not under the project's root."""
    import shutil
    import sys
    import types

    import livetips_m0
    ws = here.data / "workspace" / "p-1"
    shutil.copytree(here.live, ws / "live")
    shutil.rmtree(here.live)
    m = types.ModuleType("livetips_m0.workspace_m2")
    m.m2_projects = lambda data: [{"name": "Orbit", "slug": "orbit", "storage_mode": "server"}]
    m.project_dir = lambda data, p: ws
    monkeypatch.setitem(sys.modules, "livetips_m0.workspace_m2", m)
    monkeypatch.setattr(livetips_m0, "workspace_m2", m, raising=False)
    here.edit("tasks", "Send the plan", status="done")
    assert pull(here, sx3=True)["merged"] == 1
    assert {i["id"]: i["status"] for i in commitments.load(ws / "live")}["c-1"] == "done"
    shutil.rmtree(ws / "live")                               # uploaded, checked and gone from this computer
    (ws / "live").mkdir()
    here.edit("tasks", "Book the room", status="done")
    here.note("n1", "Ask about the venue")
    r = pull(here, sx3=True)
    assert (r["ok"], r["merged"], here.taken) == (True, 0, []) and not list((ws / "live").iterdir())
    assert json.loads((here.data / P.PENDING).read_text(encoding="utf-8")) == {"call-1": ""}


def test_a_call_being_sent_now_waits_for_the_next_pull(here):
    here.edit("tasks", "Send the plan", status="done")
    with S.call_lock(here.data, str(here.t), 0) as held:
        assert held
        r = pull(here)
        assert not r["ok"] and r["merged"] == 0
    assert pull(here)["merged"] == 1


def test_an_unreadable_record_holds_the_cursor(here, monkeypatch):
    here.edit("tasks", "Send the plan", status="done")
    real = S.read_state
    monkeypatch.setattr(S, "read_state", lambda p: ("failed", None, False))
    pull(here)
    assert not (here.data / P.CURSORS).exists()
    monkeypatch.setattr(S, "read_state", real)
    assert pull(here)["merged"] == 1


def test_tasks_that_live_in_the_notes_enter_the_register_first(here):
    Path(commitments.path_for(here.live)).unlink()
    lists = call_lists.read(here.t)
    if not lists["tasks"]:
        pytest.skip("the fixture's notes have no tasks")
    send(here)
    text = lists["tasks"][0]["text"]
    here.edit("tasks", text, status="done")
    assert pull(here)["merged"] == 1
    assert [i["status"] for i in reg(here).values() if i["text"] == text] == ["done"]


def test_a_call_that_recorded_nothing_never_reaches_the_server(here):
    new = here.live / "2026-12-21-1100-stopped.app.md"
    new.write_text("# Stopped\n", encoding="utf-8", newline="")
    here.clear()
    r = S.sync_call(str(new), {"name": "Orbit", "slug": "orbit", "serverSync": True}, dict(SESSION), API, http=here,
                    data=here.data, device="pc123456", now=NOW)
    assert (r["outcome"], r["sent"]) == ("empty", []) and not here.puts()
    meta = call_layout.recording_meta(new)                   # audio without a recognized speech stays a call
    meta.parent.mkdir(parents=True, exist_ok=True)
    meta.write_text("{}", encoding="utf-8")
    assert not S.leaves_no_trace(new)


def test_the_first_pull_sends_what_waited_in_the_last_30_days(here):
    def add(name):
        p = here.live / name
        p.write_text("# Call\n[10:15:01] Me (en): hello\n", encoding="utf-8", newline="")
        os.utime(p, (NOW - 3600, NOW - 3600))
        return p
    os.utime(here.t, (NOW - 3600, NOW - 3600))
    recent, old, hidden, running = (add(n) for n in ("2026-12-20-0900-recent.app.md", "2026-10-01-0900-old.app.md",
                                                    "2026-12-20-1000-hidden.app.md", "2026-12-20-1100-running.app.md"))
    os.utime(running, (NOW - 5, NOW - 5))
    (here.data / "state").mkdir(exist_ok=True)
    (here.data / "state" / "hidden-calls.json").write_text(json.dumps({"calls": [{"file": str(hidden)}]}), encoding="utf-8")
    assert [Path(t).name for t, _ in P.sweep_calls(here.data, NOW)] == [here.t.name, recent.name]
    r = pull(here, sweep=True)
    assert r["ok"] and r["swept"] == 1                       # the call already on the server had nothing new
    assert S.load_state(S.state_path(str(recent)))["callID"] and not S.state_path(str(old)).exists()
    assert sum(q["path"] == "/v1/me" for q in here.requests) == 1
    assert "swept" not in pull(here)


def test_signed_out_asks_nothing(here):
    here.clear()
    assert P.pull(here.data, None, API, http=here)["error"] == "not_signed_in" and here.requests == []


def test_the_words_are_the_mac_s():
    root = Path(__file__).resolve().parents[3] / "app" / "Resources" / "i18n"
    for lang in ("en", "uk"):
        o = json.loads((root / (lang + ".json")).read_text(encoding="utf-8"))
        assert phone_notes.TEXTS[lang] == (o["call.fromPhone"], o["call.fromPhoneNoTime"]) and P.THEM[lang] == o["callEdit.them"]


def test_a_call_in_the_workspace_found_by_the_real_workspace_m2(here):
    """The same with the real module of parity G8: the project's mode in projects.json and its projectID rule decide
    the folder (<data>/workspace/<evidence_uid>), nothing is stubbed."""
    import shutil

    from livetips_m0 import workspace_m2 as W
    reg_path = here.data / "projects.json"
    o = json.loads(reg_path.read_text(encoding="utf-8"))
    o["projects"][0].update(storage_mode="server", evidence_uid="ev-orbit-1")
    reg_path.write_text(json.dumps(o), encoding="utf-8")
    p = W.m2_projects(here.data)[0]
    ws = Path(W.project_dir(here.data, p))
    assert ws == here.data / "workspace" / "ev-orbit-1"
    shutil.copytree(here.live, ws / "live")
    shutil.rmtree(here.live)
    here.edit("tasks", "Send the plan", status="done")
    assert pull(here, sx3=True)["merged"] == 1
    assert {i["id"]: i["status"] for i in commitments.load(ws / "live")}["c-1"] == "done"

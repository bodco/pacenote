"""W15 (parity C10): call sync in the core (livetips_m0.call_sync), against a fake Pacenote server.

The fake answers like the server's call routes and records every request; nothing reaches the network. Example
people: Mike and Emily.
"""
import base64
import io
import json
import os
import sys
import time

import pytest

from livetips_m0 import call_layout
from livetips_m0 import call_sync as S

USER = "a" * 32
DEVICE = "b" * 32
PERSONAL = "11111111-1111-1111-1111-111111111111"
API = "https://api.pacenote.test"
NOW = 1_797_000_000.0

TRANSCRIPT = """# Call
[10:15:01] Me (en): hello Emily, the secret budget is 42k
[10:15:09] Emily (en): send it to emily.clark@example.com please
"""
NOTES = """## Meeting notes

### TL;DR
We agreed on the plan.

### Decisions
- **Emily**: Go with plan B

### Action items
- **Mike**: send the deck (due: 2026-12-24)

### Risks
- Budget may slip
"""
TIPS = [
    {"kind": "tip", "uid": "a", "gist": "secret tip text, ask Emily about mike@example.com"},
    {"kind": "fact", "uid": "b", "gist": "another hidden tip"},
    {"kind": "consent", "mode": "said", "at": "2026-12-21T10:15:00Z"},
]
SHEET = {
    "schema": 1, "id": "s1", "title": "Kickoff", "goal": "Agree the plan",
    "sources": [{"id": "w1", "type": "web_page", "uri": "https://brightline.example/about?token=x", "title": "About us"},
                {"id": "d1", "type": "doc", "uri": "https://docs.example/plan?key=abc#p2", "title": "Plan", "read": {"state": "full"}}],
    "blocks": [{"id": "b1", "type": "context", "title": "Context", "visible": True, "order": 1, "only_if_data": False,
                "edited_by_user": False,
                "facts": [{"id": "f-header-goal", "label": "Goal", "text": "Agree the plan", "source_ids": ["d1"]},
                          {"id": "f2", "label": "Web", "text": "crawled page words", "source_ids": ["w1"]},
                          {"id": "f3", "label": "Flag", "text": "model saw a web page", "source_ids": ["d1"], "from_web": True}]},
               {"id": "v1", "type": "verbatim", "title": "Copy", "visible": True, "order": 2, "only_if_data": False,
                "edited_by_user": False, "facts": [], "verbatim": {"text": "pasted verbatim words"}}],
}


def b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


class Fake:
    """A fake server: `handler` is the http function the module calls."""

    def __init__(self):
        self.requests = []
        self.n = 0
        self.call_status = 200
        self.part_status = {}
        self.unauthorized_once = False
        self.refreshes = 0

    def tokens(self):
        self.refreshes += 1
        acc = "pna_" + b64("{}|{}|{}".format(USER, DEVICE, int(time.time()) + 900).encode()) + ".sig"
        return {"access_token": acc, "refresh_token": "pnr_{}".format(self.refreshes), "access_expires_in": 900}

    def __call__(self, method, url, body, headers):
        assert url.startswith(API)
        path = url[len(API):]
        self.requests.append({"method": method, "path": path, "body": body, "headers": dict(headers)})
        if path == "/v1/auth/refresh":
            return 200, json.dumps(self.tokens()).encode(), {}
        if self.unauthorized_once and path != "/v1/me":
            self.unauthorized_once = False
            return 401, b'{"title":"expired"}', {}
        if path == "/v1/me":
            return 200, json.dumps({"user": {"id": USER, "email": "mike@example.com", "name": "Mike"},
                                    "organizations": [{"id": PERSONAL, "kind": "personal", "name": "Mike"}],
                                    "default_org_id": PERSONAL}).encode(), {}
        if method == "POST" and path == "/v1/projects":
            return 201, b'{"id":"proj-1"}', {}
        if method == "PUT" and path.count("/") == 3:          # /v1/calls/{client_call_id}
            if self.call_status != 200:
                return self.call_status, b'{"title":"gone"}', {}
            return 200, b'{"id":"call-1","version":"v1"}', {}
        if method == "PUT":
            part = path.split("/")[4].split("?")[0]
            st = self.part_status.get(part, 200)
            if st != 200:
                return st, b'{"title":"no"}', {}
            rows = json.loads(body.decode())
            items = [{"id": r["id"], "rev": 1} for r in rows] if isinstance(rows, list) else []
            return 200, json.dumps({"count": len(items), "items": items}).encode(), {}
        if method == "DELETE":
            return 204, b"", {}
        return 404, b"", {}

    def puts(self):
        return [r for r in self.requests if r["method"] == "PUT"]

    def parts(self):
        return [r["path"].split("/")[4] if r["path"].count("/") == 4 else "call" for r in self.puts()]

    def clear(self):
        self.requests = []


@pytest.fixture
def call(tmp_path):
    root = tmp_path / "Orbit"
    folder = root / "live" / "2026-12-21-orbit-kickoff"
    (folder / call_layout.WORK_DIR).mkdir(parents=True)
    t = folder / "2026-12-21-1015-orbit-kickoff.app.md"
    t.write_text(TRANSCRIPT, encoding="utf-8", newline="")
    call_layout.sidecar(str(t)[:-3], ".notes.md").write_text(NOTES, encoding="utf-8", newline="")
    tips = "\n".join(json.dumps(x) for x in TIPS) + "\n"
    call_layout.sidecar(str(t), ".tips.jsonl").write_text(tips, encoding="utf-8", newline="")
    S.sheet_path(str(t)).write_text(json.dumps(SHEET), encoding="utf-8", newline="")
    return t


PROJECT = {"name": "Orbit", "slug": "orbit", "root": "", "serverSync": True}
SESSION = {"refresh_token": "pnr_0", "email": "mike@example.com", "user_id": USER, "device_id": DEVICE}


def sync(t, fake, tmp_path, **kw):
    return S.sync_call(str(t), dict(PROJECT, **kw.pop("project", {})), dict(SESSION), API, http=fake,
                       data=tmp_path / "data", device="pc123456", now=NOW, **kw)


def test_json_is_the_macs_compact_sorted_form():
    assert S.json_bytes({"b": 1, "a": "x/y", "c": 1.0, "d": 0.46, "e": "Emily"}) == \
        b'{"a":"x/y","b":1,"c":1,"d":0.46,"e":"Emily"}'
    assert S.hash_of(b"{}") == "44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a"
    assert S.client_call_id("pc123456", "/w/live/2026-12-21-1015-x.app.md") == "pc123456-2026-12-21-1015-x.app"


def test_first_sync_then_nothing_changed_sends_nothing(call, tmp_path):
    fake = Fake()
    r = sync(call, fake, tmp_path)
    assert r["ok"], r
    assert fake.parts() == ["call", "summary", "decisions", "tasks", "risks", "sheet"]
    assert r["sent"] == ["call", "summary", "decisions", "tasks", "risks", "sheet"]
    assert r["state"]["callID"] == "call-1" and r["state"]["version"] == "v1"
    assert r["status"]["kind"] == "synced" and r["session"]["refresh_token"] == "pnr_1"
    on_disk = json.loads(S.state_path(str(call)).read_text(encoding="utf-8"))
    assert set(on_disk["hashes"]) == {"call", "summary", "decisions", "tasks", "risks", "sheet"}
    assert on_disk["items"]["decisions"]["go with plan b"]["rev"] == 1
    put = {p: json.loads(r_["body"]) for p, r_ in zip(fake.parts(), fake.puts())}
    assert put["call"]["project_id"] == "proj-1" and put["call"]["consent"] == {"mode": "said", "at": "2026-12-21T10:15:00Z"}
    assert put["call"]["analysis"]["tips_shown"] == 2 and "org_id" not in put["call"]
    assert put["decisions"][0]["made_by"] == "Emily"
    assert put["tasks"][0]["assignee"] == "Mike" and "due_date" not in put["tasks"][0]     # a due goes from the register only
    assert all(r_["headers"]["Pacenote-Problems"] == "2" and r_["headers"]["Authorization"].startswith("Bearer pna_")
               for r_ in fake.puts())
    fake.clear()
    r2 = sync(call, fake, tmp_path)
    assert r2["ok"] and r2["sent"] == [] and fake.puts() == []
    assert not any(x["path"] == "/v1/projects" for x in fake.requests)     # the project id is kept


def test_changed_notes_send_only_the_summary(call, tmp_path):
    fake = Fake()
    sync(call, fake, tmp_path)
    fake.clear()
    notes = call_layout.sidecar(str(call)[:-3], ".notes.md")
    notes.write_text(NOTES.replace("We agreed on the plan.", "We agreed on the plan, Mike leads."), encoding="utf-8", newline="")
    r = sync(call, fake, tmp_path)
    assert r["ok"] and fake.parts() == ["summary"] and r["sent"] == ["summary"]
    assert "Mike leads" in json.loads(fake.puts()[0]["body"])["body_md"]


def test_second_sync_sends_revs_back(call, tmp_path):
    fake = Fake()
    sync(call, fake, tmp_path)
    fake.clear()
    notes = call_layout.sidecar(str(call)[:-3], ".notes.md")
    notes.write_text(NOTES.replace("- Budget may slip", "- Budget may slip\n- Vendor may be late"), encoding="utf-8", newline="")
    sync(call, fake, tmp_path)
    assert fake.parts() == ["summary", "risks"]
    rows = json.loads(fake.puts()[1]["body"])
    assert rows[0]["text"] == "Budget may slip" and rows[0]["rev"] == 1 and "rev" not in rows[1]


class RevFake(Fake):
    """Keeps the items as the server does (calls.py): an older rev keeps the server's values, a change bumps the rev."""

    def __init__(self):
        super().__init__()
        self.items, self.read_status = {}, 200

    def __call__(self, method, url, body, headers):
        path = url[len(API):].split("?")[0]
        part = path.split("/")[-1]
        if method == "GET" and path == "/v1/calls/call-1":
            self.requests.append({"method": method, "path": path, "body": body, "headers": dict(headers)})
            return self.read_status, json.dumps({k: list(v.values()) for k, v in self.items.items()}).encode(), {}
        if method != "PUT" or part not in ("decisions", "tasks", "risks"):
            return super().__call__(method, url, body, headers)
        self.requests.append({"method": method, "path": path, "body": body, "headers": dict(headers)})
        have, out = self.items.setdefault(part, {}), []
        for r in json.loads(body.decode()):
            new = dict({"status": "open"}, **{k: v for k, v in r.items() if k != "rev"})
            row = have.get(r["id"])
            if row is None:
                have[r["id"]] = dict(new, rev=1)
            elif r.get("rev", row["rev"]) >= row["rev"] and any(row.get(k) != v for k, v in new.items()):
                row.update(new, rev=row["rev"] + 1)
            out.append({"id": r["id"], "rev": have[r["id"]]["rev"]})
        return 200, json.dumps({"count": len(out), "items": out}).encode(), {}


def _risks(call, *more):
    notes = call_layout.sidecar(str(call)[:-3], ".notes.md")
    notes.write_text(NOTES.replace("- Budget may slip", "\n".join(["- Budget may slip", *more])), encoding="utf-8", newline="")


def test_a_change_made_on_the_phone_survives_every_later_send(call, tmp_path):
    fake = RevFake()
    sync(call, fake, tmp_path)
    row = next(r for r in fake.items["risks"].values() if r["text"] == "Budget may slip")
    row.update(status="closed", rev=2)                    # ticked on the phone
    for more in (["- Vendor may be late"], ["- Vendor may be late", "- No test data"], ["- No test data"]):
        _risks(call, *more)
        assert sync(call, fake, tmp_path)["ok"]
        assert (row["status"], row["rev"]) == ("closed", 2)


def test_an_answer_ahead_with_our_own_values_takes_the_rev():
    rows = [{"_key": "k", "id": "A1", "text": "Send the plan", "status": "done"}]
    state = {"items": {"tasks": {"k": {"id": "A1", "rev": 1}}}}
    assert S.remember_items(rows, "tasks", b'{"items":[{"id":"a1","rev":2}]}', state)
    assert state["items"]["tasks"]["k"]["rev"] == 1
    there = {"id": "a1", "text": "Send the plan", "status": "done", "assignee": None, "due_date": None, "rev": 2}
    S.adopt_confirmed(rows, "tasks", {"tasks": [dict(there, due_date="2026-12-30")]}, state)
    assert state["items"]["tasks"]["k"]["rev"] == 1       # the phone set a date: not ours
    S.adopt_confirmed(rows, "tasks", {"tasks": [there]}, state)
    assert state["items"]["tasks"]["k"]["rev"] == 2


def test_an_answer_ahead_that_cannot_be_read_is_asked_again(call, tmp_path):
    fake = RevFake()
    sync(call, fake, tmp_path)
    next(iter(fake.items["risks"].values())).update(status="closed", rev=2)
    fake.read_status = 503
    _risks(call, "- Vendor may be late")
    sync(call, fake, tmp_path)
    fake.read_status = 200
    fake.clear()
    sync(call, fake, tmp_path)
    assert fake.parts() == ["risks"]
    fake.clear()
    sync(call, fake, tmp_path)
    assert fake.parts() == []


def test_410_marks_deleted_elsewhere_and_never_resends(call, tmp_path):
    fake = Fake()
    fake.call_status = 410
    r = sync(call, fake, tmp_path)
    assert r["state"]["deletedElsewhere"] is True and r["status"]["kind"] == "deletedElsewhere"
    assert fake.parts() == ["call"]
    fake.call_status = 200
    fake.clear()
    r2 = sync(call, fake, tmp_path)
    assert r2["outcome"] == "deleted_elsewhere" and fake.requests == []


def test_410_on_a_part_stops_and_marks(call, tmp_path):
    fake = Fake()
    fake.part_status["decisions"] = 410
    r = sync(call, fake, tmp_path)
    assert fake.parts() == ["call", "summary", "decisions"] and r["state"]["deletedElsewhere"] is True
    fake.clear()
    sync(call, fake, tmp_path)
    assert fake.puts() == []


def test_skip_sends_nothing_and_allow_sends_again(call, tmp_path):
    assert S.set_skip(str(call), True)["state"]["skip"] is True
    fake = Fake()
    r = sync(call, fake, tmp_path)
    assert r["outcome"] == "skipped" and fake.requests == [] and r["status"]["kind"] == "skipped"
    S.set_skip(str(call), False)
    r = sync(call, fake, tmp_path)
    assert r["ok"] and fake.parts()[0] == "call"


def test_project_switch_off_sends_nothing(call, tmp_path):
    fake = Fake()
    r = sync(call, fake, tmp_path, project={"serverSync": False})
    assert r["outcome"] == "not_syncing" and fake.requests == []
    del_sync = dict(PROJECT)
    del_sync.pop("serverSync")
    r = S.sync_call(str(call), del_sync, dict(SESSION), API, http=fake, data=tmp_path / "d", now=NOW)
    assert r["outcome"] == "not_syncing" and fake.requests == []     # off by default


def test_forbidden_data_never_in_a_request(call, tmp_path):
    fake = Fake()
    sync(call, fake, tmp_path)
    sent = b"\n".join(r["body"] or b"" for r in fake.requests if r["path"] != "/v1/auth/refresh").decode("utf-8")
    for bad in ("secret budget", "42k", "emily.clark@example.com", "mike@example.com", "secret tip text",
                "another hidden tip", "@", "crawled page words", "model saw a web page", "pasted verbatim",
                "token=x", "key=abc", "About us", "from_web", '"read"'):
        assert bad not in sent, bad
    sheet = json.loads(fake.puts()[-1]["body"])["sheet"]
    assert [s["title"] for s in sheet["sources"]] == ["brightline.example", "Plan"]
    assert sheet["sources"][1]["uri"] == "https://docs.example/plan"
    assert [f["id"] for f in sheet["blocks"][0]["facts"]] == ["f-header-goal"] and len(sheet["blocks"]) == 1
    assert sheet["goal"] == "Agree the plan"


def test_unreadable_state_is_never_overwritten(call, tmp_path):
    p = S.state_path(str(call))
    p.write_text("{ not json", encoding="utf-8", newline="")
    fake = Fake()
    r = sync(call, fake, tmp_path)
    assert not r["ok"] and r["outcome"] == "unreadable" and fake.puts() == []
    assert p.read_text(encoding="utf-8") == "{ not json"
    assert S.set_skip(str(call), True)["ok"] is False and p.read_text(encoding="utf-8") == "{ not json"


def test_401_refreshes_once_and_retries(call, tmp_path):
    fake = Fake()
    fake.unauthorized_once = True
    r = sync(call, fake, tmp_path)
    assert r["ok"] and fake.refreshes == 2 and r["session"]["refresh_token"] == "pnr_2"


def test_server_error_waits_and_keeps_the_hashes(call, tmp_path):
    fake = Fake()
    sync(call, fake, tmp_path)
    notes = call_layout.sidecar(str(call)[:-3], ".notes.md")
    notes.write_text(NOTES.replace("the plan.", "the plan again."), encoding="utf-8", newline="")
    fake.part_status["summary"] = 503
    r = sync(call, fake, tmp_path)
    assert not r["ok"] and r["code"] == 503 and r["status"]["kind"] == "failed"
    fake.part_status = {}
    fake.clear()
    r = sync(call, fake, tmp_path)
    assert r["ok"] and fake.parts() == ["summary"]


def test_remove_deletes_and_never_resends(call, tmp_path):
    fake = Fake()
    sync(call, fake, tmp_path)
    fake.clear()
    r = S.remove_call(str(call), dict(SESSION), API, http=fake, now=NOW)
    assert r["ok"] and r["state"]["removed"] and r["state"]["callID"] == ""
    assert [x["method"] + " " + x["path"] for x in fake.requests if x["method"] == "DELETE"] == ["DELETE /v1/calls/call-1"]
    fake.clear()
    r = sync(call, fake, tmp_path)
    assert r["outcome"] == "removed" and fake.requests == []


def test_private_call_off_in_org_is_held(call, tmp_path):
    S.update(S.state_path(str(call)), lambda st: st.update(isPrivate=True))

    class NoPrivate(Fake):
        def __call__(self, method, url, body, headers):
            if url.endswith("/v1/me"):
                self.requests.append({"method": method, "path": "/v1/me", "body": None, "headers": headers})
                return 200, json.dumps({"user": {"id": USER, "email": "mike@example.com"},
                                        "organizations": [{"id": PERSONAL, "kind": "personal",
                                                           "policy": {"allow_private_calls": False}, "name": "Home"}],
                                        "default_org_id": PERSONAL}).encode(), {}
            return super().__call__(method, url, body, headers)
    fake = NoPrivate()
    r = sync(call, fake, tmp_path)
    assert fake.puts() == [] and "private calls are off in Home" in r["error"]


def test_cli_status_and_skip_print_one_json_line(call, tmp_path, monkeypatch, capsys):
    assert S.main(["skip", "--file", str(call)]) == 0
    out = capsys.readouterr().out
    assert out.count("\n") == 1 and json.loads(out)["state"]["skip"] is True
    assert S.main(["status", "--file", str(call)]) == 0
    assert json.loads(capsys.readouterr().out)["status"]["kind"] == "skipped"


def test_cli_sync_reads_the_request_on_stdin(call, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("LT_SUPPORT_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(S, "urllib_http", lambda timeout=30.0: Fake())
    req = {"session": SESSION, "project": PROJECT, "meta": {"call_type": "client", "language": "en"}}
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps(req).encode())))
    assert S.main(["sync", "--file", str(call), "--api", API]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] and out["sent"][0] == "call" and out["state"]["meta"]["call_type"] == "client"
    assert len((tmp_path / "data" / "state" / "sync-device.txt").read_text().strip()) == 8


def test_no_em_dash_in_the_module():
    src = open(S.__file__, encoding="utf-8").read()
    assert chr(0x2014) not in src and "\r" not in src


def test_tasks_come_from_the_register_with_status_and_due(call, tmp_path):
    reg = call_layout.live_folder(call) / "commitments.jsonl"
    ev = [{"v": 1, "op": "add", "id": "c-1", "text": "send the deck", "owner": "me", "call": call.name,
           "created": "2026-12-21T10:20:00+00:00", "due": "2026-12-24"},
          {"v": 1, "op": "add", "id": "c-2", "text": "review the budget", "owner": "Emily", "call": call.name,
           "created": "2026-12-21T10:21:00+00:00", "due": "friday"},
          {"v": 1, "op": "done", "id": "c-2", "at": "2026-12-22T09:00:00+00:00"}]
    reg.write_text("".join(json.dumps(e) + "\n" for e in ev), encoding="utf-8", newline="")
    fake = Fake()
    sync(call, fake, tmp_path, my_name="Mike")
    rows = json.loads(fake.puts()[fake.parts().index("tasks")]["body"])
    assert rows[0]["text"] == "send the deck" and rows[0]["assignee"] == "Mike" and rows[0]["due_date"] == "2026-12-24"
    assert rows[1]["assignee"] == "Emily" and rows[1]["status"] == "done" and rows[1]["due_date"] == "2026-12-25"
    assert all(not k.startswith("_") for r in rows for k in r)


def test_due_date_rules():
    import datetime as dt
    mon = dt.date(2026, 12, 21)
    assert S.due_date("by 31.12", mon) == dt.date(2026, 12, 31)
    assert S.due_date("12/31/2026", mon) == dt.date(2026, 12, 31)
    assert S.due_date("01.02", mon) == dt.date(2027, 2, 1) and S.due_date("01.08", mon) == dt.date(2026, 8, 1)
    assert S.due_date("01.05", dt.date(2026, 12, 21)) == dt.date(2027, 5, 1)
    assert S.due_date("monday", mon) == mon and S.due_date("tomorrow", mon) == dt.date(2026, 12, 22)
    assert S.due_date("soon", mon) is None


def test_the_project_switch_and_the_slug(tmp_path, monkeypatch, capsys):
    import io
    from livetips_m0 import call_sync as CS
    data = tmp_path / "data"
    data.mkdir()
    root = tmp_path / "Acme"
    (root / "live").mkdir(parents=True)
    md = root / "live" / "2026-12-21-1000-weekly.app.md"
    md.write_text("# Live transcript: Weekly\n\n[00:00:01] Me (en): hello\n", encoding="utf-8")
    (data / "projects.json").write_text(json.dumps({"projects": [{"name": "Acme", "slug": "acme", "root": str(root), "color": "blue"}]}), encoding="utf-8")
    monkeypatch.setenv("LT_SUPPORT_DIR", str(data))
    assert CS.main(["project", "--slug", "acme"]) == 0
    assert json.loads(capsys.readouterr().out) == {"ok": True, "serverSync": False, "slug": "acme"}
    assert CS.main(["status", "--file", str(md), "--slug", "acme"]) == 0
    assert json.loads(capsys.readouterr().out)["syncs"] is False
    assert CS.main(["project", "--slug", "acme", "--on"]) == 0
    assert json.loads(capsys.readouterr().out)["serverSync"] is True
    saved = json.loads((data / "projects.json").read_text(encoding="utf-8"))["projects"][0]
    assert saved["serverSync"] is True and saved["color"] == "blue", "the other keys stay"
    assert CS.main(["status", "--file", str(md), "--slug", "acme"]) == 0
    assert json.loads(capsys.readouterr().out)["syncs"] is True
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(b"{}")))
    assert CS.main(["sync", "--file", str(md), "--slug", "acme", "--api", "https://api.example.com"]) == 0
    assert json.loads(capsys.readouterr().out)["outcome"] == "not_signed_in", "no session: nothing is sent"
    assert CS.main(["project", "--slug", "nope", "--on"]) == 0
    assert json.loads(capsys.readouterr().out) == {"ok": False, "error": "unknown_project"}


def test_a_read_only_state_is_replaced_and_leaves_no_temporary_file(tmp_path):
    """G8 (M3): the copy of a project kept on the server is read-only, the sync state too. Windows refuses to replace
    a read-only file, so Delete everywhere removed the call from the server and then said it had not (state_not_saved).
    The flag is cleared only for a service file of a call folder (call_layout.replace_service)."""
    p = S.state_path(str(tmp_path / "live" / "2026-12-21-orbit-kickoff" / "2026-12-21-1015-orbit-kickoff.app.md"))
    tmp_path = p.parent
    st = S.new_state()
    assert S.save_state(st, p)
    os.chmod(p, 0o444)
    st["removed"] = True
    assert S.save_state(st, p)
    assert S.load_state(p)["removed"] is True
    assert [x.name for x in tmp_path.iterdir()] == [p.name]


def test_a_state_that_cannot_be_saved_leaves_no_temporary_file(tmp_path, monkeypatch):
    def refuse(src, dst):
        raise PermissionError(13, "in use")
    monkeypatch.setattr(S.os, "replace", refuse)
    assert S.save_state(S.new_state(), tmp_path / "x.app.sync.json") is False
    assert list(tmp_path.iterdir()) == []


# PB-388: a call started from a calendar event carries the key the phone calendar upload makes for that event

EVENT = {"uid": "uid-a", "start_ms": 1_800_000_000_000}      # 2027-01-15T08:00:00Z, the shared PB-384 vector's start
VECTOR_KEY = "f1c7b4032cfd4bcbaffea7cb96ed30058f1025c39c1f6a1f5d9f3a2483b21241"   # CoreChecks callEventKeyPB388 too


def call_put(fake):
    return json.loads(next(r for r, p in zip(fake.puts(), fake.parts()) if p == "call")["body"])


def test_pb388_the_kept_event_makes_the_phone_calendars_key():
    import datetime as dt
    from livetips_m0 import calendar_share as CSH
    kept = S.event_meta(EVENT)
    assert kept == {"event_uid": "uid-a", "event_start": "2027-01-15T08:00:00Z"}
    assert S.event_meta({"uid": "uid-a", "start": "2027-01-15T10:00:00+02:00"}) == kept       # any time zone
    assert S.event_meta(None) == {} and S.event_meta({"uid": "", "start_ms": 1}) == {} and S.event_meta({"uid": "x"}) == {}
    assert S.event_meta({"uid": "x", "start_ms": "soon"}) == {} and S.event_meta({"uid": 5, "start_ms": 1}) == {}
    start = dt.datetime(2027, 1, 15, 8, 0, tzinfo=dt.timezone.utc)
    assert S.event_key_of(kept, "user-mike-1") == VECTOR_KEY == CSH.event_key("user-mike-1", "uid-a", start)
    assert S.event_key_of({}, "user-mike-1") is None and S.event_key_of(kept, "") is None
    assert S.event_key_of(kept, "user-mike-1", private_project=True) is None
    assert S.event_key_of(kept, "user-mike-1", private_call=True) is None
    assert S.event_key_of({"event_uid": "uid-a", "event_start": "bad"}, "user-mike-1") is None
    assert "event_key" not in S.call_body("p", "t", 0, 1, {}, "x", event_key="ab")
    assert S.call_body("p", "t", 0, 1, {}, "x", event_key=VECTOR_KEY)["event_key"] == VECTOR_KEY


def test_pb388_a_call_from_an_event_sends_its_event_key_and_nothing_else_of_it(call, tmp_path):
    import datetime as dt
    from livetips_m0 import calendar_share as CSH
    fake = Fake()
    r = sync(call, fake, tmp_path, event=EVENT)
    assert r["ok"], r
    start = dt.datetime(2027, 1, 15, 8, 0, tzinfo=dt.timezone.utc)
    assert call_put(fake)["event_key"] == CSH.event_key(USER, "uid-a", start)        # /v1/me's user id, as the upload
    sent = b"".join(x["body"] or b"" for x in fake.requests).decode()
    assert "uid-a" not in sent and "event_uid" not in sent and "2027-01-15T08:00:00Z" not in sent
    kept = json.loads(S.state_path(str(call)).read_text(encoding="utf-8"))["meta"]
    assert kept["event_uid"] == "uid-a" and kept["event_start"] == "2027-01-15T08:00:00Z"
    fake.clear()
    assert sync(call, fake, tmp_path)["sent"] == [], "the next sync (Sync now, no event) sends nothing again"


def test_pb388_the_first_event_stays_when_the_event_moves(call, tmp_path):
    fake = Fake()
    sync(call, fake, tmp_path, event=EVENT)
    assert len(call_put(fake)["event_key"]) == 64
    fake.clear()
    r = sync(call, fake, tmp_path, event={"uid": "uid-a", "start_ms": EVENT["start_ms"] + 3_600_000})
    assert r["ok"] and r["sent"] == [] and r["state"]["meta"]["event_start"] == "2027-01-15T08:00:00Z"
    assert S.merge_meta({"call_type": "client"}, {"event_uid": "u"}) == {"call_type": "client"}, "half an event is never kept"
    assert S.merge_meta({"call_type": "client", **S.event_meta(EVENT)}, {"call_type": "team"})["event_uid"] == "uid-a"


def test_pb388_no_event_an_older_record_or_a_private_project_send_no_key(call, tmp_path):
    fake = Fake()
    assert sync(call, fake, tmp_path)["ok"] and "event_key" not in call_put(fake)
    fake.clear()
    assert sync(call, fake, tmp_path)["sent"] == [], "an older record keeps its hash: nothing is sent again"
    other = call.with_name("2026-12-21-1100-orbit-review.app.md")
    other.write_text(TRANSCRIPT, encoding="utf-8", newline="")
    fake.clear()
    r = sync(other, fake, tmp_path, event=EVENT, project={"privateByDefault": True})
    assert r["outcome"] == "done", r
    assert all("event_key" not in json.loads(x["body"]) for x in fake.puts() if x["path"].count("/") == 3)
    assert r["state"]["meta"]["event_uid"] == "uid-a", "the event stays on this PC"


def test_pb388_the_event_is_kept_when_the_project_does_not_sync_yet(call, tmp_path):
    fake = Fake()
    r = sync(call, fake, tmp_path, event=EVENT, project={"serverSync": False})
    assert r["outcome"] == "not_syncing" and fake.requests == []
    assert json.loads(S.state_path(str(call)).read_text(encoding="utf-8"))["meta"]["event_uid"] == "uid-a"
    assert sync(call, fake, tmp_path)["ok"] and len(call_put(fake)["event_key"]) == 64, "turned on later, it goes with its key"


def test_pb388_the_event_is_kept_at_the_start_without_a_session_and_goes_with_a_later_sync(call, tmp_path, monkeypatch, capsys):
    import datetime as dt
    from livetips_m0 import calendar_share as CSH
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps({"event": EVENT}).encode())))
    assert S.main(["event", "--file", str(call)]) == 0
    assert json.loads(capsys.readouterr().out) == {"ok": True, "kept": True}
    st = json.loads(S.state_path(str(call)).read_text(encoding="utf-8"))
    assert st["meta"] == {"event_uid": "uid-a", "event_start": "2027-01-15T08:00:00Z"} and st["callID"] == ""
    # a later start op (a continued part) or an event moved meanwhile changes nothing
    assert S.keep_event(call, {"uid": "uid-b", "start_ms": 1})["kept"]
    assert S.load_state(S.state_path(str(call)))["meta"]["event_uid"] == "uid-a"
    assert S.keep_event(call, None) == {"ok": True, "kept": False} and S.keep_event(call.with_name("gone.app.md"), EVENT)["kept"] is False
    # the plain sync later (the shell locked at the end, Sync now) sends the key with /v1/me's account id
    fake = Fake()
    r = S.sync_call(str(call), dict(PROJECT), dict(SESSION, user_id="session-id-not-hashed"), API, http=fake,
                    data=tmp_path / "data", device="pc123456", now=NOW)
    assert r["ok"], r
    start = dt.datetime(2027, 1, 15, 8, 0, tzinfo=dt.timezone.utc)
    assert call_put(fake)["event_key"] == CSH.event_key(USER, "uid-a", start)


def test_pb388_an_unreadable_state_is_never_replaced_by_the_event(call):
    p = S.state_path(str(call))
    p.write_text("{not json", encoding="utf-8", newline="")
    assert S.keep_event(call, EVENT) == {"ok": False, "kept": False}
    assert p.read_text(encoding="utf-8") == "{not json"


def test_pb388_the_cli_takes_the_event_from_the_request(call, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("LT_SUPPORT_DIR", str(tmp_path / "data"))
    fake = Fake()
    monkeypatch.setattr(S, "urllib_http", lambda timeout=30.0: fake)
    req = {"session": SESSION, "project": PROJECT, "event": EVENT}
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps(req).encode())))
    assert S.main(["sync", "--file", str(call), "--api", API]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] and len(call_put(fake)["event_key"]) == 64

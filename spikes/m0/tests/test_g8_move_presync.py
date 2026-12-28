"""G8: a move to the Pacenote server (M1 > M2 or M3) uploads the records of the project's calls that have none yet.

With "Sync to Pacenote server" off, a call recorded before the move has no `.sync.json`, so its transcript, notes and
recording stayed pending (call_not_synced) and the move always ended "incomplete" (QA on Dev, 622464b9). The move now
sends those calls first, only for the project it moves and only once the move was confirmed (op `start`, never `plan`),
and never turns the project's switch on. Hidden calls, calls marked not to sync, other accounts' calls and a call that
may still continue are left as they are, and the answer names each one with its reason. Example people: Mike, Emily.
"""
import json
import uuid
from pathlib import Path

import pytest

from livetips_m0 import call_layout as CL
from livetips_m0 import call_sync as CS
from livetips_m0 import sx3_drive as D

STEMS = ("2026-12-21-1015-orbit-kickoff", "2026-12-22-0930-orbit-review", "2026-12-23-1100-orbit-demo")
API = "https://api.pacenote.test"


def project(tmp_path, sync_on=False):
    data, root = tmp_path / "support", tmp_path / "Orbit"
    data.mkdir()
    for s in STEMS:
        folder = root / "live" / CL.folder_name(s[:10], s[16:])
        (folder / CL.WORK_DIR).mkdir(parents=True)
        (folder / (s + ".app.md")).write_text("# Call\n[10:15:01] Mike (en): hello Emily\n", encoding="utf-8")
        CL.sidecar(str(folder / s), ".notes.md").write_text("## Meeting notes\n", encoding="utf-8")
    p = {"name": "Orbit", "slug": "orbit", "root": str(root), "storage_mode": "local"}
    if sync_on:
        p["serverSync"] = True
    (data / "projects.json").write_text(json.dumps({"projects": [p], "lastUsed": "orbit"}), encoding="utf-8")
    return data, root, p


def transcripts(root):
    return [root / "live" / CL.folder_name(s[:10], s[16:]) / (s + ".app.md") for s in STEMS]


class Syncs:
    """sync_call as the move sees it: records what it was asked and writes the record a sync leaves."""

    def __init__(self, answer=None):
        self.asked = []
        self.answer = answer or {}

    def __call__(self, t, project, session, api_url, **kw):
        self.asked.append({"t": Path(t).name, "project": project, "kw": kw})
        a = self.answer.get(Path(t).name, "done")
        if a != "done":
            return {"ok": False, "outcome": a, "state": None}
        cid = str(uuid.uuid4())
        CS.save_state(dict(CS.new_state(), callID=cid), CS.state_path(t))
        return {"ok": True, "outcome": "done", "state": {"callID": cid}}


def test_a_move_sends_the_calls_with_no_record_and_never_turns_the_switch_on(tmp_path):
    data, root, p = project(tmp_path)
    syncs = Syncs()
    left = D.presync(None, API, data, p, sync=syncs)
    assert left == {} and sorted(a["t"] for a in syncs.asked) == sorted(s + ".app.md" for s in STEMS)
    assert all(a["project"]["serverSync"] is True and a["kw"]["sx3"] is True for a in syncs.asked)
    assert "serverSync" not in json.loads((data / "projects.json").read_text(encoding="utf-8"))["projects"][0]
    syncs.asked.clear()
    assert D.presync(None, API, data, p, sync=syncs) == {} and syncs.asked == []      # every call has its record now


def test_hidden_skipped_other_and_active_calls_stay_and_are_named(tmp_path):
    data, root, p = project(tmp_path)
    t = transcripts(root)
    (data / "state").mkdir()
    (data / "state" / "hidden-calls.json").write_text(json.dumps({"calls": [{"file": str(t[0])}]}), encoding="utf-8")
    syncs = Syncs({t[1].name: "skipped"})
    left = D.presync(None, API, data, p, active=[str(t[2])], sync=syncs)
    assert left == {t[0].name: "hidden", t[1].name: "skipped", t[2].name: "active"}
    assert [a["t"] for a in syncs.asked] == [t[1].name]                # a hidden or active call is never sent
    syncs = Syncs({t[1].name: "other_account"})
    assert D.presync(None, API, data, p, sync=syncs)[t[1].name] == "other_account"


def test_only_the_confirmed_move_sends_calls_and_the_plan_counts_them(tmp_path, monkeypatch):
    data, root, p = project(tmp_path)
    monkeypatch.setattr(D, "context", lambda api, d, slug: (p, {}, "", "proj-1"))
    monkeypatch.setattr(D, "drive", lambda *a, **k: [{"event": "dry_run", "files": 6}])
    syncs = Syncs()
    monkeypatch.setattr(CS, "sync_call", syncs)
    out = D.step(None, {"op": "plan", "slug": "orbit", "args": {"to": "server_copy"}}, API, data)
    assert out["ok"] and out["unsynced_calls"] == 3 and syncs.asked == []          # the check sends nothing
    monkeypatch.setattr(D, "drive", lambda *a, **k: [{"state": "done"}])
    out = D.step(None, {"op": "start", "slug": "orbit", "args": {"to": "server_copy"}}, API, data)
    assert out["ok"] and len(syncs.asked) == 3 and "calls_left" not in out


def test_a_move_that_could_not_send_a_call_says_which_and_removes_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(D, "SP_OFFERED", D.MODES)              # the engine's move to M2, for when this PC offers it
    data, root, p = project(tmp_path)
    t = transcripts(root)
    monkeypatch.setattr(D, "context", lambda api, d, slug: (p, {}, "", "proj-1"))
    monkeypatch.setattr(D, "drive", lambda *a, **k: [{"state": "incomplete"}])
    monkeypatch.setattr(CS, "sync_call", Syncs({t[0].name: "offline"}))
    out = D.step(None, {"op": "start", "slug": "orbit", "args": {"to": "server"}}, API, data)
    # PB-438: offline holds for every call, so the pass stops there and names each call that waits, in order
    assert not out["ok"] and out["calls_left"] == [{"call": x.name, "why": "offline"} for x in t]
    assert all(x.exists() for x in t) and CL.sidecar(str(t[0])[:-len(".app.md")], ".notes.md").exists()


# --- against the call sync itself: a failed send leaves the call, and the next move sends it once -----------------

class Server:
    def __init__(self):
        self.calls, self.fail = [], True

    def __call__(self, method, url, body, headers):
        path = url[len(API):]
        if path == "/v1/me":
            return 200, json.dumps({"user": {"id": "a" * 32, "email": "mike@example.com", "name": "Mike"},
                                    "organizations": [{"id": "o1", "kind": "personal", "name": "Mike"}],
                                    "default_org_id": "o1"}).encode(), {}
        if path == "/v1/auth/refresh":
            return 200, json.dumps({"access_token": "pna_x.sig", "refresh_token": "pnr_1", "access_expires_in": 900}).encode(), {}
        if method == "POST" and path == "/v1/projects":
            return 201, b'{"id":"proj-1"}', {}
        if method == "PUT" and path.count("/") == 3:
            self.calls.append(path)
            if self.fail:
                return 503, b'{"title":"busy"}', {}
            return 200, json.dumps({"id": str(uuid.uuid5(uuid.NAMESPACE_URL, path)), "version": "v1"}).encode(), {}
        if method == "PUT":
            return 200, b'{"count":0,"items":[]}', {}
        return 404, b"", {}


def test_a_failed_send_leaves_everything_and_a_second_move_makes_no_second_row(tmp_path, monkeypatch):
    data, root, p = project(tmp_path)
    t = transcripts(root)
    server = Server()
    session = {"refresh_token": "pnr_0", "email": "mike@example.com", "user_id": "a" * 32, "device_id": "b" * 32}
    real = CS.sync_call

    def sync(tr, proj, sess, url, **kw):
        return real(tr, proj, dict(session), url, http=server, device="pc123456", **kw)
    left = D.presync(None, API, data, p, sync=sync)
    assert set(left) == {x.name for x in t} and all(left.values())
    assert all(x.exists() for x in t)
    server.fail = False
    assert D.presync(None, API, data, p, sync=sync) == {}
    assert len(set(server.calls)) == 3                               # the same client call id both times: one row each
    from livetips_m0.sx3 import host as H
    assert all(H.server_call_id(root, x.relative_to(root).as_posix()) for x in t)


def test_the_calls_get_the_shells_session_never_a_refresh_token(tmp_path):
    from livetips_m0 import shell_access
    data, root, p = project(tmp_path)
    seen = []

    def sync(t, proj, session, url, **kw):
        seen.append(session)
        return {"outcome": "not_signed_in"}

    class Api:
        session = {"access": shell_access.MARK, "user_id": "a" * 32}
    D.presync(Api(), API, data, p, sync=sync)
    assert seen and all(shell_access.held(s) and "refresh_token" not in s for s in seen)

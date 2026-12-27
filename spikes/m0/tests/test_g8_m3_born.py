"""G8 (M3 on Windows, QA live on 53ddc1eb): a project the wizard made on the server, never moved there, had no acked mode,
so every pass was refused as `mode_unknown` and said ok; and a call recorded into the folder of any project kept as the
server and a copy was never sent (`pacenote_file_not_in_copy`), moved there or not. The real worker in this process
against the fake object server over a loopback socket. Synthetic data only."""
import base64
import json
import os
import stat
import uuid
from pathlib import Path

import pytest

from fake_objects_server import TOKEN, FakeHTTP, FakeObjectsServer
from livetips_m0 import call_sync as CS
from livetips_m0 import sx3_drive as D
from livetips_m0 import workspace_m2 as W

PID = str(uuid.UUID(int=0x2222))
KEY = base64.b64encode(bytes(range(32))).decode()


class Api:
    access = TOKEN
    session = {"refresh_token": "r"}

    @staticmethod
    def token():
        return TOKEN


def call(root, fake, stem="2026-12-24-1000-weekly-sync", synced=True):
    d = root / "live" / (stem[:10] + stem[15:])
    files = {f"{stem}.app.md": b"# Live transcript\n[00:00:01] Mike (en): hello\n", f"{stem}.app.notes.md": b"# Notes\n",
             f".work/{stem}.app.tips.jsonl": b"{}\n", f".work/{stem}.app.voices.json": b'{"v": [1]}',
             f".work/{stem}.app.speakers.json": b'{"speakers": {"S1": {"name": "Emily", "vector": [0.5]}}}'}
    if synced:
        files[f".work/{stem}.app.sync.json"] = json.dumps({"callID": fake.add_call(PID)}).encode()
    for r, b in files.items():
        (d / r).parent.mkdir(parents=True, exist_ok=True)
        (d / r).write_bytes(b)
    (root / "video").mkdir(exist_ok=True)
    (root / "video" / f"{stem}.recording.mp4").write_bytes(b"\x00video" * 10)
    return d / f"{stem}.app.md"


@pytest.fixture
def world(tmp_path, monkeypatch):
    http = FakeHTTP(FakeObjectsServer(strict_calls=True))
    data, root = tmp_path / "support", tmp_path / "Orbit"
    data.mkdir()
    root.mkdir()
    (data / "projects.json").write_text(json.dumps({"projects": [
        {"name": "Orbit", "slug": "orbit", "root": str(root), "storage_mode": "server_copy"}]}), encoding="utf-8")
    monkeypatch.setattr(D, "context", lambda api, d, slug: (D._reload(d, slug), {}, "", PID))
    monkeypatch.setattr(D, "active_calls", lambda d: [])
    w = type("World", (), {})()
    w.data, w.root, w.fake, w.http = data, root, http.fake, http

    def after(op="after_call", conditions=None):
        return D.step(Api(), {"op": op, "slug": "orbit", "dedup_key": KEY}, http.base, data, conditions=conditions)
    w.after = after
    yield w
    http.close()


def rels(w):
    """The paths of the current revisions on the server."""
    return sorted(w.fake.objects[i]["rel_path"] for i in w.fake.current.values())


def writable(p):
    return bool(os.stat(p).st_mode & stat.S_IWUSR)


def test_a_call_of_a_project_made_on_the_server_goes_up_and_joins_the_copy(world):
    md = call(world.root, world.fake)
    (world.root / "budget.csv").write_bytes(b"item,cost\n")
    out = world.after()
    assert out["ok"], out
    have = rels(world)
    folder = md.parent.relative_to(world.root).as_posix()
    for r in (f"{folder}/{md.name}", f"{folder}/{md.name[:-3]}.notes.md", "budget.csv"):
        assert r in have, have
    assert any(r.startswith("video/") for r in have) and any(r.endswith(".zip") for r in have)
    assert not any("voices" in r or "speakers" in r for r in have)
    assert out["waiting"]["files"] == 0 and out["waiting"]["held"] == 0
    assert not writable(md)
    n = len(world.fake.objects)
    again = world.after()
    assert again["ok"] and len(world.fake.objects) == n, "a second pass sends nothing again"
    # the copy's promise holds for it: an edit in another app is replaced by the server's file
    os.chmod(md, 0o644)
    md.write_bytes(b"edited\n")
    out = world.after()
    assert out["answers"][0]["restored"] == [f"{folder}/{md.name}"] and md.read_bytes().startswith(b"# Live")
    assert len(world.fake.objects) == n


def test_a_call_that_is_not_done_is_sent_but_joins_the_copy_only_when_done(world, monkeypatch):
    md = call(world.root, world.fake)
    monkeypatch.setattr(D, "active_calls", lambda d: [str(md)])
    out = world.after()
    assert out["ok"] and out["waiting"]["held"] == 1 and writable(md)
    n = rels(world)
    assert any(r.endswith(md.name) for r in n)
    md.write_bytes(md.read_bytes() + b"[00:10:00] Emily (en): more\n")           # the call was continued
    monkeypatch.setattr(D, "active_calls", lambda d: [])
    out = world.after()
    assert out["waiting"] == {"files": 0, "calls": 0, "oldest": None, "held": 0} and not writable(md)
    assert rels(world) == n                                    # the newer revision replaced the first
    assert world.after()["answers"][0]["restored"] == [] and b"Emily" in md.read_bytes()


def test_a_call_that_starts_during_the_pass_stays_writable(world, monkeypatch):
    """QA live (c0c67962): Pacenote opened, a call started 24 s later while the start pass was still sending. Its tips and
    inbox files became read-only, the tips engine died and the whole call had no tips."""
    from livetips_m0.evidence import app as EA
    old = call(world.root, world.fake)
    for f in (world.root / "live").rglob("*.*"):
        os.utime(f, (1_700_000_000, 1_700_000_000))             # it ended long ago
    state, new = world.data / "state" / "ai-state.json", []

    def start_a_call(*a, **k):                                  # after the pass listed the calls that are not done
        if not new:
            state.parent.mkdir(exist_ok=True)
            EA.call_start(state, os.getpid())
            new.append(call(world.root, world.fake, "2026-12-24-1158-measured-call"))
        return {}
    monkeypatch.setattr(D, "sync_copy", start_a_call)
    out = world.after()
    assert out["ok"] and not writable(old), "the finished call joins the copy as before"
    service = sorted((new[0].parent / ".work").iterdir())
    assert service and all(writable(f) for f in [new[0], *service])
    EA.call_end(state)                                           # the call ended: the next pass takes it
    tips = new[0].parent / ".work" / (new[0].name[:-3] + ".tips.jsonl")
    tips.write_bytes(b'{"tip": 1}\n')
    out = world.after()
    assert out["ok"] and out["waiting"]["files"] == 0 and not writable(new[0]) and not writable(tips)
    assert tips.read_bytes() == b'{"tip": 1}\n' and world.after()["answers"][0]["restored"] == []


def test_a_service_file_written_later_goes_up_with_its_whole_folder(world):
    md = call(world.root, world.fake)
    world.after()
    n = len(world.fake.objects)
    (md.parent / ".work" / (md.name[:-3] + ".quality.json")).write_bytes(b'{"state": "judged"}')
    out = world.after()
    assert out["ok"] and len(world.fake.objects) == n + 1 and sum(r.endswith(".zip") for r in rels(world)) == 1
    assert out["answers"][1]["adopted"] > 0
    assert len(world.fake.objects) == n + 1
    world.after()
    assert len(world.fake.objects) == n + 1


def test_a_folder_with_a_known_file_missing_is_not_packed_smaller(world):
    from livetips_m0.sx3 import host as H
    md = call(world.root, world.fake)
    world.after()
    tips = md.parent / ".work" / (md.name[:-3] + ".tips.jsonl")
    os.chmod(tips, 0o644)
    tips.unlink()
    (md.parent / ".work" / (md.name[:-3] + ".quality.json")).write_bytes(b"{}")
    ph = H.ProjectHost(type("S", (), {"support": world.data})(), PID, world.root)
    assert ph.copy_inventory(world.root) == []


def test_a_call_with_no_server_record_gets_one_first_and_is_named_when_it_cannot(world, monkeypatch):
    md = call(world.root, world.fake, synced=False)
    monkeypatch.setattr(CS, "sync_call", lambda *a, **k: {"ok": False, "outcome": "offline"})
    out = world.after()
    assert out["calls_left"] == [{"call": md.name, "why": "offline"}] and out["waiting"]["held"] == 1 and writable(md)

    def sync(t, *a, **k):
        CS.save_state(dict(CS.new_state(), callID=world.fake.add_call(PID)), CS.state_path(t))
        return {"ok": True, "outcome": "done"}
    monkeypatch.setattr(CS, "sync_call", sync)
    out = world.after()
    assert "calls_left" not in out and any(r.endswith(md.name) for r in rels(world)) and not writable(md)


def test_a_call_kept_off_the_server_by_choice_is_not_asked_for_ever(world, monkeypatch):
    call(world.root, world.fake, synced=False)
    monkeypatch.setattr(CS, "sync_call", lambda *a, **k: {"ok": True, "outcome": "removed"})
    out = world.after()
    assert out["waiting"]["files"] == 0 and out["waiting"]["held"] == 0 and out["calls_left"][0]["why"] == "removed"


def test_a_pause_sends_nothing_and_says_so(world):
    md = call(world.root, world.fake)
    out = world.after(conditions=lambda: {"call": True})
    assert out["paused"] == "call" and not any(r.endswith(md.name) for r in rels(world)) and writable(md)


def test_no_network_keeps_the_files_waiting(world):
    call(world.root, world.fake)
    world.http.down = True
    out = world.after()
    assert not out["ok"] or out["waiting"]["files"] > 0
    world.http.down = False
    assert world.after()["waiting"]["files"] == 0


def test_the_mode_the_app_holds_is_the_engines_and_a_refused_pass_is_never_ok(world, monkeypatch):
    f = world.data / "sx3" / PID / "mode.json"
    world.after("mirror")
    assert json.loads(f.read_text())["mode"] == "m3"
    monkeypatch.setattr(D, "remember_mode", lambda *a: None)
    f.write_text(json.dumps({"mode": "m1"}))
    out = world.after()
    assert not out["ok"] and out["error"].startswith("mirror refused")


def test_a_project_made_on_the_server_alone_gets_its_mode_too(world):
    D.remember_mode(world.data, PID, "server")
    assert json.loads((world.data / "sx3" / PID / "mode.json").read_text())["mode"] == "m2"
    D.remember_mode(world.data, PID, "local")                                    # a move answers for that one
    assert json.loads((world.data / "sx3" / PID / "mode.json").read_text())["mode"] == "m2"


def test_the_check_of_a_move_back_to_this_pc_counts_the_calls(world):
    call(world.root, world.fake)
    world.after()
    out = D.step(Api(), {"op": "plan", "slug": "orbit", "dedup_key": KEY, "args": {"to": "server"}}, world.http.base, world.data)
    assert "mode_unknown" not in json.dumps(out), out


def test_the_lock_of_the_recording_record_never_goes_as_an_own_file():
    from livetips_m0.sx3.mirror import Mirror
    m = Mirror.__new__(Mirror)
    m._target = lambda r: r
    item = {"origin": "own", "kind": "project_file"}
    assert m._is_own_candidate("video/2026-12-24-1845-normal-call.recording.json.lock", item) == ""
    assert m._is_own_candidate("app/yarn.lock", item) is None                    # a person's own lock file still goes


def test_a_cut_move_is_told_after_a_restart_and_a_finished_or_running_one_is_not(tmp_path, monkeypatch):
    from livetips_m0 import filelock
    alive = {"on": False}
    monkeypatch.setattr(filelock, "pid_alive", lambda pid: alive["on"])
    D.move_begin(tmp_path, "one", "local", "server_copy")
    alive["on"] = True
    assert D.status_of(tmp_path, "one", "local")["move_to"] is None              # it runs right now
    alive["on"] = False
    assert D.status_of(tmp_path, "one", "local")["move_to"] == "server_copy"     # the app closed in the middle
    assert D.status_of(tmp_path, "one", "server_copy")["move_to"] is None        # it is there already
    D.move_end(tmp_path, "one", {"ok": False, "answer": {"state": "error", "reason": "stopped"}})
    assert D.status_of(tmp_path, "one", "local")["move_to"] == "server_copy"
    D.move_end(tmp_path, "one", {"ok": True, "answer": {"state": "done"}})
    assert D.status_of(tmp_path, "one", "local")["move_to"] is None
    D.move_begin(tmp_path, "one", "local", "server_copy")
    D.move_end(tmp_path, "one", {"ok": False, "answer": {"state": "refused", "reason": "pending_here"}})
    assert D.status_of(tmp_path, "one", "local")["move_to"] is None


def test_files_that_wait_for_the_server_are_told_until_they_are_sent(tmp_path):
    D.waits_note(tmp_path, "one", {"waiting": {"files": 4, "held": 1}})
    assert D.status_of(tmp_path, "one", "server_copy")["waiting"] == 4 and D.status_of(tmp_path, "one", "local")["waiting"] == 0
    D.waits_note(tmp_path, "one", {"waiting": {"files": 0, "held": 1}})
    assert D.status_of(tmp_path, "one", "server_copy")["waiting"] == 0

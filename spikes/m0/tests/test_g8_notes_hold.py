"""Owed notes (QA live on 0.36.1 e9f7b76d, the Mac's PB-377): a run that stopped between the transcript and the notes
(closed right after Stop, while the tail or the notes were written, the process killed) leaves a mark
(`livetips_m0.notes_owed`), written during the call. A start writes the owed notes once, oldest first, never over a
call that may still be continued, and never for a call without a mark (an update starts no AI work over the history).
In a project on the Pacenote server alone the call stays on this PC while its notes are owed. Example people: Mike, Emily.
"""
import json
import os
import time

import pytest

from livetips_m0 import call_layout, notes_owed as N
from livetips_m0 import projects, workspace_m2 as W
from livetips_m0.sx3.workspace import Workspace

SPOKEN = "# Live transcript: Release call\n[10:00:01] Mike (en): ship it, Emily\n"


def call(folder, stem, text=SPOKEN, notes=None, age=60.0):
    folder.mkdir(parents=True, exist_ok=True)
    md = folder / (stem + ".app.md")
    md.write_text(text, encoding="utf-8")
    if notes:
        (folder / ".work").mkdir(exist_ok=True)
        (folder / ".work" / (stem + ".app.notes.md")).write_text("## Notes\n", encoding="utf-8")
    t = time.time() - age
    os.utime(md, (t, t))
    return md


def test_a_quit_after_stop_leaves_a_mark_and_the_start_writes_it_once(tmp_path):
    md = call(tmp_path / "proj" / "live" / "2026-12-24-release", "2026-12-24-1000-release")
    N.mark(tmp_path, md)                                            # during the call, before any notes
    assert N.due(tmp_path)["write"] == [os.path.abspath(md)]
    (md.parent / ".work").mkdir()
    (md.parent / ".work" / "2026-12-24-1000-release.app.notes.md").write_text("## Notes\n", encoding="utf-8")
    d = N.due(tmp_path)                                             # the second start: the notes are there
    assert d["write"] == [] and d["cleared"] == [{"file": os.path.abspath(md), "why": "notes"}]
    assert N.due(tmp_path)["cleared"] == []                         # and the mark is gone


def test_a_mark_twice_keeps_the_first_and_its_tries(tmp_path):
    md = call(tmp_path / "c", "2026-12-24-1000-release")
    first = N.mark(tmp_path, md, now=100.0)
    N.tried(tmp_path, md, "offline", now=200.0)
    assert N.mark(tmp_path, md, now=300.0)["at"] == first["at"] and N.get(tmp_path, md)["tries"] == 1


def test_an_old_call_without_a_mark_gets_nothing(tmp_path):
    for i in range(5):                                              # the history after an update: none has notes
        call(tmp_path / "proj" / "live" / f"2026-11-0{i + 1}-old", f"2026-11-0{i + 1}-1000-old", age=30 * 86400)
    assert N.due(tmp_path) == {"ok": True, "write": [], "stopped": [], "wait_until": None, "cleared": []}


@pytest.mark.parametrize("why", ["offline", "no key", "the AI refused"])
def test_a_failed_start_keeps_the_mark_and_stops_after_max_tries(tmp_path, why):
    md = call(tmp_path / "c", "2026-12-24-1000-release")
    N.mark(tmp_path, md)
    for n in range(1, N.MAX_TRIES):
        assert N.tried(tmp_path, md, why) == n and N.due(tmp_path)["write"] == [os.path.abspath(md)]
    N.tried(tmp_path, md, why)
    d = N.due(tmp_path)
    assert d["write"] == [] and d["stopped"] == [os.path.abspath(md)]          # no endless retry
    st = N.status(tmp_path, md)
    assert st["owed"] and st["stopped"] and st["last_error"] == why             # the page's button still writes them


def test_two_calls_waiting_are_written_oldest_first(tmp_path):
    a = call(tmp_path / "a", "2026-12-24-0900-standup")
    b = call(tmp_path / "b", "2026-12-24-1000-release")
    N.mark(tmp_path, b, now=time.time() - 10)
    N.mark(tmp_path, a, now=time.time() - 100)
    assert N.due(tmp_path)["write"] == [os.path.abspath(a), os.path.abspath(b)]


def test_a_call_without_speech_and_a_deleted_call_lose_their_mark(tmp_path):
    quiet = call(tmp_path / "q", "2026-12-24-1100-quiet", text="# Live transcript: Quiet\n--- call started 11:00 ---\n")
    gone = call(tmp_path / "g", "2026-12-24-1200-gone")
    N.mark(tmp_path, quiet)
    N.mark(tmp_path, gone)
    gone.unlink()
    d = N.due(tmp_path)
    assert d["write"] == [] and sorted(c["why"] for c in d["cleared"]) == ["deleted", "no_speech"]
    assert not gone.exists() and list(N.folder(tmp_path).glob("*.json")) == []   # nothing written back


def test_a_call_that_may_still_be_continued_waits_for_the_offer(tmp_path):
    md = call(tmp_path / "c", "2026-12-24-1000-release")
    N.mark(tmp_path, md)
    ended = "2026-12-24T10:30:00+00:00"
    (tmp_path / "state" / "resumable-call.json").write_text(json.dumps(
        {"file": str(md), "request": {"title": "Release"}, "ended_at": ended}), encoding="utf-8")
    from datetime import datetime
    t_end = datetime.fromisoformat(ended).timestamp()
    d = N.due(tmp_path, now=t_end + 60)                              # the offer is open for 60 minutes
    assert d["write"] == [] and d["wait_until"] == pytest.approx(t_end + 3600)
    assert N.due(tmp_path, now=t_end + 3601)["write"] == [os.path.abspath(md)]


def test_the_cli_answers_as_documented(tmp_path, capsys):
    md = call(tmp_path / "c", "2026-12-24-1000-release")
    assert N.main(["mark", "--data", str(tmp_path), "--file", str(md)]) == 0
    assert json.loads(capsys.readouterr().out) == {"ok": True, "owed": True}
    N.main(["tried", "--data", str(tmp_path), "--file", str(md), "--error", "offline"])
    assert json.loads(capsys.readouterr().out) == {"ok": True, "tries": 1}
    N.main(["status", "--data", str(tmp_path), "--file", str(md)])
    assert json.loads(capsys.readouterr().out) == {"ok": True, "owed": True, "tries": 1, "last_error": "offline",
                                                   "stopped": False}
    N.main(["clear", "--data", str(tmp_path), "--file", str(md), "--why", "declined"])
    assert json.loads(capsys.readouterr().out) == {"ok": True, "cleared": True}
    assert N.main(["clear", "--data", str(tmp_path), "--file", str(md), "--why", "whatever"]) == 1


# --- a project on the Pacenote server alone: the call stays until its notes are written and uploaded -------------

def ws_world(tmp_path, owed=True):
    (tmp_path / "proj").mkdir()
    (tmp_path / "projects.json").write_text(json.dumps({"projects": [{"name": "Orbit", "slug": "orbit", "storage_mode": "server",
        "root": str(tmp_path / "proj")}], "current": "orbit"}), encoding="utf-8")
    p = projects.Registry(tmp_path).by_slug("orbit")
    md = call(W.project_dir(tmp_path, p) / "live" / "2026-12-24-release-call", "2026-12-24-1000-release-call")
    call_layout.sidecar_mk(md.with_suffix(""), ".quality.json").write_text('{"judge": {"state": "done"}}', encoding="utf-8")   # PB-367: no wipe before it
    if owed:
        N.mark(tmp_path, md)
    return p, md


def confirm_all(tmp_path):
    assert W.known(tmp_path)["ok"]
    ws = Workspace(W.ws_root(tmp_path))
    for r in list(ws.entries()):
        ws.stamp(r, "h")
        assert ws.confirm(r, "h", "obj-" + r[-8:], verified_at="2026-12-24T11:00:00Z")


def test_an_owed_call_stays_here_after_a_verified_upload(tmp_path):
    p, md = ws_world(tmp_path)
    confirm_all(tmp_path)
    W.wipe_confirmed(tmp_path, p, lambda path, e: True)
    assert md.exists(), "the call left this PC before its notes were written"
    assert W.held_calls(tmp_path, "orbit") == 1


def test_a_failed_try_or_a_day_never_lets_it_go(tmp_path):
    p, md = ws_world(tmp_path)
    for _ in range(N.MAX_TRIES + 1):
        N.tried(tmp_path, md, "offline")
    confirm_all(tmp_path)
    W.wipe_confirmed(tmp_path, p, lambda path, e: True)
    assert md.exists() and W.notes_pending(tmp_path, md, now=time.time() + 2 * 86400)


@pytest.mark.parametrize("how", ["declined", "too_old"])
def test_sent_without_notes_or_a_mark_too_old_lets_it_go(tmp_path, how):
    p, md = ws_world(tmp_path)
    if how == "declined":
        assert N.clear(tmp_path, md, "declined")
    else:
        N.clear(tmp_path, md, "notes")
        N.mark(tmp_path, md, now=time.time() - N.OWED_MAX_S - 60)
    confirm_all(tmp_path)
    W.wipe_confirmed(tmp_path, p, lambda path, e: True)
    assert not md.exists()


def test_a_call_without_a_mark_leaves_as_before(tmp_path):
    p, md = ws_world(tmp_path, owed=False)                           # an older call, no notes, no mark
    confirm_all(tmp_path)
    W.wipe_confirmed(tmp_path, p, lambda path, e: True)
    assert not md.exists() and W.held_calls(tmp_path, "orbit") == 0


# Review of 0e8b0833: a mark is never dropped for a reason that may pass (drive off, file locked, call still live).

def _register(data, *roots):
    (data / "projects.json").write_text(json.dumps({"projects": [{"slug": f"p{i}", "root": str(r)} for i, r in enumerate(roots)]}),
                                        encoding="utf-8")


def test_a_project_folder_that_is_away_keeps_the_mark_until_it_is_back(tmp_path):
    root = tmp_path / "drive" / "orbit"
    md = call(root / "live" / "2026-12-24-release", "2026-12-24-1000-release")
    _register(tmp_path, root)
    N.mark(tmp_path, md)
    away = tmp_path / "drive" / "orbit-off"
    root.rename(away)                                               # the drive is off
    d = N.due(tmp_path)
    assert d["cleared"] == [] and d["write"] == [] and N.get(tmp_path, md) is not None
    away.rename(root)                                               # back again
    assert N.due(tmp_path)["write"] == [os.path.abspath(md)]


def test_a_folder_that_is_there_but_lost_the_call_is_deleted(tmp_path):
    root = tmp_path / "orbit"
    md = call(root / "live" / "2026-12-24-release", "2026-12-24-1000-release")
    _register(tmp_path, root)
    N.mark(tmp_path, md)
    md.unlink()
    assert N.due(tmp_path)["cleared"] == [{"file": os.path.abspath(md), "why": "deleted"}]


def test_a_call_moved_by_change_project_takes_its_mark_along(tmp_path):
    a, b = tmp_path / "orbit", tmp_path / "nova"
    md = call(a / "live" / "2026-12-24-release", "2026-12-24-1000-Release")
    _register(tmp_path, a, b)
    N.mark(tmp_path, md)
    (b / "live").mkdir(parents=True)
    md.parent.rename(b / "live" / "2026-12-24-release")
    new = b / "live" / "2026-12-24-release" / md.name
    d = N.due(tmp_path)
    assert d["cleared"] == [] and d["write"] == [os.path.abspath(new)]   # the real spelling: file names and ids come from it
    assert N.get(tmp_path, new) is not None and N.get(tmp_path, md) is None


def test_a_transcript_that_cannot_be_read_now_keeps_the_mark(tmp_path, monkeypatch):
    md = call(tmp_path / "c", "2026-12-24-1000-release")
    N.mark(tmp_path, md)

    def locked(*a, **k):
        raise PermissionError("locked by another program")
    monkeypatch.setattr(N, "open", locked, raising=False)
    d = N.due(tmp_path)
    assert d["cleared"] == [] and d["write"] == [] and N.owed(tmp_path, md)
    monkeypatch.undo()
    assert N.due(tmp_path)["write"] == [os.path.abspath(md)]


def test_a_live_call_without_speech_yet_keeps_its_mark(tmp_path):
    md = call(tmp_path / "c", "2026-12-24-1000-release", text="# Live transcript: Release call\n")
    N.mark(tmp_path, md)
    st = tmp_path / "state"
    st.mkdir(exist_ok=True)
    (st / "status.json").write_text(json.dumps({"state": "recording", "file": str(md)}), encoding="utf-8")
    (st / "pid").write_text(str(os.getpid()), encoding="utf-8")
    d = N.due(tmp_path)                                             # the start's second look, during the call
    assert d["cleared"] == [] and d["write"] == [] and N.owed(tmp_path, md)
    (st / "status.json").write_text(json.dumps({"state": "stopped", "file": str(md)}), encoding="utf-8")
    assert N.due(tmp_path)["cleared"] == [{"file": os.path.abspath(md), "why": "no_speech"}]


def test_a_call_whose_tail_is_still_finished_is_not_judged(tmp_path):
    md = call(tmp_path / "c", "2026-12-24-1000-release", text="# Live transcript: Release call\n")
    N.mark(tmp_path, md)
    tails = tmp_path / "state" / "tails"
    tails.mkdir(parents=True)
    (tails / "t.json").write_text(json.dumps({"file": str(md), "state": "running", "pid": os.getpid()}), encoding="utf-8")
    d = N.due(tmp_path)
    assert d["cleared"] == [] and d["write"] == []

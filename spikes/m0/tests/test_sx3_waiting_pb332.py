"""PB-332: one workspace file stayed `waiting` and the pass ran again every 5 minutes without end.

`upload_pending` skipped some pending files without a word (a flagged entry, a never-sent path, a `.work` file with no
call folder, a missing file, a link, a `.work` file that is not in the call's archive) while `pending_summary` still
counted them as waiting. Now every file the pass does not send says why on its workspace entry: one that must not go up
is not counted at all, one that keeps failing backs off up to an hour and counts as not synced. The entry of a file that
is still on the disk is never dropped. The waiting rule is the same as WorkspaceService.waitingEntries (CoreChecks PB332).

Synthetic data only: the names Mike and Emily, no real address, key or token."""
import json
import os
import time
import uuid

import pytest

from test_sx3_int_f import (FOLDER, NOTES, PID, QUALITY, SYNC, TRANSCRIPT, VOICES, WORK, _inits, _m2_call, _session,
                            _sync_record, _write, register)
from livetips_m0.sx3 import host as H
from livetips_m0.sx3 import workspace as W
from livetips_m0.sx3.workspace import Workspace

SCRATCH = FOLDER + "/.work/emily-scratch.txt"


def _rig(tmp_path):
    fake, s = _session(tmp_path)
    wsroot = tmp_path / "support" / "workspace"
    wsdir = wsroot / "orbit"
    return fake, s, Workspace(wsroot), wsroot, wsdir


def _pending(ws, rel, data, call=None):
    ws.mark_pending("orbit/" + rel, call=call)
    if data is not None:
        ws.write_bytes("orbit/" + rel, data)


def _reason(ws, rel):
    return W.held_reason(ws.entries()["orbit/" + rel])


def _due_now(wsroot, rel):
    """Move the file's retry time into the past (the backoff ran out)."""
    doc = json.loads((wsroot / "manifest.json").read_text())
    doc["entries"]["orbit/" + rel]["upload"]["retry_at"] = time.time() - 1
    (wsroot / "manifest.json").write_text(json.dumps(doc))


def _no_paths(items):
    for it in items:
        assert set(it) == {"kind", "call_id", "reason"}, it
        for v in it.values():
            assert v is None or ("/" not in v and "weekly" not in v and "emily" not in v.lower()), it


def test_a_file_that_must_not_go_up_is_held_and_never_counted(tmp_path):
    fake, s, ws, wsroot, wsdir = _rig(tmp_path)
    _pending(ws, VOICES, b'{"voices": []}')                            # a voice print an older build registered
    _pending(ws, ".work/old.json", b"{}")                              # a .work file at the project root: no call folder
    _pending(ws, "Budget/plan.csv", None)                              # registered, its bytes gone
    r = s.project(PID).upload_pending(wsdir)
    assert r["files"] == 0 and r["waiting"] == 0 and r["not_synced"] == 0 and r["stopped"] is None, r
    assert _reason(ws, VOICES) == "never_sent" and _reason(ws, ".work/old.json") == "no_call_folder"
    assert _reason(ws, "Budget/plan.csv") == "missing"
    assert all(e["state"] == "pending" for e in ws.entries().values())  # every entry stays, nothing is dropped
    assert (wsdir / VOICES).exists() and (wsdir / ".work/old.json").exists()
    assert _inits(fake) == []
    _write(wsdir, "Budget/plan.csv", b"a,b\n1,2\n")                     # the file is there again: it goes
    r = s.project(PID).upload_pending(wsdir)
    assert r["confirmed"] == 1 and r["files"] == 0, r
    assert ws.entries()["orbit/Budget/plan.csv"]["state"] == "confirmed"


@pytest.mark.skipif(not hasattr(os, "symlink") or os.name == "nt", reason="symlinks need a POSIX disk")
def test_a_link_is_held_and_never_counted(tmp_path):
    fake, s, ws, wsroot, wsdir = _rig(tmp_path)
    ws.mark_pending("orbit/Budget/link.csv")
    (wsdir / "Budget").mkdir(parents=True)
    target = tmp_path / "elsewhere.csv"
    target.write_bytes(b"x\n")
    os.symlink(target, wsdir / "Budget/link.csv")
    r = s.project(PID).upload_pending(wsdir)
    assert r["files"] == 0 and _reason(ws, "Budget/link.csv") == "link" and _inits(fake) == []
    assert "orbit/Budget/link.csv" in ws.entries()


def test_a_work_file_that_is_not_pacenotes_stays_on_the_mac_and_is_not_counted(tmp_path):
    """Decision PB-332: a file in a call's `.work/` that no archive holds (here a person's scratch file) is like a voice
    print: never retried, never counted, never shown; its entry and its bytes stay, so its call is never wiped."""
    fake, s, ws, wsroot, wsdir = _rig(tmp_path)
    key = "orbit/" + TRANSCRIPT
    _pending(ws, WORK[0], b'{"tip": 1}\n', key)
    _pending(ws, SCRATCH, b"Emily's scratch\n", key)
    r = s.project(PID).upload_pending(wsdir)
    assert r["confirmed"] == 1 and r["files"] == 0 and r["waiting"] == 0 and r["not_synced"] == 0, r
    assert _reason(ws, SCRATCH) == "not_in_archive" and ws.entries()["orbit/" + SCRATCH]["state"] == "pending"
    assert (wsdir / SCRATCH).exists()
    n = len(_inits(fake))
    for _ in range(3):
        r = s.project(PID).upload_pending(wsdir)                       # nothing is sent again for it
        assert r["files"] == 0 and r["waiting"] == 0
    assert len(_inits(fake)) == n


def test_a_call_not_synced_is_not_waiting_and_goes_as_soon_as_its_call_is_synced(tmp_path):
    fake, s, ws, wsroot, wsdir = _rig(tmp_path)
    _m2_call(wsdir)
    _write(wsdir, NOTES, b"# Notes\n")
    _write(wsdir, QUALITY, b'{"local": {}, "judge": {"state": "done"}}')   # PB-367: the quality run and judge
    key = "orbit/" + TRANSCRIPT
    register(ws, wsroot, wsdir / TRANSCRIPT, key)
    r = s.project(PID).upload_pending(wsdir)
    assert r["waiting"] == 0 and r["not_synced"] == 4 and r["files"] == 4, r   # still told to the server as pending
    assert {it["reason"] for it in r["items"]} == {H.CALL_NOT_SYNCED}
    assert {it["kind"] for it in r["items"]} == {"transcript_app", "notes_app", "recording", "recording_meta"}
    _no_paths(r["items"])
    assert r["retry_at"] is not None
    cid = fake.add_call(PID)
    _write(wsdir, SYNC, _sync_record(cid))                             # the call sync ran: no backoff wait for it
    register(ws, wsroot, wsdir / TRANSCRIPT, key)
    r = s.project(PID).upload_pending(wsdir)
    assert r["files"] == 0 and r["not_synced"] == 0 and ws.entries() == {}, r


def test_a_file_that_keeps_failing_backs_off_up_to_an_hour_and_shows_as_not_synced(tmp_path):
    fake, s, ws, wsroot, wsdir = _rig(tmp_path)
    key = "orbit/" + TRANSCRIPT
    _write(wsdir, SYNC, _sync_record(str(uuid.uuid4())))               # a call id the server has no row for
    _pending(ws, TRANSCRIPT, b"[00:00:01] Mike (en): hello\n", key)
    t0 = time.time()
    r = s.project(PID).upload_pending(wsdir)
    assert r["waiting"] == 0 and r["not_synced"] == 1 and r["files"] == 1, r
    assert [it["reason"] for it in r["items"]] == ["not_found"] and r["items"][0]["kind"] == "transcript_app"
    _no_paths(r["items"])
    note = W.upload_note(ws.entries()["orbit/" + TRANSCRIPT])
    assert note["tries"] == 1 and t0 + 290 <= note["retry_at"] <= time.time() + 310
    n = len(_inits(fake))
    r = s.project(PID).upload_pending(wsdir)                           # inside the backoff: not tried again
    assert r["not_synced"] == 1 and len(_inits(fake)) == n
    assert W.upload_note(ws.entries()["orbit/" + TRANSCRIPT])["tries"] == 1
    for _ in range(6):                                                 # each due retry waits longer, up to an hour
        _due_now(wsroot, TRANSCRIPT)
        s.project(PID).upload_pending(wsdir)
    note = W.upload_note(ws.entries()["orbit/" + TRANSCRIPT])
    assert note["tries"] == 7 and W.RETRY_MAX - 5 <= note["retry_at"] - time.time() <= W.RETRY_MAX + 5
    assert len(_inits(fake)) > n                                       # a due retry does send again
    assert [W.retry_delay(i) for i in range(1, 7)] == [300, 600, 1200, 2400, 3600, 3600]
    assert ws.entries()["orbit/" + TRANSCRIPT]["state"] == "pending" and (wsdir / TRANSCRIPT).exists()
    _write(wsdir, TRANSCRIPT, b"[00:00:01] Mike (en): hello again\n")
    ws.mark_pending("orbit/" + TRANSCRIPT, call=key)                  # new bytes: waiting again at once
    assert W.is_waiting(ws.entries()["orbit/" + TRANSCRIPT])


def test_a_flagged_file_shows_as_not_synced(tmp_path):
    """Transfer flags a path in `uploads.json` after the third checksum failure; an older entry may carry it too."""
    fake, s, ws, wsroot, wsdir = _rig(tmp_path)
    _pending(ws, "Budget/plan.csv", b"a\n")
    _pending(ws, "Budget/old.csv", b"b\n")
    s.project(PID).manifest("uploads.json").update("orbit/Budget/plan.csv", flagged=True)
    doc = json.loads((wsroot / "manifest.json").read_text())
    doc["entries"]["orbit/Budget/old.csv"]["flagged"] = True
    (wsroot / "manifest.json").write_text(json.dumps(doc))
    r = s.project(PID).upload_pending(wsdir)
    assert r["waiting"] == 0 and r["not_synced"] == 2, r
    assert r["items"] == [{"kind": "file", "call_id": None, "reason": "flagged"}] * 2
    assert _inits(fake) == []


def test_a_missing_file_that_arrives_waits_again_after_refresh(tmp_path):
    """The recorder marks a path pending before its bytes exist; a pass in between holds it as missing. The app's
    `refresh` (before it picks the projects to ask for) puts it back to waiting once the file is there."""
    ws = Workspace(tmp_path / "w")
    ws.mark_pending("orbit/live/a/x.app.md")
    ws.mark_pending("orbit/live/a/y.app.md")
    assert ws.note_upload("orbit/live/a/x.app.md", reason="missing") and ws.note_upload("orbit/live/a/y.app.md", reason="missing")
    _write(tmp_path / "w" / "orbit", "live/a/x.app.md", b"[00:00:01] Mike (en): hello\n")
    assert ws.clear_stale_holds() == ["orbit/live/a/x.app.md"]
    assert W.is_waiting(ws.entries()["orbit/live/a/x.app.md"])
    assert W.held_reason(ws.entries()["orbit/live/a/y.app.md"]) == "missing"   # still gone: still held
    assert ws.clear_stale_holds() == []


def test_a_file_that_cannot_be_read_backs_off_with_a_reason(tmp_path):
    fake, s, ws, wsroot, wsdir = _rig(tmp_path)
    _pending(ws, "Budget/plan.csv", b"a\n")
    ph = s.project(PID)

    def broken(path):
        raise OSError("unreadable")
    ph.hmac_file = broken
    r = ph.upload_pending(wsdir)
    assert r["waiting"] == 0 and r["not_synced"] == 1 and r["items"][0]["reason"] == "unreadable", r
    assert W.upload_note(ws.entries()["orbit/Budget/plan.csv"])["retry_at"] > time.time() + 200


def test_the_count_matches_the_swift_rule():
    """The same entries as CoreChecks `pb332Parity`: 2 waiting, 2 not synced, the rest never counted."""
    ents = {
        "orbit/live/a/x.app.md": {"state": "pending"},
        "orbit/Budget/plan.csv": {"state": "pending", "upload": {"reason": None}},
        "orbit/live/a/x.app.notes.md": {"state": "pending", "upload": {"reason": "call_not_synced", "retry_at": 1.0}},
        "orbit/live/a/z.md": {"state": "pending", "upload": {"reason": "not_found"}},
        "orbit/live/a/.work/s.txt": {"state": "pending", "upload": {"reason": "not_in_archive"}},
        "orbit/live/a/.work/x.app.voices.json": {"state": "pending"},
        "orbit/live/a/.work/x.app.prompts.json.lock": {"state": "pending"},
        "orbit/gone.csv": {"state": "pending", "upload": {"reason": "missing"}},
        "orbit/.work/old.json": {"state": "pending", "upload": {"reason": "no_call_folder"}},
        "orbit/live/a/x.app.clean.md": {"state": "confirmed"},
    }
    live = {r: e for r, e in ents.items() if not H.never_sent(r[len("orbit/"):])}
    assert sum(W.is_waiting(e) for e in live.values()) == 2
    assert sum(W.is_not_synced(e) for e in live.values()) == 2


def test_note_upload_keeps_codes_only_and_never_touches_a_file(tmp_path):
    ws = Workspace(tmp_path / "w")
    ws.mark_pending("orbit/a.md")
    ws.write_bytes("orbit/a.md", b"x")
    before = ws.entries()["orbit/a.md"]
    assert ws.note_upload("orbit/a.md", kind="notes", call_id="live/2026 weekly sync", reason="bad reason!", tries=2)
    e = ws.entries()["orbit/a.md"]
    assert e["upload"] == {"kind": "notes", "call_id": None, "reason": None, "retry_at": None, "tries": 2}
    assert {k: v for k, v in e.items() if k != "upload"} == before
    assert not ws.note_upload("orbit/a.md", kind="notes", call_id="live/2026 weekly sync", reason="bad reason!", tries=2)
    assert ws.confirm("orbit/a.md", before["hmac_plain"], "obj-1")
    assert "upload" not in ws.entries()["orbit/a.md"]
    assert not ws.note_upload("orbit/a.md", reason="missing")         # not pending: nothing written

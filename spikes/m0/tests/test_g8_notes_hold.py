"""G8 (M2), QA live on 0.36.1 e9f7b76d: a call of a server-only project whose app was stopped after the transcript and
before the notes was uploaded and removed without notes once Continue call moved on, and on Windows a call whose
files left is read only, so it could never get its notes. Such a call now stays on this PC while its notes are
missing, at most NOTES_HOLD_S after the transcript's last write (no AI set up, or notes that keep failing, never hold
it for good), and the shell writes the missing notes at start. Example people: Mike, Emily."""
import json
import os
import time

from livetips_m0 import projects, workspace_m2 as W
from livetips_m0.sx3.workspace import Workspace


def world(tmp_path, notes=None, age=60.0):
    (tmp_path / "proj").mkdir()
    (tmp_path / "projects.json").write_text(json.dumps({"projects": [{"name": "Orbit", "slug": "orbit", "storage_mode": "server",
        "root": str(tmp_path / "proj")}], "current": "orbit"}), encoding="utf-8")
    p = projects.Registry(tmp_path).by_slug("orbit")
    folder = W.project_dir(tmp_path, p) / "live" / "2026-12-24-release-call"
    (folder / ".work").mkdir(parents=True)
    md = folder / "2026-12-24-1000-release-call.app.md"
    md.write_text("# Live transcript: Release call\n[10:00:01] Mike (en): ship it, Emily\n", encoding="utf-8")
    if notes == "beside":
        (folder / "2026-12-24-1000-release-call.app.notes.md").write_text("## Notes\n", encoding="utf-8")
    elif notes == "work":
        (folder / ".work" / "2026-12-24-1000-release-call.app.notes.md").write_text("## Notes\n", encoding="utf-8")
    t = time.time() - age
    os.utime(md, (t, t))
    return p, md


def confirm_all(tmp_path):
    assert W.known(tmp_path)["ok"]
    root = W.ws_root(tmp_path)
    ws = Workspace(root)
    for r in list(ws.entries()):
        ws.stamp(r, "h")
        assert ws.confirm(r, "h", "obj-" + r[-8:], verified_at="2026-12-24T11:00:00Z")


def test_a_call_without_notes_stays_here_after_a_verified_upload(tmp_path):
    p, md = world(tmp_path)
    assert W.notes_pending(md)
    confirm_all(tmp_path)
    W.wipe_confirmed(tmp_path, p, lambda path, e: True)
    assert md.exists(), "the call left this PC before its notes were written"
    assert W.held_calls(tmp_path, "orbit") == 1


def test_a_call_with_its_notes_leaves_as_before(tmp_path):
    for where in ("beside", "work"):
        sub = tmp_path / where
        sub.mkdir()
        p, md = world(sub, notes=where)
        assert not W.notes_pending(md)
        confirm_all(sub)
        W.wipe_confirmed(sub, p, lambda path, e: True)
        assert not md.exists(), where


def test_the_hold_ends_after_its_time_limit(tmp_path):
    p, md = world(tmp_path, age=W.NOTES_HOLD_S + 60)
    assert not W.notes_pending(md)
    confirm_all(tmp_path)
    W.wipe_confirmed(tmp_path, p, lambda path, e: True)
    assert not md.exists()


def test_an_empty_or_missing_transcript_holds_nothing(tmp_path):
    p, md = world(tmp_path)
    md.write_text("", encoding="utf-8")
    assert not W.notes_pending(md)
    assert not W.notes_pending(md.with_name("gone.app.md"))

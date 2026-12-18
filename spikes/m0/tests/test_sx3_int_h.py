"""PB-122-int-H: fixes from the GUI test of 17.12 on Pacenote Dev 5011 (an M2 call, files uploaded, confirmed, wiped).

BUG K: the call page restores its call's files from the server as `downloaded` copies (key `open/<session>/<path>`).
A restored copy is never uploaded again and is wiped by the next pass once its page is gone. The real core script of the
app (RemoteOpen.script, in the Swift source) is run here, so the test pins what the app runs.
BUG L: the follow-up draft of a call whose files were wiped says so in a code, not in an OS message, and writes nothing.

Synthetic data only: the placeholder hosts of the contract, the names Mike and Emily."""
import json
import os
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest

from fake_objects_server import TOKEN, FakeObjectsServer
from livetips_m0 import followup
from livetips_m0.sx3 import api as A
from livetips_m0.sx3 import host as H
from livetips_m0.sx3.transfer import RetryPolicy
from livetips_m0.sx3.workspace import Workspace

APP = Path(__file__).resolve().parents[3]
M0 = Path(__file__).resolve().parents[1]
PID = str(uuid.UUID(int=0x3333))
KEY = bytes(range(32))
FOLDER = "orbit/live/2026-12-17-weekly-sync"
TRANSCRIPT = FOLDER + "/2026-12-17-2008-weekly-sync.app.md"
NOTES = FOLDER + "/2026-12-17-2008-weekly-sync.app.notes.md"
VIDEO = "orbit/video/2026-12-17-2008-weekly-sync.recording.m4a"


def _session(tmp_path):
    fake = FakeObjectsServer(strict_calls=True)
    api = A.SX3Api(fake.api, fake, lambda: TOKEN)
    return fake, H.Session(api, KEY, tmp_path / "support", retry=RetryPolicy(attempts=1, base_delay=0, poll_attempts=2,
                                                                              poll_delay=0), sleep=lambda s: None)


def _script() -> str:
    """The Python the app runs for a page's open, close and sweep (RemoteOpen.script)."""
    src = (APP / "app/Sources/LiveTipsCore/RemoteOpen.swift").read_text(encoding="utf-8")
    m = re.search(r'public static let script = #"""\n(.*?)\n"""#', src, re.S)
    assert m, "RemoteOpen.script not found"
    return m.group(1)


def _run(req: dict) -> dict:
    env = dict(os.environ, PYTHONPATH=str(M0), PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([sys.executable, "-c", _script()], input=json.dumps(req) + "\n", capture_output=True, text=True,
                       cwd=str(M0), env=env, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


def _restore(wsroot: Path, session: str, rels, keep=None):
    """What a call page's open does: the files are adopted as `downloaded` copies of the session."""
    files = []
    stage = wsroot.parent / "workspace-open" / session
    stage.mkdir(parents=True, exist_ok=True)
    for i, rel in enumerate(rels):
        f = stage / "f{}".format(i)
        f.write_bytes(b"restored " + rel.encode())
        files.append({"rel": rel, "path": str(f), "object_id": str(uuid.UUID(int=0x100 + i))})
    out = _run({"op": "adopt", "root": str(wsroot), "session": session, "keep": keep or [session], "files": files, "max_days": 7.0})
    assert sorted(out["opened"]) == sorted(rels), out
    return out


def _inits(fake):
    return [c for c in fake.calls if c[0] == "POST" and c[1] == "/v1/objects/init"]


# ---------------------------------------------------------------- BUG K: a restored copy

def test_a_restored_copy_is_never_uploaded_again(tmp_path):
    fake, s = _session(tmp_path)
    wsroot = tmp_path / "support" / "workspace"
    _restore(wsroot, "s1", [TRANSCRIPT, NOTES, VIDEO])
    ents = Workspace(wsroot).entries()
    assert {e["state"] for e in ents.values()} == {"downloaded"}
    r = s.project(PID).upload_pending(wsroot / "orbit")
    assert r["files"] == 0 and r["confirmed"] == 0 and r["stopped"] is None
    assert _inits(fake) == [] and fake.objects == {}                    # nothing sent, not even a request to init
    assert {e["state"] for e in Workspace(wsroot).entries().values()} == {"downloaded"}   # and still not pending


def test_the_pass_wipes_a_restored_copy_whose_page_is_gone_and_keeps_an_open_one(tmp_path):
    wsroot = tmp_path / "support" / "workspace"
    _restore(wsroot, "gone", [TRANSCRIPT, VIDEO])
    _restore(wsroot, "open", ["orbit/live/2026-12-17-weekly-sync/2026-12-17-2013-weekly-sync.app.md"],
             keep=["gone", "open"])      # the open page's adopt keeps the other session's files
    out = _run({"op": "sweep", "root": str(wsroot), "keep": ["open"], "max_days": 7.0})   # RemoteOpen.sweepSync
    assert sorted(out["wiped"]) == sorted([TRANSCRIPT, VIDEO])
    assert not (wsroot / TRANSCRIPT).exists() and not (wsroot / VIDEO).exists()
    assert (wsroot / "orbit/live/2026-12-17-weekly-sync/2026-12-17-2013-weekly-sync.app.md").exists()
    assert list(out["entries"]) == ["orbit/live/2026-12-17-weekly-sync/2026-12-17-2013-weekly-sync.app.md"]
    out = _run({"op": "sweep", "root": str(wsroot), "keep": [], "max_days": 7.0})
    assert not any(wsroot.joinpath("orbit").rglob("*.md")) and out["entries"] == {}


def test_the_sweep_keeps_an_edited_restored_copy_pending(tmp_path):
    """The person's own change to an opened file is data: it stays, turns pending, and goes to the server like any edit."""
    wsroot = tmp_path / "support" / "workspace"
    _restore(wsroot, "gone", [TRANSCRIPT, NOTES])
    time.sleep(0.05)
    (wsroot / NOTES).write_bytes(b"restored and edited by Emily\n")
    out = _run({"op": "sweep", "root": str(wsroot), "keep": [], "max_days": 7.0})
    assert out["wiped"] == [TRANSCRIPT] and (wsroot / NOTES).read_bytes() == b"restored and edited by Emily\n"
    assert out["entries"][NOTES]["state"] == "pending"


def test_the_app_start_wipe_also_drops_restored_copies(tmp_path):
    """A crash with a page open: the copy is recorded older than the window, so no upcoming call keeps it."""
    wsroot = tmp_path / "support" / "workspace"
    _restore(wsroot, "crashed", [TRANSCRIPT])
    rep = Workspace(wsroot).wipe_app_start(needed_calls=[])
    assert rep["wiped"] == [TRANSCRIPT] and not (wsroot / TRANSCRIPT).exists()


# ---------------------------------------------------------------- BUG L: the follow-up draft of a wiped call

def test_the_draft_of_a_wiped_call_says_why_in_a_code_and_writes_nothing(tmp_path, monkeypatch, capsys):
    called = []
    monkeypatch.setattr(followup, "ask_json", lambda *a: called.append(a) or ({"body": "x"}, None))
    md = tmp_path / "workspace" / "orbit" / "live" / "2026-12-17-weekly-sync" / "call.app.md"      # the folder is gone too
    assert followup.main(["--md", str(md)]) == 1
    out = json.loads(capsys.readouterr().out.strip())
    assert out == {"ok": False, "error": "transcript_missing"}
    assert "Errno" not in json.dumps(out) and called == []                # no model call, no OS message
    assert not (tmp_path / "workspace").exists()                          # nothing created where the call used to be


def test_a_wipe_during_the_draft_gives_the_same_code(tmp_path, monkeypatch, capsys):
    md = tmp_path / "call.md"
    md.write_text("[13:01:04] Mike (en): Let's plan.\n", encoding="utf-8")

    def wiped(*a, **k):
        md.unlink()
        raise FileNotFoundError(2, "No such file or directory", str(md))

    monkeypatch.setattr(followup, "draft", wiped)
    assert followup.main(["--md", str(md)]) == 1
    assert json.loads(capsys.readouterr().out.strip()) == {"ok": False, "error": "transcript_missing"}
    assert list(tmp_path.iterdir()) == []                                 # no stamp file recreated next to a wiped call


def test_a_draft_of_a_call_on_disk_still_works(tmp_path, monkeypatch, capsys):
    md = tmp_path / "call.md"
    md.write_text("[13:01:04] Emily (en): Let's plan.\n", encoding="utf-8")
    monkeypatch.setattr(followup, "ask_json", lambda *a: ({"subject": "Plan", "body": "Draft"}, None))
    assert followup.main(["--md", str(md)]) == 0
    assert json.loads(capsys.readouterr().out.strip())["ok"] is True


def test_a_draft_from_a_restored_copy_writes_no_stamp_next_to_it(tmp_path, monkeypatch, capsys):
    """The app restores a wiped call as a temporary copy and passes --no-stamp: nothing is left in the call's folder."""
    md = tmp_path / "live" / "call.app.md"
    md.parent.mkdir()
    md.write_text("[13:01:04] Mike (en): Let's plan.\n", encoding="utf-8")
    monkeypatch.setattr(followup, "ask_json", lambda *a: ({"subject": "Plan", "body": "Draft"}, None))
    before = sorted(p.name for p in tmp_path.rglob("*"))
    assert followup.main(["--md", str(md), "--no-stamp"]) == 0
    assert json.loads(capsys.readouterr().out.strip())["ok"] is True
    assert sorted(p.name for p in tmp_path.rglob("*")) == before


def test_another_missing_file_is_not_reported_as_a_wiped_transcript(tmp_path, monkeypatch, capsys):
    md = tmp_path / "call.md"
    md.write_text("[13:01:04] Emily (en): Let's plan.\n", encoding="utf-8")

    def broken(*a, **k):
        raise FileNotFoundError(2, "No such file or directory", "/missing/claude")

    monkeypatch.setattr(followup, "draft", broken)
    assert followup.main(["--md", str(md)]) == 1
    out = json.loads(capsys.readouterr().out.strip())
    assert out["ok"] is False and out["error"] != "transcript_missing" and "claude" in out["error"]

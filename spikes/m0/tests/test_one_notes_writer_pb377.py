"""PB-377: a call never has two notes runs at once. A run outlives an app that quit, so after a restart the app does not
know about it; the lock in the state folder does. A second run asks no AI, writes nothing and says busy."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from livetips_m0 import callnotes, filelock

CALL = "2026-12-20-sync-with-mike.app.md"

HOLDER = """
import sys, time
from livetips_m0 import callnotes
def slow(md, *a, **k):
    print("started", flush=True)
    time.sleep(60)
callnotes.make_notes = slow
sys.exit(callnotes.main(["--md", sys.argv[1]]))
"""


@pytest.fixture
def call(tmp_path, monkeypatch):
    monkeypatch.setenv("LT_AI_STATE", str(tmp_path / "state" / "ai-routes.json"))
    monkeypatch.setattr(callnotes, "BUSY_WAIT_S", 0.2)
    folder = tmp_path / "live"
    folder.mkdir()
    md = folder / CALL
    md.write_text("# Live transcript: Sync\n[10:00:01] Mike (en): hello\n", encoding="utf-8")
    return md


@pytest.fixture
def ran(monkeypatch):
    seen = []

    def fake(kind):
        def run(md, *a, **k):
            seen.append(kind)
            return {"ok": True, "path": "x", "coverage": "", "cost_usd": 0.0, "error": None}
        return run
    monkeypatch.setattr(callnotes, "make_notes", fake("full"))
    monkeypatch.setattr(callnotes, "make_meeting_only", fake("meeting"))
    return seen


def last(capsys):
    return json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def test_a_run_of_an_app_that_quit_keeps_the_second_one_out(call, ran, capsys):
    env = dict(os.environ, PYTHONPATH=str(Path(callnotes.__file__).parents[1]))
    p = subprocess.Popen([sys.executable, "-c", HOLDER, str(call)], stdout=subprocess.PIPE, env=env)
    try:
        assert p.stdout.readline().strip() == b"started"
        for extra in ([], ["--meeting"], ["--rewrite"]):
            assert callnotes.main(["--md", str(call), *extra]) == callnotes.BUSY_EXIT == 75
            res = last(capsys)
            assert res["busy"] is True and res["ok"] is False and res["cost_usd"] is None
        assert ran == []
    finally:
        p.kill()
        p.wait()
        p.stdout.close()
    end = time.monotonic() + 10       # the lock goes with the process, also a killed one
    while callnotes.main(["--md", str(call)]) == callnotes.BUSY_EXIT and time.monotonic() < end:
        pass
    assert ran == ["full"]


def test_the_named_copy_and_a_moved_call_share_the_lock(call, ran):
    named = call.parent.parent / "other" / CALL.replace(".md", ".named.md")
    assert callnotes.run_lock_path(named) == callnotes.run_lock_path(call)
    with callnotes.one_writer(call) as mine:
        assert mine
        assert callnotes.main(["--md", str(named)]) == callnotes.BUSY_EXIT
        assert callnotes.main(["--md", str(call.parent / "2026-12-21-review.app.md")]) == 0      # another call is free
    assert ran == ["full"]


def test_the_lock_file_is_the_one_the_mac_app_looks_at(call):
    # CallTag.of on the Mac: the first 6 bytes of SHA-256 of the file name without .md, in <app root>/state/notes-running
    from livetips_m0.analytics import call_tag
    p = callnotes.run_lock_path(call)
    assert p.parent == call.parent.parent / "state" / "notes-running"
    assert p.name == call_tag(CALL[:-3]) + ".lock"


def test_make_after_the_first_run_adds_only_the_meeting_notes(call, ran):
    """What to write is decided once the lock is ours: the notes the first run left are not written in full again."""
    callnotes.call_layout.place(CALL[:-3] + ".notes.md", call.parent).write_text("notes", encoding="utf-8")
    assert callnotes.main(["--md", str(call), "--meeting"]) == 0
    assert ran == ["meeting"]


def test_a_state_folder_without_locks_never_stops_the_notes(call, ran, monkeypatch):
    def refuse(f, timeout=None):
        raise OSError(95, "not supported")
    monkeypatch.setattr(filelock, "lock", refuse)
    assert callnotes.main(["--md", str(call)]) == 0
    assert ran == ["full"]

"""The audio a quit or a crash left to transcribe (PB-262) is dropped only when the call is really gone.

finish_tails used to drop the spool whenever the transcript was not at its recorded path. On both platforms that path
can be missing for a call that still exists: the call was moved to another project (Change project) or the project
folder sits on a drive that is not reachable now (Google Drive offline, a disk not mounted). A write that fails (a
locked or read-only transcript) dropped each segment too, and a call deleted while the finisher ran came back as a new
file. A call the person deleted stays deleted: its audio goes, as before.
"""
import importlib.util
import json
import os
import queue
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

SRC = Path(__file__).absolute().parents[3] / "recorder" / "src" / "transcriber.py"
sys.path.insert(0, str(SRC.parent))
NAME = "2026-12-14-1000-weekly-sync.app.md"
FOLDER = "2026-12-14-weekly-sync"


@pytest.fixture(scope="module")
def T():
    spec = importlib.util.spec_from_file_location("lt_transcriber_tailkept", SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["lt_transcriber_tailkept"] = mod
    spec.loader.exec_module(mod)
    return mod


def segs(T, n):
    t0 = 1_800_000_000.0
    rng = np.random.default_rng(7)
    return [T.Segment("them" if i % 2 else "me", t0 + i * 5.0, t0 + (i + 1) * 5.0,
                      (rng.standard_normal(int(T.SR * 5.0)) * 0.05).astype(np.float32), voiced_s=4.5) for i in range(n)]


def projects(data: Path, *roots: Path):
    (data / "projects.json").write_text(json.dumps({"projects": [
        {"name": r.name, "slug": r.name, "root": str(r)} for r in roots]}), encoding="utf-8")


@pytest.fixture
def left(T, tmp_path):
    """A call of project `proj` whose recorder died with 4 segments still to transcribe."""
    state, control = tmp_path / "state", tmp_path / "control"
    state.mkdir()
    control.mkdir()
    root = tmp_path / "proj"
    out = root / "live" / FOLDER / NAME
    out.parent.mkdir(parents=True)
    out.write_text("# Live transcript: Weekly sync\n\n", encoding="utf-8")
    projects(tmp_path, root)
    dead = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    pid = dead.pid
    dead.kill()
    dead.wait()
    q: "queue.Queue" = queue.Queue()
    for s in segs(T, 4):
        q.put(s)
    status = {"state": "stopping", "file": str(out)}
    spool, _ = T.tail_begin(state, control, out, q, None, status,
                            lambda: T.write_json_atomic(state / "status.json", status),
                            cfg={"model": "fake", "langs": ["en"], "me_lang": "en"}, pid=pid)
    return state, root, out, spool


def finish(T, state, **kw):
    return T.finish_tails(state, whisper_factory=lambda cfg: T.FakeWhisper(cfg), live=lambda: False, **kw)


def rec(spool):
    return json.loads(spool.record.read_text("utf-8"))


def test_a_call_moved_to_another_project_is_finished_where_it_is_now(T, left, tmp_path):
    state, root, out, spool = left
    other = tmp_path / "other"
    (other / "live").mkdir(parents=True)
    shutil.move(str(out.parent), str(other / "live" / FOLDER))
    projects(tmp_path, root, other)
    assert finish(T, state) == 1
    moved = other / "live" / FOLDER / NAME
    assert moved.read_text("utf-8").count("(5.0s)") == 4
    assert not out.exists() and not out.parent.exists()          # nothing comes back at the old place
    assert rec(spool)["state"] == "done" and rec(spool)["file"] == str(moved)


def test_a_folder_that_is_not_reachable_keeps_the_audio_until_it_is_back(T, left, tmp_path):
    state, root, out, spool = left
    away = tmp_path / "drive-offline"
    shutil.move(str(root), str(away))                             # the project folder is not there for now
    assert finish(T, state) == 0
    assert len(spool.pending()) == 4 and rec(spool)["state"] != "done"
    assert not root.exists()                                      # no empty folder made in its place
    shutil.move(str(away), str(root))                             # the drive is back
    assert finish(T, state) == 1
    assert out.read_text("utf-8").count("(5.0s)") == 4


def test_a_deleted_call_stays_deleted_and_its_audio_goes(T, left):
    state, root, out, spool = left
    shutil.rmtree(out.parent)                                     # the person deleted the call
    assert finish(T, state) == 0
    assert not out.exists() and not out.parent.exists()
    assert rec(spool)["state"] == "done" and not spool.dir.exists()


def test_a_project_removed_from_pacenote_with_its_folder_drops_the_audio(T, left, tmp_path):
    state, root, out, spool = left
    shutil.rmtree(root)
    projects(tmp_path)                                            # no project has that folder any more
    assert finish(T, state) == 0
    assert rec(spool)["state"] == "done" and not spool.dir.exists() and not root.exists()


def test_a_call_deleted_while_it_is_finished_does_not_come_back(T, left, monkeypatch):
    state, root, out, spool = left
    real = T.asr_segment
    calls = []

    def asr(*a, **k):
        calls.append(1)
        if len(calls) == 2:
            shutil.rmtree(out.parent)                             # deleted in the middle of the finish
        return real(*a, **k)

    monkeypatch.setattr(T, "asr_segment", asr)
    finish(T, state)
    assert not out.exists() and not out.parent.exists()
    assert rec(spool)["state"] == "done" and not spool.dir.exists()


def test_a_transcript_that_cannot_be_written_keeps_every_segment(T, left):
    state, root, out, spool = left
    os.chmod(out, stat.S_IREAD)                                   # locked or read-only for now
    try:
        assert finish(T, state) == 0
        assert len(spool.pending()) == 4
        r = rec(spool)
        assert r["state"] == "finishing" and r["pid"] == 0 and r["pending"] == 4
    finally:
        os.chmod(out, stat.S_IREAD | stat.S_IWRITE)
    assert finish(T, state) == 1
    assert out.read_text("utf-8").count("(5.0s)") == 4


def test_a_transcript_locked_in_the_middle_keeps_what_is_not_written(T, left, monkeypatch):
    state, root, out, spool = left
    real = T.asr_segment
    calls = []

    def asr(*a, **k):
        calls.append(1)
        if len(calls) == 3:
            os.chmod(out, stat.S_IREAD)
        return real(*a, **k)

    monkeypatch.setattr(T, "asr_segment", asr)
    try:
        assert finish(T, state) == 0
        assert rec(spool)["state"] == "finishing" and rec(spool)["pid"] == 0
        assert len(spool.pending()) == 2                           # the segment in hand and the one after it
    finally:
        os.chmod(out, stat.S_IREAD | stat.S_IWRITE)
    monkeypatch.setattr(T, "asr_segment", real)
    assert finish(T, state) == 1
    assert out.read_text("utf-8").count("(5.0s)") == 4              # no row lost: a done segment has its row


def test_a_project_root_written_another_way_is_still_the_project(T, left, tmp_path):
    state, root, out, spool = left
    (tmp_path / "projects.json").write_text(json.dumps({"projects": [
        {"name": "proj", "slug": "proj", "root": str(root) + os.sep}, {"name": "x", "slug": "x", "root": str(root / ".." / "x")}]}),
        encoding="utf-8")
    away = tmp_path / "drive-offline"
    shutil.move(str(root), str(away))
    assert finish(T, state) == 0 and len(spool.pending()) == 4      # offline, not deleted

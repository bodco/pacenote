"""Review of 4e34fc27: the folder leaves, or the call moves, in the middle of the finish; one locked call and the rest."""
import json, os, queue, shutil, stat, subprocess, sys
import pytest
from test_tail_spool_kept import T, left, finish, rec, projects, segs, FOLDER, NAME  # noqa: F401


def in_the_middle(T, monkeypatch, act):
    real, calls = T.asr_segment, []

    def asr(*a, **k):
        calls.append(1)
        if len(calls) == 2:
            act()
        return real(*a, **k)
    monkeypatch.setattr(T, "asr_segment", asr)
    return real


def test_a_drive_that_goes_away_in_the_middle_keeps_the_rest(T, left, tmp_path, monkeypatch):
    state, root, out, spool = left
    away = tmp_path / "drive-offline"
    real = in_the_middle(T, monkeypatch, lambda: shutil.move(str(root), str(away)))
    finish(T, state)
    monkeypatch.setattr(T, "asr_segment", real)
    assert len(spool.pending()) == 3, "the audio was dropped"
    shutil.move(str(away), str(root))
    assert finish(T, state) == 1
    assert out.read_text("utf-8").count("(5.0s)") == 4


def test_a_call_moved_in_the_middle_is_finished_where_it_is(T, left, tmp_path, monkeypatch):
    state, root, out, spool = left
    other = tmp_path / "other"
    (other / "live").mkdir(parents=True)
    projects(tmp_path, root, other)
    real = in_the_middle(T, monkeypatch, lambda: shutil.move(str(out.parent), str(other / "live" / FOLDER)))
    finish(T, state)
    monkeypatch.setattr(T, "asr_segment", real)
    finish(T, state)
    assert (other / "live" / FOLDER / NAME).read_text("utf-8").count("(5.0s)") == 4


def test_a_locked_call_does_not_hold_the_others(T, left, tmp_path):
    state, root, out, spool = left
    dead = json.loads(spool.record.read_text("utf-8"))["pid"]
    outs = [out]
    for i in range(4):                       # the order is by a hash of the path: lock whichever comes first
        o = root / "live" / f"2026-12-15-call-{i}" / f"2026-12-15-1{i}00-call-{i}.app.md"
        o.parent.mkdir(parents=True)
        o.write_text("# Live transcript: x\n\n", encoding="utf-8")
        q = queue.Queue()
        for s in segs(T, 1):
            q.put(s)
        T.tail_begin(state, tmp_path / "control", o, q, None, {"state": "stopping", "file": str(o)}, lambda: None,
                     cfg={"model": "fake", "langs": ["en"], "me_lang": "en"}, pid=dead)
        outs.append(o)
    first = sorted((state / "tails").glob("*.json"))[0]
    locked = json.loads(first.read_text("utf-8"))["file"]
    os.chmod(locked, stat.S_IREAD)
    try:
        assert finish(T, state) == 4, "one locked transcript stopped the others"
    finally:
        os.chmod(locked, stat.S_IREAD | stat.S_IWRITE)

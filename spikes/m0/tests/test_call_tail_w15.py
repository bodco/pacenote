"""W15 (A22, A25): the Windows end of a call follows CallTail.swift and DeadCall.swift (CallTailChecks, DeadCallChecks)."""
import json
from datetime import datetime

from livetips_m0 import call_tail as ct


def _rec(data, name, **o):
    d = data / "state" / "tails"
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(json.dumps(o), encoding="utf-8")


def _status(data, **o):
    (data / "state").mkdir(parents=True, exist_ok=True)
    (data / "state" / "status.json").write_text(json.dumps(o), encoding="utf-8")


def test_a_tail_is_running_while_its_recorder_lives_and_left_over_when_it_is_gone(tmp_path):
    md = str(tmp_path / "call" / "2026-12-21-sync.md")
    _rec(tmp_path, "a.json", file=md, state="finishing", pending=7, lines=12, pid=4242)
    r = ct.record(tmp_path, md, alive=lambda p: p == 4242)
    assert r["running"] and not r["leftover"] and r["pending"] == 7
    assert ct.finishing(tmp_path, md, alive=lambda p: p == 4242)
    assert ct.orphan_notes(r) == "wait"
    gone = ct.record(tmp_path, md, alive=lambda p: False)
    assert gone["leftover"] and not gone["running"]
    assert ct.orphan_notes(gone) == "skip"
    assert ct.launch(tmp_path, alive=lambda p: False)["finish"] is True


def test_a_done_tail_publishes_its_notes_and_needs_no_finisher(tmp_path):
    md = str(tmp_path / "2026-12-21-sync.md")
    _rec(tmp_path, "a.json", file=md, state="done", pending=0, lines=20, pid=0)
    r = ct.record(tmp_path, md)
    assert ct.orphan_notes(r) == "publish" and not ct.finishing(tmp_path, md)
    assert ct.orphan_notes(None) == "publish"
    out = ct.launch(tmp_path, alive=lambda p: False)
    assert out == {"closed": False, "finish": False, "busy": []}


def test_the_record_is_found_by_file_name_after_the_call_folder_moved(tmp_path):
    _rec(tmp_path, "a.json", file="C:/old/2026-12-21-sync.md", state="paused", pid=7)
    assert ct.finishing(tmp_path, "D:/new/2026-12-21-sync.md", alive=lambda p: True)


def test_bad_records_are_skipped(tmp_path):
    _rec(tmp_path, "a.json", state="finishing")
    (tmp_path / "state" / "tails" / "b.json").write_text("{", encoding="utf-8")
    assert ct.records(tmp_path) == []


def test_a_live_status_with_no_recorder_behind_it_is_closed_at_launch(tmp_path):
    _status(tmp_path, state="loading_model", file="x.md", lines=0)
    (tmp_path / "state" / "pid").write_text("999999", encoding="utf-8")
    out = ct.launch(tmp_path, alive=lambda p: False)
    assert out["closed"]
    s = json.loads((tmp_path / "state" / "status.json").read_text(encoding="utf-8"))
    assert s["state"] == "stopped" and s["closed_by"] == "app" and s["file"] == "x.md" and s["stopped_at"]


def test_a_live_recorder_or_a_stopped_status_is_left_alone(tmp_path):
    _status(tmp_path, state="recording")
    (tmp_path / "state" / "pid").write_text("4242", encoding="utf-8")
    assert not ct.close_if_dead(tmp_path, alive=lambda p: p == 4242)
    assert not ct.close_if_dead(tmp_path, engine_running=True, alive=lambda p: False)
    _status(tmp_path, state="stopped")
    assert not ct.close_if_dead(tmp_path, alive=lambda p: False)


def test_no_pid_file_counts_as_dead_and_rules_match_the_mac():
    assert ct.is_dead("standby", False, None)
    assert not ct.is_dead("stopping", False, None)
    assert ct.skips_notes(0) and not ct.skips_notes(1)
    s = ct.stopped_status({"state": "recording", "lines": 3}, datetime(2026, 12, 21, 10, 5, 7))
    assert s == {"state": "stopped", "lines": 3, "stopped_at": "10:05:07", "closed_by": "app"}


def test_cli_answers_one_json_line(tmp_path, capsys):
    assert ct.main(["finishing", "--data", str(tmp_path), "--file", "x.md"]) == 0
    assert json.loads(capsys.readouterr().out) == {"finishing": False, "notes": "publish"}

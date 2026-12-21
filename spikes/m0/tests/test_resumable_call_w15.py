"""W15 (parity A16, PB-130): continue an ended call on Windows (resumable_call.py; ResumableCallCore.swift)."""
import os
import datetime as dt
import io
import json

from livetips_m0 import resumable_call as rc

T0 = dt.datetime(2026, 12, 21, 10, 0, 0)


def _call(tmp_path):
    md = tmp_path / "Documents" / "Pacenote" / "live" / "2026-12-21-0930-weekly.app.md"
    md.parent.mkdir(parents=True)
    md.write_text("# Live transcript: Weekly\n", encoding="utf-8")
    return str(md)


def test_the_ended_call_is_offered_for_60_minutes_with_its_request_plus_resume_file(tmp_path):
    data, md = tmp_path / "data", _call(tmp_path)
    req = {"title": "Weekly", "langs": ["en"], "project_dir": str(tmp_path / "Documents" / "Pacenote")}
    rc.save(data, rc.at_part_end(None, md, T0, req, T0 - dt.timedelta(minutes=30), 12, renamed="Weekly with Mike"))
    o = rc.offer(data, T0 + dt.timedelta(minutes=59))
    assert o == {"file": md, "title": "Weekly with Mike", "until": "2026-12-21T11:00:00", "parts": 1}
    r = rc.start_request(data, T0 + dt.timedelta(minutes=5))
    assert r == {**req, "title": "Weekly with Mike", "resume_file": md}, "the part 1 request, renamed, plus resume_file"
    if os.name == "nt":
        assert rc.offer(data, T0, page=md.upper()) is not None, "Windows paths compare without case"
    assert rc.offer(data, T0, page=md + "x") is None, "another call's page shows no button"
    assert rc.offer(data, T0 + dt.timedelta(minutes=60)) is None and rc.load(data) is None, "the window passed: the offer ends"


def test_parts_add_up_and_a_gone_transcript_or_another_start_end_the_offer(tmp_path, monkeypatch, capsys):
    data, md = tmp_path / "data", _call(tmp_path)
    first = rc.at_part_end(None, md, T0, {"title": "Weekly"}, T0 - dt.timedelta(minutes=20), 5)
    second = rc.at_part_end(first, md, T0 + dt.timedelta(minutes=30), {"title": "x", "resume_file": md}, T0 + dt.timedelta(minutes=10), 7)
    assert second["request"] == {"title": "Weekly"} and [p["lines"] for p in second["parts"]] == [5, 7]
    assert rc.at_part_end(first, md + ".other", T0, {"title": "New"}, None)["parts"][0]["lines"] == 0, "another call starts fresh"
    rc.save(data, second)
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    assert rc.main(["clear", "--data", str(data), "--why", "other_start"]) == 0 and rc.load(data) is None
    rc.save(data, second)
    (tmp_path / "Documents" / "Pacenote" / "live" / "2026-12-21-0930-weekly.app.md").unlink()
    assert rc.offer(data, T0 + dt.timedelta(minutes=31)) is None and rc.load(data) is None
    capsys.readouterr()
    assert rc.main(["start", "--data", str(data)]) == 1
    assert json.loads(capsys.readouterr().out) == {"ok": False, "error": "nothing to continue"}


def test_the_cli_writes_the_state_at_a_parts_end(tmp_path, monkeypatch, capsys):
    data, md = tmp_path / "data", _call(tmp_path)
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"file": md, "request": {"title": "Weekly"}, "started": "2026-12-21T09:30:00", "lines": 3})))
    assert rc.main(["ended", "--data", str(data), "--now", "2026-12-21T10:00:00"]) == 0
    assert json.loads(capsys.readouterr().out)["offer"]["until"] == "2026-12-21T11:00:00"
    raw = (data / "state" / "resumable-call.json").read_bytes()
    assert b"\r\n" not in raw

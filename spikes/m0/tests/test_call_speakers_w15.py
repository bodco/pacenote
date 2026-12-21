"""W15 (A14): the call page's speakers on Windows follow the Mac's CallSpeakers (CoreChecks CallSpeakers)."""
import io
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from livetips_m0 import call_speakers as CS  # noqa: E402

MD = """# Live transcript: Weekly sync with Mike

[10:00:01] Me (en): Hi Mike, hi Emily.
[10:00:05] Other [S1] (en): Hello, good to see you.
[10:00:09] Other [S2] (en): Hi, I am here too.
[10:00:15] Other [S1] (en): Let's start with the dates.
[10:00:20] Other [S3] (en): Sorry, I joined late.
[10:00:25] Other (en): An untagged line.
"""

SNAP = {"clusters": {"S1": {"name": "Mike", "seconds": 12.0, "side": "client", "suggestions": [{"name": "Mike"}]},
                     "S2": {"name": None, "seconds": 4.0},
                     "S3": {"name": "Emily", "seconds": 2.5, "named_by": "meet"},
                     "S4": {"name": "Gone", "seconds": 1.0}},
        "merged": {"S4": "S1"}, "overrides": {"10:00:20": "S2"}, "edited_at": 1797840000.5}


def call(tmp, snap=SNAP, voices=None):
    d = tmp / "live" / "2026-12-20-1000-weekly"
    (d / ".work").mkdir(parents=True)
    md = d / "2026-12-20-1000-weekly.app.md"
    md.write_text(MD, encoding="utf-8", newline="")
    if snap is not None:
        (d / ".work" / "2026-12-20-1000-weekly.app.speakers.json").write_text(json.dumps(snap), encoding="utf-8")
    if voices is not None:
        (d / ".work" / "2026-12-20-1000-weekly.app.voices.json").write_text(json.dumps(voices), encoding="utf-8")
    return md


def run(argv):
    buf = io.StringIO()
    with redirect_stdout(buf):
        CS.main(argv)
    return json.loads(buf.getvalue())


def test_the_page_shows_what_named_md_says(tmp_path):
    md = call(tmp_path)
    v = run(["view", "--md", str(md)])
    assert v["editable"] is True and v["voices"] is False and v["editedAt"] == 1797840000.5
    assert [s["id"] for s in v["speakers"]] == ["S1", "S2", "S3"]               # S4 merged away
    assert [s["display"] for s in v["speakers"]] == ["Mike", "Speaker 2", "Emily"]
    who = [(ln["t"], ln["who"], ln["sid"], ln["me"]) for ln in v["lines"]]
    assert who == [("10:00:01", "Me", None, True), ("10:00:05", "Mike", "S1", False), ("10:00:09", "Speaker 2", "S2", False),
                   ("10:00:15", "Mike", "S1", False), ("10:00:20", "Speaker 2", "S2", False),   # the PM's fix wins over S3
                   ("10:00:25", "Other", None, False)]
    assert {s["id"]: s["lines"] for s in v["speakers"]} == {"S1": 2, "S2": 2, "S3": 0}
    assert v["speakers"][0]["side"] == "client" and v["speakers"][0]["suggestions"] == ["Mike"]


def test_remember_defaults_as_fromfile_edit_learns(tmp_path):
    v = run(["view", "--md", str(call(tmp_path, voices={"auto": ["S2"], "remember": True}))])
    assert v["voices"] is True
    assert {s["id"]: s["remember"] for s in v["speakers"]} == {"S1": True, "S2": False, "S3": False}   # auto, Meet name
    s = CS.Speakers(MD, dict(SNAP, remember={"S2": True}), {"auto": ["S2"], "remember": False})
    assert {x["id"]: x["remember"] for x in s.speakers} == {"S1": False, "S2": True, "S3": False}       # a public call


def test_a_name_another_speaker_has_is_a_merge_and_said_by_a_new_person_makes_one(tmp_path):
    md = call(tmp_path)
    assert run(["plan", "--md", str(md), "--rename", "S2=mike "]) == {"ok": True, "args": ["--merge", "S2=S1"]}
    assert run(["plan", "--md", str(md), "--rename", "S2=Emily Stone"]) == {"ok": True, "args": ["--name", "S2=Emily Stone"]}
    assert run(["plan", "--md", str(md), "--rename", "S1=Mike"])["args"] == ["--name", "S1=Mike"]
    assert run(["plan", "--md", str(md), "--line", "10:00:09=Emily"]) == {"ok": True, "args": ["--fix", "10:00:09=S3"]}
    assert run(["plan", "--md", str(md), "--line", "10:00:09=Ann Lee"]) == {"ok": True, "args": ["--fix", "10:00:09=@Ann Lee"]}
    assert run(["plan", "--md", str(md), "--remember", "S1=off", "--side", "S2=team"])["args"] == \
        ["--remember", "S1=off", "--side", "S2=team"]


def test_refusals_never_reach_the_recorder(tmp_path):
    md = call(tmp_path)
    assert run(["plan", "--md", str(md), "--rename", "S2=  "])["error"] == "empty_name"
    assert run(["plan", "--md", str(md), "--rename", "S9=Mike"])["error"] == "no_speaker"
    assert run(["plan", "--md", str(md), "--rename", "S4=Mike"])["error"] == "no_speaker"        # merged away
    assert run(["plan", "--md", str(md), "--line", "10:59:59=Mike"])["error"] == "no_line"
    assert run(["plan", "--md", str(md), "--merge", "S1=S1"])["error"] == "no_speaker"
    assert run(["plan", "--md", str(md), "--side", "S1=boss"])["error"] == "no_speaker"
    assert run(["plan", "--md", str(md)])["error"] == "nothing"
    md2 = call(tmp_path / "old", snap=None)
    v = run(["view", "--md", str(md2)])
    assert v["editable"] is False and v["speakers"] == [] and v["lines"][1]["who"] == "Speaker 1" and v["lines"][5]["who"] == "Other"
    assert run(["plan", "--md", str(md2), "--line", "10:00:05=Mike"])["error"] == "not_editable"

"""W15 (parity E2): the call page edits Decisions and Risks row by row; call_lists takes the PM's edit first."""
import json

from livetips_m0 import call_history, call_layout, call_page_edit


def call(tmp_path):
    md = tmp_path / "live" / "2026-12-21-weekly" / "2026-12-21-1000-weekly.app.md"
    md.parent.mkdir(parents=True)
    md.write_text("# Live transcript: Weekly\n\n[00:00:01] Mike (en): we ship on Friday\n", encoding="utf-8")
    tips = call_layout.sidecar(str(md), ".tips.jsonl")
    tips.parent.mkdir(parents=True, exist_ok=True)
    live = {"kind": "situation", "decisions": [{"text": "Ship on Friday", "by": "Mike"}, "Keep the old plan"],
            "risks": [{"what": "QA is late"}], "asks": [{"what": "Who pays?", "type": "question"}]}
    tips.write_text(json.dumps(live) + "\n", encoding="utf-8")
    return md, tips


def test_the_page_shows_the_live_lists(tmp_path):
    md, _ = call(tmp_path)
    l = call_history.page(md)["lists"]
    assert [(d["text"], d["by"]) for d in l["decisions"]] == [("Ship on Friday", "Mike"), ("Keep the old plan", "")]
    assert [r["text"] for r in l["risks"]] == ["QA is late"] and l["decisions_from"] == "live"


def test_an_edit_replaces_one_list_and_keeps_owners_and_the_other(tmp_path):
    md, tips = call(tmp_path)
    r = call_page_edit.save(md, "decisions", [{"text": "Ship on Friday"}, {"text": "Move the demo \u2014 to May"}], now="2026-12-21T10:00:00Z")
    assert [(d["text"], d["by"]) for d in r["lists"]["decisions"]] == [("Ship on Friday", "Mike"), ("Move the demo - to May", "")]
    assert r["lists"]["decisions_from"] == "pm" and r["lists"]["risks_from"] == "live"
    last = json.loads(tips.read_text(encoding="utf-8").splitlines()[-1])
    assert last["source"] == "call_page" and last["lists"] == ["decisions"] and last["asks"][0]["what"] == "Who pays?"
    r = call_page_edit.save(md, "risks", [])
    assert r["lists"]["risks"] == [] and r["lists"]["risks_from"] == "pm", "an emptied list counts"
    assert len(tips.read_text(encoding="utf-8").splitlines()) == 3, "the history stays"


def test_an_unknown_list_or_call_is_refused(tmp_path):
    md, _ = call(tmp_path)
    for name, path in (("tasks", md), ("risks", tmp_path / "nope.md")):
        try:
            call_page_edit.save(path, name, [])
            raise AssertionError("refused")
        except ValueError:
            pass


def test_the_agenda_is_the_last_agenda_line_and_an_edit_appends_one(tmp_path):
    md, tips = call(tmp_path)
    with open(tips, "a", encoding="utf-8", newline="") as f:
        f.write(json.dumps({"kind": "agenda", "items": [{"text": "Budget", "done": True}, {"text": "Hiring", "cur": True}, {"text": ""}, {"text": "Roadmap"}]}) + "\n")
    assert call_history.page(md)["lists"]["agenda"] == [
        {"text": "Budget", "state": "done"}, {"text": "Hiring", "state": "now"}, {"text": "Roadmap", "state": "todo"}]
    r = call_page_edit.save_agenda(md, [{"text": "Budget", "state": "done"}, {"text": "Hiring \u2014 two roles", "state": "skip"},
                                        {"text": " ", "state": "todo"}, {"text": "Roadmap", "state": "weird"}], now="2026-12-21T10:00:00Z")
    assert r["lists"]["agenda"] == [{"text": "Budget", "state": "done"}, {"text": "Hiring - two roles", "state": "skip"},
                                    {"text": "Roadmap", "state": "todo"}]
    last = json.loads(tips.read_text(encoding="utf-8").splitlines()[-1])
    assert last == {"kind": "agenda", "final": True, "source": "call_page", "edited": "2026-12-21T10:00:00Z", "items": [
        {"text": "Budget", "state": "done", "done": True, "cur": False},
        {"text": "Hiring - two roles", "state": "skip", "done": False, "cur": False},
        {"text": "Roadmap", "state": "todo", "done": False, "cur": False}]}
    assert r["lists"]["decisions_from"] == "live", "the agenda line leaves the call picture as it was"


def test_the_agenda_goes_through_the_cli(tmp_path, monkeypatch, capsys):
    import io
    md, _ = call(tmp_path)
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"list": "agenda", "items": [{"text": "Budget", "state": "now"}]})))
    assert call_page_edit.main(["--md", str(md)]) == 0
    assert json.loads(capsys.readouterr().out)["lists"]["agenda"] == [{"text": "Budget", "state": "now"}]

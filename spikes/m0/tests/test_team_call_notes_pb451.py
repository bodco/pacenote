"""PB-451 (parity E7, M21; Mac PB-329): a colleague's call in blocks on Windows, over livetips_m0.team_call_notes. Ported from
the Mac's CoreChecks TeamCallPageChecks (TeamCallNotes.swift). Synthetic data: Mike and Emily, example.com."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from livetips_m0 import team_call_notes as N  # noqa: E402
from livetips_m0 import team_calls as TC  # noqa: E402

NOTES = """# Call notes: Pricing review
**Date:** 2026-12-18 10:00 (30 min)
**Participants:** ours: Mike; theirs: Emily, David; Sarah

## Meeting notes
### TL;DR
We agreed on the pilot price.
### Decisions
- **Emily**: Pilot costs 1,000 per month
### Action items
- **Mike**: Send the contract (due: Friday)
### Open questions
- [10:06:29] Who signs for the client?
### Topics
#### Pricing [10:05]
Outcome: the price is fixed
- [10:06] They asked about a discount

## Discussed
- [10:06:29] Price talk
### Evidence
{"quote": "not for the page"}
Coverage: 12 of 14
"""


def detail(**o):
    d = {"id": "c1", "title": "Pricing", "is_private": False, "start": None, "duration_s": 1790, "call_type": "", "summary": NOTES,
         "decisions": [], "tasks": [], "risks": [], "owner_id": "p1", "participants": [], "analysis": None, "sheet": None}
    d.update(o)
    return d


def line(i, text, who="", status="open", due=""):
    return {"id": i, "text": text, "who": who, "status": status, "due": due, "rev": 1}


# --- the lists: the server's rows first, the notes' own when it has none ----------------------------------------------------

def test_the_lists_come_from_the_notes_when_the_server_has_no_rows():
    p = N.page(detail(), "Emily")
    assert p["lists"]["decisions_from"] == "notes" and p["lists"]["decision_items"][0]["text"] == "Pilot costs 1,000 per month"
    assert p["lists"]["decision_items"][0]["by"] == "Emily"
    assert p["lists"]["tasks"] == [{"owner": "Mike", "text": "Send the contract", "due": "Friday", "mine": None, "t": ""}] and p["task_done"] == [False]
    assert p["lists"]["tasks_from"] == "notes"


def test_the_servers_rows_win_and_a_dropped_or_repeated_task_is_left_out():
    d = detail(decisions=[line("d1", "Use plan B", "Mike")], tasks=[
        line("t1", "Send the fix", "me"), line("t2", "Send the fix"), line("t3", "Old idea", status="dropped"),
        line("t4", "Call David", "David", "done", "2026-12-30"), line("t5", "None")], risks=[line("r1", "Budget may be cut")])
    p = N.page(d, "Emily")
    assert p["lists"]["decisions_from"] == "pm" and [(i["text"], i["by"]) for i in p["lists"]["decision_items"]] == [("Use plan B", "Mike")]
    assert [(t["owner"], t["text"], t["due"]) for t in p["lists"]["tasks"]] == [("Emily", "Send the fix", ""), ("David", "Call David", "2026-12-30")]
    assert p["task_done"] == [False, True] and p["lists"]["tasks_from"] == "pm"
    assert [r["text"] for r in p["lists"]["risk_items"]] == ["Budget may be cut"] and p["lists"]["risks_from"] == "pm"


def test_i_and_me_in_an_owner_mean_the_person_whose_call_it_is():
    assert [N.whose(w, "Emily") for w in ("I", " me ", "Я", "Mike", "")] == ["Emily", "Emily", "Emily", "Mike", ""]
    assert N.whose("me", "") == "me"


# --- the blocks of the notes -----------------------------------------------------------------------------------------------

def test_the_meeting_notes_are_read_with_the_owners_parser_and_the_rest_becomes_plain_blocks():
    p = N.page(detail(), "Emily")
    assert p["notes"]["tldr"] == "We agreed on the pilot price." and p["notes"]["open"][0]["text"] == "Who signs for the client?"
    assert p["notes"]["topics"][0]["title"] == "Pricing" and p["notes"]["topics"][0]["outcome"] == "the price is fixed"
    # no header lines, no title, no Evidence JSON, no Coverage line; the time leaves the text
    assert p["rest"] == [{"kind": "heading", "t": "", "text": "Discussed"}, {"kind": "item", "t": "10:06:29", "text": "Price talk"}]
    assert p["minutes"] == 30


def test_a_text_without_meeting_notes_is_all_plain_blocks():
    p = N.page(detail(summary="# Notes\nA plain line\n\n## Next\n1. First step [10:01]\n- [x] Done thing\n> quoted"), "")
    assert p["notes"] is None
    assert p["rest"] == [{"kind": "text", "t": "", "text": "A plain line"}, {"kind": "heading", "t": "", "text": "Next"},
                         {"kind": "item", "t": "10:01", "text": "First step"}, {"kind": "item", "t": "", "text": "Done thing"},
                         {"kind": "text", "t": "", "text": "quoted"}]


def test_a_heading_with_nothing_under_it_is_dropped_and_marks_come_off():
    assert N.blocks("## A\n## B\n- **bold** item\n## C", False) == [{"kind": "heading", "t": "", "text": "A"}, {"kind": "heading", "t": "", "text": "B"},
                                                                       {"kind": "item", "t": "", "text": "bold item"}]
    assert N.blocks("", False) == []


def test_minutes_are_whole_and_never_zero_for_a_real_call():
    assert [N.minutes(s) for s in (0, -5, 10, 89, 90, 1790)] == [0, 0, 1, 1, 2, 30]


# --- participants by side --------------------------------------------------------------------------------------------------

def test_the_servers_participants_say_the_side_and_the_notes_header_is_the_fallback():
    d = detail(participants=[{"name": "Mike", "seconds": 60, "internal": True}, {"name": "Emily", "seconds": 30, "internal": False},
                             {"name": "  ", "seconds": 1, "internal": True}])
    assert N.page(d, "")["people"] == {"ours": ["Mike"], "theirs": ["Emily"], "other": []}
    assert N.people(NOTES) == {"ours": ["Mike"], "theirs": ["Emily", "David"], "other": ["Sarah"]}
    assert N.page(detail(), "")["people"]["theirs"] == ["Emily", "David"]
    assert N.people("## Meeting notes\n**Participants:** ignored") == {"ours": [], "theirs": [], "other": []}
    assert N.people("**Учасники:** наші: Mike; їхні: Emily")["theirs"] == ["Emily"]


# --- the sections of the page ----------------------------------------------------------------------------------------------

def test_there_is_one_analysis_section_where_the_call_has_numbers_or_the_level_allows():
    base = ["summary", "discussed", "decisions", "tasks", "risks", "sheet"]
    p = N.page(detail(), "")
    assert N.tabs(detail(), p, False) == base
    assert N.tabs(detail(analysis={"tips_shown": 3}), p, False) == base + ["analysis"]
    assert N.tabs(detail(), p, True) == base + ["analysis"]
    assert "discussed" not in N.tabs(detail(summary="plain"), N.page(detail(summary="plain"), ""), False)


def test_the_call_step_returns_the_page_with_the_detail():
    # the page rides on the call step, so the window needs no second request
    assert "page" in TC.detail_with_page(json.loads(json.dumps({"id": "c1", "title": "Pricing", "summary": {"body_md": NOTES}})), "Emily")

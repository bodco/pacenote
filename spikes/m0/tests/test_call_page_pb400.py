"""PB-400: one call page on Windows. The summary shows the decisions and risks once: the page edits them in place
(call_lists), so the notes the page shows lose their own Decisions and Risks sections; the page also carries the
call's tasks (the Tasks tab) by call_lists' one rule. Copy and Save as Markdown keep the full notes."""
from livetips_m0 import call_history as CH
from livetips_m0 import call_lists as CL

NOTES = """# Notes: Weekly sync with Mike

## Meeting notes
### TL;DR
The budget moved to March.
### Decisions
- **Mike**: ship the beta in March
### Action items
- **Emily**: send the plan (due: Friday)
### Risks
- The vendor may be late
#### not a heading of its own
- still the risks
### Open questions
- Who pays for the pilot?

## Summary
A short sync about the budget.

## Decisions
- Ship the beta in March

## Рішення
- Випустити бету

## Ризики
- Постачальник

## Facts and numbers
- March 5
"""


def test_lists_from_the_notes_hide_only_the_sections_they_were_read_from():
    s = CL.notes_without_lists(NOTES, "notes", "notes")
    assert "**Mike**: ship the beta" not in s and "vendor" not in s and "still the risks" not in s
    # the older ## sections were not read into the lists: they stay
    assert "## Decisions\n- Ship the beta in March" in s and "Випустити" in s and "Постачальник" in s
    legacy = CL.notes_without_lists(NOTES, "legacy", "none")
    # the older reading takes the first ## Decisions section only (call_lists.legacy): the second one stays
    assert "\n## Decisions\n" not in legacy and "Випустити" in legacy and "**Mike**: ship the beta" in legacy and "vendor" in legacy
    assert CL.legacy(NOTES, ["decisions", "рішення"]) == ["Ship the beta in March"]
    # a list from the live call picture, or none, hides nothing
    assert CL.notes_without_lists(NOTES, "live", "live") == NOTES
    assert CL.notes_without_lists(NOTES, "none", "none") == NOTES


def test_summary_notes_drop_decisions_and_risks_only():
    s = CL.notes_without_lists(NOTES)    # the PM's edit of both lists replaces every section of them
    assert "ship the beta" not in s.lower() and "vendor" not in s and "still the risks" not in s
    assert "Випустити" not in s and "Постачальник" not in s
    for kept in ("### TL;DR", "The budget moved to March.", "### Action items", "send the plan", "### Open questions",
                 "Who pays for the pilot?", "## Summary", "A short sync", "## Facts and numbers", "March 5",
                 "## Meeting notes", "# Notes: Weekly sync with Mike"):
        assert kept in s, kept


def test_summary_notes_keep_text_without_lists_and_a_heading_that_only_starts_alike():
    plain = "# Notes\n\n## Summary\nAll good.\n\n## Decisions made elsewhere? no\n- kept\n"
    assert CL.notes_without_lists(plain) == plain
    assert CL.notes_without_lists("") == ""
    assert CL.notes_without_lists("### Decisions:\n- a\n### Risks\n- b\n").strip() == ""


def _call(root, notes=None):
    d = root / "live" / "2026-12-16-weekly"
    (d / ".work").mkdir(parents=True, exist_ok=True)
    md = d / "2026-12-16-2121-weekly.app.md"
    md.write_text("# Live transcript: Weekly sync with Mike\n- Start: 2026-12-16 21:21\n\n[21:21:05] Me (en): Hi Mike\n",
                  encoding="utf-8")
    if notes is not None:
        CL.notes_path(md).write_text(notes, encoding="utf-8")
    return md


def test_page_has_the_tasks_and_the_notes_it_shows(tmp_path):
    p = CH.page(_call(tmp_path, NOTES))
    assert [(t["owner"], t["text"], t["due"]) for t in p["lists"]["tasks"]] == [("Emily", "send the plan", "Friday")]
    assert [d["text"] for d in p["lists"]["decisions"]] == ["ship the beta in March"]
    assert p["lists"]["decisions_from"] == "notes" and p["lists"]["risks_from"] == "notes"
    assert p["notes_shown"] == CL.notes_without_lists(NOTES, "notes", "notes")
    assert "vendor" not in p["notes_shown"] and "send the plan" in p["notes_shown"]
    # every line the summary hides is in the page's lists
    assert [r["text"] for r in p["lists"]["risks"]][0].startswith("The vendor may be late")


def test_page_without_notes_shows_none(tmp_path):
    p = CH.page(_call(tmp_path))
    assert p["notes_shown"] is None and p["lists"]["tasks"] == []

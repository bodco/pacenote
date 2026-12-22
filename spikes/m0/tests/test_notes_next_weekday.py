"""QA call 21.12 (Windows, Zoom): "next Wednesday" said on Monday 2026-12-21 came out as 2026-12-30 in Action items
(the model's own reading of the calendar) and as 2026-12-23 in Promises (the code's). One reading, the code's and the
rule's (rules/notes.yaml: "next Friday" is the nearest Friday after the call day): 2026-12-23 in both. Synthetic
call (Mike and Emily), no network."""
import datetime as _dt
from pathlib import Path

from livetips_m0 import callnotes as CN
from livetips_m0 import notes_check as NC

DAY = _dt.date(2026, 12, 21)          # a Monday
MD = Path("2026-12-21-1000-pricing.md")
TRANSCRIPT = """# Live transcript: Pricing

- Project: orbit
- Start: 2026-12-21 10:00:05
- Languages: Me = en, allowed = en

--- call started 10:00:40 ---
[10:00:41] Me (en): Hi Mike, hi Emily.
[10:06:52] Mike (en): I will take the pricing to Emily next Wednesday.
[10:07:30] Mike (en): And I send the summary tomorrow, then we talk on Friday.
[10:08:00] Me (en): Thanks everyone.
"""


def _actions(line, quote):
    sec = ("## Meeting notes\n### Action items\n" + line + "\n### Evidence\n"
           '- {"list": "action", "n": 1, "t": "10:06:52", "quote": "' + quote + '", "side": "them", "person": true}\n')
    out, _ = NC.verify(sec, TRANSCRIPT, MD, "en", [], None)
    return [a["text"] for a in CN.parse_meeting(out)["actions"]]


def test_next_wednesday_in_an_action_item_is_the_code_reading_not_the_models():
    got = _actions("- [10:06:52] **Mike**: take the pricing to Emily (due: 2026-12-30)",
                   "I will take the pricing to Emily next Wednesday")
    assert got == ["**Mike**: take the pricing to Emily (due: 2026-12-23)"], got


def test_next_wednesday_is_the_same_date_in_promises_and_action_items():
    assert NC.to_iso("next Wednesday", DAY) == "2026-12-23"
    text, _ = NC._date_text("take the pricing to Emily next Wednesday.", DAY)
    assert text == "take the pricing to Emily 2026-12-23."


def test_a_quote_with_two_days_leaves_the_models_due():
    got = _actions("- [10:07:30] **Mike**: send the summary (due: 2026-12-22)",
                   "And I send the summary tomorrow, then we talk on Friday")
    assert got == ["**Mike**: send the summary (due: 2026-12-22)"], got

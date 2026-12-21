"""QA call 21.12 (Windows, Zoom): a weekday said with its day of the month ("Thursday the 7th") names one date. The
notes wrote "planned for 2026-12-24 the 7th (2027-01-07)": the weekday was dated as the next Thursday and the day
number was left behind it. Synthetic call (Mike and Emily), no network."""
import datetime as _dt
from pathlib import Path

from livetips_m0 import callnotes as CN
from livetips_m0 import notes_check as NC

DAY = _dt.date(2026, 12, 21)          # a Monday
MD = Path("2026-12-21-1000-check-in.md")
TRANSCRIPT = """# Live transcript: Check-in

- Project: orbit
- Start: 2026-12-21 10:00:05
- Languages: Me = en, allowed = en

--- call started 10:00:40 ---
[10:00:41] Me (en): Hi Mike, hi Emily.
[10:05:10] Mike (en): Let us have a check-in call two weeks from now, Thursday the 7th works for us.
[10:06:00] Me (en): Thanks everyone.
"""


def test_a_weekday_with_its_day_of_the_month_is_that_date():
    for said in ("planned for Thursday the 7th", "planned for Thursday the 7th (2027-01-07)",
                 "planned for Thursday, January 7", "planned for Thursday 7th of January"):
        got, due, n = NC.dates_in_text(said + ".", "", DAY, may_due=False)
        assert got == "planned for Thursday 2027-01-07.", said
        assert due == "" and n == 1, said
    assert NC.to_iso("Thursday the 7th", DAY) == "2027-01-07"
    assert NC.to_iso("Thursday", DAY) == "2026-12-24"          # a bare weekday is still its next one


def test_a_promise_with_a_weekday_and_its_day_is_dated_once():
    got, n = NC._date_text("join the check-in call Thursday the 7th.", DAY)
    assert got == "join the check-in call Thursday 2027-01-07." and n == 1
    assert NC._date_text("join the call Thursday 2027-01-07.", DAY) == ("join the call Thursday 2027-01-07.", 0)


def test_a_decision_with_a_weekday_and_its_day_is_written_cleanly():
    sec = ("## Meeting notes\n### Decisions\n"
           "- [10:05:10] A check-in call is planned for Thursday the 7th (2027-01-07).\n### Evidence\n"
           '- {"list": "decision", "n": 1, "t": "10:05:10", "quote": "Thursday the 7th works for us"}\n')
    out, stats = NC.verify(sec, TRANSCRIPT, MD, "en", [], None)
    dec = CN.parse_meeting(out)["decisions"][0]["text"]
    assert dec == "A check-in call is planned for Thursday 2027-01-07.", dec
    assert "2026-12-24" not in out and "the 7th" not in out
    assert NC.counts(out)["relative_dates"] == 0


# QA call 21.12: the notes heading said "Call notes: zoom live test with northwind", the file name's slug, not the
# title the person typed (the transcript header holds it, on Windows and on the Mac).
import types


class _Prov:
    def complete(self, model, system, user, max_tokens, cache_ttl=None):
        return types.SimpleNamespace(text="## Summary\nok\n## Topics\n- t", error=None, model=model, input_tokens=1,
                                     cache_write_5m=0, cache_write_1h=0, cache_read=0, output_tokens=1)


def test_the_notes_heading_is_the_typed_title_not_the_slug(tmp_path):
    md = tmp_path / "2026-12-21-1000-weekly-sync-with-northwind.app.md"
    md.write_text(TRANSCRIPT.replace("# Live transcript: Check-in", "# Live transcript: Weekly sync with Northwind"),
                  encoding="utf-8")
    res = CN.make_notes(md, "m", "en", provider=_Prov())
    assert res["ok"], res
    first = Path(res["path"]).read_text(encoding="utf-8").splitlines()[0]
    assert first == "# Call notes: Weekly sync with Northwind", first


def test_the_title_falls_back_to_the_slug_without_a_header():
    assert CN.call_title(Path("2026-12-21-1000-weekly-sync.app.md"), "[10:00:01] Me (en): hi\n") == "weekly sync"
    assert CN.call_title(Path("x.md"), "# Live transcript: Emily and Mike 1:1\n") == "Emily and Mike 1:1"

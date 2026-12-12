"""PB-256 (call review 11.12): the notes checked against the transcript. One Decisions and one Action items, clean
commitments (no duplicates, no status lines, ISO dates, owners that are people of the call), the header written by
code and the notes of an internal call in the owner's language. Synthetic call (Mike and Emily), no network."""
import json
from pathlib import Path

from livetips_m0 import call_language as CL
from livetips_m0 import call_layout as CLY
from livetips_m0 import callnotes as CN
from livetips_m0 import notes_check as NC

TRANSCRIPT = """# Live transcript: Pilot sync

- Project: orbit
- Start: 2026-12-08 10:00:05
- Languages: Me = en, allowed = en

--- call started 10:00:40 ---
[10:00:41] Me (en): Hi Mike, hi Emily, let us go through the pilot.
[10:02:10] Mike (en): We agreed to start the pilot on the first of February with ten accounts.
[10:05:30] Me (en): I will send the updated estimate tomorrow.
[10:06:00] Speaker 2 (en): And we will review the contract by Friday on our side.
[10:07:15] Emily (en): The payment fix is live since yesterday.
[10:08:00] Mike (en): PayPal still has to confirm the business account.
[11:25:10] Me (en): Thanks everyone, talk next week.
"""

SECTION = """## Meeting notes
### TL;DR
The pilot starts February 1.
### Decisions
- [10:02:00] **Mike**: start the pilot on February 1 with ten accounts
- [10:03:00] **Emily**: move the pilot to March
### Action items
- [10:05:00] **Me**: send the updated estimate (due: tomorrow)
- [10:05:40] **Me**: send the new estimate (due: tomorrow)
- [10:06:00] **Speaker 2**: review the contract (due: Friday)
- [10:07:15] **Emily**: the payment fix is live
- [10:08:00] **PayPal**: confirm the business account
### Topics
#### Pilot [10:02:10]
Outcome: starts February 1.
- [10:02:10] Mike: ten accounts.
### Decision register
- {"n": 1, "area": "", "door": "", "context": "", "replaces": 0}
- {"n": 2, "area": "", "door": "", "context": "", "replaces": 0}
### Evidence
- {"list": "decision", "n": 1, "t": "10:02:10", "quote": "start the pilot on the first of February with ten accounts"}
- {"list": "decision", "n": 2, "t": "10:03:00", "quote": "we move the pilot to March"}
- {"list": "action", "n": 1, "t": "10:05:30", "quote": "I will send the updated estimate tomorrow", "side": "us"}
- {"list": "action", "n": 2, "t": "10:05:30", "quote": "I will send the updated estimate tomorrow", "side": "us"}
- {"list": "action", "n": 3, "t": "10:06:00", "quote": "we will review the contract by Friday on our side", "side": "them"}
- {"list": "action", "n": 4, "t": "10:07:15", "quote": "The payment fix is live since yesterday", "side": "them", "status": true}
- {"list": "action", "n": 5, "t": "10:08:00", "quote": "PayPal still has to confirm the business account", "side": "them", "person": false}
"""


def _sec():
    return CN.checked_meeting(SECTION, TRANSCRIPT, Path("2026-12-08-1000-pilot-sync.md"), "en", [], None, [], False)


REG_TRANSCRIPT = """# Live transcript: Pilot sync
- Start: 2026-12-08 10:00
[10:00:05] Mike (en): Let us agree the pilot starts next week with two accounts only.
[10:01:10] Emily (en): And we keep the weekly sync on Thursdays as it is.
[10:02:20] Mike (en): Fine, so the weekly sync stays on Thursdays.
"""


def _reg_case(decisions, register, evidence):
    sec = "## Meeting notes\n### Decisions\n" + "".join("- " + d + "\n" for d in decisions) + "### Action items\n"
    sec += "### Decision register\n" + "".join("- " + json.dumps(r) + "\n" for r in register)
    sec += "### Evidence\n" + "".join("- " + json.dumps(e) + "\n" for e in evidence)
    return CN.checked_meeting(sec, REG_TRANSCRIPT, Path("2026-12-08-1000-pilot-sync.md"), "en", [], None, [], False)


def _rows_match_decisions(sec):
    from livetips_m0.call_lists import decision_items
    return [d["text"] for d in decision_items(CN.parse_meeting(sec)["decisions"])]


def test_a_decision_whose_date_the_check_writes_keeps_its_register_row():
    """Fix round 4 (the blocker): the register row was bound to the decision's text before the check turned "next week"
    into a date, so the row of a decision that stayed was dropped as if the decision were gone."""
    sec, stats = _reg_case(
        ["[10:00:05] **Mike**: the pilot starts next week with two accounts",
         "[10:01:10] **Emily**: the weekly sync stays on Thursdays"],
        [{"n": 1, "area": "Pilot", "door": "two-way", "context": "c1", "replaces": 0},
         {"n": 2, "area": "Process", "door": "two-way", "context": "c2", "replaces": 0}],
        [{"list": "decision", "n": 1, "t": "10:00:05", "quote": "the pilot starts next week with two accounts only"},
         {"list": "decision", "n": 2, "t": "10:01:10", "quote": "we keep the weekly sync on Thursdays as it is"}])
    assert stats["dates"] == 1
    decs = _rows_match_decisions(sec)
    assert decs == ["the pilot starts 2026-12-14 with two accounts", "the weekly sync stays on Thursdays"]
    reg = CN.register_in(sec)
    assert [(r["decision"], r["area"], r["context"]) for r in reg] == [(decs[0], "Pilot", "c1"), (decs[1], "Process", "c2")]


def test_register_rows_follow_their_decisions_when_the_check_drops_some():
    """Not found, a rewritten one and a duplicate of it: one row stays, the rewritten decision's own area and context,
    never a row shifted onto another decision."""
    sec, stats = _reg_case(
        ["[10:00:30] **Emily**: the pilot moves to March",
         "[10:00:05] **Mike**: the pilot starts next week with two accounts",
         "[10:02:20] **Mike**: the pilot starts next week with two accounts only"],
        [{"n": 1, "area": "Wrong", "door": "", "context": "c1", "replaces": 0},
         {"n": 2, "area": "Pilot", "door": "two-way", "context": "c2", "replaces": 0},
         {"n": 3, "area": "Dup", "door": "", "context": "c3", "replaces": 0}],
        [{"list": "decision", "n": 1, "t": "10:00:30", "quote": "we move the pilot to March"},
         {"list": "decision", "n": 2, "t": "10:00:05", "quote": "the pilot starts next week with two accounts only"},
         {"list": "decision", "n": 3, "t": "10:00:05", "quote": "the pilot starts next week with two accounts only"}])
    assert stats["not_found"] == 1 and stats["duplicates"] == 1
    decs = _rows_match_decisions(sec)
    assert decs == ["the pilot starts 2026-12-14 with two accounts"]
    assert [(r["decision"], r["area"], r["context"]) for r in CN.register_in(sec)] == [(decs[0], "Pilot", "c2")]


def test_a_none_line_under_decisions_is_no_unchecked_item():
    """An answer with ### Evidence and "- None" under Decisions: the line is no decision, so it neither shifts the
    numbers nor lands in ### Unclear as an item without a quote."""
    sec, stats = _reg_case(
        ["None", "[10:01:10] **Emily**: the weekly sync stays on Thursdays"],
        [{"n": 1, "area": "Process", "door": "", "context": "c", "replaces": 0}],
        [{"list": "decision", "n": 1, "t": "10:01:10", "quote": "we keep the weekly sync on Thursdays as it is"}])
    assert stats["no_quote"] == 0 and CN.parse_meeting(sec)["unclear"] == []
    assert [(r["decision"], r["area"]) for r in CN.register_in(sec)] == [("the weekly sync stays on Thursdays", "Process")]


def test_the_same_decision_by_two_owners_keeps_rows_on_their_decisions():
    """Two owners, the same words, then another decision: the call page shows the words once (decision_items), so the
    check must count them once too, or the third row's area lands on the wrong decision."""
    sec, stats = _reg_case(
        ["[10:00:05] **Mike**: the weekly sync stays on Thursdays",
         "[10:01:10] **Emily**: the weekly sync stays on Thursdays",
         "[10:00:05] **Mike**: the pilot starts with two accounts"],
        [{"n": 1, "area": "Process", "door": "", "context": "c1", "replaces": 0},
         {"n": 2, "area": "Dup", "door": "", "context": "c2", "replaces": 0},
         {"n": 3, "area": "Pilot", "door": "", "context": "c3", "replaces": 0}],
        [{"list": "decision", "n": 1, "t": "10:01:10", "quote": "we keep the weekly sync on Thursdays as it is"},
         {"list": "decision", "n": 2, "t": "10:01:10", "quote": "we keep the weekly sync on Thursdays as it is"},
         {"list": "decision", "n": 3, "t": "10:00:05", "quote": "the pilot starts next week with two accounts only"}])
    decs = _rows_match_decisions(sec)
    assert decs == ["the weekly sync stays on Thursdays", "the pilot starts with two accounts"]
    assert [(r["decision"], r["area"]) for r in CN.register_in(sec)] == [(decs[0], "Process"), (decs[1], "Pilot")]


def test_make_meeting_saves_a_register_that_matches_the_saved_decisions(tmp_path):
    md = tmp_path / "2026-12-08-1000-pilot-sync.md"
    answer = ("## Meeting notes\n### Decisions\n- [10:00:05] **Mike**: the pilot starts next week with two accounts\n"
              "### Action items\n### Decision register\n"
              '- {"n": 1, "area": "Pilot", "door": "two-way", "context": "c", "replaces": 0}\n### Evidence\n'
              '- {"list": "decision", "n": 1, "t": "10:00:05", "quote": "the pilot starts next week with two accounts only"}\n')
    sec = CN.make_meeting(md, "# Call notes\n## Summary\nx\n", REG_TRANSCRIPT, "en", lambda s, u, n: answer)
    notes = CN.take_register(md, CN.put_meeting("# Call notes\n", sec))
    assert [r["decision"] for r in CN.decision_register(md)] == _rows_match_decisions(notes) == ["the pilot starts 2026-12-14 with two accounts"]


def test_a_decision_the_transcript_does_not_hold_leaves_the_lists():
    sec, stats = _sec()
    m = CN.parse_meeting(sec)
    assert [d["text"] for d in m["decisions"]] == ["**Mike**: start the pilot on February 1 with ten accounts"]
    assert m["decisions"][0]["t"] == "10:02:10"                     # the time of the line the quote was said on
    assert any("move the pilot to March" in u["text"] and "Not found in the transcript" in u["text"] for u in m["unclear"])
    assert stats["not_found"] == 1
    assert "### Evidence" not in sec
    reg = CN.register_in(sec)                                       # its register line went with it
    assert [r["decision"] for r in reg] == ["start the pilot on February 1 with ten accounts"]


def test_action_items_are_clean_commitments():
    sec, stats = _sec()
    acts = [a["text"] for a in CN.parse_meeting(sec)["actions"]]
    assert acts == ["**Me**: send the updated estimate (due: 2026-12-09)",       # tomorrow from the call day
                    "**them**: review the contract (due: 2026-12-11)",           # Speaker 2 -> them, Friday -> its date
                    "**them**: confirm the business account"]                    # a company is no owner
    assert stats["duplicates"] == 1 and stats["status"] == 1 and stats["owners"] == 2
    assert NC.counts(sec) == {"actions": 3, "decisions": 1, "duplicates": 0, "relative_dates": 0, "undated_relative": 0,
                              "non_iso_dues": 0,
                              "speaker_owners": 0, "decisions_sections": 1, "actions_sections": 1}


def test_a_missing_evidence_line_leaves_the_lists_and_numbers_keep_items_apart():
    """Fix round 3: the answer has ### Evidence but was cut before the last line: that item is not checked, so it goes
    to ### Unclear, never stays as if it were."""
    cut = SECTION.split('- {"list": "action", "n": 5')[0]          # the answer was cut before the last line
    out, stats = NC.verify(cut, TRANSCRIPT, Path("2026-12-08-1000-pilot-sync.md"), "en", [], None)
    m = CN.parse_meeting(out)
    assert not any("confirm the business account" in a["text"] for a in m["actions"])
    assert any("confirm the business account" in u["text"] and "No quote from the transcript" in u["text"]
               for u in m["unclear"])
    assert stats["no_quote"] == 1 and stats["not_found"] == 1 and stats["no_evidence"] == 0
    two = ("## Meeting notes\n### Decisions\n- [10:02:10] Item 5 stays in Phase 3\n- [10:02:10] Item 8 stays in Phase 3\n")
    out, stats = NC.clean(two, TRANSCRIPT, None, "en", [])
    assert len(CN.parse_meeting(out)["decisions"]) == 2 and stats["duplicates"] == 0


def test_us_goes_on_the_pm_in_the_register(tmp_path):
    from livetips_m0 import commitments as CM
    notes = "## Meeting notes\n### Action items\n- [10:05:30] **us**: send the estimate\n- [10:06:00] **them**: review it\n"
    CM.record_notes(tmp_path, call="2026-12-08-1000-pilot-sync.md", notes=notes, people={})
    assert sorted(i["owner"] for i in CM.load(tmp_path)) == ["me", "them"]


def test_the_live_item_of_a_speaker_label_takes_the_notes_name(tmp_path):
    """The call window kept "Speaker 2: review the contract"; the notes say Mike. One item, owned by Mike."""
    from livetips_m0 import commitments as CM
    call = "2026-12-08-1000-pilot-sync.md"
    CM.record_call(tmp_path, call=call, project="orbit", title="pilot sync", actions=[],
                   theirs=[{"who": "Speaker 2", "what": "review the contract by Friday"}], people={})
    notes = "## Meeting notes\n### Action items\n- [10:06:00] **Mike**: review the contract (due: 2026-12-11)\n"
    CM.record_notes(tmp_path, call=call, notes=notes, people={})
    items = CM.load(tmp_path)
    assert [(i["owner"], i["due"]) for i in items] == [("Mike", "2026-12-11")]


def test_clean_fixes_saved_notes_without_the_quote_check():
    """clean() is the clean-up alone, for notes already saved (no ### Evidence left): nothing is dropped as not found,
    owners and dates are fixed."""
    sec = SECTION.split("### Evidence")[0]
    out, stats = NC.clean(sec, TRANSCRIPT, Path("2026-12-08-1000-pilot-sync.md"), "en", [])
    m = CN.parse_meeting(out)
    assert len(m["decisions"]) == 2 and stats["not_found"] == 0 and stats["no_quote"] == 0
    c = NC.counts(out)
    assert c["relative_dates"] == 0 and c["speaker_owners"] == 0
    assert any(a["text"].startswith("**them**: review the contract") for a in m["actions"])   # by the line's speaker


# ---------------------------------------------------------------- fix round 5: fail-closed
HELLO = """# Live transcript: Pilot sync
- Start: 2026-12-08 10:00
[10:00:05] Me (en): Hello.
[10:00:09] Mike (en): Hi.
"""
NO_EVIDENCE = ("## Meeting notes\n### TL;DR\nA short call.\n### Decisions\n- [10:00:05] **Mike**: move the launch to March\n"
               "### Action items\n- [10:00:09] **Mike**: send the signed contract (due: 2026-12-11)\n"
               "### Decision register\n"
               '- {"n": 1, "area": "Launch", "door": "", "context": "c", "replaces": 0}\n')


def test_an_answer_without_evidence_keeps_no_item():
    """Review r4 blocker: a fresh answer with no ### Evidence at all kept invented items in both lists."""
    out, stats = NC.verify(NO_EVIDENCE, HELLO, Path("2026-12-08-1000-pilot-sync.md"), "en", [], None)
    m = CN.parse_meeting(out)
    assert m["decisions"] == [] and m["actions"] == []
    assert any("move the launch to March" in u["text"] for u in m["unclear"])
    assert any("send the signed contract" in u["text"] for u in m["unclear"])
    assert stats["no_quote"] == 2 and stats["no_evidence"] == 1
    assert NC.lacks_evidence(NO_EVIDENCE) and not NC.lacks_evidence("## Meeting notes\n### Decisions\n- None\n")


def test_make_meeting_asks_again_and_records_nothing_unchecked(tmp_path):
    """Through the production path: make_meeting asks once more, the second answer still has no ### Evidence, so no
    item reaches the lists, the register of decisions or the commitments register."""
    from livetips_m0 import commitments as CM
    md = tmp_path / "2026-12-08-1000-pilot-sync.md"
    asked = []

    def ask(system, user, n):
        asked.append(user)
        return NO_EVIDENCE
    sec = CN.make_meeting(md, "# Call notes\n## Summary\nx\n", HELLO, "en", ask)
    assert len(asked) == 2
    notes = NC.drop_full_lists(CN.take_register(md, CN.put_meeting(
        "# Call notes\n## Summary\nx\n## Decisions\n- move the launch to March\n## Action items\n- **Mike**: send it\n", sec)))
    m = CN.parse_meeting(notes)
    assert m["decisions"] == [] and m["actions"] == [] and len(m["unclear"]) == 2
    assert "\n## Decisions" not in notes and "\n## Action items" not in notes
    assert CN.decision_register(md) == []
    CM.record_notes(tmp_path, call=md.name, notes=notes, people={})
    assert CM.load(tmp_path) == []


def test_make_meeting_takes_the_second_answer_when_it_has_evidence(tmp_path):
    md = tmp_path / "2026-12-08-1000-pilot-sync.md"
    good = NO_EVIDENCE.replace("move the launch to March", "start the pilot with ten accounts") + (
        '### Evidence\n- {"list": "decision", "n": 1, "t": "10:02:10", "quote": "start the pilot on the first of February with ten accounts"}\n'
        '- {"list": "action", "n": 1, "t": "10:06:00", "quote": "we will review the contract by Friday on our side", "side": "them"}\n')
    answers = [NO_EVIDENCE, good]
    sec = CN.make_meeting(md, "# Call notes\n## Summary\nx\n", TRANSCRIPT, "en", lambda s, u, n: answers.pop(0))
    m = CN.parse_meeting(sec)
    assert [d["text"] for d in m["decisions"]] == ["**Mike**: start the pilot with ten accounts"] and len(m["actions"]) == 1
    assert answers == []


def test_an_empty_or_failed_second_answer_keeps_the_first_one_fail_closed(tmp_path):
    md = tmp_path / "2026-12-08-1000-pilot-sync.md"

    def boom():
        raise RuntimeError("network")
    for second in (lambda: "", lambda: "## Meeting notes\nSorry.", boom):
        answers = [lambda: NO_EVIDENCE, second]
        sec = CN.make_meeting(md, "# Call notes\n## Summary\nx\n", HELLO, "en", lambda s, u, n: answers.pop(0)())
        m = CN.parse_meeting(sec)
        assert m["tldr"] == "A short call." and m["decisions"] == [] and m["actions"] == [] and len(m["unclear"]) == 2


def test_evidence_under_another_heading_form_is_read():
    for head in ("## Evidence", "### Evidence:", "**Evidence**", "**Evidence:**"):
        sec = ("## Meeting notes\n### Action items\n- [10:05:30] **Me**: send the updated estimate\n" + head + "\n"
               '- {"list": "action", "n": 1, "t": "10:05:30", "quote": "I will send the updated estimate tomorrow"}\n'
               "### Topics\n#### Pilot [10:02:10]\nOutcome: x.\n")
        out, stats = NC.verify(sec, TRANSCRIPT, Path("2026-12-08-1000-pilot-sync.md"), "en", [], None)
        assert stats["actions"] == 1 and stats["no_quote"] == 0, head
        assert "Evidence" not in out and "#### Pilot" in out, head      # evidence before Topics: the rest stays


def test_a_weekday_with_next_week_after_it_is_that_day():
    got, _ = _one("**Mike**: send it Thursday next week")
    assert got == "**Mike**: send it (due: 2026-12-17)"
    assert NC.counts("## Meeting notes\n### Action items\n- " + got + "\n")["relative_dates"] == 0


def test_an_ownerless_line_is_kept_only_when_the_answer_has_no_evidence():
    """Fix round 1: clean() on saved notes keeps "Me: send" as written; an answer with Evidence gets us/them
    for an ownerless item from the transcript's speaker, and (fix round 3) an item without its own line leaves."""
    old = "## Meeting notes\n### Action items\n- [10:06:00] Me: review the contract\n"
    out, stats = NC.clean(old, TRANSCRIPT, Path("2026-12-08-1000-pilot-sync.md"), "en", [])
    assert CN.parse_meeting(out)["actions"][0]["text"] == "Me: review the contract" and stats["owners"] == 0
    cut = ("## Meeting notes\n### Action items\n- [10:06:00] review the contract\n"
           "- [10:08:00] confirm the business account\n### Evidence\n"
           '- {"list": "action", "n": 2, "t": "10:08:00", "quote": "PayPal still has to confirm the business account"}\n')
    out, stats = NC.verify(cut, TRANSCRIPT, Path("2026-12-08-1000-pilot-sync.md"), "en", [], None)
    acts = [a["text"] for a in CN.parse_meeting(out)["actions"]]
    assert acts == ["**them**: confirm the business account"]   # by the line's speaker
    assert stats["owners"] == 1 and stats["no_quote"] == 1 and stats["no_evidence"] == 0


def test_a_named_person_who_did_not_speak_keeps_the_task():
    sec = ("## Meeting notes\n### Action items\n- [10:08:00] **Emily**: confirm the business account\n### Evidence\n"
           '- {"list": "action", "n": 1, "t": "10:08:00", "quote": "PayPal still has to confirm the business account"}\n')
    out, stats = NC.verify(sec, TRANSCRIPT, Path("2026-12-08-1000-pilot-sync.md"), "en", [], None)
    assert CN.parse_meeting(out)["actions"][0]["text"] == "**Emily**: confirm the business account" and stats["owners"] == 0


def test_relative_dates():
    d = NC.call_date("2026-12-08-1000-x.md")         # a Tuesday
    assert NC.to_iso("tomorrow", d) == "2026-12-09" and NC.to_iso("завтра", d) == "2026-12-09"
    assert NC.to_iso("Friday", d) == "2026-12-11" and NC.to_iso("у п'ятницю", d) == "2026-12-11"
    assert NC.to_iso("Tuesday", d) == "2026-12-15"   # the same weekday is the next one
    assert NC.to_iso("next week", d) == "2026-12-14" and NC.to_iso("Wednesday next week", d) == "2026-12-16"
    assert NC.to_iso("end of the month", d) == "2026-12-31" and NC.to_iso("today", d) == "2026-12-08"
    assert NC.to_iso("2026-12-20", d) == "2026-12-20" and NC.to_iso("after the estimate", d) == ""
    assert NC.is_relative("next week") and NC.is_relative("до п'ятниці") and not NC.is_relative("2026-12-20")
    assert not NC.is_relative("after the estimate") and not NC.is_relative("end of January")


def test_a_same_day_due_is_the_call_date_and_is_counted():
    """Fix round 4 (review follow-up): "now", "ASAP", "this afternoon", "зараз", "одразу", "під вечір" are the call
    day, not a due left in words; counts() sees them as relative."""
    d = NC.call_date("2026-12-08-1000-x.md")
    for due in ("now", "ASAP", "right away", "this afternoon", "tonight", "зараз", "одразу", "під вечір", "до вечора"):
        assert NC.to_iso(due, d) == "2026-12-08", due
        assert NC.is_relative(due), due
    assert NC.to_iso("end of day tomorrow", d) == "2026-12-09"
    assert NC.to_iso("у п'ятницю ввечері", d) == NC.to_iso("до вечора п'ятниці", d) == "2026-12-11"   # the day wins
    assert NC.to_iso("end of week, ASAP", d) == "2026-12-11" and NC.to_iso("next week, not now", d) == "2026-12-14"
    assert NC.to_iso("a week from now", d) != "2026-12-08" and NC.to_iso("two weeks from now", d) != "2026-12-08"
    assert not NC.is_relative("2026-12-08") and NC.to_iso("knowledge base", d) == ""
    sec = "## Meeting notes\n### Action items\n- **Mike**: send the deck (due: ASAP)\n"
    assert NC.counts(sec)["relative_dates"] == 1
    out, _ = NC.clean(sec, TRANSCRIPT, Path("2026-12-08-1000-pilot-sync.md"), "en", [])
    assert "(due: 2026-12-08)" in out and NC.counts(out)["relative_dates"] == 0


def test_one_decisions_and_one_action_items_in_the_file():
    full = ("# Call notes: pilot\n\n## Summary\nx\n## Topics\n- t\n## Decisions\n- old\n## Action items\n- **Mike**: old\n"
            "## Promises\n- p\n\nCoverage: numbers 1/1. Made 2026-12-08 11:30 by m.\n")
    notes = NC.drop_full_lists(CN.put_meeting(full, SECTION.split("### Decision register")[0]))
    assert notes.count("Decisions\n") == 1 and notes.count("Action items\n") == 1
    assert "### Decisions" in notes and "## Promises\n- p" in notes and notes.rstrip().endswith("by m.")
    assert NC.drop_full_lists(full) == full          # no Meeting notes: the full lists stay for the readers


def test_header_by_code(tmp_path):
    md = tmp_path / "2026-12-08-1000-pilot-sync.md"
    head = NC.header(md, TRANSCRIPT, "pilot sync", "en")
    assert head.splitlines() == ["# Call notes: pilot sync",
                                 "**Date and time:** 2026-12-08, 10:00:40 - 11:25:10 (length 1 h 24 min)",
                                 "**Participants:** Mike, Emily"]
    sheet = {"participants": {"ours": [{"name": "You"}, {"name": "Emily"}], "theirs": [{"name": "Mike"}]}}
    uk = NC.header(md, TRANSCRIPT, "pilot sync", "uk", sheet)
    assert "**Учасники:** наші: Emily; їхні: Mike" in uk and "(тривалість 1 год 24 хв)" in uk
    body = NC.with_header("# Call notes: x\nDate 2026-12-08, 1 hour 28 minutes, people.\n## Summary\nS\n", head)
    assert body.startswith(head) and "1 hour 28 minutes" not in body and "## Summary\nS" in body


def test_internal_call():
    ev = {"event_id": "e1"}
    assert NC.is_internal({"participants": {"ours": [{"name": "You"}], "theirs": []}, "meeting_ref": ev})
    assert NC.is_internal({"audience": "team", "participants": {"theirs": [{"name": "Mike"}]}})
    assert not NC.is_internal({"participants": {"ours": [], "theirs": [{"name": "Mike"}]}, "meeting_ref": ev})
    assert not NC.is_internal({"participants": {"theirs": []}})        # no invite: not known
    assert not NC.is_internal(None) and not NC.is_internal({})


def _sheet(tmp_path, theirs):
    p = CLY.place("2026-12-08-1000-pilot-sync.sheet.json", tmp_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"schema": "pacenote.sheet/1", "blocks": [], "meeting_ref": {"event_id": "e1"},
                             "participants": {"ours": [{"name": "You"}], "theirs": theirs}}), encoding="utf-8")


def test_internal_notes_follow_the_owner_language(tmp_path):
    md = tmp_path / "2026-12-08-1000-pilot-sync.md"
    md.write_text(TRANSCRIPT, encoding="utf-8")
    assert CN.notes_lang(md, TRANSCRIPT) == "en"                      # no sheet: PB-32, the call's language
    _sheet(tmp_path, [{"name": "Mike"}])
    assert CN.notes_lang(md, TRANSCRIPT) == "en"                      # a client call keeps PB-32
    _sheet(tmp_path, [])
    assert CN.notes_lang(md, TRANSCRIPT) == "uk"                      # internal: the owner's rule
    sc = CL.read_sidecar(md)
    assert sc["output_language"] == "uk" and sc["set_by"] == "internal"   # the rest of the call follows, nothing stale
    CL.write_sidecar(md, output_language="en")                        # the PM's toggle wins
    assert CN.notes_lang(md, TRANSCRIPT) == "en"
    assert CN.notes_lang(md, TRANSCRIPT, "pl") == "pl"


def test_meeting_prompt_asks_for_evidence_and_the_client_recap_only_when_internal(tmp_path):
    md = tmp_path / "2026-12-08-1000-pilot-sync.md"
    md.write_text(TRANSCRIPT, encoding="utf-8")
    seen = []

    def ask(system, user, max_tokens):
        seen.append(system)
        return SECTION + "### Client recap\nWe start the pilot on February 1.\n"
    sec = CN.make_meeting(md, "# Call notes\n## Summary\nx\n", TRANSCRIPT, "en", ask)
    assert "### Evidence" in seen[0] and "2026-12-09 Wednesday" in seen[0] and "### Client recap" not in seen[0]
    assert "Speaker 2" in seen[0] and "{CAL}" not in seen[0] and "{INTERNAL}" not in seen[0]
    assert "### Evidence" not in sec and "Speaker 2" not in sec.split("### Unclear")[0]
    assert CN.parse_meeting(sec)["client_recap"] == []              # fix round 2: not internal, no recap kept
    _sheet(tmp_path, [])
    sec = CN.make_meeting(md, "# Call notes\n## Summary\nx\n", TRANSCRIPT, "uk", ask)
    assert "### Client recap" in seen[1] and "in English" in seen[1]
    m = CN.parse_meeting(sec)
    assert m["client_recap"] == ["We start the pilot on February 1."]


def test_agreement_terms_follow_the_checked_action_items():
    sec = SECTION + ('### Agreement terms\n- {"n": 1, "kind": "decision", "quote": "x"}\n- {"n": 3, "kind": "target", "quote": "y"}\n'
                     '- {"n": 4, "kind": "decision", "quote": "z"}\n')
    out, _ = NC.verify(sec, TRANSCRIPT, Path("2026-12-08-1000-pilot-sync.md"), "en", [], None)
    terms = [json.loads(l[2:]) for l in out.split("### Agreement terms\n")[1].splitlines() if l.startswith("- {")]
    assert [(t["n"], t["kind"]) for t in terms] == [(1, "decision"), (2, "target")]   # item 4 (a status) went with it


def test_merge_prompt_leaves_the_header_to_the_code():
    assert "Date and time, length, participants" not in CN.MERGE_SYS and "written by the app" in CN.MERGE_SYS
    assert chr(0x2014) not in CN.MEETING_SYS + CN.MERGE_SYS + CN.CLIENT_RECAP_SYS


# ---------------------------------------------------------------- fix round 2
def test_an_answer_without_lists_keeps_the_full_lists():
    full = "# Call notes: pilot\n\n## Summary\nx\n## Decisions\n- d\n## Action items\n- **Mike**: a\n"
    for answer in ("## Meeting notes\n", "## Meeting notes\nSorry, I cannot help with that.\n"):
        notes = NC.drop_full_lists(CN.put_meeting(full, answer))
        assert "## Decisions\n- d" in notes and "## Action items\n- **Mike**: a" in notes     # nothing lost
    one = NC.drop_full_lists(CN.put_meeting(full, "## Meeting notes\n### TL;DR\nx\n### Action items\n- **Mike**: b\n"))
    assert "\n## Decisions" not in one and "\n## Action items" not in one     # one list heading: both full lists go


def test_full_lists_go_even_when_the_check_emptied_the_meeting_lists():
    """Every item of the Meeting notes was not found: the full notes' own lists must not come back as the only ones."""
    full = ("# Call notes: pilot\n\n## Summary\nx\n## Decisions\n- move the pilot to March\n"
            "## Action items\n- **Speaker 2**: review the contract tomorrow\n## Promises\n- p\n")
    sec = ("## Meeting notes\n### Decisions\n- [10:03:00] move the pilot to March\n### Action items\n"
           "- [10:06:00] **Speaker 2**: sign the lease\n### Evidence\n"
           '- {"list": "decision", "n": 1, "t": "10:03:00", "quote": "we move the pilot to March"}\n'
           '- {"list": "action", "n": 1, "t": "10:06:00", "quote": "we will sign the lease today"}\n')
    out, stats = NC.verify(sec, TRANSCRIPT, Path("2026-12-08-1000-pilot-sync.md"), "en", [], None)
    assert stats["not_found"] == 2
    notes = NC.drop_full_lists(CN.put_meeting(full, out))
    assert "\n## Decisions" not in notes and "\n## Action items" not in notes
    assert "Speaker 2**: review" not in notes and "## Promises\n- p" in notes
    assert "move the pilot to March" in notes.split("### Unclear")[1]


def test_a_relative_day_in_the_item_text_becomes_the_due_date():
    sec = "## Meeting notes\n### Action items\n- [10:05:30] **Me**: send the updated estimate tomorrow\n"
    assert NC.counts(sec)["relative_dates"] == 1                    # the replay metric sees it in the text
    out, stats = NC.clean(sec, TRANSCRIPT, Path("2026-12-08-1000-pilot-sync.md"), "en", [])
    assert CN.parse_meeting(out)["actions"][0]["text"] == "**Me**: send the updated estimate (due: 2026-12-09)"
    assert stats["dates"] == 1 and NC.counts(out)["relative_dates"] == 0
    two = "## Meeting notes\n### Action items\n- **Mike**: review the contract by Friday (due: 2026-12-11)\n"
    out, _ = NC.clean(two, TRANSCRIPT, Path("2026-12-08-1000-pilot-sync.md"), "en", [])
    assert CN.parse_meeting(out)["actions"][0]["text"] == "**Mike**: review the contract (due: 2026-12-11)"
    other = "## Meeting notes\n### Action items\n- **Mike**: draft it tomorrow, sign it (due: 2026-12-11)\n"
    out, _ = NC.clean(other, TRANSCRIPT, Path("2026-12-08-1000-pilot-sync.md"), "en", [])
    assert CN.parse_meeting(out)["actions"][0]["text"] == "**Mike**: draft it 2026-12-09, sign it (due: 2026-12-11)"
    assert NC.counts(out)["relative_dates"] == 0
    demo = "## Meeting notes\n### Action items\n- **Mike**: prepare for tomorrow's demo\n"
    out, _ = NC.clean(demo, TRANSCRIPT, Path("2026-12-08-1000-pilot-sync.md"), "en", [])
    assert CN.parse_meeting(out)["actions"][0]["text"] == "**Mike**: prepare for tomorrow's demo"
    deck = "## Meeting notes\n### Action items\n- **Mike**: prepare the deck for tomorrow\n"
    out, _ = NC.clean(deck, TRANSCRIPT, Path("2026-12-08-1000-pilot-sync.md"), "en", [])
    assert CN.parse_meeting(out)["actions"][0]["text"] == "**Mike**: prepare the deck (due: 2026-12-09)"
    def one(item, lang="en"):
        out, _ = NC.clean("## Meeting notes\n### Action items\n- " + item + "\n", TRANSCRIPT,
                          Path("2026-12-08-1000-pilot-sync.md"), lang, [])
        assert NC.counts(out)["relative_dates"] == 0
        return CN.parse_meeting(out)["actions"][0]["text"]
    assert one("**Mike**: send the contract in two weeks") == "**Mike**: send the contract (due: 2026-12-22)"
    assert one("**Mike**: send it tomorrow morning") == "**Mike**: send it 2026-12-09 morning"   # mid-sentence: in place
    assert one("**Mike**: інвайт на завтра 17:00", "uk") == "**Mike**: інвайт на 2026-12-09 17:00"
    assert one("**Mike**: здати до кінця наступного тижня", "uk") == "**Mike**: здати (due: 2026-12-18)"
    assert one("**Mike**: прийняти у четвер наступного тижня", "uk") == "**Mike**: прийняти (due: 2026-12-17)"
    assert one("**Mike**: закрити цього тижня", "uk") == "**Mike**: закрити (due: 2026-12-11)"
    assert one("**Mike**: check what broke yesterday") == "**Mike**: check what broke 2026-12-07"  # past: never the due
    assert one("**Mike**: тестувати з понеділка", "uk") == "**Mike**: тестувати з 2026-12-14"    # a start: in place, no due
    c = NC.counts("## Meeting notes\n### Action items\n- **Mike**: send the contract in a few days\n")
    assert c["undated_relative"] == 1 and c["relative_dates"] == 0      # seen, never stripped silently
    uk = "## Meeting notes\n### Action items\n- **Mike**: надіслати оцінку до п'ятниці\n"
    out, _ = NC.clean(uk, TRANSCRIPT, Path("2026-12-08-1000-pilot-sync.md"), "uk", [])
    assert CN.parse_meeting(out)["actions"][0]["text"] == "**Mike**: надіслати оцінку (due: 2026-12-11)"


def test_words_that_only_look_like_a_day_stay():
    d = NC.call_date("2026-12-08-1000-x.md")
    for s in ("серед клієнтів", "четвертий етап", "до середини січня", "середовище"):
        assert NC.to_iso(s, d) == "" and not NC.is_relative(s) and not NC.relative_in_text(s), s
    for s in ("**Mike**: обговорити серед клієнтів четвертий етап", "**Mike**: update the Friday release notes"):
        sec = "## Meeting notes\n### Action items\n- " + s + "\n"
        out, _ = NC.clean(sec, TRANSCRIPT, Path("2026-12-08-1000-pilot-sync.md"), "uk", [])
        assert CN.parse_meeting(out)["actions"][0]["text"] == s and NC.counts(out)["relative_dates"] == 0


def test_other_speaker_labels_are_no_owner():
    from livetips_m0 import commitments as CM
    for lab in ("Speaker Two", "Speaker A", "SPEAKER_01", "Unknown speaker", "speaker-3", "Спікер 2"):
        assert not NC._owner_ok(lab, {}) and CM.SPEAKER_OWNER.match(lab), lab
        assert NC.counts("## Meeting notes\n### Action items\n- **" + lab + "**: send it\n")["speaker_owners"] == 1, lab
    for name in ("Mike", "Emily T.", "Mike S.", "Emily Smith"):
        assert NC._owner_ok(name, {}) and not CM.SPEAKER_OWNER.match(name), name


# ---------------------------------------------------------------- fix round 3
def _one(item, lang="en", head="### Action items"):
    sec = "## Meeting notes\n" + head + "\n- " + item + "\n"
    out, _ = NC.clean(sec, TRANSCRIPT, Path("2026-12-08-1000-pilot-sync.md"), lang, [])
    m = CN.parse_meeting(out)
    return (m["actions"] or m["decisions"])[0]["text"], out


def test_a_weekday_without_a_preposition_is_dated_and_counted():
    """Review r3: "send it Monday", "next Tuesday", "наступний тиждень" stayed in the notes and counts() said 0."""
    cases = [("**Mike**: send it Monday", "**Mike**: send it (due: 2026-12-14)", "en"),
             ("**Mike**: send it next Friday", "**Mike**: send it (due: 2026-12-11)", "en"),
             ("**Mike**: send Friday", "**Mike**: send (due: 2026-12-11)", "en"),
             ("**Mike**: call them Friday morning", "**Mike**: call them 2026-12-11 morning", "en"),
             ("**Mike**: send the estimate next Tuesday.", "**Mike**: send the estimate (due: 2026-12-15)", "en"),
             ("**Mike**: test on Tuesday and Wednesday", "**Mike**: test on 2026-12-15 and 2026-12-09", "en"),
             ("**Mike**: перенести демо на наступний тиждень", "**Mike**: перенести демо (due: 2026-12-14)", "uk"),
             ("**Mike**: здати звіт наступного понеділка", "**Mike**: здати звіт (due: 2026-12-14)", "uk"),
             ("**Mike**: здати звіт, середа", "**Mike**: здати звіт (due: 2026-12-09)", "uk")]
    for item, want, lang in cases:
        assert NC.counts("## Meeting notes\n### Action items\n- " + item + "\n")["relative_dates"] == 1, item
        got, out = _one(item, lang)
        assert got == want, item
        assert NC.counts(out)["relative_dates"] == 0, item


def test_names_that_hold_a_day_word_stay_and_are_not_counted():
    for item in ("**Mike**: set up the board in Monday.com", "**Mike**: update the Friday release notes",
                 "**Mike**: prepare for tomorrow's demo", "**Mike**: send the status report every Friday",
                 "**Mike**: check what broke last Friday", "**Mike**: звіт кожної п'ятниці",
                 "**Mike**: перевірити, що зламалось минулої п'ятниці"):
        got, out = _one(item)
        assert got == item and NC.counts(out)["relative_dates"] == 0, item
    got, _ = _one("we meet every Friday", head="### Decisions")
    assert got == "we meet every Friday"


def test_a_day_after_a_function_word_is_written_in_place():
    for item, want in (("**Mike**: move the demo to Friday", "**Mike**: move the demo to 2026-12-11"),
                       ("**Mike**: confirm the deadline is Friday", "**Mike**: confirm the deadline is 2026-12-11"),
                       ("**Mike**: send it no later than Friday", "**Mike**: send it no later than 2026-12-11"),
                       ("**Mike**: send it the coming week, by Friday", "**Mike**: send it, by 2026-12-11 (due: 2026-12-14)")):
        got, out = _one(item)
        assert got == want and NC.counts(out)["relative_dates"] == 0, item


def test_a_relative_day_in_a_decision_is_written_as_a_date():
    got, _ = _one("the pilot starts next week", head="### Decisions")
    assert got == "the pilot starts 2026-12-14"


def test_an_item_without_its_quote_leaves_when_the_answer_has_evidence():
    """Review r3 probe: "deploy the hotfix" is nowhere in the transcript and had no evidence line; it stayed."""
    sec = ("## Meeting notes\n### Action items\n- [10:05:30] **Me**: send the updated estimate (due: 2026-12-09)\n"
           "- [10:09:00] **Mike**: deploy the hotfix\n### Evidence\n"
           '- {"list": "action", "n": 1, "t": "10:05:30", "quote": "I will send the updated estimate tomorrow"}\n')
    out, stats = NC.verify(sec, TRANSCRIPT, Path("2026-12-08-1000-pilot-sync.md"), "en", [], None)
    m = CN.parse_meeting(out)
    assert [a["text"] for a in m["actions"]] == ["**Me**: send the updated estimate (due: 2026-12-09)"]
    assert any("deploy the hotfix" in u["text"] for u in m["unclear"]) and stats["no_quote"] == 1
    uk, _ = NC.verify(sec, TRANSCRIPT, Path("2026-12-08-1000-pilot-sync.md"), "uk", [], None)
    assert "Немає цитати з транскрипту" in uk
    empty = sec.split("### Evidence")[0] + "### Evidence\n- not json at all\n"
    out, stats = NC.verify(empty, TRANSCRIPT, Path("2026-12-08-1000-pilot-sync.md"), "en", [], None)
    m = CN.parse_meeting(out)
    assert m["actions"] == [] and len(m["unclear"]) == 2 and stats["no_quote"] == 2   # nothing vanishes


def test_an_evidence_line_json_cannot_read_still_counts():
    sec = ("## Meeting notes\n### Action items\n- [10:05:30] **Me**: send the updated estimate\n### Evidence\n"
           '- {"list": "action", "n": 1, "t": "10:05:30", "quote": "I will send the "updated" estimate tomorrow", '
           '"side": "us"}\n')
    out, stats = NC.verify(sec, TRANSCRIPT, Path("2026-12-08-1000-pilot-sync.md"), "en", [], None)
    assert [a["text"] for a in CN.parse_meeting(out)["actions"]] == ["**Me**: send the updated estimate"]
    assert stats["no_quote"] == 0 and stats["not_found"] == 0 and stats["actions"] == 1


# ---------------------------------------------------------------- fix round 6
_D6 = "2026-12-08-1000-pilot-sync.md"
UNDATED_DUES = [("within two weeks", "en"), ("within a week", "en"), ("in a couple of days", "en"),
                ("next sprint", "en"), ("before the meeting, in ~2 h", "en"), ("after the estimate", "en"),
                ("на цьому тижні", "uk"), ("протягом тижня", "uk"), ("за тиждень", "uk"),
                ("до наступної зустрічі", "uk"), ("до зустрічі, через ~2 год", "uk")]


def test_a_due_that_is_no_date_never_stays_in_the_due():
    """Review r6 blocker 1: to_iso and is_relative knew a list of words, so every other form ("within two weeks",
    "протягом тижня", "до наступної зустрічі") stayed in (due: ...) and counts() said 0. Fail-closed: a due that is not
    YYYY-MM-DD after the check and names no month or numeric date leaves the due; the item stays, the words go to
    ### Unclear, and counts() counts every such due as relative."""
    for due, lang in UNDATED_DUES:
        sec = "## Meeting notes\n### Action items\n- **Mike**: send the deck (due: " + due + ")\n"
        assert NC.counts(sec)["relative_dates"] == 1, due
        out, stats = NC.clean(sec, TRANSCRIPT, Path(_D6), lang, [])
        m = CN.parse_meeting(out)
        assert [a["text"] for a in m["actions"]] == ["**Mike**: send the deck"], due
        assert any(due in u["text"] for u in m["unclear"]), due
        c = NC.counts(out)
        assert c["relative_dates"] == 0 and c["non_iso_dues"] == 0, due


def test_an_absolute_due_stays_and_is_not_counted():
    for due in ("end of January", "January 15", "15 січня", "до середини лютого", "15.01", "Q1 2027", "May 5"):
        sec = "## Meeting notes\n### Action items\n- **Mike**: send the deck (due: " + due + ")\n"
        assert NC.counts(sec)["relative_dates"] == 0, due
        out, _ = NC.clean(sec, TRANSCRIPT, Path(_D6), "en", [])
        assert CN.parse_meeting(out)["actions"][0]["text"] == "**Mike**: send the deck (due: " + due + ")", due


def test_weekday_abbreviations_in_a_due_are_dated():
    """Review r6: "Tue next week" gave the Monday 2026-12-14; "Fri" and "by Thu" stayed as words."""
    d = NC.call_date(_D6)
    assert NC.to_iso("Tue next week", d) == "2026-12-15"
    assert NC.to_iso("Fri", d) == "2026-12-11" and NC.to_iso("by Thu", d) == "2026-12-10"
    assert NC.to_iso("Thurs.", d) == "2026-12-10" and NC.to_iso("до пт", d) == "2026-12-11"
    assert NC.to_iso("a month", d) == "" and NC.to_iso("Sunday", d) == "2026-12-13"


def test_the_gate_keeps_a_found_item_and_moves_only_its_undated_due():
    sec = ("## Meeting notes\n### Action items\n- [10:05:30] **Me**: send the updated estimate (due: within a week)\n"
           "### Evidence\n"
           '- {"list": "action", "n": 1, "t": "10:05:30", "quote": "I will send the updated estimate tomorrow", "side": "us"}\n')
    out, stats = NC.verify(sec, TRANSCRIPT, Path(_D6), "en", [], None)
    m = CN.parse_meeting(out)
    assert [a["text"] for a in m["actions"]] == ["**Me**: send the updated estimate"]
    assert stats["actions"] == 1 and any("within a week" in u["text"] for u in m["unclear"])
    uk, _ = NC.verify(sec, TRANSCRIPT, Path(_D6), "uk", [], None)
    assert "Термін без дати" in uk


REPEATED = """## Meeting notes
### Decisions
- [10:02:00] **Mike**: start the pilot on February 1 with ten accounts
### Action items
- [10:05:00] **Me**: send the updated estimate (due: tomorrow)
### Topics
#### Pilot [10:02:10]
- [10:02:10] Mike: ten accounts.
###  Decisions
- [10:09:00] we move everything to the cloud
### Action items:
- [10:09:30] **Speaker 3**: deploy the hotfix (due: tomorrow)
1. [10:09:40] **Mike**: rewrite the docs
### Evidence
- {"list": "decision", "n": 1, "t": "10:02:10", "quote": "start the pilot on the first of February with ten accounts"}
- {"list": "action", "n": 1, "t": "10:05:30", "quote": "I will send the updated estimate tomorrow", "side": "us"}
- {"list": "action", "n": 1, "t": "10:08:00", "quote": "PayPal still has to confirm the business account", "side": "them"}
"""


def test_a_repeated_list_heading_is_checked_too():
    """Review r6 blocker 2: _bounds read only the first ### Decisions and ### Action items, while parse_meeting reads
    every one, so items under a second heading (or a numbered line, or "###  Decisions") reached Notion unchecked.
    The blocks are merged into the first before the check; a second evidence line for the same number (a restarted
    numbering) never replaces the first."""
    out, stats = CN.checked_meeting(REPEATED, TRANSCRIPT, Path(_D6), "en", [], None, [], False)
    m = CN.parse_meeting(out)
    assert [d["text"] for d in m["decisions"]] == ["**Mike**: start the pilot on February 1 with ten accounts"]
    assert [a["text"] for a in m["actions"]] == ["**Me**: send the updated estimate (due: 2026-12-09)"]
    un = " ".join(u["text"] for u in m["unclear"])
    for s in ("move everything to the cloud", "deploy the hotfix", "rewrite the docs"):
        assert s in un, s
    c = NC.counts(out)
    assert c["decisions_sections"] == 1 and c["actions_sections"] == 1 and c["speaker_owners"] == 0
    assert m["topics"] and m["topics"][0]["title"] == "Pilot"
    assert NC.lacks_evidence(REPEATED.split("### Evidence")[0])


def test_a_due_with_its_own_date_is_never_re_dated():
    """Advisor r6: to_iso read a weekday or "EOD" anywhere in the due, so "Fri, Dec 18" became the Friday after the call."""
    for due in ("Fri, Dec 18", "Friday, December 18", "15.12 EOD", "15 січня ввечері"):
        sec = "## Meeting notes\n### Action items\n- **Mike**: send the deck (due: " + due + ")\n"
        out, _ = NC.clean(sec, TRANSCRIPT, Path(_D6), "en", [])
        assert CN.parse_meeting(out)["actions"][0]["text"] == "**Mike**: send the deck (due: " + due + ")", due
        assert NC.counts(out)["relative_dates"] == 0, due


def test_number_and_word_shapes_that_are_no_date():
    for due in ("within 1.5 weeks", "за 1.5 тижня", "24/7", "червоний етап", "in 2 h", "by the 15th"):
        assert NC.undated(due), due
        sec = "## Meeting notes\n### Action items\n- **Mike**: send the deck (due: " + due + ")\n"
        out, _ = NC.clean(sec, TRANSCRIPT, Path(_D6), "en", [])
        assert CN.parse_meeting(out)["actions"][0]["text"] == "**Mike**: send the deck", due


def test_a_placeholder_due_leaves_quietly():
    for due in ("TBD", "-", "n/a", "невідомо"):
        sec = "## Meeting notes\n### Action items\n- **Mike**: send the deck (due: " + due + ")\n"
        out, _ = NC.clean(sec, TRANSCRIPT, Path(_D6), "en", [])
        m = CN.parse_meeting(out)
        assert m["actions"][0]["text"] == "**Mike**: send the deck" and m["unclear"] == [], due


def test_a_wrapped_line_stays_with_its_item_and_keeps_the_numbers():
    sec = ("## Meeting notes\n### Action items\n- [10:05:30] **Me**: send the updated estimate\n"
           "- [10:06:00] **Speaker 2**: review the contract\n  on their side\n"
           "- [10:08:00] **Mike**: confirm the business account\n### Decisions\nNo decisions.\n### Evidence\n"
           '- {"list": "action", "n": 1, "t": "10:05:30", "quote": "I will send the updated estimate tomorrow", "side": "us"}\n'
           '- {"list": "action", "n": 2, "t": "10:06:00", "quote": "we will review the contract by Friday on our side", "side": "them"}\n'
           '- {"list": "action", "n": 3, "t": "10:08:00", "quote": "PayPal still has to confirm the business account", "side": "them"}\n')
    out, stats = NC.verify(sec, TRANSCRIPT, Path(_D6), "en", [], None)
    m = CN.parse_meeting(out)
    assert [a["text"] for a in m["actions"]] == ["**Me**: send the updated estimate",
                                                 "**them**: review the contract on their side",
                                                 "**Mike**: confirm the business account"]
    assert stats["actions"] == 3 and stats["no_quote"] == 0 and m["unclear"] == []

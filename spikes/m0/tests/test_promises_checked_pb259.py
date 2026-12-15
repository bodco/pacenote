"""PB-259: the ## Promises of the full notes checked against the transcript like the Decisions and Action items of
PB-256 (notes_check): a quote and a time from the transcript, unconfirmed promises to ### Unclear, no repeats (also of
an action item), no status lines, relative days as YYYY-MM-DD, owners a named person or us/them. Also the PB-256
review leftovers: owners limited to the names of the call, clean() on the fallback path. Synthetic call (Mike and
Emily), no network."""
import json
from pathlib import Path

from livetips_m0 import callnotes as CN
from livetips_m0 import notes_check as NC

MD = Path("2026-12-08-1000-pilot-sync.md")        # a Tuesday
TRANSCRIPT = """# Live transcript: Pilot sync

- Project: orbit
- Start: 2026-12-08 10:00:05

--- call started 10:00:40 ---
[10:00:41] Me (en): Hi Mike, hi Emily, let us go through the pilot.
[10:05:30] Me (en): I will send the updated estimate tomorrow.
[10:06:00] Mike (en): I will review the contract by Friday on our side.
[10:07:15] Emily (en): The payment fix is live since yesterday.
[10:09:00] Speaker 2 (en): I can share the test accounts on Monday.
[10:09:30] Emily (en): I will invite the finance team next week.
[10:20:00] Me (en): Thanks everyone.
"""

FULL = """# Call notes: pilot sync

## Summary
A pilot sync.

## Promises
**Ours (Me):**
- send the updated estimate tomorrow
- call PayPal about the business account
**Theirs:**
- Mike: review the contract by Friday
- **Speaker 2:** share the test accounts on Monday
- Emily: the payment fix is live
- Emily: invite the finance team next week
- Emily: book the venue for the launch party

## Concerns and mood
Calm.

Coverage: numbers 1/1. Made 2026-12-08 11:30 by m.
"""

ANSWER = """## Meeting notes
### TL;DR
A pilot sync.
### Action items
- [10:05:30] **Me**: send the updated estimate (due: tomorrow)
### Evidence
- {"list": "action", "n": 1, "t": "10:05:30", "quote": "I will send the updated estimate tomorrow", "side": "us"}
- {"list": "promise", "n": 1, "t": "10:05:30", "quote": "I will send the updated estimate tomorrow", "side": "us"}
- {"list": "promise", "n": 3, "t": "10:06:00", "quote": "I will review the contract by Friday", "side": "them"}
- {"list": "promise", "n": 4, "t": "10:09:00", "quote": "I can share the test accounts on Monday", "side": "them"}
- {"list": "promise", "n": 5, "t": "10:07:15", "quote": "The payment fix is live since yesterday", "side": "them", "status": true}
- {"list": "promise", "n": 6, "t": "10:09:30", "quote": "I will invite the finance team next week", "side": "them"}
- {"list": "promise", "n": 7, "t": "10:11:00", "quote": "I will book the venue for the launch party", "side": "them"}
### Topics
#### Pilot [10:05:30]
Outcome: estimate tomorrow.
- [10:05:30] Me: the estimate.
"""


def _promises(notes):
    return [l[2:] for l in NC.promise_block(notes) if l.startswith("- ")]


def test_promises_are_numbered_by_code_with_their_group_owner():
    lines = NC.promise_items(FULL)
    assert sum(1 for p in lines if p["group"]) == 2          # "**Ours (Me):**" and "**Theirs:**"
    items = [p for p in lines if not p["group"]]
    assert [p["n"] for p in items] == [1, 2, 3, 4, 5, 6, 7]
    assert [(p["owner"], p["side"]) for p in items][:2] == [("Me", "us"), ("Me", "us")]
    assert [p["owner"] for p in items][2:] == ["Mike", "", "Emily", "Emily", "Emily"]
    assert items[3]["speaker"] and items[3]["side"] == "them"        # "Speaker 2" is a label, the group gives the side
    assert len(items) == 7


def test_each_promise_is_checked_against_the_transcript():
    ev = NC.take_evidence(ANSWER)[1]
    sec, _ = NC.verify(ANSWER, TRANSCRIPT, MD, "en", [], None)
    notes, unclear, st = NC.check_promises(FULL, TRANSCRIPT, MD, "en", [], ev=ev, actions_sec=sec, gate=True)
    got = _promises(notes)
    assert got == ["[10:06:00] **Mike**: review the contract by 2026-12-11",
                   "[10:09:00] **them**: share the test accounts on 2026-12-14",
                   "[10:09:30] **Emily**: invite the finance team 2026-12-14"]
    assert any("call PayPal about the business account" in u and "No quote" in u for u in unclear)
    assert any("book the venue for the launch party" in u and "Not found" in u for u in unclear)
    assert st["duplicates"] == 1 and st["status"] == 1 and st["not_found"] == 1 and st["no_quote"] == 1
    assert "**Ours (Me):**" not in notes and "**Theirs:**" not in notes        # the owners moved onto the items
    assert "## Concerns and mood\nCalm." in notes and notes.rstrip().endswith("by m.")


def test_make_meeting_checks_the_promises_and_puts_the_unconfirmed_in_unclear(tmp_path):
    md = tmp_path / MD.name
    asked = []

    def ask(system, user, n):
        asked.append((system, user))
        return ANSWER
    box = {}
    sec = CN.make_meeting(md, FULL, TRANSCRIPT, "en", ask, box=box)
    assert '"list": "promise"' in asked[0][0] and "# PROMISES" in asked[0][1]
    assert "\n7. " in asked[0][1].split("# PROMISES", 1)[1]
    notes = NC.put_promises(FULL, box["promises"])
    assert len(_promises(notes)) == 3
    u = [x["text"] for x in CN.parse_meeting(CN.put_meeting(notes, sec))["unclear"]]
    assert any("call PayPal" in x for x in u) and any("book the venue" in x for x in u)


def test_no_promise_evidence_at_all_keeps_no_unchecked_promise(tmp_path):
    """Fail-closed as PB-256: an answer with no promise lines is asked once more, then no promise stays unchecked."""
    md = tmp_path / MD.name
    bare = ANSWER.split("- {\"list\": \"promise\"")[0] + "### Topics\n"
    asked = []

    def ask(system, user, n):
        asked.append(user)
        return bare
    box = {}
    sec = CN.make_meeting(md, FULL, TRANSCRIPT, "en", ask, box=box)
    assert len(asked) == 2
    assert _promises(NC.put_promises(FULL, box["promises"])) == []
    assert len(CN.parse_meeting(sec)["unclear"]) == 7


def test_clean_promises_of_saved_notes():
    """The replay path (criterion 3): no quote check, every relative day dated, no speaker label as an owner, a
    promise that repeats an action item of the Meeting notes goes."""
    saved = CN.put_meeting(FULL, "## Meeting notes\n### Action items\n- [10:05:30] **Me**: send the updated estimate (due: 2026-12-09)\n")
    notes, unclear, st = NC.check_promises(saved, TRANSCRIPT, MD, "en", [], gate=False)
    c = NC.promise_counts(notes)
    assert c["relative_dates"] == 0 and c["speaker_owners"] == 0, c
    assert NC.promise_counts(saved)["relative_dates"] == 4 and NC.promise_counts(saved)["speaker_owners"] == 1
    got = _promises(notes)
    assert "**them**: share the test accounts on 2026-12-14" in got
    assert not any("send the updated estimate" in g for g in got) and st["duplicates"] == 1
    assert unclear == [] and st["not_found"] == 0


def test_a_day_inside_a_quote_stays_as_said_and_gets_its_date_after():
    notes = "## Promises\n- **Theirs, Mike.** said «I send it tomorrow» about the deck.\n"
    out, _, _ = NC.check_promises(notes, TRANSCRIPT, MD, "en", [], gate=False)
    assert _promises(out) == ["**Mike**: said «I send it tomorrow» (2026-12-09) about the deck."]
    assert NC.promise_counts(out)["relative_dates"] == 0


def test_a_weekday_mid_sentence_is_dated_but_a_name_or_a_habit_stays():
    notes = ("## Promises\n- Theirs: Mike picked Tuesday for the demo.\n- Ours: share the Friday release notes\n"
             "- Ours: join the sync every Monday\n")
    out, _, _ = NC.check_promises(notes, TRANSCRIPT, MD, "en", [], gate=False)
    assert _promises(out) == ["**them**: Mike picked 2026-12-15 for the demo.",
                              "**us**: share the Friday release notes", "**us**: join the sync every Monday"]
    assert NC.promise_counts(out)["relative_dates"] == 0


def test_a_date_already_given_is_not_written_twice():
    notes = "## Promises\n- Ours: send the deck tomorrow (2026-12-09).\n"
    out, _, _ = NC.check_promises(notes, TRANSCRIPT, MD, "en", [], gate=False)
    assert _promises(out) == ["**us**: send the deck 2026-12-09."]


def test_a_line_that_says_there_were_no_promises_goes_quietly():
    notes = "## Promises\n- **Theirs.** No promises.\n- Ours: send the deck\n"
    out, unclear, _ = NC.check_promises(notes, TRANSCRIPT, MD, "en", [], gate=False)
    assert _promises(out) == ["**us**: send the deck"] and unclear == []


def test_promises_in_ukrainian():
    notes = "## Promises\n- **Наші, Mike.** надішле кошторис завтра\n- Їхні: до п'ятниці перевірити договір\n"
    out, _, _ = NC.check_promises(notes, TRANSCRIPT, MD, "uk", [], gate=False)
    assert _promises(out) == ["**Mike**: надішле кошторис 2026-12-09", "**вони**: до 2026-12-11 перевірити договір"]


# ---------------------------------------------------------------- PB-256 review leftovers
MIKE_ONLY = """# Live transcript: Pilot sync
- Start: 2026-12-08 10:00
[10:06:00] Mike (en): I will review the contract by Friday on our side.
[10:09:30] Mike (en): I will invite the finance team next week.
"""


def test_an_owner_who_is_no_name_of_the_call_becomes_us_or_them():
    """Owners limited to the names of the Sheet, the transcript and the PM's aliases."""
    sec = ("## Meeting notes\n### Action items\n- [10:06:00] **Emily**: review the contract\n"
           "- [10:09:30] **Mike**: invite the finance team\n### Evidence\n"
           '- {"list": "action", "n": 1, "t": "10:06:00", "quote": "I will review the contract by Friday", "side": "them"}\n'
           '- {"list": "action", "n": 2, "t": "10:09:30", "quote": "I will invite the finance team next week", "side": "them"}\n')
    out, st = NC.verify(sec, MIKE_ONLY, MD, "en", [], None)
    acts = [a["text"] for a in CN.parse_meeting(out)["actions"]]
    assert acts[0] == "**them**: review the contract" and acts[1].startswith("**Mike**:")
    sheet = {"participants": {"ours": [], "theirs": [{"name": "Emily Clark"}]}}
    out, _ = NC.verify(sec, MIKE_ONLY, MD, "en", [], sheet)
    assert CN.parse_meeting(out)["actions"][0]["text"] == "**Emily**: review the contract"
    out, _ = NC.verify(sec, MIKE_ONLY, MD, "en", ["Emily"], None)
    assert CN.parse_meeting(out)["actions"][0]["text"] == "**Emily**: review the contract"
    said = MIKE_ONLY.replace("[10:06:00] Mike", "[10:06:00] Емілі")      # the same name in the other script
    out, _ = NC.verify(sec, said, MD, "en", [], None)
    assert CN.parse_meeting(out)["actions"][0]["text"] == "**Emily**: review the contract"


def test_cleaning_twice_changes_nothing():
    saved = CN.put_meeting(FULL, "## Meeting notes\n### Action items\n- [10:05:30] **Me**: send the updated estimate (due: 2026-12-09)\n")
    once, _, _ = NC.check_promises(saved, TRANSCRIPT, MD, "en", [], gate=False)
    twice, _, st = NC.check_promises(once, TRANSCRIPT, MD, "en", [], gate=False)
    assert twice == once and st["dates"] == 0 and st["duplicates"] == 0


def test_a_possessive_or_adjective_day_gets_its_date_and_is_counted():
    """Review r2: "tomorrow's call", "Friday's demo", "next week's release", "завтрашнього", "сьогоднішньому" stayed
    in Promises and the count said 0. The word stays as said and its date follows it."""
    cases = [("Theirs: Emily sends it before tomorrow's call", "**them**: Emily sends it before tomorrow's (2026-12-09) call"),
             ("Theirs: Emily shows it at Friday's demo", "**them**: Emily shows it at Friday's (2026-12-11) demo"),
             ("Ours: Mike ships it with next week's release", "**us**: Mike ships it with next week's (2026-12-14) release"),
             ("Theirs: Emily відповість із завтрашнього дня", "**them**: Emily відповість із завтрашнього (2026-12-09) дня"),
             ("Ours: Mike sends it по сьогоднішньому дзвінку", "**us**: Mike sends it по сьогоднішньому (2026-12-08) дзвінку"),
             ("Theirs: Emily said «I send it before tomorrow's call»",
              "**them**: Emily said «I send it before tomorrow's call» (2026-12-09)")]
    for item, want in cases:
        notes = "## Promises\n- " + item + "\n"
        assert NC.promise_counts(notes)["relative_dates"] == 1, item
        out, _, st = NC.check_promises(notes, TRANSCRIPT, MD, "en", [], gate=False)
        assert _promises(out) == [want], item
        assert NC.promise_counts(out)["relative_dates"] == 0 and st["dates"] == 1, item
        again, _, st2 = NC.check_promises(out, TRANSCRIPT, MD, "en", [], gate=False)
        assert again == out and st2["dates"] == 0, item
    past = "## Promises\n- Ours: Mike reuses the notes of last Friday's demo\n"
    out, _, _ = NC.check_promises(past, TRANSCRIPT, MD, "en", [], gate=False)
    assert _promises(out) == ["**us**: Mike reuses the notes of last Friday's demo"]
    assert NC.promise_counts(past)["relative_dates"] == 0
    for q in ("«we reuse last Friday's notes»", "«we skip every Friday's sync»"):
        notes = "## Promises\n- Ours: Mike said " + q + "\n"
        out, _, _ = NC.check_promises(notes, TRANSCRIPT, MD, "en", [], gate=False)
        assert _promises(out) == ["**us**: Mike said " + q], q
        assert NC.promise_counts(notes)["relative_dates"] == 0, q


def test_a_no_promises_line_with_a_few_words_between_goes():
    notes = "## Promises\n- Обіцянок з датами немає.\n- Ours: send the deck\n"
    out, _, _ = NC.check_promises(notes, TRANSCRIPT, MD, "uk", [], gate=False)
    assert _promises(out) == ["**ми**: send the deck"]
    more = "## Promises\n- Обіцянок з датами немає, але Emily надішле звіт\n"
    out, _, _ = NC.check_promises(more, TRANSCRIPT, MD, "uk", [], gate=False)
    assert len(_promises(out)) == 1 and "Emily надішле звіт" in _promises(out)[0]


def test_a_weekday_that_names_a_written_date_stays_and_same_day_words_get_the_call_day():
    notes = ("## Promises\n- Ours: send the deck on December 18 (Friday)\n- Theirs: Mike checks it now\n"
             "- Theirs: Mike keeps the old plan for now\n")
    out, _, _ = NC.check_promises(notes, TRANSCRIPT, MD, "en", [], gate=False)
    assert _promises(out) == ["**us**: send the deck on December 18 (Friday)", "**them**: Mike checks it now (2026-12-08)",
                              "**them**: Mike keeps the old plan for now"]
    assert NC.promise_counts(out)["relative_dates"] == 0 and NC.promise_counts(notes)["relative_dates"] == 1


def test_the_fallback_path_cleans_the_full_lists(tmp_path, monkeypatch):
    """When the Meeting notes step fails, the full notes' Decisions, Action items and Promises are still cleaned."""
    full = FULL.replace("## Promises", "## Decisions\n- Mike: the pilot starts next week\n\n## Action items\n"
                                        "- **Speaker 2**: share the test accounts (due: Monday)\n\n## Promises")
    out = NC.clean_full(full, TRANSCRIPT, MD, "en", [])
    assert "starts 2026-12-14" in out and "**them**: share the test accounts (due: 2026-12-14)" in out
    assert NC.promise_counts(out)["relative_dates"] == 0 and "**Speaker 2**" not in out

    from livetips_m0.providers import Completion
    md = tmp_path / MD.name
    md.write_text(TRANSCRIPT, encoding="utf-8")

    class Prov:
        name = "api"

        def complete(self, **kw):
            return Completion(model="m", text=full.split("## Summary", 1)[1].join(["## Summary", ""]),
                              input_tokens=1, output_tokens=1)

    def boom(*a, **k):
        raise RuntimeError("meeting step down")
    monkeypatch.setattr(CN, "make_meeting", boom)
    res = CN.make_notes(md, "m", "en", provider=Prov())
    assert res["ok"] and res["failed_steps"] == ["meeting_notes"]
    saved = Path(res["path"]).read_text(encoding="utf-8")
    assert "**them**: share the test accounts (due: 2026-12-14)" in saved
    assert NC.promise_counts(saved)["relative_dates"] == 0


# ---------------------------------------------------------------- fix round 1
SPK = """# Live transcript: Pilot sync
- Start: 2026-12-08 10:00
[10:06:00] Me (en): Let us check the open items.
[10:09:30] Speaker 2 (en): I will send the deck by Friday.
"""
SPK_SEC = ("## Meeting notes\n### Action items\n- [10:09:30] **Emily**: send the deck\n### Evidence\n"
           '- {"list": "action", "n": 1, "t": "10:09:30", "quote": "I will send the deck by Friday", "side": "SIDE"}\n')
SPK_FULL = "## Promises\n- **Emily**: send the deck\n"
SPK_EV = ('### Evidence\n- {"list": "promise", "n": 1, "t": "10:09:30", "quote": "I will send the deck by Friday", '
          '"side": "them"}\n')


def _spk(sheet=None, names="", side="them", gate=True):
    sec = SPK_SEC.replace("SIDE", side)
    kw = {"names": names} if names else {}
    out, _ = (NC.verify if gate else NC.clean)(sec, SPK, MD, "en", [], sheet, **kw)
    return CN.parse_meeting(out)["actions"][0]["text"]


def _spk_promise(sheet=None, names="", gate=True):
    kw = {"names": names} if names else {}
    out, _, _ = NC.check_promises(SPK_FULL, SPK, MD, "en", [], ev=NC.take_evidence(SPK_EV)[1], actions_sec="",
                                  gate=gate, sheet=sheet, **kw)
    return _promises(out)[0]


WAITING = {"tracker": {"waiting": [{"who": "Emily", "what": "the deck"}]}}
FACT = {"blocks": [{"facts": [{"text": "deck", "value": {"owner": "Emily Clark"}}]}]}
NAMES = "Names and terms of the project (from its config): use them to correct garbled words.\n| Emily | designer |"


def test_a_name_from_any_person_field_of_the_sheet_stays_an_owner():
    """Review r1: Emily is only in the Sheet's Tracker (waiting) or a fact's owner, not a participant nor a speaker."""
    assert _spk() == "**them**: send the deck"                       # no source: still us/them (criterion 4)
    assert _spk(side="us") == "**us**: send the deck"
    for sheet in (WAITING, FACT):
        assert _spk(sheet) == "**Emily**: send the deck"
        assert _spk(sheet, side="us") == "**Emily**: send the deck"
        assert _spk(sheet, gate=False) == "**Emily**: send the deck"
        assert _spk_promise(sheet) == "[10:09:30] **Emily**: send the deck"
        assert _spk_promise(sheet, gate=False) == "**Emily**: send the deck"


def test_a_name_from_the_project_names_stays_an_owner():
    """Review r1: the names_block text the meeting request gets is a source of names too."""
    assert _spk(names=NAMES) == "**Emily**: send the deck"
    assert _spk(names=NAMES, gate=False) == "**Emily**: send the deck"
    assert _spk_promise(names=NAMES) == "[10:09:30] **Emily**: send the deck"
    assert _spk_promise() == "[10:09:30] **them**: send the deck"


def test_a_name_from_the_notes_participants_line_stays_an_owner():
    """Review r1: the header's participants line (written by code when the notes were made) is a source too."""
    head = "# Call notes: pilot sync\n**Participants:** ours: Emily; theirs: Mike\n\n"
    assert NC.people_of(head + SPK_FULL).replace(";", " ").split() == ["Emily", "Mike"]
    assert NC.people_of(SPK_FULL) == ""
    out, _, _ = NC.check_promises(head + SPK_FULL, SPK, MD, "en", [], gate=False)
    assert _promises(out) == ["**Emily**: send the deck"]
    out = NC.clean_full(head + "## Action items\n- **Emily**: send the deck\n", SPK, MD, "en", [])
    assert "- **Emily**: send the deck" in out
    assert NC.clean_full("## Action items\n- **Emily**: send the deck\n", SPK, MD, "en", []).count("**them**") == 1


def test_make_meeting_passes_the_project_names_to_the_check(tmp_path):
    md = tmp_path / MD.name
    ans = SPK_SEC.replace("SIDE", "them") + SPK_EV.split("\n", 1)[1]
    box = {}
    sec = CN.make_meeting(md, SPK_FULL, SPK, "en", lambda s, u, n: ans, NAMES, box=box)
    assert CN.parse_meeting(sec)["actions"][0]["text"].endswith("**Emily**: send the deck")
    # the promise keeps Emily, so it is a repeat of her action item and goes (as "them" it would stay)
    assert not [l for l in box["promises"] if l.startswith("- ")]


def test_a_long_side_label_with_a_speaker_is_no_owner():
    """Review r1: a plain label of 5+ words, a side and a speaker label in brackets."""
    notes = "## Promises\n- Theirs (Speaker 2 and QA): copy the doc\n- Speaker 2, QA and Emily: copy the doc\n"
    assert NC.promise_counts(notes)["speaker_owners"] == 2
    out, _, _ = NC.check_promises(notes, TRANSCRIPT, MD, "en", [], gate=False)
    assert _promises(out) == ["**them**: copy the doc"]                  # the second is a repeat of the first
    assert NC.promise_counts(out)["speaker_owners"] == 0
    ev = NC.take_evidence('### Evidence\n- {"list": "promise", "n": 1, "t": "10:09:00", '
                          '"quote": "I can share the test accounts on Monday"}\n')[1]
    out, _, _ = NC.check_promises(notes.split("\n- Speaker")[0] + "\n", TRANSCRIPT, MD, "en", [], ev=ev,
                                  actions_sec="", gate=True)
    assert _promises(out) == ["[10:09:00] **them**: copy the doc"]


def test_the_count_sees_a_speaker_lead_the_parser_does_not_read():
    notes = "## Promises\n- Speaker 2 together with QA and the design team: copy the doc\n"
    assert NC.promise_counts(notes)["speaker_owners"] == 1
    out, _, _ = NC.check_promises(notes, TRANSCRIPT, MD, "en", [], gate=False)
    assert _promises(out) == ["**them**: copy the doc"] and NC.promise_counts(out)["speaker_owners"] == 0
    # the count reads the lead apart from the parser: a speaker label before a colon the cleaner does not read
    assert NC.promise_counts("## Promises\n- Copy it, says Speaker 2: the doc\n")["speaker_owners"] == 1


def test_a_clause_with_a_side_word_is_still_no_label():
    notes = "## Promises\n- We agreed with the whole client team that: Mike sends the deck\n"
    out, _, _ = NC.check_promises(notes, TRANSCRIPT, MD, "en", [], gate=False)
    assert _promises(out) == ["We agreed with the whole client team that: Mike sends the deck"]
    notes = "## Promises\n- We, as agreed with the client last week, will send: the deck\n"
    out, _, _ = NC.check_promises(notes, TRANSCRIPT, MD, "en", [], gate=False)
    assert _promises(out) == ["We, as agreed with the client last week, will send: the deck"]


def test_the_names_block_instructions_are_no_names():
    sec = SPK_SEC.replace("SIDE", "them").replace("**Emily**", "**Project**")
    out, _ = NC.verify(sec, SPK, MD, "en", [], None, names=NAMES)
    assert CN.parse_meeting(out)["actions"][0]["text"] == "**them**: send the deck"


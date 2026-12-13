"""PB-253-C: the time coach uses the real time budget; one owner and date card at 60-70 % of it."""
import importlib
import json

import pytest

from test_engine import _feed, _meeting_engine, _no_tip_classify, _out

CARD_UID = "timecoach-owner-date"


@pytest.fixture
def TB():
    # imported per test, so the engine tests below fail on main by their assertions, not at collection
    return importlib.import_module("livetips_m0.time_budget")

BRIEF = """# Brief

## Checklist
- [ ] 1. Release date for the export
- [ ] 2. Test accounts for the pilot
- [ ] 3. Pricing for the second team
"""

SHEET = {"meeting_ref": {"start": "2026-12-14T10:00:00+02:00", "end": "2026-12-14T10:45:00+02:00"},
         "blocks": [{"type": "action_items", "facts": [
             {"id": "ai-1", "text": "Send the export demo build", "value": {"owner": "Mike", "due": "2026-12-15"}},
             {"id": "ai-2", "text": "Share the staging login", "value": {"owner": "Emily"}}]}]}
SHEET_NO_CALENDAR = {"blocks": SHEET["blocks"]}


# ---------- the resolver ----------

def test_resolver_order_sheet_planned_then_said_then_calendar_then_config(TB):
    tc = TB.TimeCoach(planned_min=20)
    assert tc.resolve(None) == TB.Budget(20 * 60.0, "config")
    assert TB.TimeCoach().resolve(None).source == "default" and not TB.TimeCoach().resolve(None).known
    assert tc.resolve(SHEET) == TB.Budget(45 * 60.0, "calendar")
    tc.hear("We have 25 minutes today, so let's be quick.", "them", 36000.0, 60.0)
    assert tc.resolve(SHEET) == TB.Budget(60.0 + 25 * 60.0, "said")
    planned = dict(SHEET, planned={"minutes": 60, "from": "2026-12-14-0900-acme-internal-sync"})
    assert tc.resolve(planned) == TB.Budget(60 * 60.0, "sheet")


def test_calendar_end_is_kept_when_an_internal_decision_moved_end(TB):
    s = {"meeting_ref": {"start": "2026-12-14T10:00:00", "end": "2026-12-14T11:00:00", "calendar_end": "2026-12-14T10:30:00"}}
    assert TB.calendar_minutes(s) == 30


def test_said_budgets_in_english_and_ukrainian(TB):
    at = 14 * 3600 + 20 * 60                                     # the line said at 14:20
    assert TB.said_end_s("I need to leave at 3, sorry", at, 600.0) == 600.0 + 40 * 60
    assert TB.said_end_s("I have a hard stop at 2:45 pm", at, 0.0) == 25 * 60
    assert TB.said_end_s("у нас є 30 хвилин", at, 0.0) == 30 * 60
    assert TB.said_end_s("мушу піти о 15:00", at, 0.0) == 40 * 60
    assert TB.said_end_s("We shipped 3 builds last week", at, 0.0) is None
    assert TB.said_end_s("We have 5 minor issues left", at, 0.0) is None           # "minor" is no minute
    assert TB.said_end_s("у нас 3 хворих у команді", at, 0.0) is None              # "хворих" is no хвилина
    assert TB.said_end_s("I need to leave at 30% done", at, 0.0) is None


def test_phrases_need_whole_words(TB):
    assert not TB.SOME_TIME.search("Є частина питань") and TB.SOME_TIME.search("Я маю час, не поспішаю")
    assert not TB.GOODBYE.search("I see your point") and TB.GOODBYE.search("See you, bye!")
    assert not TB.GOODBYE.search("I'll take care of it") and TB.GOODBYE.search("Take care!")


def test_i_have_some_time_extends_the_budget(TB):
    tc = TB.TimeCoach()
    tc.hear("We have 20 minutes.", "them", 36000.0, 0.0)
    assert tc.resolve(None).total_s == 20 * 60
    assert tc.hear("No rush, I have some time today.", "them", 36000.0 + 120, 2 * 60.0) == "extend"   # said early
    b = tc.resolve(None)
    assert b.total_s == (20 + TB.EXTEND_MIN) * 60 and b.source == "said"
    tc2 = TB.TimeCoach()
    tc2.hear("я не поспішаю", "them", None, 25 * 60.0)          # a guessed budget becomes a known one
    b2 = tc2.resolve(None)
    assert b2.total_s == (30 + TB.EXTEND_MIN) * 60 and b2.known
    tc3 = TB.TimeCoach(planned_min=30)
    tc3.hear("We can run longer, I'm not in a hurry.", "them", None, 40 * 60.0)   # past the budget: from the moment
    assert tc3.resolve(None) == TB.Budget((40 + TB.EXTEND_MIN) * 60.0, "config")


def test_only_their_plain_some_time_extends(TB):
    """Fix round 1: "take your time", "go over the numbers", questions, conditionals and our own side never extend."""
    for text in ("Take your time with the report.", "We can go over the numbers next.",
                 "Do you have more time on Friday?", "When I have some time I'll look at it.",
                 "No rush on the invoice.", "Чи є час на це?", "Коли маю час, дивлюсь.",
                 "I have some time on Friday to look at it.", "I have some time next week.",
                 "No rush, send it next week.", "There's no rush to decide.", "Я маю час завтра.",
                 "Не поспішаю з рішенням.", "У мене є час у п'ятницю."):
        tc = TB.TimeCoach(planned_min=30)
        assert tc.hear(text, "them", None, 2 * 60.0) is None, text
        assert tc.resolve(None) == TB.Budget(30 * 60.0, "config"), text
    for text in ("I can stay longer, I have some time.", "We can continue, no rush.",
                 "Do it properly, I'm not in a hurry.", "Do you have some time?",
                 "I have some time, let's take the next item.", "Не поспішаю, давайте наступне питання."):
        assert TB.says_some_time(text) == (not text.endswith("?")), text
    tc = TB.TimeCoach(planned_min=30)
    assert tc.hear("I have some time today.", "me", None, 2 * 60.0) is None          # the PM's own words
    assert tc.resolve(None).total_s == 30 * 60
    assert not tc.wrap_allowed(tc.resolve(None), 15 * 60.0)


def test_later_said_budget_drops_the_extension(TB):
    tc = TB.TimeCoach()
    assert tc.hear("I have some time today.", "them", None, 2 * 60.0) == "extend"
    assert tc.hear("Sorry, I need to leave in 10 minutes, we have 10 minutes.", "them", None, 5 * 60.0) == "said"
    assert tc.resolve(None) == TB.Budget(15 * 60.0, "said")                          # 5 + 10, no +15
    assert tc.hear("Actually I'm not in a hurry.", "them", None, 6 * 60.0) == "extend"   # a newer extension counts
    assert tc.resolve(None).total_s == (15 + TB.EXTEND_MIN) * 60


def test_missing_lists_only_items_without_owner_or_date(TB):
    items = TB.goals([("Release date for the export", "done"), ("Pricing for the second team", "open"),
                      ("Dropped item", "skip")], SHEET)
    heard = [{"who": "Emily", "what": "confirm the release date for the export", "due": "Friday"},
             {"who": "PM", "what": "send the pricing for the second team", "due": ""}]
    gaps = TB.missing(items, TB.promises({"theirs": [heard[0]], "actions": [{"what": heard[1]["what"], "due": ""}]}))
    assert [g["what"] for g in gaps] == ["Pricing for the second team", "Share the staging login"]
    assert gaps[0] == {"what": "Pricing for the second team", "owner": True, "date": False}
    all_set = [{"who": "Mike", "what": "pricing for the second team", "due": "Monday"},
               {"who": "Emily", "what": "share the staging login", "due": "Tuesday"}]
    assert TB.missing([i for i in items if i["what"] != "Release date for the export"], all_set) == []
    uk = TB.goals([("Дата релізу для експорту", "open")], None)                     # Ukrainian word forms meet
    assert TB.missing(uk, [{"who": "Emily", "what": "назве дату релізу експорт", "due": "пʼятниця"}]) == []


# ---------- the engine ----------

def _resp(seen):
    def resp(model, user):
        if "WRAP CHECK" in user:
            seen.append(user)
            return json.dumps({"gist": "🎯 Not covered yet: 1", "level": "red", "items": ["Pricing"]})
        if "ROLE classify" in user:
            return _no_tip_classify(model, user)
        return json.dumps({"skip": True, "reason": "x"})
    return resp


def _wraps(tmp_path):
    tips, _ = _out(tmp_path)
    return [t for t in tips if t.get("trigger") == "timer_checkpoint" and t.get("uid", "").startswith("wrap")]


def test_no_wrap_at_half_of_a_known_budget_on_anything_else(tmp_path):
    """Fails on main: the wrap fired on "anything else" 8 minutes in, whatever the planned time."""
    seen = []
    eng, clock = _meeting_engine(tmp_path, _resp(seen), planned_min=60)
    eng.set_agenda_items(BRIEF)
    _feed(eng, clock, "[10:00:00] Me (en): Let's start with the release date.", 1, 36001)
    _feed(eng, clock, "[10:30:00] Other (en): Anything else you wanted to go over today?", 2, 37800)   # 50 %
    assert _wraps(tmp_path) == [] and seen == []
    _feed(eng, clock, "[10:52:00] Other (en): Anything else before we finish?", 3, 39120)              # 87 %
    assert len(_wraps(tmp_path)) == 1


def test_wrap_before_the_budget_when_both_sides_said_goodbye(tmp_path):
    eng, clock = _meeting_engine(tmp_path, _resp([]), planned_min=60)
    eng.set_agenda_items(BRIEF)
    _feed(eng, clock, "[10:00:00] Me (en): Let's start.", 1, 36001)
    _feed(eng, clock, "[10:20:00] Other (en): Great, thanks, bye for now.", 2, 37200)
    _feed(eng, clock, "[10:20:05] Me (en): Bye, talk soon.", 3, 37205)
    _feed(eng, clock, "[10:20:10] Other (en): Oh wait, anything else?", 4, 37210)
    assert len(_wraps(tmp_path)) == 1


def test_said_budget_moves_the_wrap_and_the_status(tmp_path):
    eng, clock = _meeting_engine(tmp_path, _resp([]))             # no planned_min: the old rule until a budget is said
    eng.set_agenda_items(BRIEF)
    _feed(eng, clock, "[10:00:00] Other (en): I have some time today, we have 40 minutes.", 1, 36001)
    st = eng.time_status()
    assert st["budget_from"] == "said" and st["budget_min"] == 40
    _feed(eng, clock, "[10:16:10] Other (en): What else? Anything else you wanted to go over today?", 2, 36971)
    assert _wraps(tmp_path) == []                                 # 40 % of 40 minutes
    _, timing = _out(tmp_path)
    rows = [r for r in timing if r.get("outcome") == "time_budget"]
    assert rows and rows[0]["budget_from"] == "said" and "text" not in rows[0]


def _cards(tmp_path):
    tips, _ = _out(tmp_path)
    return [t for t in tips if t.get("uid") == CARD_UID]


def test_owner_and_date_card_once_at_60_to_70_percent(tmp_path):
    eng, clock = _meeting_engine(tmp_path, _resp([]), planned_min=30)
    eng.set_agenda_items(BRIEF)
    eng._sheet = lambda: SHEET_NO_CALENDAR
    eng.situation = {"theirs": [{"who": "Emily", "what": "release date for the export", "due": "Friday"},
                                {"who": "Mike", "what": "pricing for the second team", "due": "Monday"}],
                     "actions": [{"what": "set up the test accounts for the pilot", "due": "Tuesday"}]}
    _feed(eng, clock, "[10:00:00] Me (en): Let's start.", 1, 36001)
    clock["t"] = 36000 + 15 * 60                                  # 50 %: nothing yet
    eng.tick()
    assert _cards(tmp_path) == []
    clock["t"] = 36000 + 19 * 60                                  # 63 %
    eng.tick()
    eng.tick()
    _feed(eng, clock, "[10:19:30] Other (en): Okay.", 2, 36000 + 19 * 60 + 30)
    cards = _cards(tmp_path)
    assert len(cards) == 1
    c = cards[0]
    # the agenda items have an owner and a date from the promises; the Sheet's staging login item has no date
    assert c["items"] == ["Share the staging login (no date)"] and c["gist"].endswith(": 1")
    assert c["level"] == "orange" and c["kind"] == "tip" and "Share the staging login" in c["phrase"]


def test_no_owner_and_date_card_when_everything_has_both(tmp_path):
    eng, clock = _meeting_engine(tmp_path, _resp([]), planned_min=30)
    eng.set_agenda_items(BRIEF)
    eng.situation = {"theirs": [{"who": "Emily", "what": "release date for the export", "due": "Friday"},
                                {"who": "Mike", "what": "pricing for the second team", "due": "Monday"},
                                {"who": "Mike", "what": "test accounts for the pilot", "due": "Tuesday"}]}
    _feed(eng, clock, "[10:00:00] Me (en): Let's start.", 1, 36001)
    clock["t"] = 36000 + 20 * 60
    eng.tick()
    assert _cards(tmp_path) == []
    _, timing = _out(tmp_path)
    assert any(r.get("outcome") == "time_owner_date" and r.get("n") == 0 for r in timing)


def test_no_owner_and_date_card_on_a_guessed_budget(tmp_path):
    eng, clock = _meeting_engine(tmp_path, _resp([]))             # the built-in 30 minutes is a guess
    eng.set_agenda_items(BRIEF)
    _feed(eng, clock, "[10:00:00] Me (en): Let's start.", 1, 36001)
    clock["t"] = 36000 + 20 * 60
    eng.tick()
    assert _cards(tmp_path) == []


def test_some_time_said_early_holds_the_wrap_back(tmp_path):
    """No planned time: "I have some time" 2 minutes in makes the budget known (30 + 15), so no wrap at 9 minutes."""
    eng, clock = _meeting_engine(tmp_path, _resp([]))
    eng.set_agenda_items(BRIEF)
    _feed(eng, clock, "[10:00:00] Me (en): Let's start.", 1, 36001)
    _feed(eng, clock, "[10:02:00] Other (en): No rush, I have some time today.", 2, 36120)
    _feed(eng, clock, "[10:09:00] Other (en): Anything else you wanted to go over today?", 3, 36540)
    assert _wraps(tmp_path) == []
    assert eng.time_status()["budget_min"] == 45


def test_owner_and_date_card_has_the_wrap_card_keys(tmp_path):
    """The window reads the same fields as on the wrap checkpoint card (kind, level, trigger, uid, gist, items, phrase)."""
    eng, clock = _meeting_engine(tmp_path, _resp([]), planned_min=60)
    eng.set_agenda_items(BRIEF)
    _feed(eng, clock, "[10:00:00] Me (en): Let's start.", 1, 36001)
    clock["t"] = 36000 + 38 * 60
    eng.tick()
    _feed(eng, clock, "[10:52:00] Other (en): Anything else before we finish?", 2, 39120)
    tips, _ = _out(tmp_path)
    card = next(t for t in tips if t.get("uid") == CARD_UID)
    wrap = next(t for t in tips if str(t.get("uid", "")).startswith("wrap"))
    need = {"kind", "level", "trigger", "uid", "gist", "items", "src", "t", "at"}
    assert need <= set(card) and need <= set(wrap) and card["kind"] == wrap["kind"] and card["trigger"] == wrap["trigger"]
    assert len(card["items"]) == 3                                # no promises heard: every agenda item is open


def test_no_owner_and_date_card_on_an_interview(tmp_path):
    eng, clock = _meeting_engine(tmp_path, _resp([]), planned_min=30, call_type="interview", hiring_role="interviewer")
    eng.set_agenda_items(BRIEF)
    _feed(eng, clock, "[10:00:00] Me (en): Let's start.", 1, 36001)
    clock["t"] = 36000 + 20 * 60
    eng.tick()
    assert _cards(tmp_path) == []

"""PB-252: the PM's own words against the general limits and the Meeting Sheet's red lines, one card per point; the
Sheet's my_focus cards are kept when the Sheet replaces the derived cards; the best outcome card is not spent in the first
10 minutes; a closing card 5 minutes before the planned end (or on the first goodbye) lists our promises, theirs and the
Sheet points not covered.

The call is invented (fixtures/sheet/client-sync-redlines-pb252.call.json), with the shape of the 08.12 call: a
Ukrainian Sheet and an English call. Before the fix nothing in it fired but the best outcome card, 4 minutes in."""
import json
from pathlib import Path

from test_engine import _feed, _meeting_engine, _no_tip_classify, _out
from test_presentation_rules import T  # noqa: F401  (module fixture: the recorder)

FIX = Path(__file__).parent / "fixtures" / "sheet" / "client-sync-redlines-pb252.call.json"


def _case():
    return json.loads(FIX.read_text(encoding="utf-8"))


def _wire(T, tmp_path, sheet):
    stem = tmp_path / "2026-12-03-1000-orbit-roadmap.app.md"
    tips = tmp_path / "2026-12-03-1000-orbit-roadmap.app.tips.jsonl"
    tips.write_text("")
    (tmp_path / (stem.stem + ".sheet.json")).write_text(json.dumps(sheet), encoding="utf-8")
    sl, c = T.SheetLive(stem, tips), T.Cards(stem, tips)
    c.sheet = sl
    sl.refresh()
    return sl, c, tips


def _cards(tips):
    return [json.loads(x) for x in tips.read_text(encoding="utf-8").splitlines() if x.strip()
            and json.loads(x).get("kind") == "card"]


def _play(T, tmp_path, upto=None):
    case = _case()
    sl, c, tips = _wire(T, tmp_path, case["sheet"])
    t0 = T._iso_ts(case["sheet"]["meeting_ref"]["start"])
    for off, ch, lang, text in case["lines"]:
        if upto is not None and off > upto:
            break
        c.check(T.Line(channel=ch, t=t0 + off, lang=lang, text=text))
    return sl, c, tips, t0


def _by_card(tips):
    out = {}
    for r in _cards(tips):
        out.setdefault(r["card"], []).append(r)
    return out


# ---------------------------------------------------------------- the 08.12 causes

def test_red_line_points_match_an_english_call_with_a_ukrainian_sheet(T, tmp_path):
    """Cause 1 (08.12): the red line's words came only from its Ukrainian text, so an English call never matched it. Its
    kinds (numbers, hours, dates) are points of their own, matched by the value the PM names, in any language."""
    _, _, tips, _ = _play(T, tmp_path)
    got = _by_card(tips)
    assert len(got.get("ms-red-f-red-numbers.money", [])) == 1        # 5,000 dollars, not again for 6,000
    assert len(got.get("ms-red-f-red-numbers.date", [])) == 1         # 72 minutes in, after the money point
    date = got["ms-red-f-red-numbers.date"][0]
    assert date["src"] == T.hhmmss(T._iso_ts(_case()["sheet"]["meeting_ref"]["start"]) + 4335)
    assert date["gist"].startswith("Червона лінія: ") and "Без цифр і дат" in date["gist"]
    assert "January" not in json.dumps(date, ensure_ascii=False)       # the Sheet's words, never the PM's
    assert "ms-red-f-red-numbers.hours" not in got                     # nobody named hours


def test_a_topic_red_line_fires_by_its_keywords_once(T, tmp_path):
    """The "Phase 2" red line: its English keyword matches the PM's promise, never the client's words or a plain mention."""
    _, _, tips, t0 = _play(T, tmp_path)
    p2 = _by_card(tips).get("ms-red-f-red-p2", [])
    assert len(p2) == 1 and p2[0]["src"] == T.hhmmss(t0 + 3300)


def test_the_my_focus_card_is_kept_with_a_sheet(T, tmp_path):
    """Cause 2 (08.12): with a Sheet the recorder dropped derive.py's my_focus card and made none of its own, so "Phase 2"
    said by the client three times showed nothing."""
    _, c, tips, t0 = _play(T, tmp_path)
    focus = _by_card(tips).get("ms-f-my_focus-p2", [])
    assert len(focus) == 1 and focus[0]["src"] == T.hhmmss(t0 + 150)
    derived = [{"id": "sh-my_focus-p2", "triggers": ["phase 2"], "on": "them", "gist": "x", "sheet_fact": "f-my_focus-p2"}]
    ids = [T.Cards.cid(x) for x in c.sheet.merge_cards(derived)]
    assert ids.count("ms-f-my_focus-p2") == 1 and "sh-my_focus-p2" not in ids     # never twice


def test_best_outcome_is_not_spent_in_the_first_10_minutes(T, tmp_path):
    """Cause 3 (08.12): the best outcome card fired 4 minutes in and was gone at T-5."""
    sl, c, tips, t0 = _play(T, tmp_path, upto=900)
    assert "ms-best" not in _by_card(tips)                             # "next steps" 4.6 minutes in: held
    assert c.fire_semantic("ms-best", T.Line(channel="them", t=t0 + 300, lang="en", text="best outcome"), 0.9) == "too early"
    sl.tick(T._iso_ts(_case()["sheet"]["meeting_ref"]["end"]) - 290, c.emit_direct)
    assert len(_by_card(tips).get("ms-best", [])) == 1                  # T-5: shown


# ---------------------------------------------------------------- the general limits

def test_general_limits_fire_once_each_on_the_pm_line(T, tmp_path):
    _, _, tips, t0 = _play(T, tmp_path)
    got = _by_card(tips)
    for cid, off in (("pm-scope", 2510), ("pm-free", 2600), ("pm-prod", 2700), ("pm-blame", 2800)):
        assert [r["src"] for r in got.get(cid, [])] == [T.hhmmss(t0 + off)], cid
        assert got[cid][0]["level"] == "red" and got[cid][0]["phrase"]
    assert "pm-date" not in got                 # the Sheet's dates point is the same point: one card, not two


def test_general_dates_limit_without_a_dates_red_line(T, tmp_path):
    case = _case()
    for b in case["sheet"]["blocks"]:
        if b["type"] == "red_lines":
            b["facts"] = [f for f in b["facts"] if f["id"] != "f-red-numbers"]
    sl, c, tips = _wire(T, tmp_path, case["sheet"])
    c.check(T.Line(channel="me", t=1.0, lang="en", text="I can't give you a date before the estimate is done."))
    c.check(T.Line(channel="me", t=2.0, lang="en", text="Can we meet on Friday?"))
    c.check(T.Line(channel="them", t=3.0, lang="en", text="We will have it by Friday."))
    assert "pm-date" not in _by_card(tips)
    c.check(T.Line(channel="me", t=4.0, lang="en", text="Sure, we'll deliver it by Friday."))
    c.check(T.Line(channel="me", t=5.0, lang="uk", text="Зробимо до п'ятниці, без проблем."))
    assert len(_by_card(tips).get("pm-date", [])) == 1


def test_limit_phrases_follow_the_line_language_and_hedges_hold_them(T, tmp_path):
    case = _case()
    sl, c, tips = _wire(T, tmp_path, case["sheet"])
    for text in ("Sure, we can add that, we will estimate it separately.",       # scope with an estimate
                 "We can spend two days on it, I'll send a change request.",     # long work with a CR
                 "We could restart the server on production as agreed in the plan.",
                 "If it was our fault, the RCA will show it.",
                 "Was that our fault?"):
        c.check(T.Line(channel="me", t=1.0, lang="en", text=text))
    assert not [r for r in _cards(tips) if r["card"].startswith("pm-")]
    c.check(T.Line(channel="me", t=2.0, lang="uk", text="Так, це наша вина, вибачте."))
    blame = _by_card(tips)["pm-blame"][0]
    assert any(ch in blame["phrase"] for ch in "абвгдеєжзиіїйклмнопрстуфхцчшщьюя")


def test_no_limits_on_an_internal_sheet(T, tmp_path):
    case = _case()
    case["sheet"]["preset"] = "internal_presentation"
    sl, c, tips = _wire(T, tmp_path, case["sheet"])
    c.check(T.Line(channel="me", t=1.0, lang="en", text="That login outage was our fault, sorry about that."))
    assert "pm-blame" not in _by_card(tips)


# ---------------------------------------------------------------- the closing card (engine)

BRIEF = """# Brief

## Checklist
- [ ] 1. Roadmap for the next quarter
- [ ] 2. Login outage follow-up
"""
SHEET = {"meeting_ref": {"start": "2026-12-03T10:00:00+02:00", "end": "2026-12-03T10:30:00+02:00"},
         "blocks": [{"type": "best_outcome", "facts": [{"id": "b1", "text": "Mike signs off the roadmap"},
                                                      {"id": "b2", "text": "Emily gets the staging login"}]}]}
UID = "closing-promises"


def _resp(model, user):
    if "ROLE classify" in user:
        return _no_tip_classify(model, user)
    return json.dumps({"skip": True, "reason": "x"})


def _closing(tmp_path):
    tips, _ = _out(tmp_path)
    return [t for t in tips if t.get("uid") == UID]


def _closing_engine(tmp_path):
    eng, clock = _meeting_engine(tmp_path, _resp, planned_min=30)
    eng.set_agenda_items(BRIEF)
    eng._sheet = lambda: SHEET
    eng.agenda_done = {0}
    eng.situation = {"decisions": ["Mike signs off the roadmap"],
                     "actions": [{"what": "send the roadmap estimate", "due": "Friday"}, {"what": "check the login logs"}],
                     "theirs": [{"who": "Mike", "what": "share the staging login", "due": "Monday"}]}
    return eng, clock


def test_closing_card_five_minutes_before_the_end_once(tmp_path):
    eng, clock = _closing_engine(tmp_path)
    _feed(eng, clock, "[10:00:00] Me (en): Let's start.", 1, 36001)
    clock["t"] = 36000 + 24 * 60
    eng.tick()
    assert _closing(tmp_path) == []
    clock["t"] = 36000 + 25 * 60 + 5
    eng.tick()
    eng.tick()
    _feed(eng, clock, "[10:26:00] Other (en): Thanks, bye for now.", 2, 36000 + 26 * 60)
    cards = _closing(tmp_path)
    assert len(cards) == 1
    c = cards[0]
    assert c["kind"] == "tip" and c["trigger"] == "timer_checkpoint" and c["level"] == "orange"
    assert c["items"] == ["Ours: send the roadmap estimate (Friday)", "Ours: check the login logs (no date)",
                          "Theirs: Mike: share the staging login (Monday)", "Not covered: Login outage follow-up",
                          "Not covered: Emily gets the staging login"]
    assert chr(0x2014) not in json.dumps(c, ensure_ascii=False)


def test_closing_card_on_the_first_goodbye_but_not_in_the_first_10_minutes(tmp_path):
    eng, clock = _closing_engine(tmp_path)
    _feed(eng, clock, "[10:00:00] Me (en): Let's start.", 1, 36001)
    _feed(eng, clock, "[10:04:00] Other (en): Sorry, bye, wrong room.", 2, 36000 + 4 * 60)
    assert _closing(tmp_path) == []
    _feed(eng, clock, "[10:12:00] Other (en): Okay, thanks, see you.", 3, 36000 + 12 * 60)
    assert len(_closing(tmp_path)) == 1
    clock["t"] = 36000 + 26 * 60
    eng.tick()
    assert len(_closing(tmp_path)) == 1                                   # once a call


def test_no_closing_card_on_a_guessed_budget_without_a_goodbye(tmp_path):
    eng, clock = _meeting_engine(tmp_path, _resp)                         # the built-in 30 minutes is a guess
    eng.set_agenda_items(BRIEF)
    eng.situation = {"actions": [{"what": "send the roadmap estimate", "due": "Friday"}]}
    _feed(eng, clock, "[10:00:00] Me (en): Let's start.", 1, 36001)
    clock["t"] = 36000 + 26 * 60
    eng.tick()
    assert _closing(tmp_path) == []


def test_a_second_red_line_of_a_taken_kind_keeps_its_own_card(T, tmp_path):
    """Review: two red lines about money. The first owns the money point; the second still warns on its own topic."""
    case = _case()
    for b in case["sheet"]["blocks"]:
        if b["type"] == "red_lines":
            b["facts"].append({"id": "f-red-support", "label": "Support", "text": "No discount on the support plan",
                               "keywords": ["support discount"], "status": "found", "source_ids": ["s1"]})
    ids = [c["id"] for c in T.sheet_cards(case["sheet"])]
    assert "ms-red-f-red-numbers.money" in ids and "ms-red-f-red-support" in ids
    sl, c, tips = _wire(T, tmp_path, case["sheet"])
    c.check(T.Line(channel="me", t=1.0, lang="en", text="Sure, we can give you a support discount."))
    assert len(_by_card(tips).get("ms-red-f-red-support", [])) == 1


def test_follow_ups_meetings_and_plain_numbers_never_spend_a_point(T):
    """Review: a point fires once a call, so a harmless line must not take it."""
    for rule, text in (("date", "Sure, I'll send the recap tomorrow."), ("date", "Sure, let's have a call on Monday."),
                       ("money", "Sure, we can handle ten thousand users."), ("free", "We can check it once a day."),
                       ("date", "Of course, Mike will send it by Friday?")):
        assert not T.pm_rule_hit(rule, text), text
    assert T.pm_rule_hit("money", "Sure, we can do it for twenty thousand dollars.")


def test_an_early_goodbye_never_fires_the_closing_card_later(tmp_path):
    eng, clock = _closing_engine(tmp_path)
    _feed(eng, clock, "[10:00:00] Me (en): Let's start.", 1, 36001)
    _feed(eng, clock, "[10:04:00] Other (en): Sorry, bye, wrong room.", 2, 36000 + 4 * 60)
    clock["t"] = 36000 + 11 * 60
    eng.tick()
    assert _closing(tmp_path) == []

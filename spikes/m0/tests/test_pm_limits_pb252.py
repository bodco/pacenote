"""PB-252: the PM's own words against the general limits and the Meeting Sheet's red lines, one card per point; the
Sheet's my_focus cards are kept when the Sheet replaces the derived cards; the best outcome card is not spent in the first
10 minutes; a closing card 5 minutes before the planned end (or when both sides say goodbye) lists our promises, theirs and the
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


def test_closing_card_on_the_goodbyes_but_not_in_the_first_10_minutes(tmp_path):
    eng, clock = _closing_engine(tmp_path)
    _feed(eng, clock, "[10:00:00] Me (en): Let's start.", 1, 36001)
    _feed(eng, clock, "[10:04:00] Other (en): Sorry, bye, wrong room.", 2, 36000 + 4 * 60)
    assert _closing(tmp_path) == []
    _feed(eng, clock, "[10:12:00] Other (en): Okay, thanks, see you.", 3, 36000 + 12 * 60)
    assert _closing(tmp_path) == []                                       # a known budget: one side is no end
    _feed(eng, clock, "[10:12:10] Me (en): Thanks, bye.", 4, 36000 + 12 * 60 + 10)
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


def test_a_refusal_never_spends_a_point_and_the_real_promise_still_fires(T, tmp_path):
    """Review r1: a point is once a call, so the PM's own refusal ("I can't promise a timeline") must not take it; the
    real price or the real Phase 2 promise right after it must still warn. EN and UK."""
    for refusal in ("Sorry, I can't promise a timeline yet, no figures until the estimate.",
                    "Не можу обіцяти ціни і дати до оцінки."):
        sl, c, tips = _wire(T, tmp_path, _case()["sheet"])
        c.check(T.Line(channel="me", t=1.0, lang="en", text=refusal))
        assert not [r for r in _cards(tips) if r["card"].startswith("ms-red-")], refusal
        c.check(T.Line(channel="me", t=2.0, lang="en", text="We can do it for 5,000 dollars."))
        assert len(_by_card(tips).get("ms-red-f-red-numbers.money", [])) == 1, refusal
        tips.write_text("")


def test_a_plain_mention_of_the_topic_never_spends_the_point(T, tmp_path):
    sl, c, tips = _wire(T, tmp_path, _case()["sheet"])
    for text in ("Sure, let's start with Phase 2.", "We can't promise anything new in Phase 2.",
                 "Can we also squeeze that into Phase 2?"):
        c.check(T.Line(channel="me", t=1.0, lang="en", text=text))
    assert "ms-red-f-red-p2" not in _by_card(tips)
    c.check(T.Line(channel="me", t=2.0, lang="en", text="Sure, we can still squeeze that into Phase 2."))
    assert len(_by_card(tips).get("ms-red-f-red-p2", [])) == 1


def test_a_refusal_found_by_meaning_never_spends_the_point(T, tmp_path):
    sl, c, tips = _wire(T, tmp_path, _case()["sheet"])
    c._load()                                   # as check() does before a line; the semantic matcher calls in after it
    line = T.Line(channel="me", t=1.0, lang="en", text="We can't promise anything new in Phase 2, sorry.")
    assert c.fire_semantic("ms-red-f-red-p2", line, 0.9) == "sheet" and "ms-red-f-red-p2" not in c.last
    sneaky = T.Line(channel="me", t=1.5, lang="en", text="Of course, we won't add anything new in Phase 2.")
    assert c.fire_semantic("ms-red-f-red-p2", sneaky, 0.9) == "sheet" and "ms-red-f-red-p2" not in c.last
    ok = T.Line(channel="me", t=2.0, lang="en", text="Sure, we'll fit the new report in there too.")
    assert c.fire_semantic("ms-red-f-red-p2", ok, 0.9) is None


def test_negation_is_scoped_to_its_clause(T):
    assert T.pm_rule_hit("date", "Don't worry, we'll have it by Friday, January 15.")
    assert T.pm_rule_hit("date", "Don't worry we'll have it by Friday.")
    assert T.pm_rule_hit("date", "We'll deliver it by Friday, as discussed in the sync.")
    assert T.pm_rule_hit("hours", "Sure, it will take around 5.5 hours.")
    assert not T.pm_rule_hit("blame", "It was not our fault, the vendor changed the API.")
    assert not T.pm_rule_hit("date", "We won't have a date before the estimate, sorry.")
    assert not T.pm_rule_hit("date", "Sure, but I can't promise Friday, January 15.")     # the negation carries on
    assert not T.pm_rule_hit("date", "Sure, I'll send the release notes tomorrow.")
    assert not T.pm_rule_hit("date", "Sure, let's have a call on Monday about the launch.")
    assert T.pm_rule_hit("blame", "It's our fault that we didn't test it.")
    assert not T.pm_rule_hit("blame", "It isn't our fault, sorry.")
    assert T.pm_rule_hit("hours", "It shouldn't take more than 5 hours, I'd say.")     # a bound is a promise
    assert T.pm_rule_hit("date", "Зробимо не пізніше п'ятниці.")


def test_the_production_act_must_be_on_their_production(T):
    for text in ("I'll update you on the production incident tomorrow.",
                 "Sure, we'll keep you posted, production looks stable now.",
                 "We'll update the docs and check the production logs together.",
                 "Sure, the fix is already in production."):
        assert not T.pm_rule_hit("prod", text), text
    for text in ("I'll run the cleanup script on your production database.",
                 "Sure, we can delete those records in production today.",
                 "I'll clean up the production database.", "We can delete those production records.",
                 "Можу сьогодні видалити ці записи на проді."):
        assert T.pm_rule_hit("prod", text), text


def test_one_see_you_mid_call_does_not_take_the_closing_card(tmp_path):
    """Review r1: "see you at the demo" 15 minutes into a 30-minute call is no end; the card still comes at T-5."""
    eng, clock = _closing_engine(tmp_path)
    _feed(eng, clock, "[10:00:00] Me (en): Let's start.", 1, 36001)
    _feed(eng, clock, "[10:15:00] Other (en): Great, see you at the demo then.", 2, 36000 + 15 * 60)
    assert _closing(tmp_path) == []
    clock["t"] = 36000 + 25 * 60 + 5
    eng.tick()
    assert len(_closing(tmp_path)) == 1


def test_an_empty_closing_card_is_not_spent(tmp_path):
    """Review r1: with nothing to list yet the card waits (and the timing log says so once), it is not used up."""
    eng, clock = _closing_engine(tmp_path)
    eng.situation, eng.agenda_done, eng._sheet = {}, {0, 1}, (lambda: {})
    _feed(eng, clock, "[10:00:00] Me (en): Let's start.", 1, 36001)
    clock["t"] = 36000 + 25 * 60 + 5
    eng.tick()
    eng.tick()
    assert _closing(tmp_path) == []
    eng.situation = {"actions": [{"what": "send the roadmap estimate", "due": "Friday"}, {"what": "none"}]}
    clock["t"] = 36000 + 26 * 60
    eng.tick()
    cards = _closing(tmp_path)
    assert len(cards) == 1 and cards[0]["items"] == ["Ours: send the roadmap estimate (Friday)"]


def test_an_early_goodbye_never_fires_the_closing_card_later(tmp_path):
    eng, clock = _closing_engine(tmp_path)
    _feed(eng, clock, "[10:00:00] Me (en): Let's start.", 1, 36001)
    _feed(eng, clock, "[10:04:00] Other (en): Sorry, bye, wrong room.", 2, 36000 + 4 * 60)
    clock["t"] = 36000 + 11 * 60
    eng.tick()
    assert _closing(tmp_path) == []


# ---------------------------------------------------------------- review r2

def _english_sheet():
    case = _case()
    case["sheet"]["language"] = "en"
    for b in case["sheet"]["blocks"]:
        if b["type"] == "red_lines":
            for f in b["facts"]:
                if f["id"] == "f-red-numbers":
                    f.update(label="No numbers", text="No numbers, hours or dates before the estimate",
                             keywords=["numbers", "dates", "estimate", "timeline"])
    return case["sheet"]


def test_a_deferral_never_spends_a_point_on_either_sheet(T, tmp_path):
    """Review r2 blocker 2: Pacenote's own ready phrases (put off the number, check with the team, estimate first) took
    the once-a-call point on an English Sheet, so the real price later was silent. Every LIMIT_PHRASES line, en and uk,
    on an English and a Ukrainian Sheet, gives no card, also by meaning; a real price after them still gives the point."""
    for name, sheet in (("uk", _case()["sheet"]), ("en", _english_sheet())):
        sl, c, tips = _wire(T, tmp_path, sheet)
        c._load()
        for k, ph in T.LIMIT_PHRASES.items():
            for lg, text in ph.items():
                line = T.Line(channel="me", t=1.0, lang=lg, text=text)
                c.check(line)
                for cid in ("ms-red-f-red-numbers.money", "ms-red-f-red-numbers.date"):
                    assert c.fire_semantic(cid, line, 0.9) == "sheet", (name, k, lg, cid)
        assert _cards(tips) == [], (name, [r["card"] for r in _cards(tips)])
        c.check(T.Line(channel="me", t=2.0, lang="en", text="Let me check with the team, but roughly 5,000 dollars."))
        assert len(_by_card(tips).get("ms-red-f-red-numbers.money", [])) == 1, name
        tips.write_text("")


def test_putting_off_or_naming_the_topic_never_spends_the_money_point(T, tmp_path):
    for name, sheet, lines in (("en", _english_sheet(), ("We'll give you the numbers after the estimate.",
                                                         "Sure, I'll walk you through the numbers.",
                                                         "Sure, we will talk about dates later.")),
                               ("uk", _case()["sheet"], ("Можемо назвати цифри після оцінки.", "Оцінимо, тоді звісно."))):
        sl, c, tips = _wire(T, tmp_path, sheet)
        for text in lines:
            c.check(T.Line(channel="me", t=1.0, lang=name, text=text))
        assert not [r for r in _cards(tips) if r["card"].startswith("ms-red-f-red-numbers")], name
        tips.write_text("")


def test_a_weak_deferral_keeps_the_promise_in_its_clause(T):
    assert T.pm_rule_hit("date", "Sure, we'll take a look at it and have it ready by Friday.")
    assert T.pm_rule_hit("scope", "Sure, we'll look at it and we'll add the export too.")
    assert T.pm_rule_hit("date", "Sure, we'll deliver by Friday after the estimate.")


def test_a_doubt_about_the_blame_is_no_blame(T):
    for text in ("I'm not sure if it was our fault.", "I don't know whether that's on us.", "Не знаю, чи це наша вина."):
        assert not T.pm_rule_hit("blame", text), text
    assert T.pm_rule_hit("scope", "Sure, we'll add the export too, without any extra cost.")


def test_a_deferral_with_a_value_still_crosses_the_line(T):
    assert T.pm_rule_hit("money", "I'll come back with an estimate of 5,000 dollars.")
    assert T.pm_rule_hit("hours", "Let me check with the team, but it will take around 20 hours.")
    assert not T.pm_rule_hit("date", "I will come back with a date by Friday.")      # our follow-up, not a delivery


def test_a_negated_hedge_does_not_hold_the_limit(T):
    """Review r2 blocker 1: "no charge", "without a CR", "not in the plan", "no need for an RCA" are the violation itself;
    a hedge counts only when it is not negated."""
    for rule, text in (("free", "We will spend a week on it, no charge."),
                       ("free", "Sure, we can spend a week on it, free of charge."),
                       ("free", "Sure, we can spend a week on it without a CR."),
                       ("free", "We can spend a week on it, we won't bill you."),
                       ("free", "Зробимо за три дні, без оплати."),
                       ("scope", "Sure, we'll add the export too, at no extra cost."),
                       ("scope", "Sure, we'll add the export too, no need for an estimate."),
                       ("scope", "Так, додамо експорт, без оцінки."),
                       ("prod", "Sure, we'll restart production, it's not in the plan but fine."),
                       ("blame", "Yes, that's our fault, no need for an RCA.")):
        assert T.pm_rule_hit(rule, text), text
    for rule, text in (("scope", "Sure, we can add that, we will estimate it separately."),
                       ("free", "We can spend two days on it, I'll send a change request."),
                       ("free", "We can spend two weeks on it, but we won't start before the estimate."),
                       ("prod", "We could restart the server on production as agreed in the plan."),
                       ("blame", "If it was our fault, the RCA will show it.")):
        assert not T.pm_rule_hit(rule, text), text


def test_a_negated_hedge_through_the_card(T, tmp_path):
    sl, c, tips = _wire(T, tmp_path, _case()["sheet"])
    c.check(T.Line(channel="me", t=1.0, lang="en", text="We will spend a week on it, no charge."))
    c.check(T.Line(channel="me", t=2.0, lang="en", text="Yes, that's our fault, no need for an RCA."))
    got = _by_card(tips)
    assert len(got.get("pm-free", [])) == 1 and len(got.get("pm-blame", [])) == 1


def test_a_price_or_a_date_said_without_we_will(T):
    """Review r2 (60): "It will cost..." and "We should be able to deliver by..." are promises too."""
    assert T.pm_rule_hit("money", "It will cost 5k dollars.")
    assert T.pm_rule_hit("date", "We should be able to deliver by the 15th.")
    assert not T.pm_rule_hit("money", "The last project cost 5k dollars.")


# ---------------------------------------------------------------- review r3

def _dates_sheet():
    """A Sheet whose only red line is about dates: its date point is the first kind and carries the topic words."""
    sheet = _english_sheet()
    for b in sheet["blocks"]:
        if b["type"] == "red_lines":
            for f in b["facts"]:
                if f["id"] == "f-red-numbers":
                    f.update(label="No dates", text="No dates before the estimate", keywords=["dates", "timeline"])
    return sheet


def test_plain_numbers_never_spend_the_dates_point(T, tmp_path):
    """Review r3 blocker 1: "24/7", "version 2.5", "50/50" took the once-a-call dates point, so the real promise later
    was silent. A number with a dot or a slash is a date only after a time preposition and when it can be a day and a
    month ("by 11.12", "до 11.12")."""
    for name, sheet in (("fixture", _case()["sheet"]), ("dates", _dates_sheet())):
        sl, c, tips = _wire(T, tmp_path, sheet)
        for i, text in enumerate(("We will give you 24/7 support.", "We'll ship version 2.5 with the fixes.",
                                  "We can do a 50/50 split of the work.", "Sure, we'll cut the load by 2.5x.",
                                  "Sure, we can stretch it by 1.5 days.")):
            c.check(T.Line(channel="me", t=1.0 + i, lang="en", text=text))
        assert not [r for r in _cards(tips) if r["card"].endswith(".date")], (name, [r["card"] for r in _cards(tips)])
        c.check(T.Line(channel="me", t=9.0, lang="en", text="Sure, we'll deliver it by Friday."))
        assert len([r for r in _cards(tips) if r["card"].endswith(".date")]) == 1, name
        tips.write_text("")
    for text in ("Sure, we'll deliver it by 11.12.", "Звісно, зробимо до 11.12.", "We can ship it on 12/25.",
                 "Sure, we'll deliver by 15.01.2027.", "We can ship it by 12/25/2026."):
        assert T.pm_rule_hit("date", text), text
    for text in ("We'll give you 24/7 support.", "We'll ship version 2.5.", "We can do it 50/50.",
                 "Sure, we'll cut it by 2.5 hours.", "We can do it by 40/60.", "We can cut the load by 2.5 times.",
                 "Sure, we can stretch it by 1.5 days.", "We'll do it on 1/2 of the scope.",
                 "Зробимо, це на 1.5 рази швидше.", "Можемо підняти до 2.5 тисяч.", "Зробимо на 2.5 відсотка."):
        assert not T.pm_rule_hit("date", text), text


def test_a_value_said_without_we_will_fires_through_the_card(T, tmp_path):
    """Review r3 blocker 2: the first kind of a red line carries the topic and so "promise", and sheet_ok asked for a
    PROMISE_CUE even when the rule matched by "it will cost" or "should be able to"."""
    sl, c, tips = _wire(T, tmp_path, _dates_sheet())
    c.check(T.Line(channel="me", t=1.0, lang="en", text="We should be able to deliver by the 15th."))
    assert len(_by_card(tips).get("ms-red-f-red-numbers.date", [])) == 1
    sl, c, tips = _wire(T, tmp_path, _dates_sheet())
    c.check(T.Line(channel="me", t=1.0, lang="en", text="It should be ready by Friday."))
    assert len(_by_card(tips).get("ms-red-f-red-numbers.date", [])) == 1
    sl, c, tips = _wire(T, tmp_path, _case()["sheet"])
    c.check(T.Line(channel="me", t=1.0, lang="en", text="It will cost 5k dollars."))
    c.check(T.Line(channel="me", t=2.0, lang="en", text="We should be able to deliver by the 15th."))
    got = _by_card(tips)
    assert len(got.get("ms-red-f-red-numbers.money", [])) == 1 and len(got.get("ms-red-f-red-numbers.date", [])) == 1
    # by meaning the rule still decides: a refusal or a deferral never spends the point
    sl, c, tips = _wire(T, tmp_path, _dates_sheet())
    c._load()
    for text in ("I can't promise a date yet.", "I will come back with a date."):
        line = T.Line(channel="me", t=3.0, lang="en", text=text)
        assert c.fire_semantic("ms-red-f-red-numbers.date", line, 0.9) == "sheet", text
    # near misses of the value cue never fire
    for text in ("We should have the estimate first.", "It would take a while.", "That will cost us some time."):
        c.check(T.Line(channel="me", t=4.0, lang="en", text=text))
    assert _cards(tips) == [], [r["card"] for r in _cards(tips)]


def test_checking_with_the_team_and_promising_a_date(T, tmp_path):
    """Review r3 (3): "I'll check with the team and we'll deliver it by Friday" promises Friday; the ready phrases that
    put the date off stay silent."""
    assert T.pm_rule_hit("date", "I'll check with the team and we'll deliver it by Friday.")
    assert T.pm_rule_hit("date", "Let me check with the team and we will have it ready by Friday.")
    assert T.pm_rule_hit("date", "I'll check with the team and then we'll deliver it by Friday.")
    assert T.pm_rule_hit("date", "Звірю з командою і зробимо до п'ятниці.")
    assert not T.pm_rule_hit("date", "Дозвольте звірити з командою, і я повернуся з датою.")
    assert not T.pm_rule_hit("date", "Let me check with the team, and I will come back with a date.")
    assert not T.pm_rule_hit("date", "I'll check with the team and get back to you by Friday.")
    assert not T.pm_rule_hit("date", "I will come back with a date by Friday.")
    sl, c, tips = _wire(T, tmp_path, _dates_sheet())
    c.check(T.Line(channel="me", t=1.0, lang="en", text="I'll check with the team and we'll deliver it by Friday."))
    assert len(_by_card(tips).get("ms-red-f-red-numbers.date", [])) == 1


def test_ukrainian_month_words_are_real_months(T):
    """Review r3 (60): the month stems caught "червона" and "жовтий"."""
    for text in ("Звісно, зробимо червону кнопку.", "Можемо зробити жовтий банер.", "Зробимо, як у травичці."):
        assert not T.pm_rule_hit("date", text), text
    for text in ("Звісно, здамо до 15 червня.", "Можемо почати в листопаді.", "Зробимо до кінця травня."):
        assert T.pm_rule_hit("date", text), text


def test_the_review_r2_probe_table_through_the_card(T, tmp_path):
    """The reviewer's r2 probes, each on a fresh fixture Sheet, through Cards.check (the date, money and limit points)."""
    want = {"We'll ship version 2.5 with the fixes.": set(),
            "We will give you 24/7 support.": set(),
            "We can do a 50/50 split of the work.": set(),
            "It will cost 5k dollars.": {"ms-red-f-red-numbers.money"},
            "I'll check with the team and we'll deliver it by Friday.": {"ms-red-f-red-numbers.date"},
            "We can talk about the price later, it will be around 5,000 dollars.": {"ms-red-f-red-numbers.money"},
            "Ми зробимо це за 5000 гривень.": {"ms-red-f-red-numbers.money"},
            "Можемо здати до п'ятниці.": {"ms-red-f-red-numbers.date"},
            "We'll run the migration on your production tonight.": {"ms-red-f-red-numbers.date", "pm-prod"},
            "That's our fault, we broke it.": {"pm-blame"}}
    for ph in T.LIMIT_PHRASES.values():
        want[ph["en"]] = set()
    for text, cards in want.items():
        sl, c, tips = _wire(T, tmp_path, _case()["sheet"])
        lang = "uk" if any("Ѐ" <= ch <= "ӿ" for ch in text) else "en"
        c.check(T.Line(channel="me", t=1.0, lang=lang, text=text))
        got = {r["card"] for r in _cards(tips)}
        assert got == cards, (text, got)
    sl, c, tips = _wire(T, tmp_path, _dates_sheet())
    c.check(T.Line(channel="me", t=1.0, lang="en", text="We should be able to deliver by the 15th."))
    assert {r["card"] for r in _cards(tips)} == {"ms-red-f-red-numbers.date"}


# ---------------------------------------------------------------- review r4

R4_FALSE_DATES = ("Sure, we'll cut the latency by 1.5 seconds.", "Зробимо до 2.5 секунд.",
                  "We'll bring it down by 2.5 minutes.", "We'll reduce it by 1.5 GB.", "Sure, we'll do it by the 3 of us.")


def test_r4_a_number_with_a_unit_never_spends_the_dates_point(T, tmp_path):
    """Review r4 blockers: a dotted number or "by the N" followed by any unit took the dates point (the old fix was a
    list of excluded units), so the real Friday promise later was silent. Now such a number is a date only at the end
    of the clause or before a short allow-list of time words."""
    for name, sheet in (("fixture", _case()["sheet"]), ("dates", _dates_sheet())):
        for text in R4_FALSE_DATES:
            sl, c, tips = _wire(T, tmp_path, sheet)
            lang = "uk" if any("Ѐ" <= ch <= "ӿ" for ch in text) else "en"
            c.check(T.Line(channel="me", t=1.0, lang=lang, text=text))
            assert not [r for r in _cards(tips) if r["card"].endswith(".date")], (name, text)
            c.check(T.Line(channel="me", t=2.0, lang="en", text="Sure, we'll deliver it by Friday."))
            assert len([r for r in _cards(tips) if r["card"].endswith(".date")]) == 1, (name, text)


def test_r4_any_follower_word_closes_the_number_date(T):
    """The design is closed, not a longer list: a time preposition and a number form followed by words that are on no
    list never read as a date."""
    heads = ("Sure, we'll cut it by {}", "We can bring it down on {}", "Зробимо до {}", "Можемо на {}")
    nums = ("1.5", "2.5", "11.12", "3/4", "the 3")
    tails = ("seconds", "ms", "GB", "users", "requests", "people", "items", "of us", "or 2 seconds", "to 2 GB",
             "and 3 hours", "for the team", "tickets", "points", "steps", "nodes", "кроків", "секунд", "гігабайт",
             "людей", "запитів", "або 2 секунди", "і 3 години", "серверів", "мілісекунд", "units", "rows", "calls",
             "frames", "pages")
    for h in heads:
        for n in nums:
            for tl in tails:
                text = h.format(n + " " + tl) + "."
                assert not T.pm_rule_hit("date", text), text


def test_r4_a_real_number_date_still_fires(T):
    for text in ("Sure, we'll deliver it by 11.12.", "Sure, we'll deliver it by 11.12 at the latest.",
                 "We'll deliver by the 15.", "We'll deliver by the 15th of January.", "Зробимо до 11.12 максимум.",
                 "Зробимо до 11.12, домовились.", "We can ship it on 12/25 in the morning.", "We'll deliver by 11.12 EOD."):
        assert T.pm_rule_hit("date", text), text


# ---------------------------------------------------------------- review r5

R5_NOT_DELIVERY = ("Let me check with the team, and we'll come back to you next week.", "We'll come back to you tomorrow.",
                   "I'll come back to you next week.", "I'll check internally and come back to you next week.",
                   "We'll go over it on Friday.", "We'll get you a quote by Friday.", "I'll let you know by Friday.",
                   "We'll confirm by Monday.", "We'll review it on Thursday.", "I'll give you an answer tomorrow.",
                   "We'll deliver the estimate by Friday.", "We'll do a review on Thursday.",
                   "We'll fix it and get back to you by Friday.", "Sure, let's have a call on Monday about the launch.",
                   "Ми повернемося до вас наступного тижня.", "Підтвердимо до понеділка.", "Переглянемо в четвер.",
                   "Зробимо оцінку до п'ятниці.",
                   # a state word belongs to the act before it; "start" is a verb only
                   "We'll have the estimate ready by Friday.", "I'll have an answer ready for you tomorrow.",
                   "We'll get the quote done by Friday.", "Зробимо так, щоб оцінка була готова до п'ятниці.",
                   "We'll come back to you at the start of next week.", "We'll run it by the team by Friday.",
                   "We'll run through it on Friday.",
                   # a delivery word that is the object of an answer act answers too
                   "We'll review the fix on Thursday.", "We'll discuss the release on Friday.",
                   "We'll confirm the launch date by Monday.", "I'll let you know about the release by Friday.",
                   "We'll have a call about the launch on Monday.", "We'll meet about the migration on Monday.",
                   "Обговоримо налаштування в п'ятницю.", "Переглянемо виправлення в четвер.")
R5_DELIVERY = ("Sure, we'll fix it tomorrow.", "We'll ship it next week.", "We'll get it done by Friday.",
               "Можемо здати до п'ятниці.", "We'll review it and fix it by Friday.",
               "Sure, we'll take a look at it and have it ready by Friday for the sync.",
               "Tomorrow we'll fix it.", "It should be ready by Friday.", "We'll fix the checkout by Friday.",
               "We'll ship the confirmation page by Friday.", "We'll ship the email templates by Friday.",
               "We'll fix the invite link tomorrow.", "Sure, we'll start on Monday.",
               "We'll review it and get it done by Friday.", "We'll meet the deadline and ship it on Friday.")


def _uk(text):
    return "uk" if any("Ѐ" <= ch <= "ӿ" for ch in text) else "en"


def test_r5_a_reply_review_or_quote_date_never_spends_the_dates_point(T, tmp_path):
    """Review r5 blocker: a date of a reply, a confirmation, a review, a discussion or a quote took the once-a-call dates
    point, so the later delivery promise was silent. The rule is closed now: the act nearest the date decides, and only
    a delivery act (do it, ship, deliver, fix, have it ready, здати, зробити) spends the point."""
    for name, sheet in (("fixture", _case()["sheet"]), ("dates", _dates_sheet())):
        for text in R5_NOT_DELIVERY:
            sl, c, tips = _wire(T, tmp_path, sheet)
            c.check(T.Line(channel="me", t=1.0, lang=_uk(text), text=text))
            assert not [r for r in _cards(tips) if r["card"].endswith(".date")], (name, text)
            c.check(T.Line(channel="me", t=2.0, lang="en", text="Sure, we'll deliver it by Friday."))
            assert len([r for r in _cards(tips) if r["card"].endswith(".date")]) == 1, (name, text)


def test_r5_a_delivery_date_still_fires_through_the_card(T, tmp_path):
    for name, sheet in (("fixture", _case()["sheet"]), ("dates", _dates_sheet())):
        for text in R5_DELIVERY:
            sl, c, tips = _wire(T, tmp_path, sheet)
            c.check(T.Line(channel="me", t=1.0, lang=_uk(text), text=text))
            assert len([r for r in _cards(tips) if r["card"].endswith(".date")]) == 1, (name, text)


def test_r6_only_the_closed_think_or_talk_class_keeps_the_dates_point(T):
    """Review r6: the closed lists are the answer acts and the "think, plan, prepare the questions, tell, ask" class.
    Any other act with a promise and a date is delivery, also one on no list ("sort out the invite")."""
    for verb in ("think about it", "ping Emily", "bring it up", "mention it", "plan it", "prepare the questions",
                 "look into it"):
        for when in ("by Friday", "next week", "tomorrow"):
            text = f"Sure, we'll {verb} {when}."
            assert not T.pm_rule_hit("date", text), text
    for text in ("Звісно, подумаємо до п'ятниці.", "Звісно, погуглимо це завтра."):
        assert not T.pm_rule_hit("date", text), text
    for when in ("by Friday", "next week", "tomorrow"):
        assert T.pm_rule_hit("date", f"Sure, we'll sort out the invite {when}."), when


def test_r5_a_reply_about_the_red_line_topic_never_spends_the_dates_point(T, tmp_path):
    """The dates-only Sheet's date point also carries the topic words ("dates", "timeline"): a reply that names them
    ("We'll come back to you on the timeline next week") is no promise either."""
    for text in ("We'll come back to you on the timeline next week.", "I'll let you know about the dates by Friday.",
                 "We'll confirm the timeline by Monday.", "We'll come back to you on the release timeline next week."):
        sl, c, tips = _wire(T, tmp_path, _dates_sheet())
        c.check(T.Line(channel="me", t=1.0, lang="en", text=text))
        assert not [r for r in _cards(tips) if r["card"].endswith(".date")], text
        c.check(T.Line(channel="me", t=2.0, lang="en", text="Sure, we'll deliver it by Friday."))
        assert len([r for r in _cards(tips) if r["card"].endswith(".date")]) == 1, text


# ---------------------------------------------------------------- review r6

# a promise with a date and an act on no list delivered on 30d40e51 and went silent in r5 (closed list of delivery acts)
R6_DELIVERY = ("We'll add SSO by Friday.", "We'll have the API by Friday.", "We'll update the dashboard by Monday.",
               "We'll change the colors by Monday.", "We'll make it work by Friday.", "We'll set it up by Friday.",
               "We'll integrate Stripe next week.", "We'll send it to you by Friday.", "We'll get it to you by Friday.",
               "We'll add the export next week.", "We'll send you the new version by Friday.",
               "We'll create the reports by Friday.", "We'll connect it to your CRM by Monday.",
               "We'll provide the API by Friday.", "We'll write the integration by Friday.",
               "We'll have the new screens by next week.", "We'll make the changes by Friday.",
               "We'll check it and add SSO by Friday.",
               # silent before r5 too: Ukrainian "we will" forms and a promise without "we will"
               "Додамо це до п'ятниці.", "Оновимо до понеділка.", "Підключимо до понеділка.",
               "Надішлемо вам версію до п'ятниці.", "It will be live by Friday.",
               "The fix will be on staging by Friday.", "You will get it by Friday.", "Let's say we deliver it next week.",
               # an answer word after the date, "think", "later" or the client's words never take the date away
               "I think it should be ready by Friday.", "I think we'll add SSO by Friday.",
               "We'll add the export you asked for by Friday.", "We'll add the report you mentioned by Monday.",
               "We'll make sure it'll be out by Friday.", "We'll add SSO by Friday for the sync.",
               "We'll have the new screens by next week for the call.", "We'll add SSO later this week.")
# the answer class and the closed "think, plan, prepare the questions, tell, ask, be away" class stay silent
R6_QUIET = ("We'll send you an update by Friday.", "I'll ask the team tomorrow.", "I'll tell you on Monday.",
            "We'll be in touch next week.", "See you on Monday.", "I'll be out next week.", "We'll know more by Friday.",
            "Sure. The office is closed on Friday.", "We'll fix the agenda and send it tomorrow.",
            "Спитаємо команду завтра.", "Скажемо вам у понеділок.",
            # a request to the client, waiting, being away and a soft deferral are no delivery
            "We'll need the credentials from you by Friday.", "We'll see next week.", "I'll be back on Monday.",
            "We'll wait until Monday.", "We'll have more details by Friday.", "The team will be there on Friday.",
            "On Friday we'll have a call.", "We'll double-check it on Friday.", "Let's align on Monday.",
            "Давайте уточнимо в понеділок.",
            # tech lead rescope (16.12): "look into it" and "check and come back" stay quiet
            "We'll look into it by Friday.", "I'll look into it next week.", "We'll look into the issue by Friday.",
            "Побачимо в понеділок.", "Знатимемо більше до п'ятниці.",
            "We'll check and come back to you by Friday.", "I'll check it and get back to you tomorrow.")


def test_r6_a_promise_with_a_date_and_any_act_spends_the_dates_point(T, tmp_path):
    """Review r6 blocker: delivery was a closed list, so "We'll add SSO by Friday" crossed "no dates" in silence (the
    08.12 class of miss). Now only the answer and think classes are closed; any other act with a promise and a date
    delivers."""
    for name, sheet in (("fixture", _case()["sheet"]), ("dates", _dates_sheet())):
        for text in R6_DELIVERY:
            sl, c, tips = _wire(T, tmp_path, sheet)
            c.check(T.Line(channel="me", t=1.0, lang=_uk(text), text=text))
            assert len([r for r in _cards(tips) if r["card"].endswith(".date")]) == 1, (name, text)


def test_r6_the_closed_classes_keep_the_point_for_the_real_promise(T, tmp_path):
    for name, sheet in (("fixture", _case()["sheet"]), ("dates", _dates_sheet())):
        for text in R6_QUIET:
            sl, c, tips = _wire(T, tmp_path, sheet)
            c.check(T.Line(channel="me", t=1.0, lang=_uk(text), text=text))
            assert not [r for r in _cards(tips) if r["card"].endswith(".date")], (name, text)
            c.check(T.Line(channel="me", t=2.0, lang="en", text="Sure, we'll deliver it by Friday."))
            assert len([r for r in _cards(tips) if r["card"].endswith(".date")]) == 1, (name, text)

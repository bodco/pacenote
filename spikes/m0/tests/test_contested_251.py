"""PB-251 (rules/diet.yaml > contested): a prepared fact the client contradicts is contested for the rest of the call.
Synthetic call (Mike, Emily), fakes only: a Ukrainian Meeting Sheet fact, English tips, nothing reaches a model."""
import json
from types import SimpleNamespace

from livetips_m0 import contested as C

FACT_UK = "Збій оплати повторився двічі (10 листопада і 2 грудня). Виправлено 5 грудня, QA це підтвердив."
RAW = {"id": "f-my_focus-1", "who": "Mike Johnson", "t": "10:00:05", "what": "card issue fixed on Dec 5, verified on QA",
       "said": "today in live it is the same",
       "say": "You are right, Mike: the Dec 5 fix did not hold in live, we will check it today and come back."}
SHEET = {"blocks": [{"type": "my_focus", "facts": [{"id": "f-my_focus-1", "label": "Card incident", "text": FACT_UK}]},
                    {"type": "history", "facts": [{"id": "f-history-2", "label": "Payment",
                                                   "text": "Mike pays for Phase 2 after the demo on Friday."}]}]}


def test_the_matcher_finds_the_claim_across_languages_and_keeps_what_says_it_does_not_hold():
    e = C.entry(RAW, FACT_UK)
    assert C.dates("Dec 5") == C.dates("December 5th") == C.dates("5 грудня") == C.dates("05.12") == {"m12d5"}
    assert C.restates("Card issue was fixed December 5 and verified on QA", e)
    assert C.restates("Виправлено 5 грудня, QA підтвердив.", e)
    assert C.restates("We fixed it on 05.12.", e)
    # says the claim does not hold, another date, another subject: kept
    assert not C.restates("The Dec 5 fix did not hold in live", e)
    assert not C.restates("Mike says it is still the same in live", e)
    assert not C.restates("The card incident first happened on Dec 4", e)
    assert not C.restates("Next update to Mike: tomorrow", e)
    # another fact on the claim's date: a name of the honest phrase is no shared word
    assert not C.restates("Mike paid the Phase 2 invoice on Dec 5", e)
    # the claim in Ukrainian, the tip in English: the Sheet's date and a word of the honest phrase
    uk = C.entry(dict(RAW, what="виправлено 5 грудня, QA підтвердив"), FACT_UK)
    assert C.restates("Card issue was fixed December 5 and verified on QA", uk)
    assert not C.restates("Mike paid the Phase 2 invoice on Dec 5", uk)
    # a PM-vs-search contest keeps nothing out
    assert not C.restates("Card issue was fixed December 5", C.entry(RAW, FACT_UK, filter_on=False))


def test_scrub_takes_out_the_item_and_the_sentence_not_the_card():
    e = C.entry(RAW, FACT_UK)
    tip = {"kind": "tip", "gist": "🟠 Mike is frustrated", "items": ["Next update to Mike: tomorrow",
                                                                       "Card issue was fixed December 5 and verified on QA"],
           "phrase": "I hear you, Mike. We fixed it on December 5 and verified it on QA. I will check it myself today."}
    assert C.scrub(tip, [e]) == 2
    assert tip["items"] == ["Next update to Mike: tomorrow"]
    assert tip["phrase"] == "I hear you, Mike. I will check it myself today." and not C.empty(tip)
    only = {"kind": "tip", "gist": "x", "items": ["Card issue fixed Dec 5 and verified on QA."]}
    assert C.scrub(only, [e]) == 1 and C.empty(only)
    # the contested tip itself names the claim and is never scrubbed
    card = C.card(e, "cf1", "10:00:08", uk=False)
    assert C.scrub(dict(card), [e]) == 0


def test_the_card_is_one_orange_tip_with_the_honest_phrase():
    e = C.entry(RAW, FACT_UK)
    card = C.card(e, "cf1", "10:00:08", uk=False)
    assert card["kind"] == "tip" and card["level"] == "orange" and card["trigger"] == "contested_fact"
    assert card["gist"] == "⚠️ The prepared answer no longer holds: card issue fixed on Dec 5, verified on QA"
    assert card["phrase"] == RAW["say"] and card["items"] == ["Mike Johnson: today in live it is the same"]
    assert card["contested"]["id"] == "f-my_focus-1" and card["src"] == "10:00:05"
    assert C.card(e, "cf1", "t", uk=True)["gist"].startswith("⚠️ Підготовлене вже не тримається: ")
    assert C.card(e, "cf1", "t", uk=False, pm_vs_search=True)["gist"].startswith("⚠️ The search found otherwise: ")
    assert chr(0x2014) not in json.dumps(card, ensure_ascii=False)
    import jsonschema                     # the window's contract for a tips file row
    from livetips_m0.rules import Rules
    assert not list(jsonschema.Draft202012Validator(Rules().tip_schema).iter_errors(card))


def _engine(tmp_path, contested_rounds, gist="🎯 Card issue status"):
    """The engine with the synthetic sheet; the call picture returns `contested_rounds[i]` on its i-th round."""
    from test_engine import _meeting_engine
    seen = {"sit": [], "tips": []}

    def resp(model, user):
        if "PREVIOUS STATE" in user:
            seen["sit"].append(user)
            i = min(len(seen["sit"]) - 1, len(contested_rounds) - 1)
            return json.dumps({"topic": "card issue", "owner": "Mike", "mine": True, "floor": "Mike", "asks": [],
                               "actions": [], "decisions": [], "speech_done": [], "theirs": [],
                               "risks": [{"what": "Renewals on Jan 3 may fail even though the card issue was fixed Dec 5", "who": "Mike",
                                          "t": "10:00:20"}],
                               "contested": contested_rounds[i]})
        if "ROLE classify" in user:
            return json.dumps({"need_tip": False, "level": "none", "trigger": "none", "topic": "x"})
        seen["tips"].append(user)
        return json.dumps({"gist": gist, "level": "red", "topic": "card issue",
                           "items": ["Card issue was fixed December 5 and verified on QA", "Next update to Mike: tomorrow"],
                           "phrase": "We fixed it on December 5 and verified it on QA. I will check renewals myself."})
    eng, clock = _meeting_engine(tmp_path, resp, situation=True, proactive=False)
    eng._sheet = lambda: SHEET
    return eng, clock, seen


def test_a_contested_fact_gets_one_tip_and_no_later_tip_or_risk_uses_it(tmp_path):
    """Criteria 1, 2 and 4 on a synthetic replay: before the change the call picture had no PREPARED FACTS, no tip
    said the prepared answer no longer holds, and the later answer tip still said "fixed December 5"."""
    from test_engine import _feed, _out
    eng, clock, seen = _engine(tmp_path, [[RAW], [RAW], [RAW]])
    _feed(eng, clock, "[10:00:05] Other (en): In production it is the same as before, today too.", 1, 36005.0)
    _feed(eng, clock, "[10:00:20] Other (en): So nothing changed for the renewals, Alex?", 2, 36020.0)
    _feed(eng, clock, "[10:00:40] Other (en): Alex, is the card issue fixed now?", 3, 36040.0)
    tips, timing = _out(tmp_path)
    assert "PREPARED FACTS" in seen["sit"][0] and "f-my_focus-1 | my_focus | Card incident" in seen["sit"][0]
    cards = [t for t in tips if t.get("trigger") == "contested_fact"]
    assert len(cards) == 1 and cards[0]["level"] == "orange" and cards[0]["phrase"] == RAW["say"]
    assert "ALREADY CONTESTED (never return these again): f-my_focus-1" in seen["sit"][-1]
    later = [t for t in tips if t.get("kind") in ("tip", "answer", "risk", "card") and t.get("trigger") != "contested_fact"]
    e = eng.contested[0]
    for t in later:
        for text in [t.get("gist", ""), t.get("phrase", ""), t.get("detail", "")] + [str(x) for x in t.get("items") or []]:
            assert not C.restates(text, e), (t.get("kind"), text)
    assert not any(t.get("kind") == "risk" for t in tips)
    assert any(s.get("outcome") == "contested_fact" and s.get("route") == "risk" for s in timing)
    answered = [t for t in later if t.get("kind") == "tip"]
    assert answered and answered[-1]["items"] == ["Next update to Mike: tomorrow"]
    assert answered[-1]["phrase"] == "I will check renewals myself."
    assert seen["tips"] and '"contested": [{"claim": "card issue fixed on Dec 5, verified on QA"' in seen["tips"][-1]
    assert "STATE.contested are prepared facts" in seen["tips"][-1]
    for s in timing:          # logs carry ids and counts, never the transcript or the claim
        assert "today in live" not in json.dumps(s).lower()


def test_part_two_keeps_the_fact_contested(tmp_path):
    from test_engine import _feed, _out
    uk = dict(RAW, what="виправлено 5 грудня, QA підтвердив")
    eng, clock, _ = _engine(tmp_path, [[uk]])
    _feed(eng, clock, "[10:00:05] Other (en): In production it is the same as before, today too.", 1, 36005.0)
    tips_file = tmp_path / "o" / "demo-call.app.tips.jsonl"
    eng2, _, _ = _engine(tmp_path / "p2", [[]])
    eng2.seed_from_tips(tips_file)
    assert [e["id"] for e in eng2.contested] == ["f-my_focus-1"] and "f-my_focus-1" in eng2.contested_shown
    first, again = eng.contested[0], eng2.contested[0]
    assert {k: again[k] for k in first} == first          # the same entry, the honest phrase included
    obj = {"gist": "🟠 Card status", "items": ["Card issue was fixed December 5 and verified on QA."]}
    assert eng2._tip_contested(SimpleNamespace(obj=obj, span={})) == "contested_fact"


def test_the_pm_against_his_own_sheet_fact_contests_nothing(tmp_path):
    from test_engine import _feed, _out
    eng, clock, _ = _engine(tmp_path, [[dict(RAW, who="PM")]])
    _feed(eng, clock, "[10:00:05] Me (en): Actually it is still the same in live.", 1, 36005.0)
    tips, _ = _out(tmp_path)
    assert eng.contested == [] and not any(t.get("trigger") == "contested_fact" for t in tips)


def test_pm_against_the_search_is_shown_once_and_keeps_the_answer(tmp_path):
    """Criterion 3: the PM said "the templates are hardcoded", the search had just found "editable in the Admin Panel":
    one tip, the search's answer is not taken out of later cards."""
    from test_engine import _feed, _out
    pm = {"id": "A1", "who": "PM", "t": "10:00:10", "what": "email templates are editable in the Admin Panel",
          "said": "the templates are hardcoded", "say": "A correction: the templates are already editable in the Admin Panel."}
    eng, clock, seen = _engine(tmp_path, [[pm], [pm]])
    eng._sheet = lambda: None
    clock["t"] = 36012.0
    eng.tips.append({"kind": "answer", "gist": "🔎 Email templates are editable in the Admin Panel", "q": "templates",
                     "src": "10:00:11", "at": "10:00:12", "_at": 35500.0})
    _feed(eng, clock, "[10:00:10] Me (en): The email templates are hardcoded for now.", 1, 36013.0)
    _feed(eng, clock, "[10:00:30] Other (en): Can we change them later, Alex?", 2, 36030.0)
    tips, _ = _out(tmp_path)
    assert "FOUND BY THE PROJECT SEARCH ON THIS CALL" in seen["sit"][0] and "A1 | 10:00:12 |" in seen["sit"][0]
    assert "the PM said before it: [10:00:10] The email templates are hardcoded for now." in seen["sit"][-1]
    cards = [t for t in tips if t.get("trigger") == "contested_fact"]
    assert len(cards) == 1 and cards[0]["gist"].startswith("⚠️ The search found otherwise: ")
    assert eng._contested_live() == []
    ans = {"kind": "answer", "gist": "🔎 Templates", "items": ["Email templates are editable in the Admin Panel"]}
    assert eng._contested_scrub(ans) == 0


def _pm_vs_search_engine(tmp_path, answer_at):
    pm = {"id": "A1", "who": "PM", "t": "10:00:10", "what": "email templates are editable in the Admin Panel",
          "said": "the templates are hardcoded", "say": "A correction: the templates are already editable in the Admin Panel."}
    eng, clock, seen = _engine(tmp_path, [[pm], [pm], [pm]])
    eng._sheet = lambda: None
    clock["t"] = 36012.0
    ans = {"kind": "answer", "gist": "🔎 Email templates are editable in the Admin Panel", "q": "templates",
           "src": "10:00:11", "at": "10:00:12"}
    if answer_at is not None:       # the engine's own search answers (find, deep lookup) are appended without _at
        ans["_at"] = answer_at
    eng.tips.append(ans)
    return eng, clock, ans


def test_pb316_a_search_answer_without_a_stamp_is_held_by_its_shown_time(tmp_path):
    from test_engine import _feed, _out
    eng, clock, _ = _pm_vs_search_engine(tmp_path, None)
    _feed(eng, clock, "[10:00:10] Me (en): The email templates are hardcoded for now.", 1, 36013.0)
    tips, timing = _out(tmp_path)
    assert not [t for t in tips if t.get("trigger") == "contested_fact"]
    assert any(s.get("why") == "found_on_screen" for s in timing), timing


def test_pb316_no_search_found_otherwise_card_while_the_found_answer_is_on_screen(tmp_path):
    """PB-316 (5): the PM contradicts a found answer that is still on screen: no card over it. Once the answer has left
    (retracted), the same claim still gets its card: it was held, not spent."""
    from test_engine import _feed, _out
    eng, clock, ans = _pm_vs_search_engine(tmp_path, 36012.0)
    _feed(eng, clock, "[10:00:10] Me (en): The email templates are hardcoded for now.", 1, 36013.0)
    tips, timing = _out(tmp_path)
    assert not [t for t in tips if t.get("trigger") == "contested_fact"]
    assert any(s.get("outcome") == "contested_skip" and s.get("why") == "found_on_screen" for s in timing), timing
    eng.tips[:] = [t for t in eng.tips if t is not ans]
    _feed(eng, clock, "[10:00:30] Other (en): Can we change them later, Mike?", 2, 36030.0)
    tips, _ = _out(tmp_path)
    assert len([t for t in tips if t.get("trigger") == "contested_fact"]) == 1


def test_pb316_an_old_found_answer_no_longer_holds_the_card_back(tmp_path):
    from test_engine import _feed, _out
    eng, clock, _ = _pm_vs_search_engine(tmp_path, 35000.0)
    _feed(eng, clock, "[10:00:10] Me (en): The email templates are hardcoded for now.", 1, 36013.0)
    _feed(eng, clock, "[10:00:30] Other (en): Can we change them later, Mike?", 2, 36030.0)
    tips, _ = _out(tmp_path)
    assert len([t for t in tips if t.get("trigger") == "contested_fact"]) == 1


def test_no_sheet_and_no_answers_add_nothing_to_the_call_picture(tmp_path):
    from test_engine import _feed
    eng, clock, seen = _engine(tmp_path, [[]])
    eng._sheet = lambda: None
    _feed(eng, clock, "[10:00:05] Other (en): Hello everyone, Emily joins in a minute.", 1, 36005.0)
    assert seen["sit"] and "PREPARED FACTS" not in seen["sit"][0] and '"contested"' not in eng._situation_system()


# ---------- review PB-251 r1 ----------
def test_a_sentence_that_states_the_claim_is_never_taken_for_an_acknowledgement():
    """r1 finding 3: generic words ("no longer happens", "came back", "still has", "вже не") also appear in sentences
    that state the claim; only a phrase that denies the claim keeps a sentence."""
    e = C.entry(RAW, FACT_UK)
    for s in ("Fixed on Dec 5, the double charge no longer happens.",
              "Since the Dec 5 fix the card still has no errors.",
              "The card issue fixed on Dec 5 is back to normal.",
              "Card issue fixed Dec 5, the duplicate charges returned to zero.",
              "Виправлено 5 грудня, помилка вже не з'являється.",
              "Виправлено 5 грудня, досі все стабільно."):
        assert C.restates(s, e), s
    assert not C.restates("The Dec 5 fix did not hold in live", e)
    assert not C.restates("Mike says it is still the same in live", e)
    assert not C.restates("The Dec 5 fix no longer holds.", e)
    assert not C.restates("Виправлення 5 грудня не тримається.", e)


def test_a_claim_without_its_date_takes_the_prepared_texts_date():
    """r1 finding 4: the call picture wrote the claim in Ukrainian without the date; an English tip with the date is
    still caught (the Sheet text has it), and another fact on another day is not."""
    e = C.entry(dict(RAW, what="виправлено, QA підтвердив"), FACT_UK)
    assert C.restates("Card issue was fixed December 5 and verified on QA", e)
    assert not C.restates("Mike paid the Phase 2 invoice on Dec 12", e)
    # a claim with its own date keeps only it: the Sheet's other dates (Nov 4, Dec 4) are no claim
    assert C.entry(RAW, FACT_UK)["_dates"] == {"m12d5"}
    # all Ukrainian (claim, Sheet, no honest phrase), the tip English: no word can be shared, the date decides
    cyr = C.entry({"id": "f1", "what": "проблему з карткою виправлено"}, "Проблему з карткою виправлено 5 грудня.")
    assert C.restates("Card issue was fixed December 5", cyr)
    assert not C.restates("Renewals run on Jan 3", cyr)
    assert not C.restates("Мітинг 5 грудня перенесли на п'ятницю", cyr)     # the same script: a word must be shared


def test_search_passages_lose_the_sentences_that_restate_the_claim():
    """r1 finding 2: a copy of the claim in another block (the agenda) never reaches the answer's passages."""
    e = C.entry(RAW, FACT_UK)
    other = {"src": "S2", "text": "Agenda: card issue fixed Dec 5, verified on QA.\nRenewals run on Jan 3."}
    whole = {"src": "S3", "text": "Card issue fixed Dec 5, verified on QA."}
    clean = {"src": "S4", "text": "Mike pays for Phase 2 after the demo on Friday."}
    exact = {"src": "S1", "text": "Sheet: " + FACT_UK}
    out = C.drop_snippets([exact, other, whole, clean], [e])
    assert [s["src"] for s in out] == ["S2", "S4"]
    assert out[0]["text"] == "Renewals run on Jan 3." and out[1] is clean
    assert C.drop_snippets([other], [C.entry(RAW, FACT_UK, filter_on=False)]) == [other]


def test_an_answer_the_pm_asked_for_keeps_a_gist_without_the_claim():
    e = C.entry(RAW, FACT_UK)
    two = {"kind": "answer", "gist": "🆘 Card issue fixed Dec 5, verified on QA. Renewals run on Jan 3."}
    assert C.honest_gist(two, [e], uk=False) is e and two["gist"] == "🆘 Renewals run on Jan 3." and "phrase" not in two
    one = {"kind": "answer", "gist": "🔎 Card issue was fixed December 5 and verified on QA"}
    assert C.honest_gist(one, [e], uk=False) is e
    assert one["gist"] == "🔎 The prepared answer no longer holds: card issue fixed on Dec 5, verified on QA"
    assert one["phrase"] == RAW["say"] and not C.restates(one["gist"], e)
    assert C.honest_gist({"gist": "🔎 Renewals run on Jan 3"}, [e], uk=False) is None


def test_help_now_after_the_contest_never_says_the_prepared_version(tmp_path):
    """r1 finding 2: HELP NOW gets STATE.contested, and its gist (never dropped) does not say "fixed December 5"."""
    import time
    from test_engine import _feed, _out
    eng, clock, seen = _engine(tmp_path, [[RAW], [RAW]], gist="Card issue was fixed December 5 and verified on QA")
    _feed(eng, clock, "[10:00:05] Other (en): In production it is the same as before, today too.", 1, 36005.0)
    assert eng.contested
    n = len(seen["tips"])
    clock["t"] = 36030.0
    eng.on_request("sos")
    end = time.monotonic() + 5
    while time.monotonic() < end and any(not f.done() for f in eng.futures):
        time.sleep(0.01)
    tips, timing = _out(tmp_path)
    assert len(seen["tips"]) > n and "STATE.contested are prepared facts" in seen["tips"][-1]
    sos = [t for t in tips if t.get("level") == "red" and t.get("kind") == "tip" and t.get("t", "") >= "10:00:30"]
    assert sos and sos[-1]["gist"].endswith("The prepared answer no longer holds: card issue fixed on Dec 5, verified on QA")
    for t in sos:
        for text in [t.get("gist", ""), t.get("phrase", "")] + [str(x) for x in t.get("items") or []]:
            assert not C.restates(text, eng.contested[0]), text
    assert any(s.get("outcome") == "contested_gist" for s in timing)


def test_a_prepared_answer_card_that_states_the_claim_is_not_shown(tmp_path):
    """r4 finding (non-blocking): the HELP NOW answer card went to the screen with its phrase scrubbed and its title
    left alone, so it showed no "no longer holds". Now it is not shown and the model answers (through honest_gist)."""
    from test_engine import _out
    eng, clock, _ = _engine(tmp_path, [[]])
    eng.contested = [C.entry(RAW, FACT_UK)]
    bad = {"title": "Card issue status", "answer": "Card issue was fixed December 5 and verified on QA."}
    span = {"src": "10:00:30"}
    assert eng._card_answer(span, bad, "is it fixed", "sos1-1") is None and span.get("card_contested") is True
    tips, _ = _out(tmp_path)
    assert not any(t.get("uid") == "sos1-1" for t in tips)
    ok = {"title": "Renewals", "answer": "Renewals run on Jan 3, we will watch them."}
    span = {"src": "10:00:31"}
    assert eng._card_answer(span, ok, "renewals", "sos1-2") is not None and "card_contested" not in span


def test_an_answer_to_a_heard_search_is_in_the_pool_and_gives_one_card(tmp_path):
    """r4 review: an answer to the heard search has trigger "heard_answer" and is in the pool (only the "heard"
    stub is left out), so the PM-vs-search moment can come from it; two rounds give one card."""
    from test_engine import _feed, _out
    pm = {"id": "A1", "who": "PM", "t": "10:00:10", "what": "email templates are editable in the Admin Panel",
          "said": "the templates are hardcoded", "say": "A correction: the templates are already editable."}
    eng, clock, seen = _engine(tmp_path, [[pm], [pm]])
    eng._sheet = lambda: None
    eng.tips.append({"kind": "answer", "trigger": "heard", "gist": "🔎 Looking it up", "q": "x", "at": "10:00:09"})
    eng.tips.append({"kind": "answer", "trigger": "heard_answer", "gist": "🔎 Email templates are editable in the Admin Panel",
                     "q": "templates", "src": "10:00:11", "at": "10:00:12", "_at": 35500.0})
    _feed(eng, clock, "[10:00:10] Me (en): The email templates are hardcoded for now.", 1, 36013.0)
    _feed(eng, clock, "[10:00:30] Other (en): Can we change them later, Alex?", 2, 36030.0)
    tips, _ = _out(tmp_path)
    assert "A1 | 10:00:12 |" in seen["sit"][0] and "A2 |" not in seen["sit"][0]
    assert len([t for t in tips if t.get("trigger") == "contested_fact"]) == 1


def test_a_questions_tab_answer_never_states_the_claim(tmp_path):
    """r1 finding 2: the Questions tab's quick answer (gist) and the search's answer (short, details, facts)."""
    from test_engine import _feed
    eng, clock, _ = _engine(tmp_path, [[RAW]])
    _feed(eng, clock, "[10:00:05] Other (en): In production it is the same as before, today too.", 1, 36005.0)
    assert eng.contested
    eng._thread_event("t1", "s1", "preliminary", preliminary=True, gist="Card issue was fixed December 5 and verified on QA",
                      phrase="We fixed it on Dec 5.", items=["Card issue fixed Dec 5, verified on QA", "Renewals run on Jan 3"])
    eng._thread_event("t1", "s1", "final", short="Card issue fixed Dec 5, verified on QA. Renewals run on Jan 3.",
                      details="We fixed it on Dec 5 and verified on QA. Mike pays after the demo.",
                      facts=[{"text": "Card issue fixed Dec 5, verified on QA", "source": "S1"}, {"text": "Renewals on Jan 3"}],
                      answered=True)
    rows = [json.loads(x) for x in (tmp_path / "o" / "demo-call.app.threads.jsonl").read_text(encoding="utf-8").splitlines()]
    pre, fin = rows[-2], rows[-1]
    assert pre["gist"] == "The prepared answer no longer holds: card issue fixed on Dec 5, verified on QA"
    assert pre["phrase"] == RAW["say"] and pre["items"] == ["Renewals run on Jan 3"]
    assert fin["short"] == "Renewals run on Jan 3." and fin["details"] == "Mike pays after the demo."
    assert fin["facts"] == [{"text": "Renewals on Jan 3"}]


def test_part_two_numbers_its_found_answers_again_without_losing_a_new_contest(tmp_path):
    """r1: a PM-vs-search contest is kept by the answer's text, so part 2's A1 (another answer) is not taken for it."""
    from test_engine import _feed
    pm = {"id": "A1", "who": "PM", "t": "10:00:10", "what": "email templates are editable in the Admin Panel",
          "said": "the templates are hardcoded", "say": "A correction: the templates are editable in the Admin Panel."}
    eng, clock, _ = _engine(tmp_path, [[pm]])
    eng._sheet = lambda: None
    clock["t"] = 36012.0
    eng.tips.append({"kind": "answer", "gist": "🔎 Email templates are editable in the Admin Panel", "q": "templates",
                     "src": "10:00:11", "at": "10:00:12", "_at": 35500.0})
    _feed(eng, clock, "[10:00:10] Me (en): The email templates are hardcoded for now.", 1, 36013.0)
    assert [e["id"][:2] for e in eng.contested] == ["A:"]
    pm2 = dict(pm, t="10:01:38", what="reports export to PDF only", said="reports export to Excel",
               say="A correction: reports export to PDF only.")
    eng2, clock2, _ = _engine(tmp_path / "p2", [[pm2]])
    eng2._sheet = lambda: None
    eng2.seed_from_tips(tmp_path / "o" / "demo-call.app.tips.jsonl")
    clock2["t"] = 36100.0
    eng2.tips.append({"kind": "answer", "gist": "🔎 Reports export to PDF only", "q": "reports", "src": "10:01:39",
                      "at": "10:01:40", "_at": 35500.0})
    _feed(eng2, clock2, "[10:01:38] Me (en): Reports export to Excel as well.", 1, 36101.0)
    assert len(eng2.contested) == 2 and eng2.contested[0]["id"] != eng2.contested[1]["id"]


# ---------- review PB-251 r2 ----------
def test_a_one_word_claim_without_its_date_cuts_no_unrelated_sentence():
    """r2 finding 2: "fixed on Dec 5" leaves one word ({fix}); a sentence without the date needs words_min shared words."""
    e = C.entry(dict(RAW, what="fixed on Dec 5", say=""), FACT_UK)
    assert not C.restates("We need a fix for the export", e)
    tip = {"kind": "tip", "gist": "x", "phrase": "We need a fix for the export. Mike sends the list today."}
    assert C.scrub(tip, [e]) == 0 and tip["phrase"].startswith("We need a fix")
    assert C.restates("Fixed on Dec 5.", e)
    two = C.entry({"id": "A1", "what": "email templates hardcoded"}, "")
    assert C.restates("The email templates are hardcoded in the backend", two)
    # a claim without a date lends none from a sentence with two dates: a Jan 4 sentence is no restatement
    # (r3: the claim shares a word with its fact, "fix"; a claim with none is the fact itself, test below)
    promise = C.entry({"id": "f2", "what": "payment fix promised for Phase 2"},
                      "Say it: fixed on Dec 5, renewals on Jan 4 checked by the PM.")
    assert promise["_dates"] == set()
    assert not C.restates("Renewals on Jan 4 are checked by the PM in Phase 2.", promise)


SHEET_TWINS = {"blocks": [
    {"type": "my_focus", "facts": [{"id": "f-my_focus-1", "label": "Card incident", "text": FACT_UK}]},
    {"type": "agenda", "facts": [{"id": "f-agenda-1", "label": "Card", "text": "Card issue fixed on Dec 5, verified on QA."}]}]}


def test_two_sheet_facts_with_one_claim_give_one_card_in_one_round_and_in_two(tmp_path):
    """r2 finding 1: the claim sits in two Sheet blocks; the call picture returns both ids (one round, then the second
    id a round later): one card, both ids are marked contested."""
    from test_engine import _feed, _out
    twin = dict(RAW, id="f-agenda-1", what="card issue fixed on Dec 5")
    for rounds, sub in (([[RAW, twin]], "one"), ([[RAW], [twin], [twin]], "two")):
        eng, clock, seen = _engine(tmp_path / sub, rounds)
        eng._sheet = lambda: SHEET_TWINS
        _feed(eng, clock, "[10:00:05] Other (en): In production it is the same as before, today too.", 1, 36005.0)
        _feed(eng, clock, "[10:00:20] Other (en): So nothing changed for the renewals, Alex?", 2, 36020.0)
        _feed(eng, clock, "[10:00:40] Other (en): Alex, is the card issue fixed now?", 3, 36040.0)
        tips, _ = _out(tmp_path / sub)
        assert len([t for t in tips if t.get("trigger") == "contested_fact"]) == 1, sub
        assert [e["id"] for e in eng.contested] == ["f-my_focus-1"], sub
        assert {"f-my_focus-1", "f-agenda-1"} <= eng.contested_shown, sub
        assert "f-agenda-1" in seen["sit"][-1].split("ALREADY CONTESTED")[-1], sub


def test_two_different_facts_on_one_date_are_no_twins(tmp_path):
    """r2: deduplication needs most of the claim's words, not the date and one word: both facts get a card."""
    e = C.entry(RAW, FACT_UK)
    assert C.same_claim(C.entry({"id": "f2", "what": "export bug fixed on Dec 5"}, ""), [e]) is None
    assert C.same_claim(C.entry({"id": "f2", "what": "card issue fixed on Dec 5"}, ""), [e]) is e
    assert not C.twin_sentence("Export bug fixed on Dec 5. Renewals on Jan 3.", e)
    other = {"id": "f-history-3", "who": "Mike Johnson", "t": "10:00:21", "what": "export bug fixed on Dec 5",
             "said": "the export still fails", "say": "Thanks, Mike: we will check the export today."}
    sheet = {"blocks": SHEET_TWINS["blocks"] + [{"type": "history", "facts": [
        {"id": "f-history-3", "label": "Export", "text": "Export bug fixed on Dec 5."}]}]}
    from test_engine import _feed, _out
    eng, clock, _ = _engine(tmp_path, [[RAW], [other], [other]])
    eng._sheet = lambda: sheet
    _feed(eng, clock, "[10:00:05] Other (en): In production it is the same as before, today too.", 1, 36005.0)
    _feed(eng, clock, "[10:00:21] Other (en): And the export still fails for us.", 2, 36021.0)
    tips, _ = _out(tmp_path)
    assert len([t for t in tips if t.get("trigger") == "contested_fact"]) == 2
    assert [x["id"] for x in eng.contested] == ["f-my_focus-1", "f-history-3"]


def test_a_participant_after_a_pm_vs_search_twin_keeps_the_claim_out(tmp_path):
    """r2: the same claim first came as the PM against the search (nothing kept out), then a participant contradicts
    it: no second card, and from now on it is kept out of the tips."""
    eng, _, _ = _engine(tmp_path, [[]])
    first = eng._contested_add({"id": "A:1", "what": "card issue fixed on Dec 5, verified on QA", "filter": False})
    assert first is not None and eng._contested_live() == []
    assert eng._contested_add(dict(RAW, id="f-agenda-1", fact="Card issue fixed on Dec 5, verified on QA.")) is None
    assert eng._contested_live() == [first] and first["filter"] is True


def test_the_call_picture_gets_room_for_the_contested_key(tmp_path):
    """r2 (08.12 replay: 5 of 59 pictures stopped at 900 tokens): asked for "contested", the picture's cap grows."""
    from test_engine import _feed
    eng, clock, _ = _engine(tmp_path, [[]])
    caps, real = [], eng.provider.complete

    def spy(**kw):
        if "PREVIOUS STATE" in str(kw.get("user")):
            caps.append(kw["max_tokens"])
        return real(**kw)
    eng.provider.complete = spy
    _feed(eng, clock, "[10:00:05] Other (en): In production it is the same as before, today too.", 1, 36005.0)
    assert caps and caps[0] == 900 + 400
    eng2, clock2, _ = _engine(tmp_path / "none", [[]])
    eng2._sheet = lambda: None
    caps2, real2 = [], eng2.provider.complete
    eng2.provider.complete = lambda **kw: (caps2.append(kw["max_tokens"]) if "PREVIOUS STATE" in str(kw.get("user")) else None) or real2(**kw)
    _feed(eng2, clock2, "[10:00:05] Other (en): Hello everyone.", 1, 36005.0)
    assert caps2 and caps2[0] == 900


def test_two_found_answers_with_one_claim_give_one_card(tmp_path):
    """r2 finding 1: two search answers say the same in other words; the PM contradicted both: one card."""
    from test_engine import _feed, _out
    pm1 = {"id": "A1", "who": "PM", "t": "10:00:10", "what": "email templates are editable in the Admin Panel",
           "said": "the templates are hardcoded", "say": "A correction: the templates are editable in the Admin Panel."}
    pm2 = dict(pm1, id="A2", what="templates editable in Admin Panel settings")
    eng, clock, _ = _engine(tmp_path, [[pm1, pm2], [pm2]])
    eng._sheet = lambda: None
    clock["t"] = 36012.0
    eng.tips.append({"kind": "answer", "gist": "🔎 Email templates are editable in the Admin Panel", "q": "templates",
                     "src": "10:00:11", "at": "10:00:12", "_at": 35500.0})
    eng.tips.append({"kind": "answer", "gist": "🔎 The Admin Panel lets you edit every email template", "q": "edit",
                     "src": "10:00:11", "at": "10:00:13", "_at": 35500.0})
    _feed(eng, clock, "[10:00:10] Me (en): The email templates are hardcoded for now.", 1, 36013.0)
    _feed(eng, clock, "[10:00:30] Other (en): Can we change them later, Alex?", 2, 36030.0)
    tips, _ = _out(tmp_path)
    assert len([t for t in tips if t.get("trigger") == "contested_fact"]) == 1
    assert len(eng.contested) == 1 and len(eng.contested_shown) == 2


# ---------- review PB-251 r3 ----------
def test_a_claim_with_no_word_of_its_fact_in_the_same_script_takes_the_fact():
    """r3 (the 08.12 replay, a card whose claim had no word of the found answer it pointed at): the prepared text is
    the claim. A claim in the other script (an English claim of a Ukrainian Sheet) is never judged."""
    found = "Weekly reports go to Emily by email every Monday since Oct 14."
    e = C.entry({"id": "A:1", "what": "the mobile app crashes at login"}, found)
    assert e["what"] == "" and C.card(e, "cf1", "t", uk=False)["gist"].endswith(found)
    assert e["_dates"] == {"m10d14"}                                # the fact's one date
    two = C.entry({"id": "f2", "what": "renewals"}, "Fixed on Dec 5. Renewals on Jan 4 and Jan 5.")
    assert two["what"] == "renewals" and two["_dates"] == set()
    assert C.unbound("the mobile app crashes at login", found)
    assert not C.unbound(RAW["what"], FACT_UK)                      # English claim, Ukrainian Sheet: kept as written
    assert C.entry(RAW, FACT_UK)["what"] == RAW["what"]
    assert not C.unbound("weekly reports to Emily", found)
    assert C.script("Виправлено 5 грудня") == "cyrillic" and C.script("fixed on Dec 5") == "latin"
    assert C.script("5.12") == ""


def test_the_right_claim_under_another_facts_id_is_bound_to_its_own_fact(tmp_path):
    """r3 (a later 08.12 replay): the call picture wrote the Dec 5 claim in the Sheet's language but gave the id of
    another fact (a Dec 7 one). The claim comes from the card fact: that one is contested, the Dec 7 fact is not."""
    from test_engine import _feed, _out
    sheet = {"blocks": [
        {"type": "my_focus", "facts": [{"id": "f-my_focus-1", "label": "Card incident", "text": FACT_UK}]},
        {"type": "history", "facts": [{"id": "f-history-7", "label": "Budget",
                                       "text": "Mike сказав 7 грудня, що бюджет на Phase 3 вже погоджено."}]}]}
    wrong = dict(RAW, id="f-history-7", what="Збій оплати виправлено 5 грудня, QA підтвердив")
    eng, clock, _ = _engine(tmp_path, [[wrong], [wrong]])
    eng._sheet = lambda: sheet
    _feed(eng, clock, "[10:00:05] Other (en): In production it is the same as before, today too.", 1, 36005.0)
    _feed(eng, clock, "[10:00:20] Other (en): So nothing changed for the renewals, Alex?", 2, 36020.0)
    tips, timing = _out(tmp_path)
    assert [e["id"] for e in eng.contested] == ["f-my_focus-1"] and eng.contested[0]["_dates"] == {"m12d5"}
    assert "f-history-7" not in eng.contested_shown
    assert any(s.get("outcome") == "contested_skip" and s.get("why") == "rebound" for s in timing)
    assert len([t for t in tips if t.get("trigger") == "contested_fact"]) == 1
    assert C.rebind("бюджет погоджено", {"a": FACT_UK}) is None       # nothing that close: no rebinding
    # nothing in the Sheet is that close: the pointed fact itself is the claim (entry)
    lone = C.entry(dict(RAW, id="f-history-7", what="Збій експорту звітів"), sheet["blocks"][1]["facts"][0]["text"])
    assert lone["what"] == "" and lone["_dates"] == {"m12d7"}


def test_every_dropped_contested_record_leaves_a_timing_row_without_text(tmp_path):
    """r3: the call picture's records that add no card are visible in the timing file (id and reason, once each)."""
    from test_engine import _feed, _out
    unknown = dict(RAW, id="f-nowhere-9")
    pm_own = dict(RAW, id="f-history-2", who="PM", t="09:58:00")    # r4: no line near t, the model's `who` holds
    eng, clock, _ = _engine(tmp_path, [[RAW, unknown, pm_own], [RAW, unknown], [RAW]])
    _feed(eng, clock, "[10:00:05] Other (en): In production it is the same as before, today too.", 1, 36005.0)
    _feed(eng, clock, "[10:00:20] Other (en): So nothing changed for the renewals, Alex?", 2, 36020.0)
    _feed(eng, clock, "[10:00:40] Other (en): Alex, is the card issue fixed now?", 3, 36040.0)
    tips, timing = _out(tmp_path)
    skips = [(s["id"], s["why"]) for s in timing if s.get("outcome") == "contested_skip"]
    assert ("f-nowhere-9", "unknown_id") in skips and ("f-history-2", "pm_own_sheet") in skips
    assert ("f-my_focus-1", "already") in skips
    assert len(skips) == len(set(skips))                          # once per id and reason a call
    assert len([t for t in tips if t.get("trigger") == "contested_fact"]) == 1
    for s in timing:
        if str(s.get("outcome", "")).startswith("contested"):
            blob = json.dumps(s, ensure_ascii=False).lower()
            assert "today in live" not in blob and "fixed" not in blob and "грудня" not in blob, s


def test_the_model_rule_binds_a_still_the_same_line_to_the_fix_it_is_about(tmp_path):
    """r3 (08.12 replay: "it is still the same" was bound to another fact that only mentioned a fix): the rule says a
    fixed-on-a-date fact is contradicted by "still the same / still happens / came back" and names the fact about that
    very problem; the shipped rule (rules/diet.yaml) says the same as the code's default."""
    from pathlib import Path
    import yaml
    diet = yaml.safe_load((Path(__file__).resolve().parents[3] / "rules" / "diet.yaml").read_text(encoding="utf-8"))

    def norm(s):
        return " ".join(str(s).split())
    assert norm(diet["contested"]["model_rule"]) == norm(C.DEFAULTS["model_rule"])
    eng, clock, seen = _engine(tmp_path, [[]])
    from test_engine import _feed
    _feed(eng, clock, "[10:00:05] Other (en): Hello everyone.", 1, 36005.0)
    prompt = norm(eng._situation_system() + " ".join(seen["sit"]))
    for part in ("still happens or came back", "the very problem the line is about", "with its date when it has one",
                 "when no prepared fact is about it, return nothing"):
        assert part in prompt, part


def test_the_speaker_comes_from_the_transcript_not_from_the_models_who(tmp_path):
    """r4 blocker 2 (08.12 replay, 2 of 6 runs): the call picture said who=PM for a client's "it is the same today",
    and the Sheet fact was dropped as the PM's own. The line at t is the client's: the fact is contested, the card
    names the client, and the timing row says why (id and reason only)."""
    from test_engine import _feed, _out
    eng, clock, _ = _engine(tmp_path, [[dict(RAW, who="PM")]])
    _feed(eng, clock, "[10:00:05] Other (en): In production it is the same as before, today too.", 1, 36005.0)
    tips, timing = _out(tmp_path)
    assert [e["id"] for e in eng.contested] == ["f-my_focus-1"]
    cards = [t for t in tips if t.get("trigger") == "contested_fact"]
    assert len(cards) == 1 and cards[0]["who"] == "Other" and cards[0]["items"][0].startswith("Other: ")
    skips = [(s["id"], s["why"]) for s in timing if s.get("outcome") == "contested_skip"]
    assert ("f-my_focus-1", "who_from_transcript") in skips and not any(w == "pm_own_sheet" for _, w in skips)


def test_a_pm_line_and_a_client_line_at_one_time_go_to_the_one_that_said_it(tmp_path):
    """r4 blocker 2 (19:33:56 had a PM line and a client line): `said` matches the client's line, so the speaker is
    the client; when it matches the PM's own line better, the PM corrected himself and stays the speaker."""
    from test_engine import _feed
    eng, clock, _ = _engine(tmp_path, [[]])
    _feed(eng, clock, "[10:00:05] Me (en): Let me check the board for a second.", 1, 36005.0)
    _feed(eng, clock, "[10:00:05] Other (en): Today in live it is the same, nothing changed.", 2, 36006.0)
    with eng.lock:
        assert eng._contested_who(dict(RAW, who="PM"), "f-my_focus-1") == "Other"
    eng2, clock2, _ = _engine(tmp_path / "b", [[]])
    _feed(eng2, clock2, "[10:00:05] Other (en): Hi, can you hear me?", 1, 36005.0)
    _feed(eng2, clock2, "[10:00:05] Me (en): Sorry, today in live it is the same, my note is old.", 2, 36006.0)
    with eng2.lock:
        assert eng2._is_pm(eng2._contested_who(dict(RAW, who="PM"), "f-my_focus-1"))
        assert eng2._is_pm(eng2._contested_who(dict(RAW, who="PM", t="09:50:00"), "f-my_focus-1"))   # no line near
        # a PM line near and a participant line with no word of `said`: the PM's own line, nothing is contested
        assert eng2._is_pm(eng2._contested_who(dict(RAW, who="PM", said="zzz qqq"), "f-my_focus-1"))


def test_a_participant_disagreeing_with_the_pms_scope_is_no_contested_fact():
    """r4 (Phase 2 scope was contested in 5 of 6 runs): the rule keeps negotiation out, in the code and in the
    shipped rules/diet.yaml alike."""
    from pathlib import Path
    import yaml
    diet = yaml.safe_load((Path(__file__).resolve().parents[3] / "rules" / "diet.yaml").read_text(encoding="utf-8"))
    for rule in (diet["contested"]["model_rule"], C.DEFAULTS["model_rule"]):
        assert "never a participant disagreeing with a position, plan, estimate or scope the PM proposes" in " ".join(rule.split())
    assert diet["contested"]["speaker_window_s"] == C.DEFAULTS["speaker_window_s"]


# ---------- review PB-251 r6 ----------
CLAIM_GIST = "Card issue was fixed December 5 and verified on QA"


def _contested_after_line(tmp_path, gist=CLAIM_GIST):
    from test_engine import _feed
    eng, clock, seen = _engine(tmp_path, [[RAW], [RAW]], gist=gist)
    _feed(eng, clock, "[10:00:05] Other (en): In production it is the same as before, today too.", 1, 36005.0)
    assert eng.contested
    clock["t"] = 36030.0
    return eng, clock, seen


def _no_claim_in(rows, e):
    for t in rows:
        for text in [t.get("gist", ""), t.get("phrase", ""), t.get("detail", "")] + [str(x) for x in t.get("items") or []]:
            assert not C.restates(text, e), (t.get("kind"), t.get("trigger"), text)


def test_the_pms_folder_search_never_says_the_contested_claim(tmp_path):
    """r6 blocker 1: _run_find wrote an answer whose gist was "fixed December 5" (only items and sentences were
    scrubbed). The PM asked for it, so it is shown, with the honest gist."""
    from test_engine import _out
    eng, _, _ = _contested_after_line(tmp_path)
    eng._run_find("find the card issue status", eng.history[-1], {"src": "10:00:30"})
    tips, timing = _out(tmp_path)
    found = [t for t in tips if str(t.get("q", "")).startswith("find: ")]
    assert found and found[-1]["gist"].startswith("🔎 The prepared answer no longer holds: ")
    _no_claim_in(found, eng.contested[0])
    assert any(s.get("outcome") == "contested_gist" and s.get("kind") == "answer" for s in timing)


def test_the_wrap_checkpoint_never_says_the_contested_claim(tmp_path):
    """r6 blocker 2: _run_wrap (timer_checkpoint) wrote its gist with "fixed December 5" (the agenda holds it)."""
    from test_engine import _out
    eng, _, _ = _contested_after_line(tmp_path, gist="🔴 Still open: " + CLAIM_GIST + ". Renewals run on Jan 3.")
    eng._run_wrap(eng.history[-1], {"src": "10:00:30"})
    tips, _ = _out(tmp_path)
    wrap = [t for t in tips if t.get("trigger") == "timer_checkpoint"]
    assert wrap and wrap[-1]["gist"] == "🔴 Renewals run on Jan 3."
    _no_claim_in(wrap, eng.contested[0])


def test_no_card_reaches_the_tips_file_with_the_claim_in_its_gist(tmp_path):
    """r6 root cause: each path opted into the gist check on its own, and two forgot. The tips file writer (the one
    place every card passes) now holds the last check, so a path added later cannot forget it: its card is not
    written (never a second "no longer holds" card, criterion 2) and a timing row counts it; the contested card itself
    and the PM's speech are left as they are."""
    from test_engine import _out
    eng, _, _ = _contested_after_line(tmp_path)
    eng.out_tips.write({"schema_version": 1, "engine": "app", "kind": "tip", "level": "orange", "uid": "x1",
                        "t": "10:00:31", "src": "10:00:31", "gist": "🟠 " + CLAIM_GIST})
    eng.out_tips.write({"schema_version": 1, "engine": "app", "kind": "tip", "level": "orange", "uid": "x2",
                        "t": "10:00:31", "src": "10:00:31", "gist": "🟠 Renewals run on Jan 3",
                        "items": [CLAIM_GIST, "Next update to Mike: tomorrow"]})
    eng.out_tips.write({"schema_version": 1, "engine": "app", "kind": "speech", "uid": "sp1", "t": "10:00:32",
                        "gist": "🟢 " + CLAIM_GIST, "items": [CLAIM_GIST]})
    tips, timing = _out(tmp_path)
    assert not any(t.get("uid") == "x1" for t in tips)
    assert any(s.get("outcome") == "contested_fact" and s.get("late") is True and s.get("uid") == "x1" for s in timing)
    assert [t for t in tips if t.get("uid") == "x2"][-1]["items"] == ["Next update to Mike: tomorrow"]
    assert [t for t in tips if t.get("uid") == "sp1"][-1]["gist"] == "🟢 " + CLAIM_GIST
    cards = [t for t in tips if t.get("trigger") == "contested_fact"]
    assert len(cards) == 1 and cards[0]["gist"].startswith("⚠️ The prepared answer no longer holds: ")


def test_a_wrap_that_is_only_the_claim_is_still_shown_honestly(tmp_path):
    """r6: the checkpoint the PM may have asked for is always shown; with nothing else in its gist it says the
    prepared version does not hold."""
    from test_engine import _out
    eng, _, _ = _contested_after_line(tmp_path)
    eng._run_wrap(eng.history[-1], {"src": "10:00:30"})
    tips, _ = _out(tmp_path)
    wrap = [t for t in tips if t.get("trigger") == "timer_checkpoint"]
    assert wrap and wrap[-1]["gist"] == "The prepared answer no longer holds: card issue fixed on Dec 5, verified on QA"
    _no_claim_in(wrap, eng.contested[0])


def test_an_honest_headline_never_enters_the_found_pool(tmp_path):
    """r6: the folder search's rewritten answer is in self.tips; it found nothing of its own, so the call picture
    never gets it as a search answer the PM could contest again."""
    eng, _, _ = _contested_after_line(tmp_path)
    eng._run_find("find the card issue status", eng.history[-1], {"src": "10:00:30"})
    assert any(C.is_honest(t.get("gist", "")) for t in eng.tips if t.get("kind") == "answer")
    eng.sit_last_line = -1          # a fresh pool
    assert "no longer holds" not in eng._contested_pool()[1]


def test_a_search_answer_nobody_asked_for_is_still_dropped_not_rewritten(tmp_path):
    """r6: the last check in the writer must not turn a held automatic answer into a second "no longer holds" card
    (criterion 2): the source backstop leaves the gist to _answer_held, which drops it before anything is written."""
    eng, _, _ = _contested_after_line(tmp_path)
    out = {"kind": "answer", "gist": "🔎 " + CLAIM_GIST, "q": "is it fixed", "auto": True, "t": "10:00:33"}
    eng._phrase_backstop(out)
    assert out["gist"] == "🔎 " + CLAIM_GIST
    assert eng._answer_held(out, "is it fixed", "proactive", 36033.0) is True

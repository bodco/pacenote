"""PB-251 (rules/diet.yaml > contested): a prepared fact the client contradicts is contested for the rest of the call.
Synthetic call (Mike, Emily), fakes only: a Ukrainian Meeting Sheet fact, English tips, nothing reaches a model."""
import json
from types import SimpleNamespace

from livetips_m0 import contested as C

FACT_UK = "Проблема з карткою сталася вдруге (4 листопада і 4 грудня). Виправлено 5 грудня, перевірено на QA."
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
    assert C.restates("Виправлено 5 грудня, перевірено на QA.", e)
    assert C.restates("We fixed it on 05.12.", e)
    # says the claim does not hold, another date, another subject: kept
    assert not C.restates("The Dec 5 fix did not hold in live", e)
    assert not C.restates("Mike says it is still the same in live", e)
    assert not C.restates("The card incident first happened on Dec 4", e)
    assert not C.restates("Next update to Mike: tomorrow", e)
    # another fact on the claim's date: a name of the honest phrase is no shared word
    assert not C.restates("Mike paid the Phase 2 invoice on Dec 5", e)
    # the claim in Ukrainian, the tip in English: the Sheet's date and a word of the honest phrase
    uk = C.entry(dict(RAW, what="виправлено 5 грудня, перевірено на QA"), FACT_UK)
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


def _engine(tmp_path, contested_rounds):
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
        return json.dumps({"gist": "🎯 Card issue status", "level": "red", "topic": "card issue",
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
    _feed(eng, clock, "[10:00:05] Other (en): Today in the live environment it is the same.", 1, 36005.0)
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
    uk = dict(RAW, what="виправлено 5 грудня, перевірено на QA")
    eng, clock, _ = _engine(tmp_path, [[uk]])
    _feed(eng, clock, "[10:00:05] Other (en): Today in the live environment it is the same.", 1, 36005.0)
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
                     "src": "10:00:11", "at": "10:00:12", "_at": 36012.0})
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


def test_no_sheet_and_no_answers_add_nothing_to_the_call_picture(tmp_path):
    from test_engine import _feed
    eng, clock, seen = _engine(tmp_path, [[]])
    eng._sheet = lambda: None
    _feed(eng, clock, "[10:00:05] Other (en): Hello everyone, Emily joins in a minute.", 1, 36005.0)
    assert seen["sit"] and "PREPARED FACTS" not in seen["sit"][0] and '"contested"' not in eng._situation_system()

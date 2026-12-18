"""PB-119 (SX10): HELP NOW speed. The press to first text is measured (latency_audit help_now p50/p95), a HELP NOW
answer from a prepared answer card comes at once (no model, no search), and a late automatic tip is dropped when the
talk has already moved on from its topic (rules/diet.yaml > moved_on, off by default since review r5)."""
import json
import time

from conftest import FIX
from livetips_m0 import topic_meaning
from livetips_m0.engine import TipRun
from livetips_m0.latency_audit import summarize
from livetips_m0.providers import FakeProvider
from livetips_m0.replay import build_engine
from livetips_m0.transcript import parse_line

CARDS = """## Price is too high
Orbit pays back in 4 months for a team of 20; we can start with a pilot.
Tags: price, objection
Limit: no more than 15% discount
## Northwind Analytics
They need a data team; we work with your engineers from day one.
Tags: competitor
Use when: the client compares us with Northwind
"""

CFG = {"variant": "test", "models": {"classify": "fake-haiku", "tip": "fake-sonnet"}, "cache_ttl": "1h",
       "me_label": "Me", "them_label": "Other", "name_aliases": ["Mike"], "langs": ["en"], "tips_lang": "en",
       "active_rate_seconds": 45, "periodic_classify_s": 999, "situation": False, "speech_card": False,
       "hedge": {"enabled": False}, "deep_lookup": False,
       "budget": {"ledger": "", "call_soft_usd": 1, "call_hard_usd": 2, "monthly_hard_usd": 100}}

SLOW_S = 3.0     # the model and its searches take longer than the whole target


def sos_answer(model, user):
    return json.dumps({"gist": "🆘 Let me check", "level": "red", "phrase": "Let me confirm after the call.",
                       "answered": False})


def engine(tmp_path, sales=True, cards=CARDS, total=0.02, tick=0.0):
    proj = tmp_path / "proj"
    (proj / "pacenote").mkdir(parents=True)
    (proj / "pacenote" / "answer-cards.md").write_text(cards, encoding="utf-8")
    cfg = dict(CFG, budget=dict(CFG["budget"], ledger=str(tmp_path / "spend.json")), project_dir=str(proj))
    if sales:
        cfg["sales"] = {"enabled": True, "method": "bant"}
    clock = {"t": 36000.0}

    def now():                   # review r7: tick > 0 moves the clock on every reading, so timings are not all equal
        clock["t"] += tick
        return clock["t"]
    prov = FakeProvider(sos_answer, ttft=total / 2, total=total)
    eng, _ = build_engine(cfg, FIX / "demo-call.md", tmp_path / "out", now, prov)
    return eng, clock, prov, tmp_path / "out"


def rows(out, name):
    p = out / ("demo-call.app." + name + ".jsonl")
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


def say(eng, raw, n):
    eng.history.append(parse_line(raw, n, "Me"))


def test_help_now_answers_from_a_matching_card_at_once(tmp_path):
    """The card is written before on_request returns, long before the slow model; the model still follows (r7)."""
    eng, clock, prov, out = engine(tmp_path, total=SLOW_S)
    say(eng, "[10:00:00] Other (en): Honestly, is the price not too high for a team our size?", 1)
    t0 = time.monotonic()
    eng.on_request("sos")
    wall = time.monotonic() - t0
    tips = [t for t in rows(out, "tips") if t.get("kind") == "tip"]
    assert len(tips) == 1, "the card answer is written before on_request returns, the model's answer is not there yet"
    card = tips[0]
    assert card["gist"] == "🆘 Price is too high" and card["level"] == "red" and card["uid"]
    assert card["phrase"].startswith("Orbit pays back in 4 months")
    assert card["items"] == ["Limit: no more than 15% discount"]
    assert card["source"] == "Answer card: Price is too high"
    assert wall < 2.0
    span = next(s for s in rows(out, "timing") if s.get("request") == "sos")
    assert span["route"] == "card" and span["outcome"] == "emitted"
    eng.drain(5)
    assert len(prov.calls) == 1, "review r7: the model follows every card"


def test_help_now_without_a_clear_card_goes_to_the_model_and_is_measured(tmp_path):
    eng, clock, prov, out = engine(tmp_path, total=0.02)
    say(eng, "[10:00:00] Other (en): How is the weather in Kyiv this week?", 1)
    eng.on_request("sos")
    eng.drain(5)
    assert len(prov.calls) == 1
    span = next(s for s in rows(out, "timing") if s.get("request") == "sos")
    assert span["route"] == "model" and "first_text_at" in span
    assert [t["gist"] for t in rows(out, "tips") if t.get("kind") == "tip"] == ["🆘 Let me check"]


def test_help_now_card_needs_sales_mode(tmp_path):
    eng, clock, prov, out = engine(tmp_path, sales=False, total=0.02)
    say(eng, "[10:00:00] Other (en): Honestly, is the price not too high for a team our size?", 1)
    eng.on_request("sos")
    eng.drain(5)
    assert len(prov.calls) == 1, "sales off: HELP NOW is unchanged"
    assert next(s for s in rows(out, "timing") if s.get("request") == "sos")["route"] == "model"


def test_loose_card_match_goes_to_the_model(tmp_path):
    """A card that shares only a function word or one stem with the question is not sent without the model."""
    eng, clock, prov, out = engine(tmp_path, cards="## What about the team\nTwelve engineers in two squads.\n"
                                                    "## Security\nWe hold SOC 2 Type II.\n", total=0.02)
    say(eng, "[10:00:00] Other (en): What about the timeline?", 1)
    eng.on_request("sos")
    say(eng, "[10:00:05] Other (en): Which security certificates does your hosting hold?", 2)
    eng.on_request("sos")
    eng.drain(5)
    assert len(prov.calls) == 2
    assert [s["route"] for s in rows(out, "timing") if s.get("request") == "sos"] == ["model", "model"]


def test_card_only_for_the_latest_line_of_the_other_side(tmp_path):
    """Review r1: an older question the PM already answered, or a newer one without a "?", gets no card."""
    eng, clock, prov, out = engine(tmp_path, total=0.02)
    say(eng, "[10:00:00] Other (en): Honestly, is the price not too high for a team our size?", 1)
    say(eng, "[10:00:05] Me (en): It pays back in four months for a team of twenty.", 2)
    say(eng, "[10:00:10] Other (en): how long does the rollout take for our two offices", 3)
    eng.on_request("sos")
    say(eng, "[10:00:15] Me (en): The price is not too high for a team your size.", 4)
    eng.on_request("sos")
    eng.drain(5)
    assert [s["route"] for s in rows(out, "timing") if s.get("request") == "sos"] == ["model", "model"]
    assert len(prov.calls) == 2


def test_pm_own_matching_statement_gets_no_card(tmp_path):
    """Review r1: with no question of the other side, _open_question falls back to the last line, here the PM's."""
    eng, clock, prov, out = engine(tmp_path, total=0.02)
    say(eng, "[10:00:00] Me (en): Honestly, the price is not too high for a team your size.", 1)
    eng.on_request("sos")
    eng.drain(5)
    assert [s["route"] for s in rows(out, "timing") if s.get("request") == "sos"] == ["model"]


def test_card_without_tags_needs_its_whole_title(tmp_path):
    cards = "## Data residency\nAll your data stays in the EU region.\n"
    eng, clock, prov, out = engine(tmp_path, cards=cards, total=0.02)
    say(eng, "[10:00:00] Other (en): Where is the data residency for our account?", 1)
    eng.on_request("sos")
    say(eng, "[10:00:05] Other (en): Where is the data of our account stored?", 2)
    eng.on_request("sos")
    eng.drain(5)
    assert sorted(s["route"] for s in rows(out, "timing") if s.get("request") == "sos") == ["card", "model", "update"]
    assert len(prov.calls) == 2, "the model follows the card (review r7), the second line goes to the model"


def test_card_question_without_its_mark_still_gets_the_card(tmp_path):
    eng, clock, prov, out = engine(tmp_path)
    say(eng, "[10:00:00] Other (en): So is the price not too high for a team our size", 1)
    say(eng, "[10:00:02] Other (en): Mm.", 2)
    eng.on_request("sos")
    assert [s["route"] for s in rows(out, "timing") if s.get("request") == "sos"] == ["card"]
    eng.drain(1)


def test_title_words_alone_are_no_card_match(tmp_path):
    """Review r1: "too high a risk" shares only title words with "Price is too high", no tag: the model answers."""
    eng, clock, prov, out = engine(tmp_path, total=0.02)
    say(eng, "[10:00:00] Other (en): Is it too high a risk to move all our data at once?", 1)
    eng.on_request("sos")
    eng.drain(5)
    assert [s["route"] for s in rows(out, "timing") if s.get("request") == "sos"] == ["model"]


def test_help_now_card_in_coach_mode_addresses_the_seller(tmp_path):
    eng, clock, prov, out = engine(tmp_path)
    eng.sales.observed = True
    say(eng, "[10:00:00] Other (en): Honestly, is the price not too high for a team our size?", 1)
    eng.on_request("sos")
    card = next(t for t in rows(out, "tips") if t.get("kind") == "tip")
    assert card["gist"] == "🆘 Seller: Price is too high" and card["to"] == "seller"
    eng.drain(5)


def test_second_press_on_the_same_question_goes_to_the_model(tmp_path):
    eng, clock, prov, out = engine(tmp_path, total=0.02)
    say(eng, "[10:00:00] Other (en): Honestly, is the price not too high for a team our size?", 1)
    eng.on_request("sos")
    eng.on_request("sos")
    eng.drain(5)
    assert sorted(s["route"] for s in rows(out, "timing") if s.get("request") == "sos") == ["card", "model", "update"]
    assert len(prov.calls) == 2, "the model follows the card, and the second press goes to the model"


def test_help_now_card_can_be_switched_off(tmp_path):
    eng, clock, prov, out = engine(tmp_path, total=0.02)
    eng.sales.rules = dict(eng.sales.rules, help_now_card={"enabled": False})
    say(eng, "[10:00:00] Other (en): Honestly, is the price not too high for a team our size?", 1)
    eng.on_request("sos")
    eng.drain(5)
    assert len(prov.calls) == 1


def test_help_now_card_in_ukrainian_window(tmp_path):
    eng, clock, prov, out = engine(tmp_path)
    eng.cfg["tips_lang"] = "uk"
    say(eng, "[10:00:00] Other (en): The client compares Northwind Analytics with you, a competitor?", 1)
    eng.on_request("sos")
    card = next(t for t in rows(out, "tips") if t.get("kind") == "tip")
    assert card["gist"] == "🆘 Northwind Analytics" and card["source"] == "Картка відповіді: Northwind Analytics"
    eng.drain(5)


MORE_CARDS = """## Ціна зависока
Окупається за 4 місяці для команди з 20 людей.
Tags: ціна, дорого
Limit: знижка не більше 15%
## Competitors overview
We compare well on setup time.
Tags: competitor
## Безпека
Ми маємо SOC 2 Type II.
Tags: безпека
## Integration
Our API connects in a day.
Tags: integration
## Old competitor card
We used to lose here.
Tags: competitor
## Cheaper alternatives
We cost more and include onboarding.
Type: competitor
## Акме
Ми швидші і з навчанням.
Tags: конкурент
## Acme Cloud
They are cheaper per seat; we include onboarding.
Tags: competitor
They win: lower list price
We win: onboarding included
Trap: ask how long their last rollout took
"""


def test_review_r3_real_questions_get_their_card():
    """Review r3: real wording of a call, not the card's own words: a competitor's name, Ukrainian word forms."""
    from livetips_m0.engine import help_now_card
    from livetips_m0.sales import parse_cards
    cards = parse_cards(CARDS + MORE_CARDS)
    for q, title in [("Why should we pick you over Northwind Analytics?", "Northwind Analytics"),
                     ("Is Northwind Analytics cheaper than you?", "Northwind Analytics"),
                     ("What about Northwind?", "Northwind Analytics"),
                     ("Чому ціна така висока?", "Ціна зависока"),
                     ("Яка ціна за 20 місць?", "Ціна зависока"),
                     ("Чи можна знижку на ціну?", "Ціна зависока"),
                     ("Як щодо безпеки даних?", "Безпека"),
                     ("What is your pricing?", "Price is too high"),
                     ("How does Acme compare with you?", "Acme Cloud"),
                     ("Ok. So Acme is cheaper, why you?", "Acme Cloud"),
                     ("Чим ви кращі за Акме?", "Акме")]:
        assert (help_now_card(q, cards) or {}).get("title") == title, q


def test_review_r3_near_misses_get_no_card():
    """Words match whole: a 5-letter start ("North", "integrity") or a 3-letter Cyrillic start is no hit, and a tag
    that names a kind of card ("competitor") or the first word of "Competitors overview" is no subject."""
    from livetips_m0.engine import help_now_card
    from livetips_m0.sales import parse_cards
    cards = parse_cards(CARDS + MORE_CARDS)
    for q in ["Do you host in North America?", "Who are your competitors?", "Is the integrity of our data guaranteed?",
              "Це безкоштовно?", "Ми цінуємо ваш час, що далі?", "Is it too high a risk to move all our data at once?",
              "Is it old?", "Is there a cheaper plan?", "Old setups, do you migrate them?",
              "Thanks. Old setups are a pain, do you migrate them?"]:
        assert help_now_card(q, cards) is None, q


def test_review_r3_competitor_question_gets_the_card_at_once(tmp_path):
    """Review r3: before, "Is Northwind Analytics cheaper than you?" shared too few words with the card and went to the model."""
    eng, clock, prov, out = engine(tmp_path)
    say(eng, "[10:00:00] Other (en): Is Northwind Analytics cheaper than you?", 1)
    eng.on_request("sos")
    assert [s["route"] for s in rows(out, "timing") if s.get("request") == "sos"][:1] == ["card"]
    eng.drain(5)


def test_ukrainian_question_gets_the_ukrainian_card(tmp_path):
    eng, clock, prov, out = engine(tmp_path, cards=MORE_CARDS)
    eng.cfg["tips_lang"] = "uk"
    say(eng, "[10:00:00] Other (uk): Чому ціна така висока?", 1)
    eng.on_request("sos")
    card = next(t for t in rows(out, "tips") if t.get("kind") == "tip")
    assert card["gist"] == "🆘 Ціна зависока" and card["items"] == ["Межа: знижка не більше 15%"]
    assert card["source"] == "Картка відповіді: Ціна зависока"
    eng.drain(5)          # review r6, r7: the model still answers after the card
    assert len(prov.calls) == 1


def test_competitor_card_shows_all_its_battlecard_lines(tmp_path):
    eng, clock, prov, out = engine(tmp_path, cards=MORE_CARDS)
    say(eng, "[10:00:00] Other (en): Is Acme Cloud cheaper than you?", 1)
    eng.on_request("sos")
    card = next(t for t in rows(out, "tips") if t.get("kind") == "tip")
    assert card["items"] == ["We win: onboarding included", "They win: lower list price",
                             "Ask: ask how long their last rollout took"]
    eng.drain(5)


def test_latency_audit_help_now_p50_p95_per_route():
    rows_ = [{"request": "sos", "route": "card", "available_at": 10.0, "first_text_at": 10.0 + d, "emit_at": 10.0 + d}
             for d in (0.01, 0.02, 0.05, 0.1)]
    rows_ += [{"request": "sos", "route": "model", "available_at": 20.0, "first_text_at": 24.0, "emit_at": 24.0},
              {"request": "sos", "available_at": 86399.0, "emit_at": 1.0},           # an older row: no route, over midnight
              {"request": "ask", "available_at": 1.0, "emit_at": 9.0},              # a typed question is not HELP NOW
              {"seg_end": 1, "emit_at": 3, "tip_start": 2}]
    hn = summarize(rows_)["help_now"]
    assert hn["all"]["n"] == 6 and hn["card"]["n"] == 4 and hn["model"]["n"] == 1
    assert hn["card"]["p50_s"] == 0.04 and hn["card"]["p95_s"] < 0.1
    assert hn["model"]["p95_s"] == 4.0
    assert hn["card_target_s"] == 2.0 and hn["card_target_met"] is True
    assert summarize([])["help_now"]["card_target_met"] is None


def unrelated(texts):
    """PB-139: a fake embedder whose vectors share nothing, so the word rule alone decides (no real port is used)."""
    return [[1.0 if i == j else 0.0 for j in range(len(texts))] for i in range(len(texts))]


def moved_on_engine(tmp_path):
    cfg = dict(CFG, budget=dict(CFG["budget"], ledger=str(tmp_path / "s.json")))
    clock = {"t": 36000.0}
    eng, _ = build_engine(cfg, FIX / "demo-call.md", tmp_path / "o", lambda: clock["t"],
                          FakeProvider(sos_answer))
    eng.moved_on = dict(eng.moved_on, enabled=True)    # review r5: off in rules/diet.yaml; these tests try it on
    # PB-139: the meaning check sees no same subject here (built here, not taken from the shipped meaning.enabled)
    eng.topic_meaning = topic_meaning.MeaningCheck({}, embedder=unrelated)
    q = parse_line("[10:00:00] Other (en): We need the export to work with the billing system.", 1, "Me")
    eng.history.append(q)
    return eng, clock, q


def run_of(q, trigger="add_fact", obj=None, span=None):
    r = TipRun(q, trigger, dict(span or {}), None, "a1-1")
    r.obj = obj or {"gist": "Billing export ships in 2.4", "level": "orange", "topic": "billing export"}
    return r


LATE = 36028.0      # 28 s after the line: past stale_after_s, so only a red tip or a co-driver card is still shown
CODRIVER = "question_any"


def test_late_tip_dropped_when_the_talk_moved_on(tmp_path):
    eng, clock, q = moved_on_engine(tmp_path)
    say(eng, "[10:00:05] Other (en): Yeah.", 2)
    say(eng, "[10:00:07] Other (en): Who joins the team in January?", 3)
    say(eng, "[10:00:09] Me (en): Sure, we plan two new engineers in January.", 4)
    clock["t"] = LATE
    assert eng._moved_on(run_of(q, CODRIVER), run_of(q).obj) is None, "one real line of the other side is not enough"
    say(eng, "[10:00:10] Other (en): Let us talk about the hiring plan for next quarter.", 5)
    clock["t"] = 36019.0
    assert eng._moved_on(run_of(q, CODRIVER), run_of(q).obj) is None, "on time: never dropped for the topic"
    clock["t"] = LATE
    assert eng._moved_on(run_of(q, CODRIVER), run_of(q).obj) == "topic_moved_on"
    assert eng._tip_stale(run_of(q, CODRIVER)) == "stale_topic_moved_on"
    kept = run_of(q, CODRIVER)
    kept.kept = True
    assert eng._tip_stale(kept) is None, "a gist already on screen stays"
    eng.moved_on = dict(eng.moved_on, enabled=False)
    assert eng._tip_stale(run_of(q, CODRIVER)) is None, "switched off in rules/diet.yaml"
    eng.moved_on = dict(eng.moved_on, enabled=True)
    warn = run_of(q, "new_requirement", {"gist": "New requirement", "level": "red", "topic": "billing export"})
    assert eng._tip_stale(warn) is None, "a warning is never dropped for the topic"


PROBES = [("en", "We need the export to work with the billing system.",
           ["What file format do you support, CSV or XML?", "Do you mean the SAP integration?"],
           {"gist": "Billing export ships in 2.4", "level": "orange", "topic": "billing export"}),
          ("en", "The pricing looks steep to us.",
           ["What does a seat cost per year?", "Is there a discount for annual billing?"],
           {"gist": "Pilot pays back in 4 months", "level": "orange", "topic": "pricing"}),
          ("uk", "Ціна для нас зависока.",
           ["Яку ціну ви дасте на 20 місць?", "Нам треба вкластися в бюджет."],
           {"gist": "Пілот окупається за 4 місяці", "level": "orange", "topic": "ціна"})]


def talk(eng, lang, first, later):
    q = parse_line("[10:00:00] Other ({}): {}".format(lang, first), 9, "Me")
    eng.history[:] = [q]
    for n, text in enumerate(later):
        say(eng, "[10:00:{:02d}] Other ({}): {}".format(4 + 4 * n, lang, text), 10 + n)
    return q


def test_tip_inside_stale_after_s_is_never_moved_on(tmp_path):
    """Review r2 blocker 1: at 15 s a tip is on time (the card's late flag says so too) and main shows it. With
    late_after_s 10 these probes were dropped; a lower late_after_s in a config is raised to stale_after_s."""
    for i, (lang, first, later, obj) in enumerate(PROBES):
        for late_after_s in (10, 20):
            eng, clock, _ = moved_on_engine(tmp_path / "{}-{}".format(i, late_after_s))
            eng.moved_on = dict(eng.moved_on, late_after_s=late_after_s)
            q = talk(eng, lang, first, later)
            clock["t"] = 36015.0
            assert eng._tip_stale(run_of(q, "add_fact", dict(obj))) is None, (first, late_after_s)


def test_direct_question_to_the_pm_is_kept_inside_the_window(tmp_path):
    eng, clock, q = moved_on_engine(tmp_path)
    say(eng, "[10:00:04] Other (en): Who joins the team in January?", 2)
    say(eng, "[10:00:08] Other (en): How many engineers and designers are in the hiring plan?", 3)
    clock["t"] = 36015.0
    assert eng._tip_stale(run_of(q, "direct_question", None, {"to_pm": True})) is None
    assert eng._tip_stale(run_of(q)) is None, "an add_fact tip at 15 s is on time too"
    red = {"gist": "Billing export ships in 2.4", "level": "red", "topic": "billing export"}
    clock["t"] = 36030.0
    assert eng._tip_stale(run_of(q, "direct_question", dict(red), {"to_pm": True})) is None, \
        "review r4: new words but nobody said the subject changed: kept, as main"
    say(eng, "[10:00:12] Other (en): On another note, who signs the contract on your side?", 4)
    assert eng._tip_stale(run_of(q, "direct_question", dict(red), {"to_pm": True})) == "stale_topic_moved_on", \
        "past stale_after_s a late red answer is judged"


def test_ukrainian_word_forms_keep_a_late_tip_on_its_topic(tmp_path):
    """Review r2 blocker 1: "ціна" and "ціну" are one word; a late red answer on the price stays (main shows it)."""
    eng, clock, _ = moved_on_engine(tmp_path)
    q = talk(eng, "uk", "Ціна для нас зависока, яка ваша ціна?",
             ["Яку ціну ви дасте на 20 місць?", "Хто у вас підписує договір?"])
    clock["t"] = 36030.0
    red = {"gist": "Ціна: 4 місяці окупності", "level": "red", "topic": "ціна ліцензії"}
    assert eng._tip_stale(run_of(q, "direct_question", dict(red), {"to_pm": True})) is None
    budget = {"gist": "Бюджет пілоту", "level": "orange", "topic": "бюджет"}
    eng2, clock2, _ = moved_on_engine(tmp_path / "b")
    q2 = talk(eng2, "uk", "Нам треба вкластися в бюджет.",
              ["Якого бюджету вам вистачить на рік?", "Хто у вас підписує договір?"])
    clock2["t"] = 36030.0
    assert eng2._tip_stale(run_of(q2, CODRIVER, dict(budget))) is None
    eng3, clock3, _ = moved_on_engine(tmp_path / "c")
    q3 = talk(eng3, "uk", "Нам треба вкластися в бюджет.",
              ["Хто у вас підписує договір?", "Коли ви плануєте старт команди?"])
    clock3["t"] = 36030.0
    assert eng3._tip_stale(run_of(q3, CODRIVER, dict(budget))) is None, "review r4: no shift phrase: kept"
    q3 = talk(eng3, "uk", "Нам треба вкластися в бюджет.",
              ["Перейдемо до договору: хто у вас його підписує?", "Коли ви плануєте старт команди?"])
    assert eng3._tip_stale(run_of(q3, CODRIVER, dict(budget))) == "stale_topic_moved_on", \
        "another topic in Ukrainian still moves the talk on"


def test_follow_up_with_other_words_is_not_moved_on(tmp_path):
    """Review r1 probe 3: "it" and "those" continue the billing export; both tips were shown before PB-119."""
    red = {"gist": "Billing export ships in 2.4", "level": "red", "topic": "billing export"}
    for trigger, span, obj in ((CODRIVER, {}, None), ("direct_question", {"to_pm": True}, red)):
        eng, clock, q = moved_on_engine(tmp_path / trigger)
        say(eng, "[10:00:04] Other (en): And does it handle invoices from last year too?", 2)
        say(eng, "[10:00:08] Other (en): We have about ten thousand of those.", 3)
        clock["t"] = LATE
        assert eng._tip_stale(run_of(q, trigger, obj and dict(obj), span)) is None, trigger


def test_pm_lines_and_statements_do_not_move_the_talk_on(tmp_path):
    eng, clock, q = moved_on_engine(tmp_path)
    say(eng, "[10:00:04] Me (en): Who joins the team in January, Emily?", 2)
    say(eng, "[10:00:06] Me (en): How many engineers are in the hiring plan?", 3)
    say(eng, "[10:00:08] Other (en): Let us talk about the hiring plan for next quarter.", 4)
    say(eng, "[10:00:09] Other (en): Our office moves in March.", 5)
    clock["t"] = LATE
    assert eng._tip_stale(run_of(q, CODRIVER)) is None, "only the PM asked; the other side made statements"


def test_pm_line_still_on_the_topic_keeps_the_tip(tmp_path):
    """Advisor r1: only the other side's lines are counted, but a PM line on the topic still keeps the tip."""
    eng, clock, q = moved_on_engine(tmp_path)
    say(eng, "[10:00:04] Other (en): Who joins the team in January?", 2)
    say(eng, "[10:00:06] Me (en): Before that, the billing export ships in March.", 3)
    say(eng, "[10:00:08] Other (en): How many engineers are in the hiring plan?", 4)
    clock["t"] = LATE
    assert eng._tip_stale(run_of(q, CODRIVER)) is None


def test_late_red_answer_dropped_when_moved_on_but_kept_on_topic(tmp_path):
    """Before PB-119 a late red tip (up to 2 x stale_after_s) was shown late even when the talk had left it."""
    eng, clock, q = moved_on_engine(tmp_path)
    say(eng, "[10:00:06] Other (en): Let us talk about the hiring plan for next quarter.", 2)
    say(eng, "[10:00:12] Other (en): Who joins the team in January?", 3)
    clock["t"] = 36030.0
    red = {"gist": "Billing export ships in 2.4", "level": "red", "topic": "billing export"}
    assert eng._tip_stale(run_of(q, "direct_question", dict(red), {"to_pm": True})) == "stale_topic_moved_on"
    eng2, clock2, q2 = moved_on_engine(tmp_path / "b")
    say(eng2, "[10:00:06] Other (en): And the billing numbers, do they match?", 2)
    say(eng2, "[10:00:12] Other (en): Who checks them on your side?", 3)
    clock2["t"] = 36030.0
    assert eng2._tip_stale(run_of(q2, "direct_question", dict(red), {"to_pm": True})) is None, "still on the topic: shown late"


def test_streamed_gist_of_a_moved_on_tip_is_not_shown(tmp_path):
    eng, clock, q = moved_on_engine(tmp_path)
    say(eng, "[10:00:06] Other (en): Let us talk about the hiring plan for next quarter.", 2)
    say(eng, "[10:00:09] Other (en): Who joins the team in January?", 3)
    clock["t"] = LATE
    r = run_of(q, CODRIVER)
    eng._early_gist(r, '{"gist": "Billing export ships in 2.4", "level": "orange", "topic": "billing export", ')
    assert r.shown is None, "decided against: no early card, the full tip is judged (and dropped) later"
    on_time = run_of(q, CODRIVER)
    clock["t"] = 36005.0
    eng.history[:] = eng.history[:1]
    eng._early_gist(on_time, '{"gist": "Billing export ships in 2.4", "level": "orange", "topic": "billing export", ')
    assert on_time.shown is True


def test_moved_on_tip_through_the_tip_run_to_its_timing_row(tmp_path):
    """Review r2: end to end. A co-driver card asked at 10 s comes back at 28 s, after the talk left its topic: no tip
    in the tips file, a timing row stale_topic_moved_on. The same run with the rule off shows the tip (as main)."""
    for enabled in (True, False):
        cfg = dict(CFG, budget=dict(CFG["budget"], ledger=str(tmp_path / "s{}.json".format(enabled))),
                   stream_gist=False)
        clock = {"t": 36010.0}

        def tip(model, user):
            clock["t"] = LATE          # the model took 18 s
            return json.dumps({"gist": "Billing export ships in 2.4", "level": "orange", "topic": "billing export",
                               "phrase": "The billing export ships in 2.4."})
        out = tmp_path / "o{}".format(enabled)
        eng, _ = build_engine(cfg, FIX / "demo-call.md", out, lambda: clock["t"], FakeProvider(tip))
        eng.moved_on = dict(eng.moved_on, enabled=enabled)
        eng.topic_meaning = topic_meaning.MeaningCheck({}, embedder=unrelated)
        q = parse_line("[10:00:00] Other (en): We need the export to work with the billing system.", 1, "Me")
        eng.history.append(q)
        say(eng, "[10:00:06] Other (en): Let us talk about the hiring plan for next quarter.", 2)
        say(eng, "[10:00:09] Other (en): Who joins the team in January?", 3)
        eng._run_tip(q, CODRIVER, {"line_id": 1, "src": "10:00:00"})
        timing, tips = rows(out, "timing"), rows(out, "tips")
        if enabled:
            assert timing[-1]["outcome"] == "stale_topic_moved_on" and not tips, timing[-1]
        else:
            assert timing[-1].get("outcome") != "stale_topic_moved_on" and tips, timing[-1]


def test_review_r4_probes_late_are_kept(tmp_path):
    """Review r3 blocker 1: at 28 and 30 s, past stale_after_s, the same subject in other words ("What does a seat
    cost per year?" after "pricing", "What file format..." after the billing export) was dropped for a co-driver card
    and a red answer; main shows them. Nobody said the subject changed, so they are kept."""
    for i, (lang, first, later, obj) in enumerate(PROBES):
        for t in (36028.0, 36030.0):
            for trigger, span, level in ((CODRIVER, {}, "orange"), ("direct_question", {"to_pm": True}, "red")):
                eng, clock, _ = moved_on_engine(tmp_path / "{}-{}-{}".format(i, int(t), trigger))
                q = talk(eng, lang, first, later)
                clock["t"] = t
                assert eng._tip_stale(run_of(q, trigger, dict(obj, level=level), span)) is None, (first, t, trigger)


def test_review_r4_shift_phrase_on_the_same_topic_keeps_the_tip(tmp_path):
    """A shift phrase alone is not enough: a later line still on the tip's topic keeps it, and the list is in the
    config (rules/diet.yaml > moved_on > shift)."""
    eng, clock, q = moved_on_engine(tmp_path)
    say(eng, "[10:00:04] Other (en): Moving on, how fast is the billing export?", 2)
    say(eng, "[10:00:08] Other (en): Who joins the team in January?", 3)
    clock["t"] = LATE
    assert eng._tip_stale(run_of(q, CODRIVER)) is None
    eng2, clock2, q2 = moved_on_engine(tmp_path / "b")
    say(eng2, "[10:00:04] Other (en): Moving on, who joins the team in January?", 2)
    say(eng2, "[10:00:08] Other (en): How many engineers are in the hiring plan?", 3)
    clock2["t"] = LATE
    assert eng2._tip_stale(run_of(q2, CODRIVER)) == "stale_topic_moved_on"
    eng2.moved_on = dict(eng2.moved_on, shift=["let us talk about"])
    assert eng2._tip_stale(run_of(q2, CODRIVER)) is None, "the phrase list comes from the config"


def test_review_r4_ukrainian_word_pairs():
    """Review r3 blocker 2: a 3-letter start matched "план" and "плата"; now the stems without an ending are compared."""
    from livetips_m0.engine import _card_word
    for a, b in [("ціна", "ціну"), ("ціна", "ціною"), ("безпека", "безпеки"), ("бюджет", "бюджету"),
                 ("знижка", "знижку")]:
        assert _card_word(a, b) and _card_word(b, a), (a, b)
    for a, b in [("план", "плата"), ("кошти", "кошик"), ("ціна", "цінний"), ("ціна", "цінуємо"),
                 ("безпека", "безкоштовно")]:
        assert not _card_word(a, b) and not _card_word(b, a), (a, b)


def test_review_r4_short_ukrainian_word_gets_no_wrong_card(tmp_path):
    """"Яка плата за підтримку?" got the card "План впровадження" with no model call; now the model answers."""
    cards = "## План впровадження\nЗапуск за 2 тижні.\nTags: план\n"
    eng, clock, prov, out = engine(tmp_path, cards=cards)
    say(eng, "[10:00:00] Other (uk): Яка плата за підтримку?", 1)
    eng.on_request("sos")
    eng.drain(5)
    assert [s.get("route") for s in rows(out, "timing") if s.get("request") == "sos"] == ["model"]
    eng2, clock2, prov2, out2 = engine(tmp_path / "b", cards=cards)
    say(eng2, "[10:00:00] Other (uk): Який у вас план запуску?", 1)
    eng2.on_request("sos")
    assert [s["route"] for s in rows(out2, "timing") if s.get("request") == "sos"] == ["card"]
    eng2.drain(1)


def test_review_r4_another_question_on_the_same_subject_keeps_the_tip(tmp_path):
    """"Another question: what does a seat cost per year?" after a price tip is still the price: no shift phrase."""
    for i, (lang, first, later, obj) in enumerate(PROBES):
        pre = "Наступне питання: " if lang == "uk" else "Another question: "
        for trigger, span, level in ((CODRIVER, {}, "orange"), ("direct_question", {"to_pm": True}, "red")):
            eng, clock, _ = moved_on_engine(tmp_path / "{}-{}".format(i, trigger))
            q = talk(eng, lang, first, [pre + later[0]] + later[1:])
            clock["t"] = 36030.0
            assert eng._tip_stale(run_of(q, trigger, dict(obj, level=level), span)) is None, (first, trigger)


R5_PROBES = [("en", "The pricing looks steep to us.",
              ["Let us talk about money. What does a seat cost per year?", "Is there a discount for annual plans?"],
              {"gist": "Pilot pays back in 4 months", "topic": "pricing"}),
             ("uk", "Ціна для нас зависока.",
              ["Давайте поговоримо про гроші. Скільки коштує місце на рік?", "Чи є знижка за річну оплату?"],
              {"gist": "Пілот окупається за 4 місяці", "topic": "ціна"}),
             ("en", "We need the export to work with the billing system.",
              ["We are not moving on yet. Who can answer?", "When does it ship?"],
              {"gist": "Billing export ships in 2.4", "topic": "billing export"})]


def test_review_r5_moved_on_is_off_in_the_shipped_rules(tmp_path):
    """Review r4 blocker: a shift phrase that names the same subject in other words ("money" after "pricing") dropped
    the late tip. Word overlap cannot see it, so the shipped rules turn the rule off: every probe is kept, as main."""
    from livetips_m0.rules import Rules
    assert Rules().diet["moved_on"]["enabled"] is False
    for i, (lang, first, later, obj) in enumerate(R5_PROBES):
        for trigger, span, level in ((CODRIVER, {}, "orange"), ("direct_question", {"to_pm": True}, "red")):
            cfg = dict(CFG, budget=dict(CFG["budget"], ledger=str(tmp_path / "s{}{}.json".format(i, trigger))))
            clock = {"t": 36000.0}
            eng, _ = build_engine(cfg, FIX / "demo-call.md", tmp_path / "o{}{}".format(i, trigger),
                                  lambda: clock["t"], FakeProvider(sos_answer))
            assert eng.moved_on["enabled"] is False
            q = talk(eng, lang, first, later)
            clock["t"] = LATE
            assert eng._tip_stale(run_of(q, trigger, dict(obj, level=level), span)) is None, (first, trigger)


def test_review_r5_negated_shift_does_not_move_the_talk_on(tmp_path):
    """With the rule on, "We are not moving on yet" is not a shift; "No, let's move on" still is."""
    lang, first, later, obj = R5_PROBES[2]
    eng, clock, _ = moved_on_engine(tmp_path)
    q = talk(eng, lang, first, later)
    clock["t"] = LATE
    assert eng._tip_stale(run_of(q, CODRIVER, dict(obj, level="orange"))) is None
    eng2, clock2, _ = moved_on_engine(tmp_path / "b")
    q2 = talk(eng2, "en", first, ["No, let's move on. Who joins the team in January?", "When does the hiring start?"])
    clock2["t"] = LATE
    assert eng2._tip_stale(run_of(q2, CODRIVER, dict(obj, level="orange"))) == "stale_topic_moved_on"
    eng3, clock3, _ = moved_on_engine(tmp_path / "c")
    q3 = talk(eng3, "uk", "Нам треба вкластися в бюджет.",
              ["Ми ще не перейдемо до договору. Хто його рахує?", "Коли ви плануєте старт команди?"])
    clock3["t"] = LATE
    assert eng3._tip_stale(run_of(q3, CODRIVER, {"gist": "Бюджет", "level": "orange", "topic": "бюджет"})) is None


def test_review_r5_card_row_has_its_first_text_time(tmp_path):
    """The timing row of a card answer, written by the real card path, carries route and first_text_at for the audit."""
    eng, clock, prov, out = engine(tmp_path)
    say(eng, "[10:00:00] Other (en): Honestly, is the price not too high for a team our size?", 1)
    eng.on_request("sos")
    span = next(s for s in rows(out, "timing") if s.get("request") == "sos")
    assert span["route"] == "card" and span["first_text_at"] >= span["available_at"]
    hn = summarize(rows(out, "timing"))["help_now"]
    assert hn["card"]["n"] == 1 and hn["card_target_met"] is True
    eng.drain(5)


def test_review_r5_card_answers_when_the_budget_is_out(tmp_path):
    """A card costs nothing: the API limit does not stop it. Without a card the limit still stops the model call."""
    eng, clock, prov, out = engine(tmp_path, total=0.02)
    eng.budget.state = lambda: "hard"
    say(eng, "[10:00:00] Other (en): Honestly, is the price not too high for a team our size?", 1)
    eng.on_request("sos")
    assert [s.get("route") for s in rows(out, "timing") if s.get("request") == "sos"] == ["card"]
    say(eng, "[10:00:05] Other (en): How is the weather in Kyiv this week?", 2)
    eng.on_request("sos")
    eng.drain(5)
    assert prov.calls == [], "no card: the budget stop is kept before the model"
    assert len([s for s in rows(out, "timing") if s.get("request") == "sos"]) == 1


def answered_sos(model, user):
    return json.dumps({"gist": "🆘 The pricing page is in English and Ukrainian", "level": "red",
                       "phrase": "Yes, the pricing page is in English, and we have it in Ukrainian too.", "answered": True})


def test_review_r6_off_intent_single_tag_hit_shows_the_card_then_the_model_answer(tmp_path):
    """Owner 28.11 (option b): "pricing" is the price card's one tag, but the question is about the page's language.
    The card comes at once, the model still answers, and its answer takes the card's place (same uid) marked updated."""
    from livetips_m0.engine import help_now_card
    from livetips_m0.sales import parse_cards
    q = "Is your pricing page in English?"
    assert help_now_card(q, parse_cards(CARDS))["title"] == "Price is too high"
    eng, clock, prov, out = engine(tmp_path, total=0.02)
    prov.responder = answered_sos
    say(eng, "[10:00:00] Other (en): " + q, 1)
    eng.on_request("sos")
    first = [t for t in rows(out, "tips") if t.get("kind") == "tip"]
    assert first[0]["source"] == "Answer card: Price is too high" and first[0]["uid"]
    assert "updated" not in first[0]
    eng.drain(5)
    assert len(prov.calls) == 1, "the model answers as on main"
    tips = [t for t in rows(out, "tips") if t.get("kind") in ("tip", "retract")]
    assert len(tips) == 2 and tips[1]["kind"] == "tip", "no retract of the card: the answer replaces it by uid"
    upd = tips[1]
    assert upd["uid"] == first[0]["uid"] and upd["updated"] is True
    assert upd["gist"] == "🆘 The pricing page is in English and Ukrainian"
    assert [t for t in eng.tips if t.get("uid") == upd["uid"]] == [upd]
    spans = [s for s in rows(out, "timing") if s.get("request") == "sos"]
    assert [s["route"] for s in spans] == ["card", "update"]
    assert "card" not in spans[1] and spans[1]["card_uid"] == upd["uid"]
    hn = summarize(rows(out, "timing"))["help_now"]
    assert hn["all"]["n"] == 1 and hn["card"]["n"] == 1 and hn["update"]["n"] == 1 and hn["model"]["n"] == 0


def test_review_r6_model_with_nothing_keeps_the_card(tmp_path):
    """After a card, a model answer that answers nothing (or an error) does not replace the card."""
    eng, clock, prov, out = engine(tmp_path, total=0.02)       # sos_answer: "answered": false
    say(eng, "[10:00:00] Other (en): Is your pricing page in English?", 1)
    eng.on_request("sos")
    eng.drain(5)
    assert len(prov.calls) == 1
    tips = [t for t in rows(out, "tips") if t.get("kind") in ("tip", "retract")]
    assert [t["source"] for t in tips] == ["Answer card: Price is too high"]
    assert [s["outcome"] for s in rows(out, "timing") if s.get("request") == "sos"] == ["emitted", "card_kept"]


def test_review_r6_kept_card_still_starts_the_deeper_search(tmp_path):
    """As on main, a HELP NOW the model could not answer starts the deeper search; after a card it starts too, and the
    card is not covered by "No ready answer"."""
    eng, clock, prov, out = engine(tmp_path, total=0.02)       # sos_answer: "answered": false
    eng.cfg["deep_lookup"] = True
    eng._lookup_ok = lambda: True
    started = []
    eng._start_deep = lambda q, kind, **kw: started.append((q, kind))
    say(eng, "[10:00:00] Other (en): Is your pricing page in English?", 1)
    eng.on_request("sos")
    eng.drain(5)
    assert started == [("Is your pricing page in English?", "sos")]
    assert [t["source"] for t in rows(out, "tips") if t.get("kind") == "tip"] == ["Answer card: Price is too high"]
    assert [s.get("deep") for s in rows(out, "timing") if s.get("outcome") == "card_kept"] == [True]


def test_review_r6_single_tag_card_alone_when_the_budget_is_out(tmp_path):
    eng, clock, prov, out = engine(tmp_path, total=0.02)
    eng.budget.state = lambda: "hard"
    say(eng, "[10:00:00] Other (en): Is your pricing page in English?", 1)
    eng.on_request("sos")
    eng.drain(5)
    assert prov.calls == []
    assert [t["source"] for t in rows(out, "tips") if t.get("kind") == "tip"] == ["Answer card: Price is too high"]


def test_review_r6_malformed_card_rule_falls_back_to_the_model(tmp_path):
    """A broken rules/sales.yaml > help_now_card never ends the live engine: HELP NOW goes to the model."""
    eng, clock, prov, out = engine(tmp_path, total=0.02)
    eng.sales.rules = dict(eng.sales.rules, help_now_card={"stems_min": "two"})
    say(eng, "[10:00:00] Other (en): Honestly, is the price not too high for a team our size?", 1)
    eng.on_request("sos")
    eng.drain(5)
    assert len(prov.calls) == 1
    span = next(s for s in rows(out, "timing") if s.get("request") == "sos")
    assert span["route"] == "model" and span["card_error"] == "ValueError"
    assert not [t for t in rows(out, "tips") if str(t.get("source", "")).startswith("Answer card")]


def test_review_r7_competitor_name_alone_the_model_still_answers(tmp_path):
    """Review r7: the competitor's name alone may miss the question ("We are on Northwind today, how long does the
    migration take?" is about the migration): the card shows at once and the model's answer takes its place."""
    eng, clock, prov, out = engine(tmp_path, total=0.02)
    prov.responder = answered_sos
    say(eng, "[10:00:00] Other (en): We are on Northwind today, how long does the migration take?", 1)
    eng.on_request("sos")
    first = [t for t in rows(out, "tips") if t.get("kind") == "tip"]
    assert "updated" not in first[0] and first[0]["source"] == "Answer card: Northwind Analytics" and first[0]["uid"]
    eng.drain(5)
    assert len(prov.calls) == 1, "the name alone: the model answers as on main"
    tips = [t for t in rows(out, "tips") if t.get("kind") == "tip"]
    assert tips[-1]["uid"] == first[0]["uid"] and tips[-1]["updated"] is True
    assert [s["route"] for s in rows(out, "timing") if s.get("request") == "sos"] == ["card", "update"]


SURE_CARDS = CARDS + """## Contract length
Twelve months, with a way out after the pilot.
Tags: contract, term
"""


def test_review_r7_a_sure_match_is_still_followed_by_the_model(tmp_path):
    """Review r7 blocker: a whole name or two tags did not call the model, so a wrong card stayed with no answer.
    "We use Northwind Analytics today, can you import our dashboards?" (the whole name) and "Who handles security
    during the contract term?" (two tags) show their card at once and the model's answer replaces it."""
    for n, (q, title) in enumerate([("We use Northwind Analytics today, can you import our dashboards?",
                                     "Northwind Analytics"),
                                    ("Who handles security during the contract term?", "Contract length")]):
        eng, clock, prov, out = engine(tmp_path / str(n), cards=SURE_CARDS)
        prov.responder = answered_sos
        say(eng, "[10:00:00] Other (en): " + q, 1)
        eng.on_request("sos")
        first = [t for t in rows(out, "tips") if t.get("kind") == "tip"]
        assert first[0]["source"] == "Answer card: " + title and "updated" not in first[0], q
        eng.drain(5)
        assert len(prov.calls) == 1, q
        tips = [t for t in rows(out, "tips") if t.get("kind") == "tip"]
        assert len(tips) == 2 and tips[1]["uid"] == first[0]["uid"] and tips[1]["updated"] is True, q
        assert [t for t in eng.tips if t.get("uid") == first[0]["uid"]] == [tips[1]], q
        assert [s["route"] for s in rows(out, "timing") if s.get("request") == "sos"] == ["card", "update"], q


def test_review_r7_sure_match_alone_when_the_budget_is_out(tmp_path):
    eng, clock, prov, out = engine(tmp_path, cards=SURE_CARDS)
    eng.budget.state = lambda: "hard"
    say(eng, "[10:00:00] Other (en): Who handles security during the contract term?", 1)
    eng.on_request("sos")
    eng.drain(5)
    assert prov.calls == []
    assert [t["source"] for t in rows(out, "tips") if t.get("kind") == "tip"] == ["Answer card: Contract length"]


def test_review_r7_model_giving_the_card_back_leaves_it_unmarked(tmp_path):
    """The model reads the answer cards first, so it may answer with the card's own sentence: no swap, no "updated"."""
    eng, clock, prov, out = engine(tmp_path)
    prov.responder = lambda m, u: json.dumps({"gist": "🆘 Price is too high", "level": "red", "answered": True,
                                              "phrase": "Orbit pays back in 4 months for a team of 20; we can start "
                                                        "with a pilot"})
    say(eng, "[10:00:00] Other (en): Honestly, is the price not too high for a team our size?", 1)
    eng.on_request("sos")
    eng.drain(5)
    assert len(prov.calls) == 1
    assert [t["source"] for t in rows(out, "tips") if t.get("kind") == "tip"] == ["Answer card: Price is too high"]
    spans = [s for s in rows(out, "timing") if s.get("request") == "sos"]
    assert [(s["route"], s["outcome"]) for s in spans] == [("card", "emitted"), ("update", "card_kept")]
    assert spans[1]["same"] is True and "_card_phrase" not in spans[1]
    assert summarize(rows(out, "timing"))["help_now"]["update"]["n"] == 0


def test_merge_pb107_answer_cut_whole_by_the_brief_guard_keeps_the_card(tmp_path):
    """Main's brief guard (PB-107) may cut the model's whole answer: the prepared card stays, no empty "updated"."""
    eng, clock, prov, out = engine(tmp_path)
    prov.responder = lambda m, u: json.dumps({"gist": "🆘 Price", "level": "red", "answered": True,
                                              "phrase": "The rollout is done and live for every team."})
    # r10: the card goes through the guard too; this stub cuts only the model's answer (a real brief: the r10 tests)
    eng.guard_phrase = lambda obj, span=None, drop=False: obj.get("updated") and obj.pop("phrase", None) and None
    say(eng, "[10:00:00] Other (en): Honestly, is the price not too high for a team our size?", 1)
    eng.on_request("sos")
    eng.drain(5)
    assert len(prov.calls) == 1
    tips = [t for t in rows(out, "tips") if t.get("kind") == "tip"]
    assert [t["source"] for t in tips] == ["Answer card: Price is too high"] and "updated" not in tips[0]
    spans = [s for s in rows(out, "timing") if s.get("request") == "sos"]
    assert [(s["route"], s["outcome"]) for s in spans] == [("card", "emitted"), ("update", "card_kept")]


def test_review_r7_card_and_its_update_stay_help_now_after_the_call(tmp_path):
    """quality.is_help_now told HELP NOW apart by its missing uid; the card and the answer that replaces it carry one
    now, so the post-call report must still not judge them as automatic tips from a line."""
    from livetips_m0.quality import is_help_now, tip_cards
    eng, clock, prov, out = engine(tmp_path)
    prov.responder = answered_sos
    say(eng, "[10:00:00] Other (en): Honestly, is the price not too high for a team our size?", 1)
    eng.on_request("sos")
    eng.drain(5)
    tips = [t for t in rows(out, "tips") if t.get("kind") == "tip"]
    assert len(tips) == 2 and all(is_help_now(t) for t in tips)
    assert tip_cards(tips) == []
    assert not is_help_now({"kind": "tip", "uid": "h1-2", "engine": "app", "level": "red"})


def test_review_r7_card_failing_after_its_write_is_replaced_not_doubled(tmp_path):
    """A failure in the card path after the card was written: the model's answer still takes the card's uid."""
    eng, clock, prov, out = engine(tmp_path)
    prov.responder = answered_sos
    real = eng.out_timing.write
    fail = {"n": 1}

    def write(row):
        if row.get("route") == "card" and fail["n"]:
            fail["n"] -= 1
            raise OSError("disk")
        real(row)
    eng.out_timing.write = write
    say(eng, "[10:00:00] Other (en): Honestly, is the price not too high for a team our size?", 1)
    eng.on_request("sos")
    eng.drain(5)
    assert len(prov.calls) == 1
    tips = [t for t in rows(out, "tips") if t.get("kind") == "tip"]
    assert len(tips) == 2 and tips[0]["uid"] == tips[1]["uid"] and tips[1]["updated"] is True
    assert len([t for t in eng.tips if t.get("kind") == "tip"]) == 1
    span = next(s for s in rows(out, "timing") if s.get("request") == "sos")
    assert span["route"] == "update" and span["card_error"] == "OSError"


def test_review_r7_card_latency_measured_on_a_moving_clock(tmp_path):
    """The engine's clock moves on every reading here, so the card row's first text comes after the press and the
    audit reports that gap (before, a frozen clock made every timing equal and the target check could not fail)."""
    eng, clock, prov, out = engine(tmp_path, tick=0.25)
    say(eng, "[10:00:00] Other (en): Honestly, is the price not too high for a team our size?", 1)
    eng.on_request("sos")
    span = next(s for s in rows(out, "timing") if s.get("request") == "sos")
    gap = span["first_text_at"] - span["available_at"]
    assert gap > 0
    hn = summarize([span])["help_now"]
    assert hn["card"]["n"] == 1 and abs(hn["card"]["p95_s"] - round(gap, 3)) < 0.01
    eng.drain(5)


def test_review_r7_audit_target_fails_on_slow_cards_and_skips_kept_updates():
    slow = [{"request": "sos", "route": "card", "available_at": 10.0, "first_text_at": 10.0 + d} for d in (0.1, 2.5)]
    kept = [{"request": "sos", "route": "update", "outcome": "card_kept", "available_at": 10.0, "emit_at": 14.0},
            {"request": "sos", "route": "update", "outcome": "emitted", "available_at": 10.0, "first_text_at": 13.0}]
    hn = summarize(slow + kept)["help_now"]
    assert hn["card_target_met"] is False and hn["card"]["p95_s"] >= 2.0
    assert hn["update"]["n"] == 1 and hn["update"]["p95_s"] == 3.0
    assert hn["all"]["n"] == 2


def _card_then_update(tmp_path):
    """A single-tag card and the model's answer in its place (same uid, "updated")."""
    eng, clock, prov, out = engine(tmp_path, total=0.02)
    prov.responder = answered_sos
    say(eng, "[10:00:00] Other (en): Is your pricing page in English?", 1)
    eng.on_request("sos")
    eng.drain(5)
    tips = [t for t in rows(out, "tips") if t.get("kind") == "tip"]
    assert len(tips) == 2 and tips[0]["uid"] == tips[1]["uid"] and tips[1]["updated"] is True
    return eng, clock, prov, out, tips


def test_review_r8_gate_audit_keeps_the_card_and_its_update(tmp_path):
    """Review r8 (blocking): the saved-call topic-gate audit told HELP NOW by its missing uid, so a card and its update
    ("sos..." uid) were judged as an automatic tip and the update came out as the card a second time."""
    from livetips_m0 import topic_gate as tg
    eng, clock, prov, out, tips = _card_then_update(tmp_path)
    assert [tg.is_gated(t) for t in tips] == [None, None]
    after, dropped = tg.replay(rows(out, "tips"), list(eng.history), set(), tg.load_rules())
    shown = [t for t in after if t.get("kind") == "tip"]
    assert shown == tips and not dropped, "both rows come out as written, the update with its own text"
    assert shown[1]["updated"] is True and shown[1]["gist"] == "🆘 The pricing page is in English and Ukrainian"


def test_review_r8_help_now_rows_are_never_retracted(tmp_path, monkeypatch):
    """Review r8: on main a HELP NOW row had no uid and could not be taken away; the card and its update keep that
    when a later typed answer says the opposite of them."""
    eng, clock, prov, out = engine(tmp_path, total=0.02)
    prov.responder = answered_sos
    monkeypatch.setattr(eng.topic_gate, "_opposite", lambda s, card, line_text: True)
    say(eng, "[10:00:00] Other (en): Is your pricing page in English?", 1)
    eng.on_request("sos")
    for f in list(eng.futures):
        f.result(5)                        # the update is on screen before the typed question
    clock["t"] += 5
    eng.on_request("ask", "Is the pricing page only in English?")
    eng.drain(5)
    tips = [t for t in rows(out, "tips") if t.get("kind") == "tip"]
    assert len(tips) == 2 and tips[1]["updated"] is True
    assert any(t.get("kind") == "answer" for t in rows(out, "tips")), "the typed answer came"
    gone = [t["uid"] for t in rows(out, "tips") if t.get("kind") == "retract"]
    assert tips[0]["uid"] not in gone
    assert [t for t in eng.tips if t.get("uid") == tips[0]["uid"]] == [tips[1]]


def test_review_r8_quality_judge_scores_the_update_not_the_card(tmp_path):
    """Review r8: the judge's sample keeps one row per uid; for a card and its update it is the answer the PM saw."""
    from livetips_m0.quality_judge import judged_items
    eng, clock, prov, out, tips = _card_then_update(tmp_path)
    items = judged_items(rows(out, "tips"), [], 20)
    assert [i["gist"] for i in items] == ["🆘 The pricing page is in English and Ukrainian"]


def test_review_r8_post_call_shown_count_leaves_help_now_out_as_the_app(tmp_path):
    """quality.shown_cards follows AnalyticsTracker.tipLine (call_ended.tips): HELP NOW rows are not counted, as on
    main, where they had no uid; a line tip still is."""
    from livetips_m0.quality import shown_cards
    eng, clock, prov, out, tips = _card_then_update(tmp_path)
    line_tip = {"kind": "tip", "uid": "h1-1", "gist": "Ask about the team size", "engine": "app"}
    assert shown_cards(tips + [line_tip], {"tip"}) == [line_tip]


# ---------- review r10 (escalation): the card goes through the brief guard and is written in one step ----------
GUARD_BRIEF = "**Goal:** Agree the pilot.\n\n## Red lines\n- **Pricing:** Do not mention the Keyhaven discount.\n"
GUARD_CARDS = """## Price is too high
Orbit pays back in 4 months for a team of 20. We also have the Keyhaven discount for you.
Tags: price
## Contract length
The Keyhaven discount is 15% on a twelve month contract.
Tags: contract
"""


def _guarded(tmp_path, cards=GUARD_CARDS):
    eng, clock, prov, out = engine(tmp_path, cards=cards)
    eng.prompt._brief = GUARD_BRIEF          # the real PB-107 guard (no stub), parsed from this brief
    assert eng.brief_guard() is not None and eng.brief_guard().active
    return eng, clock, prov, out


def _is_card(item):
    return str(item.get("source", "")).startswith("Answer card")


def test_review_r10_card_answer_goes_through_the_brief_guard(tmp_path):
    """Review r10 blocker 1: the card's answer went to the screen without the brief guard, and stayed there when the
    model had nothing better. The sentence that breaks a "do not" rule is cut from the card as from the model's answer."""
    eng, clock, prov, out = _guarded(tmp_path)
    say(eng, "[10:00:00] Other (en): Honestly, is the price not too high for a team our size?", 1)
    eng.on_request("sos")
    card = [t for t in rows(out, "tips") if t.get("kind") == "tip"][0]
    assert card["source"] == "Answer card: Price is too high"
    assert "Keyhaven" not in card["phrase"] and card["phrase"].startswith("Orbit pays back in 4 months")
    span = next(s for s in rows(out, "timing") if s.get("request") == "sos")
    assert span["route"] == "card" and span["brief_guard"]["cut"] == 1
    eng.drain(5)                              # sos_answer has nothing better: the guarded card stays
    tips = [t for t in rows(out, "tips") if t.get("kind") == "tip"]
    assert len(tips) == 1 and all("Keyhaven" not in json.dumps(t) for t in tips)


def test_review_r10_guarded_card_stays_under_2_s_with_a_large_brief_not_yet_parsed(tmp_path):
    """The guard is now on the press path: the first press also parses the brief. Still well under the 2 s target."""
    from test_brief_guard_pb107 import BRIEF, EN_BRIEF
    eng, clock, prov, out = engine(tmp_path, cards=GUARD_CARDS, total=SLOW_S)
    eng.prompt._brief = EN_BRIEF + "\n" + BRIEF               # PB-107's two briefs, not parsed before the press
    say(eng, "[10:00:00] Other (en): Honestly, is the price not too high for a team our size?", 1)
    t0 = time.monotonic()
    eng.on_request("sos")
    wall = time.monotonic() - t0
    card = [t for t in rows(out, "tips") if t.get("kind") == "tip"][0]
    assert _is_card(card) and "Keyhaven" not in card["phrase"]
    assert wall < 2.0, wall
    eng.drain(5)


def test_review_r10_model_giving_the_guarded_card_back_leaves_it_unmarked(tmp_path):
    """The model's answer and the card are compared after the brief guard, as the PM sees them: the card's raw answer
    from the model (its banned sentence cut the same way) is no "updated" swap."""
    eng, clock, prov, out = _guarded(tmp_path)
    prov.responder = lambda m, u: json.dumps({"gist": "🆘 Price is too high", "level": "red", "answered": True,
                                              "phrase": "Orbit pays back in 4 months for a team of 20. We also have "
                                                        "the Keyhaven discount for you."})
    say(eng, "[10:00:00] Other (en): Honestly, is the price not too high for a team our size?", 1)
    eng.on_request("sos")
    eng.drain(5)
    assert len(prov.calls) == 1
    assert len([t for t in rows(out, "tips") if t.get("kind") == "tip"]) == 1
    spans = [s for s in rows(out, "timing") if s.get("request") == "sos"]
    assert [(s["route"], s["outcome"]) for s in spans] == [("card", "emitted"), ("update", "card_kept")]
    assert spans[1]["same"] is True


def test_review_r10_card_cut_whole_by_the_brief_is_not_shown(tmp_path):
    """A card whose whole answer breaks the brief is not shown: the model answers as on main (no card, no update)."""
    eng, clock, prov, out = _guarded(tmp_path)
    prov.responder = answered_sos
    say(eng, "[10:00:00] Other (en): How long is the contract?", 1)
    eng.on_request("sos")
    assert [t for t in rows(out, "tips") if t.get("kind") == "tip"] == []
    eng.drain(5)
    tips = [t for t in rows(out, "tips") if t.get("kind") == "tip"]
    assert len(tips) == 1 and "updated" not in tips[0] and "Keyhaven" not in json.dumps(tips)
    span = next(s for s in rows(out, "timing") if s.get("request") == "sos")
    assert span["route"] == "model" and "card_uid" not in span


def test_review_r10_card_failing_before_its_write_leaves_no_ghost(tmp_path):
    """Review r10 blocker 2: the card was in the engine's tips before it was written, so a failed write counted it as
    shown: the model's answer came as an "update" of a card the PM never saw, or nothing came at all (the API limit,
    a model with nothing better). Now a failed write takes the card back and HELP NOW is the model's, as on main."""
    for n, budget_out in enumerate((False, True)):
        eng, clock, prov, out = engine(tmp_path / str(n))
        prov.responder = answered_sos
        # PB-176: the holding line shares the card's uid ("sos..."), so its answer is recorded as "_sos..." too; this
        # test is about the card that was never written, so the holding line is off here
        eng.rules.diet = dict(eng.rules.diet, help_now_hold={"enabled": False})
        if budget_out:
            eng.budget.state = lambda: "hard"
        real = eng.out_tips.write

        def write(item, real=real):
            if _is_card(item):
                raise OSError("disk")
            real(item)
        eng.out_tips.write = write
        say(eng, "[10:00:00] Other (en): Honestly, is the price not too high for a team our size?", 1)
        eng.on_request("sos")
        eng.drain(5)
        assert not [t for t in eng.tips if _is_card(t)]
        assert not any(u.startswith("_sos") for t in eng.topic_gate.topics for u in t.uids), \
            "no topic recorded for a card never shown"
        tips = [t for t in rows(out, "tips") if t.get("kind") == "tip"]
        spans = [s for s in rows(out, "timing") if s.get("request") == "sos"]
        if budget_out:
            assert tips == [] and prov.calls == [], "no card and no model: the budget stop, as on main"
        else:
            assert len(tips) == 1 and "updated" not in tips[0] and len(prov.calls) == 1
            assert spans[0]["route"] == "model" and spans[0]["card_error"] == "OSError" and "card_uid" not in spans[0]


def test_review_r10_failure_after_the_write_keeps_the_card_and_its_timing_row(tmp_path):
    """A failure after the card is on screen (the topic gate) keeps the card, writes its timing row with the error
    (the latency audit counts the press), and the model's answer still takes its place."""
    eng, clock, prov, out = engine(tmp_path)
    prov.responder = answered_sos
    real = eng._topic_supersede

    def boom(item, q, now):
        if _is_card(item):
            raise RuntimeError("gate")
        return real(item, q, now)
    eng._topic_supersede = boom
    say(eng, "[10:00:00] Other (en): Honestly, is the price not too high for a team our size?", 1)
    eng.on_request("sos")
    spans = [s for s in rows(out, "timing") if s.get("request") == "sos"]
    assert [(s["route"], s.get("card_error")) for s in spans] == [("card", "RuntimeError")]
    assert summarize(spans)["help_now"]["card"]["n"] == 1
    eng.drain(5)
    tips = [t for t in rows(out, "tips") if t.get("kind") == "tip"]
    assert len(tips) == 2 and tips[0]["uid"] == tips[1]["uid"] and tips[1]["updated"] is True
    assert [s["route"] for s in rows(out, "timing") if s.get("request") == "sos"] == ["card", "update"]


def test_review_r10_card_failing_to_show_does_not_block_the_next_press(tmp_path):
    """The "second press on the same question" mark is set only once the card is written."""
    eng, clock, prov, out = engine(tmp_path)
    real = eng.out_tips.write
    fail = {"n": 1}

    def write(item):
        if fail["n"] and _is_card(item):
            fail["n"] -= 1
            raise OSError("disk")
        real(item)
    eng.out_tips.write = write
    say(eng, "[10:00:00] Other (en): Honestly, is the price not too high for a team our size?", 1)
    eng.on_request("sos")
    for f in list(eng.futures):
        f.result(5)
    clock["t"] += 3
    eng.on_request("sos")
    assert [t["source"] for t in rows(out, "tips") if _is_card(t)] == ["Answer card: Price is too high"]
    eng.drain(5)


def test_review_r10_update_replaces_the_card_topic_in_the_gate(tmp_path):
    """Reviewer (non-blocking): the card's answer words stayed in the topic gate after the update replaced it, so a
    card that missed the question left its own answer looking said. The update's record starts from its own text."""
    from livetips_m0 import topic_gate as tg
    eng, clock, prov, out, tips = _card_then_update(tmp_path)
    mine = [t for t in eng.topic_gate.topics if "_" + tips[0]["uid"] in t.uids]
    assert len(mine) == 1
    assert not (tg.stems("Orbit pays back in 4 months") & mine[0].answer), "the card's answer words are gone"

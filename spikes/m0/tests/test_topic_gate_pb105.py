"""PB-105 (owner 25.11): one answer per topic. Tips repeated the same answer every 10-30 s on a client call: the same
topic and the same answer at most once per window unless the other side asks again with new wording or new facts,
no follow-ups once the PM or a teammate answered aloud, a re-ask never red, and no two cards a minute apart that say
the opposite of each other (livetips_m0.topic_gate, rules/diet.yaml > topic_gate)."""
import json

import pytest

from livetips_m0 import call_layout, topic_gate as tg
from test_engine import _feed, _meeting_engine, _out

Q1 = "[10:00:00] Other [S2] (en): Can we sync the Ledgerly prices with Bluebird?"
Q2 = "[10:00:20] Other [S2] (en): So can the Ledgerly prices match Bluebird?"
Q3 = "[10:00:40] Other [S2] (en): The Ledgerly prices and Bluebird prices, can they match?"

GISTS = ["🟠 Mike asks if Ledgerly prices can follow Bluebird", "🟠 Price sync question about the store listing",
         "🟠 Another word on matching the subscription amounts", "🟠 The billing difference comes up again"]
TOPICS = ["Ledgerly and Bluebird prices", "Ledgerly prices vs Bluebird", "Price sync of Ledgerly with Bluebird",
          "Ledgerly and Bluebird prices again"]


def _resp(level="orange", trigger="question_any"):
    n = {"i": 0}

    def resp(model, user):
        if "ROLE classify" in user:
            return json.dumps({"need_tip": True, "level": "orange", "trigger": "question_any", "topic": "prices"})
        i = n["i"] % len(GISTS)
        n["i"] += 1
        return json.dumps({"gist": GISTS[i] if level != "red" else "🎯" + GISTS[i][1:], "level": level,
                           "topic": TOPICS[i], "trigger": trigger,
                           "phrase": "Price sync with Bluebird to match Ledgerly is planned for the next phase, case {}.".format(i)})
    return resp


def _shown(tips):
    return [t for t in tips if t.get("kind") == "tip" and not t.get("partial")]


# ---------- acceptance 1: same topic, same answer, at most once per window ----------
def test_question_to_anyone_repeat_is_held_within_the_window(tmp_path):
    """Before: the question-to-anyone route is rate exempt and only capped at 2 a minute, so the same topic asked
    three times in 40 s gave two cards (every topic string worded apart, so the old diet never matched)."""
    eng, clock = _meeting_engine(tmp_path, _resp(), answer_any=True)
    _feed(eng, clock, Q1, 1, 36001)
    _feed(eng, clock, Q2, 2, 36021)
    _feed(eng, clock, Q3, 3, 36041)
    tips, timing = _out(tmp_path)
    assert len(_shown(tips)) == 1, _shown(tips)
    assert [s for s in timing if s.get("outcome") == "topic_repeat"], timing


def test_after_the_window_the_topic_may_come_back(tmp_path):
    eng, clock = _meeting_engine(tmp_path, _resp(), answer_any=True, topic_gate={"window_s": 180})
    _feed(eng, clock, Q1, 1, 36001)
    _feed(eng, clock, "[10:03:30] Other [S2] (en): So can the Ledgerly prices match Bluebird?", 2, 36211)
    tips, _ = _out(tmp_path)
    assert len(_shown(tips)) == 2


def test_a_new_question_on_the_topic_passes_and_the_cap_holds():
    g = tg.TopicGate()
    card = {"topic": "Ledgerly and Bluebird prices", "phrase": "Price sync is planned for the next phase."}
    g.record(card, "Can we sync the Ledgerly prices with Bluebird?", 0.0, "a")
    # new wording: a question with stems the topic has not had
    q = "What does the vendor contract say about refunds for annual plans?"
    assert g.judge({"topic": "Ledgerly prices"}, q, 10.0, "b") == (None, True)
    # a statement on the topic is talk, not a new ask
    assert g.judge({"topic": "Ledgerly prices"}, "Vendor contracts and refunds for annual plans differ.", 10.0, "b")[0] == "topic_repeat"
    # new facts: a number the topic has not had
    assert g.judge({"topic": "Ledgerly prices"}, "Is it 61 per month now?", 10.0, "b") == (None, True)
    g.record({"topic": "Ledgerly prices"}, q, 10.0, "b", reask=True)
    g.record({"topic": "Ledgerly prices"}, "Is it 61 per month now?", 20.0, "c", reask=True)
    assert g.judge({"topic": "Ledgerly price sync"}, "Who signs the invoice templates for Canada?", 30.0, "d")[0] == "topic_repeat"


SUBJECTS = [("pricing", "Alex, what is the Ledgerly pricing for teams?"), ("roadmap", "Alex, what is on the Ledgerly roadmap?"),
            ("SSO", "Alex, does Ledgerly support SSO with Keyhaven?"), ("exports", "Alex, can Ledgerly exports go to Boxwell?"),
            ("onboarding", "Alex, how long does Ledgerly onboarding take?"), ("audit logs", "Alex, does Ledgerly keep audit logs?")]


def _subject_resp(model, user):
    """A red direct-question tip on the subject the line asks about (one product, a different subject each time)."""
    if "ROLE classify" in user:
        return json.dumps({"need_tip": True, "level": "red", "trigger": "direct_question", "topic": "Ledgerly"})
    subj = max(SUBJECTS, key=lambda sq: user.rfind(sq[1]))[0]      # the prompt has the earlier lines too
    return json.dumps({"gist": "🎯 Answer on Ledgerly " + subj, "level": "red", "topic": "Ledgerly " + subj,
                       "trigger": "direct_question", "phrase": "Here is what we know about Ledgerly " + subj + "."})


def test_different_subjects_of_one_product_are_not_one_topic(tmp_path):
    """Before (review round 1): one shared stem over a two-word topic was half of it, so "Ledgerly pricing",
    "Ledgerly roadmap" and "Ledgerly SSO" were one topic: the 2nd and 3rd red cards came orange, the rest were held."""
    k = tg.topic_key
    assert tg.overlap(k({"topic": "Ledgerly pricing"}), k({"topic": "Ledgerly roadmap"})) == 0.0
    assert tg.overlap(k({"topic": "Project timeline"}), k({"topic": "Audit logs timeline"})) == 0.0
    assert tg.overlap(k({"topic": "Ціни Ledgerly"}), k({"topic": "Дорожня карта Ledgerly"})) == 0.0
    assert tg.overlap(k({"topic": "Phase 2 scope"}), k({"topic": "Phase 2 budget"})) == 0.0   # a shared number is no word
    assert tg.overlap(k({"topic": "Ledgerly"}), k({"topic": "Ledgerly pricing"})) == 1.0   # one word: contained
    # the same subject in other inflections is still one topic
    assert tg.overlap(k({"topic": "Ledgerly pricing"}), k({"topic": "Ledgerly prices"})) == 1.0
    assert tg.overlap(k({"topic": "Release date"}), k({"topic": "Release dates"})) == 1.0
    # known limit, pinned: two shared words still make one topic
    assert tg.overlap(k({"topic": "Ledgerly Pro pricing"}), k({"topic": "Ledgerly Pro roadmap"})) >= 0.5
    got = {}
    for on in (True, False):
        d = tmp_path / str(on)
        d.mkdir()
        eng, clock = _meeting_engine(d, _subject_resp, topic_gate={"enabled": on})
        for i, (_, q) in enumerate(SUBJECTS):
            _feed(eng, clock, "[10:{:02d}:00] Other [S2] (en): {}".format(i, q), i + 1, 36001 + 40 * i)
        tips, timing = _out(d)
        assert not [s for s in timing if str(s.get("outcome", "")).startswith("topic_")], timing
        got[on] = [(t.get("level"), t.get("gist"), t.get("topic")) for t in tips if t.get("kind") == "tip"]
    assert len(got[True]) == 2 * len(SUBJECTS) and got[True] == got[False]   # every subject, the same levels
    assert all(level == "red" for level, _, _ in got[True]), got[True]       # a new direct question stays red


def test_yes_and_no_to_two_questions_on_one_product_is_no_contradiction():
    g = tg.TopicGate()
    a = {"kind": "answer", "q": "Is Ledgerly on iPhone?", "gist": "Yes, Ledgerly ships on iPhone."}
    b = {"kind": "answer", "q": "Does Ledgerly support SSO?", "gist": "No, Ledgerly has no SSO yet."}
    g.record(a, a["q"], 0.0, "a")
    assert g.contradiction(b, 30.0, "b") is None
    same = {"kind": "answer", "q": "Is Ledgerly on the iPhone now?", "gist": "No, Ledgerly is web only."}
    assert g.contradiction(same, 30.0, "c") == "contradicts"


TWO_ASKS = [("[10:00:00] Other [S2] (en): Can we sync the Ledgerly prices with Bluebird?", TOPICS[0],
             "Yes, Ledgerly prices follow Bluebird every Monday."),
            ("[10:00:20] Other [S2] (en): Is there an annual discount for the yearly plan on Bluebird?", TOPICS[1],
             "No, the annual discount is not offered on Bluebird yet.")]


def _two_asks_resp(model, user):
    if "ROLE classify" in user:
        return json.dumps({"need_tip": True, "level": "orange", "trigger": "question_any", "topic": "prices"})
    i = 1 if user.rfind("annual discount") > user.rfind("sync the Ledgerly") else 0
    gist = ("🟠 Mike asks if Ledgerly prices can sync with Bluebird", "🟠 Annual discount for the yearly plan")[i]
    return json.dumps({"gist": gist, "level": "orange",
                       "topic": TWO_ASKS[i][1], "trigger": "question_any", "phrase": TWO_ASKS[i][2]})


def test_yes_and_no_to_two_questions_on_one_topic_label_both_show(tmp_path):
    """Review round 10: a lone "Yes" and "No" on one topic label read as opposite, though the two cards answer two
    questions ("sync the prices?" and "an annual discount?"): the 2nd card's first line showed, then was taken back,
    and its full card never came. Main shows both. A yes and a no say the opposite only on one question."""
    got = {}
    for on in (True, False):
        d = tmp_path / str(on)
        d.mkdir()
        eng, clock = _meeting_engine(d, _two_asks_resp, answer_any=True, topic_gate={"enabled": on})
        for n, (raw, _, _) in enumerate(TWO_ASKS):
            _feed(eng, clock, raw, n + 1, 36001 + 20 * n)
        tips, timing = _out(d)
        assert not [t for t in tips if t.get("kind") == "retract"], tips
        assert not [s for s in timing if s.get("outcome") == "contradicts"], timing
        got[on] = [t.get("phrase") for t in _shown(tips)]
    assert got[True] == got[False] == [p for _, _, p in TWO_ASKS], got


def test_same_question_reads_the_names_and_numbers():
    sq = tg.same_question
    assert sq(Q1.split(": ", 1)[1], Q2.split(": ", 1)[1])                # one question reworded
    assert sq("Is Ledgerly on iPhone?", "Mike, is Ledgerly on the iPhone now?")
    assert not sq(TWO_ASKS[0][0].split(": ", 1)[1], TWO_ASKS[1][0].split(": ", 1)[1])
    assert not sq("Does Ledgerly support SSO with Okta?", "Does Ledgerly support SSO with Azure?")   # another name
    assert not sq("Okta SSO support", "Azure SSO support")                       # a search's question: name first
    assert not sq("Please explain Okta SSO support", "Please explain Azure SSO support")
    assert sq("Ledgerly sync scope in Stage 4", "Was the Ledgerly sync in Stage 4?")
    assert not sq("Was Ledgerly sync in Phase 2?", "Was Ledgerly sync in Phase 3?")                    # another number
    assert not sq("", "Was Ledgerly sync in Phase 2?")      # a question not known: no yes/no contradiction (as main)


def test_a_yes_then_a_no_to_one_question_reworded_is_still_held(tmp_path):
    """The yes/no check stays for one question asked again in new words (acceptance 5): a reworded re-ask passes
    judge as a new ask, and its card that flips the answer is still held within the minute."""
    qs = ["[10:00:00] Other [S2] (en): Can we sync the Ledgerly prices with Bluebird?",
          "[10:00:20] Other [S2] (en): So can the Ledgerly prices sync with Bluebird during weekends, holidays and "
          "month closings without delays?"]
    phrases = ["Yes, Ledgerly prices follow Bluebird every Monday.", "No, Ledgerly prices can not follow Bluebird."]

    def resp(model, user):
        if "ROLE classify" in user:
            return json.dumps({"need_tip": True, "level": "orange", "trigger": "question_any", "topic": "prices"})
        i = 1 if "holidays" in user else 0
        return json.dumps({"gist": "🟠 Mike asks if Ledgerly prices follow Bluebird", "level": "orange",
                           "topic": TOPICS[i], "trigger": "question_any", "phrase": phrases[i]})
    eng, clock = _meeting_engine(tmp_path, resp, answer_any=True)
    for n, raw in enumerate(qs):
        _feed(eng, clock, raw, n + 1, 36001 + 20 * n)
    tips, timing = _out(tmp_path)
    assert [t.get("phrase") for t in _shown(tips)] == phrases[:1], tips
    assert [s.get("outcome") for s in timing if str(s.get("outcome")) != "emitted"] == ["contradicts"], timing


def test_topic_matcher_reads_inflection_and_two_languages():
    k = tg.topic_key
    assert tg.overlap(k({"topic": "Ціни Ledgerly і Bluebird"}), k({"topic": "Синхронізація цін Ledgerly і Bluebird"})) >= 0.5
    assert tg.overlap(k({"topic": "QUOKKA risk"}), k({"topic": "Ризики Quokka і Kestrel"})) >= 0.5
    assert tg.overlap(k({"topic": "Розклад нічних звітів"}), k({"topic": "Quokka and Kestrel status"})) < 0.5
    assert k({"kind": "answer", "q": "find: release date"}) == tg.stems("release date")


def test_english_name_in_a_ukrainian_topic_is_no_translation():
    """Review round 9: two Ukrainian topics that share one word were one topic as soon as one had an English product
    name in it (its rest "looked" English). A topic's language is the whole label's: any Cyrillic word makes it
    Ukrainian, so only an English and a Ukrainian topic can be a translation of each other."""
    k = tg.topic_key
    for a, b in (("Календар дзвінків і Notion", "Тестові дзвінки"),
                 ("Підготовка до дзвінка", "Режим Sales у підготовці"),
                 ("Тестові дзвінки Zoom", "Календар дзвінків Notion")):
        assert tg.overlap(k({"topic": a}), k({"topic": b})) == 0.0, (a, b)
        assert tg.overlap(k({"topic": b}), k({"topic": a})) == 0.0, (b, a)
    # translations still match, also with an extra name on the Ukrainian side
    assert tg.overlap(k({"topic": "QUOKKA risk"}), k({"topic": "Ризики Quokka"})) >= 0.5
    assert tg.overlap(k({"topic": "QUOKKA risk"}), k({"topic": "Ризики Quokka і Kestrel"})) >= 0.5
    assert tg.overlap(k({"topic": "Ціни Ledgerly і Bluebird"}), k({"topic": "Ledgerly and Bluebird prices"})) >= 0.5
    assert tg.overlap(k({"topic": "Ledgerly pricing"}), k({"topic": "Ledgerly roadmap"})) == 0.0
    # on the live path: a capped Ukrainian topic with an English name holds no card on another subject
    g = tg.TopicGate({"enabled": True})
    for i, t in enumerate((0.0, 20.0, 40.0)):
        g.record({"topic": "Календар дзвінків і Notion"}, "Що з календарем дзвінків у Notion?", t, "c%d" % i)
    assert g.judge({"topic": "Календар дзвінків і Notion"}, "А календар дзвінків у Notion?", 60.0, "r")[0] == "topic_repeat"
    assert g.judge({"topic": "Тестові дзвінки"}, "Коли будуть тестові дзвінки?", 60.0, "n") == (None, False)


# ---------- acceptance 2: the PM's or a teammate's speech covers the answer ----------
def test_pm_answer_aloud_suppresses_follow_ups(tmp_path):
    eng, clock = _meeting_engine(tmp_path, _resp(), answer_any=True)
    _feed(eng, clock, Q1, 1, 36001)
    _feed(eng, clock, "[10:00:10] Me (en): The Ledgerly price sync with Bluebird is planned for the next phase.", 2, 36011)
    _feed(eng, clock, "[10:00:30] Other [S2] (en): Why can the vendor not change the Ledgerly prices on Bluebird today?", 3, 36031)
    tips, timing = _out(tmp_path)
    assert len(_shown(tips)) == 1
    assert [s for s in timing if s.get("outcome") == "topic_covered"], timing


def test_teammate_answer_aloud_suppresses_follow_ups(tmp_path):
    spk = tmp_path / "speakers.json"
    spk.write_text(json.dumps({"clusters": {"S1": {"name": "Emily R."}, "S2": {"name": "David K."}},
                               "roster": [{"name": "Emily R.", "side": "team"}, {"name": "David K.", "side": None}]}), encoding="utf-8")
    eng, clock = _meeting_engine(tmp_path, _resp(), answer_any=True, speakers_file=str(spk))
    _feed(eng, clock, Q1, 1, 36001)
    _feed(eng, clock, "[10:00:10] Other [S1] (en): The Ledgerly price sync with Bluebird is planned for the next phase.", 2, 36011)
    _feed(eng, clock, "[10:00:30] Other [S2] (en): Why can the vendor not change the Ledgerly prices on Bluebird today?", 3, 36031)
    tips, timing = _out(tmp_path)
    assert len(_shown(tips)) == 1
    assert [s for s in timing if s.get("outcome") == "topic_covered"], timing


COVERED_CARD = {"topic": "Ledgerly and Bluebird prices", "phrase": "Price sync with Bluebird ships on 14 March, Ledgerly first."}
NEW_DIRECT = "Alex, who approves the refund policy for annual plans?"


def test_cover_needs_the_topic_words_and_does_not_restart_the_window():
    """Before: a PM line sharing only a date and a name with the card covered the topic (and restarted its window),
    so a new direct question a few seconds later got no card although nobody had answered it."""
    g = tg.TopicGate()
    g.record(COVERED_CARD, "Can we sync the Ledgerly prices with Bluebird?", 0.0, "a")
    g.cover("We moved the review to 14 March for everyone, March works.", 10.0)
    assert all(t.covered_at is None for t in g.topics)
    assert g.judge({"topic": "Ledgerly prices"}, NEW_DIRECT, 20.0, "b", direct=True) == (None, True)
    g2 = tg.TopicGate({"window_s": 180})    # PB-248: the mechanism at the old window
    g2.record(COVERED_CARD, "Can we sync the Ledgerly prices with Bluebird?", 0.0, "a")
    g2.cover("The Ledgerly price sync with Bluebird ships on 14 March.", 100.0)
    assert g2.topics[0].covered_at == 100.0 and g2.topics[0].last_at == 0.0
    assert g2.judge({"topic": "Ledgerly prices"}, "So can they sync?", 185.0, "c") == (None, False)


def test_a_covered_topic_still_takes_a_new_direct_question():
    g = tg.TopicGate()
    g.record(COVERED_CARD, "Can we sync the Ledgerly prices with Bluebird?", 0.0, "a")
    g.cover("The Ledgerly price sync with Bluebird ships on 14 March.", 10.0)
    # a new direct question to the PM in new words: a re-ask (orange), not covered
    assert g.judge({"topic": "Ledgerly prices"}, NEW_DIRECT, 20.0, "b", direct=True) == (None, True)
    # the same question to anyone, or a direct one in the old words: still covered
    assert g.judge({"topic": "Ledgerly prices"}, NEW_DIRECT, 20.0, "b")[0] == "topic_covered"
    assert g.judge({"topic": "Ledgerly prices"}, "Alex, can the Ledgerly prices sync with Bluebird?", 20.0, "b",
                   direct=True)[0] == "topic_covered"


def test_a_new_direct_question_after_the_pm_answered_gets_an_orange_card(tmp_path):
    eng, clock = _meeting_engine(tmp_path, _resp(level="red", trigger="direct_question"))
    _feed(eng, clock, "[10:00:00] Other [S2] (en): Alex, can we sync the Ledgerly prices with Bluebird?", 1, 36001)
    _feed(eng, clock, "[10:00:10] Me (en): The Ledgerly price sync with Bluebird is planned for the next phase.", 2, 36011)
    _feed(eng, clock, "[10:01:10] Other [S2] (en): Alex, what does the vendor contract say about refunds there?", 3, 36071)
    tips, _ = _out(tmp_path)
    full = _shown(tips)
    assert len(full) == 2, full
    assert full[0]["level"] == "red" and full[1]["level"] == "orange", full


def test_a_warning_on_a_shown_topic_keeps_its_level(tmp_path):
    """A warning (new_requirement) is never held and never made orange, even when its streamed first line (no
    trigger yet) was judged a re-ask."""
    n = {"i": 0}

    def resp(model, user):
        if "ROLE classify" in user:
            return json.dumps({"need_tip": True, "level": "orange", "trigger": "question_any", "topic": "prices"})
        n["i"] += 1
        first = n["i"] == 1
        return json.dumps({"gist": ("🟠 " if first else "🔴 ") + GISTS[0][2:], "level": "orange" if first else "red",
                           "topic": TOPICS[0], "trigger": "question_any" if first else "new_requirement",
                           "phrase": "Price sync with Bluebird to match Ledgerly is planned, case {}.".format(n["i"])})
    eng, clock = _meeting_engine(tmp_path, resp, answer_any=True)
    _feed(eng, clock, Q1, 1, 36001)
    _feed(eng, clock, "[10:01:10] Other [S2] (en): Alex, what does the vendor contract say about refunds there?", 2, 36071)
    tips, _ = _out(tmp_path)
    full = _shown(tips)
    assert len(full) == 2, full
    assert full[1]["level"] == "red", full[1]


def test_a_client_voice_does_not_cover():
    from livetips_m0.engine import SpeakerNames
    from livetips_m0.transcript import parse_line
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "s.json"
        p.write_text(json.dumps({"clusters": {"S1": {"name": "Emily R.", "side": None}, "S2": {"name": "David K.", "side": "client"}},
                                 "roster": [{"name": "Emily R.", "side": "team"}]}), encoding="utf-8")
        sn = SpeakerNames(str(p))
        assert sn.side(parse_line("[10:00:00] Other [S1] (en): hi", 0, "Me")) == "team"
        assert sn.side(parse_line("[10:00:00] Other [S2] (en): hi", 0, "Me")) == "client"
        assert sn.side(parse_line("[10:00:00] Other [S3] (en): hi", 0, "Me")) == ""
        assert sn.side(parse_line("[10:00:00] Me (en): hi", 0, "Me")) == "team"


# ---------- acceptance 3: red only for a new direct question ----------
def test_a_red_re_ask_is_shown_orange(tmp_path):
    """Before: a direct question to the PM is red, and the red diet only matched a near-identical topic string, so
    the second red card on the same topic came as red again."""
    eng, clock = _meeting_engine(tmp_path, _resp(level="red", trigger="direct_question"))
    _feed(eng, clock, "[10:00:00] Other [S2] (en): Alex, can we sync the Ledgerly prices with Bluebird?", 1, 36001)
    _feed(eng, clock, "[10:01:10] Other [S2] (en): Alex, what does the vendor contract say about refunds there?", 2, 36071)
    tips, _ = _out(tmp_path)
    full = _shown(tips)
    assert len(full) == 2, full
    assert full[0]["level"] == "red"
    assert full[1]["level"] == "orange" and full[1]["gist"].startswith("🟠"), full[1]
    early = [t for t in tips if t.get("partial") and t.get("uid") == full[1]["uid"]]
    assert all(t["level"] == "orange" for t in early), early


def _stream_red(eng, raw, n, trigger, head_only):
    """Drive the streamed first line by hand (the fake provider sends the whole JSON at once): a red gist with no
    topic yet, then with its topic."""
    from livetips_m0.engine import TipRun
    from livetips_m0.transcript import parse_line
    run = TipRun(parse_line(raw, n, "Me"), trigger, {"line_id": n}, None, "a{}-1".format(n))
    head = '{"gist": "🎯 Mike wants the store listing to say the same", "level": "red"'
    eng._early_gist(run, head + ', "phrase": "We are')
    if not head_only:
        eng._early_gist(run, head + ', "topic": "{}", "phrase": "We are'.format(TOPICS[1]))
    return run


def test_a_red_first_line_waits_for_its_topic(tmp_path):
    """Review round 4: a red first line streams before its topic, and judged by its gist alone (other words than the
    topic) a repeat on a shown topic came through red. It now waits for the topic, which streams next, and is held."""
    eng, clock = _meeting_engine(tmp_path, _resp(), answer_any=True)
    _feed(eng, clock, Q1, 1, 36001)
    clock["t"] = 36021
    raw = "[10:00:20] Other [S2] (en): Alex, so can the Ledgerly prices match Bluebird?"
    run = _stream_red(eng, raw, 2, "direct_question", head_only=True)
    assert run.shown is False and not [t for t in eng.tips if t.get("uid") == run.uid], eng.tips
    run = _stream_red(eng, raw, 3, "direct_question", head_only=False)
    assert run.shown is None and run.span.get("topic_gate") == "topic_repeat", run.span
    assert not [t for t in eng.tips if t.get("uid") == run.uid]


def test_a_red_first_line_on_a_new_topic_is_shown_red_once_its_topic_streams(tmp_path):
    eng, clock = _meeting_engine(tmp_path, _resp(), answer_any=True)
    clock["t"] = 36001
    run = _stream_red(eng, "[10:00:00] Other [S2] (en): Alex, can we sync the Ledgerly prices with Bluebird?", 1,
                      "direct_question", head_only=False)
    assert run.shown is True, run.span
    early = [t for t in eng.tips if t.get("uid") == run.uid]
    assert early and early[0]["level"] == "red", early


def test_a_red_warning_first_line_does_not_wait(tmp_path):
    """A warning is never held, so its red first line is shown at once, topic or not (as before)."""
    eng, clock = _meeting_engine(tmp_path, _resp(), answer_any=True)
    _feed(eng, clock, Q1, 1, 36001)
    clock["t"] = 36021
    run = _stream_red(eng, "[10:00:20] Other [S2] (en): We also need refunds in the store.", 2, "new_requirement",
                      head_only=True)
    assert run.shown is True, run.span


def test_demote_keeps_other_levels():
    assert tg.demote({"level": "red", "gist": "🎯 X"}) == {"level": "orange", "gist": "🟠 X"}
    assert tg.demote({"level": "info", "gist": "📌 X"}) == {"level": "info", "gist": "📌 X"}


# ---------- acceptance 5: no two cards a minute apart that contradict ----------
def test_contradiction_on_one_fact():
    a = {"kind": "tip", "topic": "Ledgerly sync", "phrase": "Ledgerly sync was not in Stage 4."}
    b = {"kind": "tip", "topic": "Ledgerly sync scope", "phrase": "Ledgerly sync was in Stage 4."}
    assert tg.contradicts(a, b) and tg.contradicts(b, a)
    # two facts, not one: "not in Stage 4" and "planned for Stage 5"
    c = {"kind": "tip", "topic": "Ledgerly sync", "phrase": "It is planned for Stage 5, the change is small."}
    assert not tg.contradicts(a, c)
    # the same fact said twice agrees
    assert not tg.contradicts(a, dict(a, phrase="Sync with Ledgerly was not part of Stage 4 either."))
    # a negation far from the fact is not about it
    d = {"kind": "tip", "topic": "Ledgerly sync", "phrase": "Not started yet, it is an item of Stage 4 now."}
    assert not tg.contradicts(b, d)
    # answers that open with opposite yes and no to one question
    y = {"kind": "answer", "q": "Was Ledgerly in Stage 4?", "gist": "🔎 Yes, Ledgerly for subscriptions was in it."}
    n = {"kind": "answer", "q": "Was Ledgerly in Stage 4?", "gist": "🎯 Mike asks if Ledgerly was in Stage 4: no, it moved."}
    assert tg.verdict(y) == 1 and tg.verdict(n) == -1 and tg.contradicts(n, y)
    # other topic: no contradiction
    assert not tg.contradicts(a, {"kind": "tip", "topic": "Audit logs", "phrase": "Audit logs were in Stage 4."})


def test_contradiction_window_is_60_s():
    g = tg.TopicGate()
    g.record({"kind": "tip", "topic": "Ledgerly sync", "phrase": "Ledgerly sync was not in Stage 4."}, "", 0.0, "a")
    b = {"kind": "tip", "topic": "Ledgerly sync scope", "phrase": "Ledgerly sync was in Stage 4."}
    assert g.contradiction(b, 59.0, "b") == "contradicts"
    assert g.contradiction(b, 61.0, "b") is None


def test_a_search_answer_that_contradicts_the_card_on_screen_is_held(tmp_path, monkeypatch):
    """Before: a search's answer passed no check at all; on a client call two answers 6 s apart said "not in
    Stage 4" and "in Stage 4"."""
    from livetips_m0 import deep

    def tip(model, user):
        if "ROLE classify" in user:
            return json.dumps({"need_tip": True, "level": "orange", "trigger": "question_any", "topic": "scope"})
        return json.dumps({"gist": "🟠 Mike asks if Ledgerly sync was in Stage 4", "level": "orange", "topic": "Ledgerly sync scope",
                           "phrase": "Ledgerly sync was not in Stage 4, it is planned later."})
    eng, clock = _meeting_engine(tmp_path, tip, answer_any=True)
    _feed(eng, clock, "[10:00:00] Other [S2] (en): Was the Ledgerly sync in Stage 4?", 1, 36001)
    eng._lookup_ok = lambda: True
    eng._prep_provider = lambda: None
    eng._project_snippets = lambda *a, **k: []
    answers = iter([{"answered": True, "gist": "Yes, Ledgerly sync was in Stage 4.", "phrase": "Ledgerly sync was in Stage 4."},
                    {"answered": True, "gist": "The audit log export ships on Friday.", "phrase": "Audit log export ships Friday."}])
    monkeypatch.setattr(deep, "local_lookup", lambda *a, **k: next(answers))
    clock["t"] = 36010
    eng.topic_gate.cfg["window_s"] = 0                 # no topic repeat: only the contradiction check is left
    eng._run_deep("Ledgerly sync scope in Stage 4", "quiet", [])
    clock["t"] = 36020
    eng._run_deep("audit log export date", "quiet", [])
    tips, timing = _out(tmp_path)
    answers_shown = [t for t in tips if t.get("kind") == "answer"]
    assert [a["gist"] for a in answers_shown] == ["🔎 The audit log export ships on Friday."], answers_shown
    assert [s for s in timing if s.get("outcome") == "contradicts"], timing


def test_a_searched_answer_on_a_shown_topic_counts_as_one_of_its_re_asks(tmp_path):
    """Before: live, an answer of the engine's own search did not count toward the topic's 1 + reask_max cards while
    the replay counted it, so live a topic could get more cards than the replay's numbers said."""
    eng, clock = _meeting_engine(tmp_path, _resp(), answer_any=True)
    with eng.lock:
        eng.topic_gate.record({"topic": "Ledgerly and Bluebird prices"}, "Can we sync the Ledgerly prices?", 36000.0, "u1")
    for i, n in enumerate(("27", "85")):        # each brings a number the topic has not had: shown
        out = {"kind": "answer", "uid": "s{}".format(i), "q": "Ledgerly and Bluebird prices",
               "gist": "🔎 The Ledgerly price is {} per month.".format(n)}
        assert eng._answer_held(out, "Ledgerly and Bluebird prices", "quiet", 36010.0 + i) is False
    assert [t.reasks for t in eng.topic_gate.topics] == [2]
    out = {"kind": "answer", "uid": "s9", "q": "Ledgerly and Bluebird prices", "gist": "🔎 The Ledgerly price is 61 now."}
    assert eng._answer_held(out, "Ledgerly and Bluebird prices", "quiet", 36020.0) is True


def test_retract_frees_the_topic(tmp_path):
    eng, clock = _meeting_engine(tmp_path, _resp(), answer_any=True)
    with eng.lock:
        eng.topic_gate.record({"topic": "Ledgerly and Bluebird prices"}, "Can we sync them?", 36000.0, "u1")
    eng._retract("u1")
    assert eng.topic_gate.judge({"topic": "Ledgerly prices"}, "Can we sync them?", 36010.0, "u2") == (None, False)


# ---------- acceptance 4 (mechanics): the replay on a saved call ----------
def _saved_call(tmp_path, cards, lines):
    md = tmp_path / "2026-01-05-1000-demo.app.md"
    md.write_text("# Live transcript: demo\n\n- Channels: Me = microphone, Other = system audio\n\n"
                  + "".join("[{}] {}: {}\n".format(t, who, x) for t, who, x in lines), encoding="utf-8")
    tips = call_layout.sidecar_of(md, ".tips.jsonl")
    tips.parent.mkdir(parents=True, exist_ok=True)
    tips.write_text("".join(json.dumps(c) + "\n" for c in cards), encoding="utf-8")
    return md


def test_replay_keeps_the_first_card_and_drops_the_reworded_repeats(tmp_path):
    lines = [("10:00:{:02d}".format(i * 10), "Other [S2] (en)", "The Ledgerly prices still differ from Bluebird, right?")
             for i in range(6)]
    cards = [{"kind": "tip", "engine": "app", "uid": "u{}".format(i), "src": "10:00:{:02d}".format(i * 10),
              "at": "10:00:{:02d}".format(i * 10 + 5), "level": "red" if i == 3 else "orange", "topic": TOPICS[i % 4],
              "gist": GISTS[i % 4], "phrase": "Price sync is planned, case {}.".format(i)} for i in range(6)]
    cards.append({"kind": "answer", "engine": "app", "q": "Was Ledgerly in Stage 4?", "gist": "🎯 Mike asks: no, it moved.",
                  "src": "10:00:58", "at": "10:00:59", "level": "red"})
    help_now = {"kind": "tip", "engine": "app", "src": "10:00:50", "at": "10:00:57", "level": "red", "topic": TOPICS[0],
                "gist": "🆘 HELP NOW on the Ledgerly prices"}      # HELP NOW has no uid: never held
    cards.insert(-1, help_now)
    md = _saved_call(tmp_path, cards, lines)
    assert help_now in tg.load_saved(md)[2]
    res = tg.compare(md)
    assert res["before"]["tips_and_answers"] == 7
    assert res["after"]["tips_and_answers"] == 2            # the first card and the PM's typed question
    assert res["after"]["per_topic_top"][0] <= 3
    assert res["dropped"] == {"topic_repeat": 5}
    assert res["after"]["cq2"]["repeats"] < res["before"]["cq2"]["repeats"]


def test_rules_carry_the_gate_defaults():
    r = tg.load_rules()
    assert r["window_s"] == 600 and r["cover_window_s"] == 180 and r["contradiction_window_s"] == 60  # PB-248 and r["enabled"] is True
    assert set(tg.DEFAULTS) <= set(r)


# ---------- review round 2: scope of the gate ----------
def test_an_interview_call_does_not_hold_its_tips(tmp_path):
    """Before: on an interviewer call the ordinary tips (with the interviewer note) went through the gate, so a
    repeat was held for good: the other side mostly answers there and only a new question reopens a topic."""
    got = {}
    for on in (True, False):
        d = tmp_path / str(on)
        d.mkdir()
        eng, clock = _meeting_engine(d, _resp(), answer_any=True, call_type="interview", hiring_role="interviewer",
                                     topic_gate={"enabled": on})
        _feed(eng, clock, Q1, 1, 36001)
        _feed(eng, clock, Q2, 2, 36021)
        _feed(eng, clock, Q3, 3, 36041)
        tips, timing = _out(d)
        assert not [s for s in timing if str(s.get("outcome", "")).startswith("topic_")], timing
        got[on] = [(t.get("level"), t.get("gist")) for t in _shown(tips)]
    assert got[True] and got[True] == got[False]              # the same cards as with the gate off


def test_an_interview_call_does_not_hold_a_search_answer(tmp_path):
    shown = {"kind": "tip", "uid": "t1", "topic": "Ledgerly and Bluebird prices", "phrase": "Price sync is planned."}
    repeat = {"kind": "answer", "uid": "q1", "q": "Ledgerly and Bluebird prices", "gist": "🔎 Price sync is planned."}
    held = {}
    for role in ("", "interviewer"):
        eng, _ = _meeting_engine(tmp_path / (role or "client"), _resp(), call_type="interview" if role else "auto",
                                 hiring_role=role)
        eng.topic_gate.record(shown, Q1, 36001.0, "t1")
        held[role] = eng._answer_held(dict(repeat), "Ledgerly and Bluebird prices", "quiet", 36020.0)
    assert held == {"": True, "interviewer": False}


def test_the_gate_switched_off_holds_nothing(tmp_path):
    eng, clock = _meeting_engine(tmp_path, _resp(), answer_any=True, topic_gate={"enabled": False})
    _feed(eng, clock, Q1, 1, 36001)
    _feed(eng, clock, Q2, 2, 36021)
    _feed(eng, clock, Q3, 3, 36041)
    _, timing = _out(tmp_path)
    assert not [s for s in timing if str(s.get("outcome", "")).startswith("topic_")], timing
    assert not eng.topic_gate.judge({"topic": TOPICS[0]}, Q2, 36050.0, "x")[0]


# ---------- review round 3: the PM's own question and the engine's own ask search ----------
NO = {"kind": "tip", "topic": "Ledgerly sync scope", "phrase": "Ledgerly sync was not in Stage 4, it is planned later."}
YES = {"kind": "answer", "uid": "d1", "q": "Was the Ledgerly sync in Stage 4?",
       "gist": "🔎 Yes, Ledgerly sync was in Stage 4.", "phrase": "Ledgerly sync was in Stage 4."}


def _retracts(d):
    return [t["uid"] for t in _out(d)[0] if t.get("kind") == "retract"]


def test_the_answer_to_the_pms_question_takes_away_the_card_it_contradicts(tmp_path):
    """Before: the answer to a typed question (never held) was only remembered, so the card on screen that said the
    opposite a few seconds earlier stayed next to it ("not in Stage 4" and "in Stage 4")."""
    eng, _ = _meeting_engine(tmp_path, _resp())
    with eng.lock:
        eng.topic_gate.record(dict(NO, uid="t1"), YES["q"], 36001.0, "t1")
    assert eng._answer_held(dict(YES), YES["q"], "ask", 36010.0) is False
    assert _retracts(tmp_path) == ["t1"]
    # a card more than a minute old is not taken away
    old = tmp_path / "old"
    eng2, _ = _meeting_engine(old, _resp())
    with eng2.lock:
        eng2.topic_gate.record(dict(NO, uid="t1"), "", 36001.0, "t1")
    eng2._answer_held(dict(YES), YES["q"], "ask", 36070.0)
    assert _retracts(old) == []


def test_a_typed_answer_gets_a_uid_and_its_search_answer_replaces_it(tmp_path, monkeypatch):
    """The call's own case: the quick answer to the PM's typed question said no, the search for the same question 6 s
    later said yes. The quick answer had no uid, so nothing could take it away; now it has one and goes."""
    from livetips_m0 import deep

    def resp(model, user):
        return json.dumps({"gist": "🎯 Ledgerly sync was not in Stage 4, it moved", "level": "red", "topic": "ask",
                           "phrase": "Ledgerly sync was not in Stage 4.", "answered": False})
    eng, clock = _meeting_engine(tmp_path, resp, deep_lookup=True)
    eng._lookup_ok = lambda: True
    eng._prep_provider = lambda: None
    eng._project_snippets = lambda *a, **k: []
    started = []
    eng._start_deep = lambda q, kind, auto=False, typed=False: started.append((q, kind))
    eng.on_request("ask", YES["q"])
    for f in list(eng.futures):
        f.result(timeout=5)
    typed = [t for t in _out(tmp_path)[0] if t.get("kind") == "answer"]
    assert typed and typed[0]["uid"].startswith("r") and typed[0]["gist"].startswith("🎯 Ledgerly"), typed
    assert started and started[0][1] == "ask", started
    monkeypatch.setattr(deep, "local_lookup", lambda *a, **k: {"answered": True, "gist": "Yes, Ledgerly sync was in Stage 4.",
                                                               "phrase": "Ledgerly sync was in Stage 4."})
    clock["t"] += 6
    eng._run_deep(started[0][0], "ask", [])
    tips, _ = _out(tmp_path)
    assert _retracts(tmp_path) == [typed[0]["uid"]], tips
    assert tips[-1].get("kind") == "answer" and tips[-1]["gist"].startswith("🔎 Yes"), tips[-1]


def _typed_with_a_quiet_search(d, monkeypatch, before):
    """The PM types a question, the quick answer says "answered": true with a "search" (the quiet search runs), and
    the search's answer 6 s later says the opposite. `before` sets the topic up first."""
    from livetips_m0 import deep

    def resp(model, user):
        if "ROLE classify" in user:
            return json.dumps({"need_tip": True, "level": "orange", "trigger": "question_any", "topic": "scope"})
        return json.dumps({"gist": "🎯 Ledgerly sync was not in Stage 4, it moved", "level": "red",
                           "topic": "Ledgerly sync scope", "phrase": "Ledgerly sync was not in Stage 4.",
                           "answered": True, "search": "Ledgerly sync scope in Stage 4"})
    eng, clock = _meeting_engine(d, resp, deep_lookup=True, answer_any=True)
    eng._lookup_ok = lambda: True
    eng._prep_provider = lambda: None
    eng._project_snippets = lambda *a, **k: []
    started = []
    eng._start_deep = lambda q, kind, auto=False, typed=False: started.append((q, kind, {k: v for k, v in dict(auto=auto, typed=typed).items() if v}))
    before(eng, clock)
    del started[:]                                     # only the typed question's search
    eng.on_request("ask", YES["q"])
    for f in list(eng.futures):
        f.result(timeout=5)
    quick = [t for t in _out(d)[0] if t.get("kind") == "answer"]
    assert quick and quick[0]["gist"].startswith("🎯 Ledgerly"), quick
    assert len(started) == 1 and started[0][1] == "quiet", started
    monkeypatch.setattr(deep, "local_lookup", lambda *a, **k: {"answered": True, "gist": "Yes, Ledgerly sync was in Stage 4.",
                                                               "phrase": "Ledgerly sync was in Stage 4."})
    clock["t"] += 6
    q, kind, kw = started[0]
    eng._run_deep(q, kind, [], **kw)
    return quick[0]


def _pm_said_it(eng, clock):
    _feed(eng, clock, "[10:00:00] Me (en): The Ledgerly sync was not in Stage 4, it is planned for the next phase.", 1, 36001)


def _a_tip_on_the_topic(eng, clock):
    _feed(eng, clock, "[10:00:00] Other [S2] (en): Was the Ledgerly sync in Stage 4?", 1, 36001)


@pytest.mark.parametrize("before", [lambda e, c: None, _pm_said_it, _a_tip_on_the_topic], ids=["plain", "covered", "repeat"])
def test_the_quiet_search_of_a_typed_question_replaces_the_quick_answer(tmp_path, monkeypatch, before):
    """Review round 10. Before: a typed question whose quick answer came with a "search" started that search as the
    engine's own quiet one, so its answer was gated (held as a contradiction, a topic repeat or a covered topic) and
    the quick answer had no uid: only the wrong quick "no" stayed. Now it is the answer to the PM's question: shown,
    and it takes the quick answer away."""
    quick = _typed_with_a_quiet_search(tmp_path, monkeypatch, before)
    tips, timing = _out(tmp_path)
    assert tips[-1].get("kind") == "answer" and tips[-1]["gist"].startswith("🔎 Yes"), (tips[-1], timing)
    assert not [s for s in timing if str(s.get("route", "")).startswith("answer_")], timing
    assert quick.get("uid", "").startswith("r"), quick
    assert "searching" not in str(quick.get("note") or ""), quick
    assert quick["uid"] in _retracts(tmp_path), tips


def test_the_quiet_search_of_a_typed_question_with_the_gate_off(tmp_path, monkeypatch):
    """The gate switched off: no uid on the quick answer and nothing taken away, as before PB-105."""
    d = tmp_path / "off"
    d.mkdir()
    from livetips_m0 import deep

    def resp(model, user):
        return json.dumps({"gist": "🎯 Ledgerly sync was not in Stage 4", "level": "red", "topic": "Ledgerly sync scope",
                           "answered": True, "search": "Ledgerly sync scope in Stage 4"})
    eng, clock = _meeting_engine(d, resp, deep_lookup=True, topic_gate={"enabled": False})
    eng._lookup_ok = lambda: True
    eng._prep_provider = lambda: None
    eng._project_snippets = lambda *a, **k: []
    monkeypatch.setattr(deep, "local_lookup", lambda *a, **k: {"answered": True, "gist": "Yes, it was in Stage 4."})
    started = []
    eng._start_deep = lambda q, kind, auto=False, typed=False: started.append((q, kind, {k: v for k, v in dict(auto=auto, typed=typed).items() if v}))
    eng.on_request("ask", YES["q"])
    for f in list(eng.futures):
        f.result(timeout=5)
    q, kind, kw = started[0]
    eng._run_deep(q, kind, [], **kw)
    tips, _ = _out(d)
    answers = [t for t in tips if t.get("kind") == "answer"]
    assert [a["gist"][:1] for a in answers] == ["🎯", "🔎"] and "uid" not in answers[0], answers
    assert _retracts(d) == []


def test_no_ready_answer_is_not_a_no():
    """Before: the English placeholder "No ready answer, searching" read as a "no", so a "yes" card on the same
    question within a minute was held as a contradiction."""
    from livetips_m0.engine import no_ready_answer
    for uk in (False, True):
        c = dict(no_ready_answer("ask", uk), kind="answer", q=YES["q"])
        assert tg.verdict(c) == 0 and not tg.contradicts(c, YES)


def test_an_interview_call_takes_nothing_away(tmp_path):
    eng, _ = _meeting_engine(tmp_path, _resp(), call_type="interview", hiring_role="interviewer")
    with eng.lock:
        eng.topic_gate.record(dict(NO, uid="t1"), "", 36001.0, "t1")
    eng._answer_held(dict(YES), YES["q"], "ask", 36010.0)
    assert _retracts(tmp_path) == []


def test_the_search_a_question_to_the_pm_starts_by_itself_is_gated(tmp_path):
    """Before: the search _asks_to_tips starts for a question to the PM ran as kind "ask", the typed kind, so its
    answer was never held as a repeat (the replay did hold it: a 🔎 answer counts as searched there)."""
    from livetips_m0.transcript import parse_line
    eng, _ = _meeting_engine(tmp_path, _resp())
    with eng.lock:
        eng.topic_gate.record({"kind": "tip", "topic": "Ledgerly and Bluebird prices", "phrase": "Price sync is planned."},
                              Q1, 36001.0, "t1")
    started = []
    eng._start_deep = lambda q, kind, auto=False: started.append((q, kind, auto))
    eng.prompt._brief = "(no brief)"
    eng._submit_tip = lambda *a, **k: None
    line = parse_line(Q2, 5, "Me")
    eng.history.append(line)
    eng._asks_to_tips({"asks": [{"type": "question", "t": line.t, "what": "Ledgerly and Bluebird prices"}]}, [line])
    assert started == [("Ledgerly and Bluebird prices", "ask", True)], started
    repeat = {"kind": "answer", "q": "Ledgerly and Bluebird prices", "gist": "🔎 Price sync is planned."}
    assert eng._answer_held(dict(repeat), repeat["q"], "auto_ask", 36020.0) is True
    assert eng._answer_held(dict(repeat), repeat["q"], "ask", 36021.0) is False    # typed: never held


def test_replay_the_search_for_a_typed_question_replaces_the_quick_answer(tmp_path):
    q = YES["q"]
    cards = [{"kind": "answer", "engine": "app", "q": q, "src": "10:00:00", "at": "10:00:02", "level": "red",
              "gist": "🎯 Mike asks if Ledgerly sync was in Stage 4: no, it moved.",
              "note": "searching the project folder, about 1 min"},
             {"kind": "answer", "engine": "app", "q": q, "src": "10:00:02", "at": "10:00:08", "level": "info",
              "gist": "🔎 Yes, Ledgerly sync was in Stage 4."}]
    md = _saved_call(tmp_path, cards, [("10:00:00", "Other [S2] (en)", q)])
    _, _, after, dropped = tg.load_saved(md)
    assert [c["gist"][:5] for c in after if c.get("kind") == "answer"] == ["🔎 Yes"], after
    assert [d["_why"] for d in dropped] == ["contradicted_later"]
    # review round 10: a typed answer without "searching" (the quiet search the model asked for next to its answer):
    # the search on its question answers the PM too, as live, and replaces the quick answer
    cards[0].pop("note")
    (tmp_path / "quiet").mkdir()
    md2 = _saved_call(tmp_path / "quiet", cards, [("10:00:00", "Other [S2] (en)", q)])
    _, _, after2, dropped2 = tg.load_saved(md2)
    assert [c["gist"][:5] for c in after2 if c.get("kind") == "answer"] == ["🔎 Yes"], after2
    assert [d["_why"] for d in dropped2] == ["contradicted_later"]
    # still gated: a 🔎 answer on another question, and an auto row (the engine's proactive search) on the same one
    for name, change in (("other_q", {"q": "Was the Ledgerly sync in Stage 4 or later?"}), ("auto", {"auto": True})):
        (tmp_path / name).mkdir()
        md3 = _saved_call(tmp_path / name, [cards[0], dict(cards[1], **change)], [("10:00:00", "Other [S2] (en)", q)])
        _, _, after3, dropped3 = tg.load_saved(md3)
        assert [d["gist"][:5] for d in dropped3] == ["🔎 Yes"], (name, dropped3)
        assert dropped3[0]["_why"] != "contradicted_later", (name, dropped3)
        assert [c["gist"][:5] for c in after3 if c.get("kind") == "answer"] == ["🎯 Mik"], (name, after3)


# ---------- review round 5: a spoken question without "?", the heard card, a deferral ----------
NO_MARK = ["Alex, what does the vendor contract say about refunds there",
           "So what does the vendor contract say about refunds there",
           "А що каже договір постачальника про повернення коштів там"]


def test_a_new_question_without_a_question_mark_is_shown_orange(tmp_path):
    """Before (review round 4): speech to text drops the "?", and the gate read a question only by the mark or by its
    very first word, so "Alex, what...", "So what..." or "А що..." on a shown topic was held as a repeat although the
    router had sent it as a question."""
    for i, text in enumerate(NO_MARK):
        d = tmp_path / str(i)
        d.mkdir()
        eng, clock = _meeting_engine(d, _resp(level="red", trigger="direct_question"), answer_any=True)
        _feed(eng, clock, "[10:00:00] Other [S2] (en): Alex, can we sync the Ledgerly prices with Bluebird?", 1, 36001)
        _feed(eng, clock, "[10:01:10] Other [S2] (en): " + text, 2, 36071)
        tips, timing = _out(d)
        full = _shown(tips)
        assert len(full) == 2, (text, full, [s.get("outcome") for s in timing])
        assert full[0]["level"] == "red" and full[1]["level"] == "orange", (text, full)


def test_is_question_skips_a_leading_name_or_filler_but_not_a_statement():
    for q in NO_MARK + ["Alex, so is it ready", "And how long does onboarding take", "Ну, скільки це коштує"]:
        assert tg.is_question(q), q
    for s in ["It is planned for the next phase", "So it is planned for the next phase",
              "Alex, it was in Phase 2", "Це заплановано на наступну фазу"]:
        assert not tg.is_question(s), s


def test_a_question_without_a_comma_after_the_name_passes_by_the_routers_signal(tmp_path):
    """The gate's own reading needs "Alex," with a comma; the router reads the first two words, so "Alex what..."
    passes on its signal alone (this pins the engine's wiring of the router's verdict into the gate)."""
    line = "Alex what does the vendor contract say about refunds there"
    assert not tg.is_question(line)
    eng, clock = _meeting_engine(tmp_path, _resp(level="red", trigger="direct_question"), answer_any=True)
    _feed(eng, clock, "[10:00:00] Other [S2] (en): Alex, can we sync the Ledgerly prices with Bluebird?", 1, 36001)
    _feed(eng, clock, "[10:01:10] Other [S2] (en): " + line, 2, 36071)
    tips, timing = _out(tmp_path)
    assert [s for s in timing if s.get("line_id") == 2 and "question" in s.get("signals", [])], timing
    full = _shown(tips)
    assert len(full) == 2 and full[1]["level"] == "orange", (full, [s.get("outcome") for s in timing])


def test_a_question_verdict_lets_a_new_number_through():
    """Gate level: with a question verdict a new number reopens the topic. Known limit: live, "And for 500 seats" has
    no "?" and no question word in the router's first two words, so it gets no verdict and stays held."""
    g = tg.TopicGate()
    g.record(COVERED_CARD, "Can we sync the Ledgerly prices with Bluebird?", 0.0, "a")
    line = "And for 500 seats"
    assert g.judge({"topic": "Ledgerly prices"}, line, 10.0, "b")[0] == "topic_repeat"
    assert g.judge({"topic": "Ledgerly prices"}, line, 10.0, "b", question=True) == (None, True)
    # a statement the router did not take for a question is still talk
    assert g.judge({"topic": "Ledgerly prices"}, "The Ledgerly prices were 61 last year", 10.0, "b")[0] == "topic_repeat"


def test_a_pm_question_without_a_mark_does_not_cover():
    g = tg.TopicGate()
    g.record(COVERED_CARD, "Can we sync the Ledgerly prices with Bluebird?", 0.0, "a")
    g.cover("And how does the Ledgerly price sync with Bluebird work in March", 10.0)
    assert all(t.covered_at is None for t in g.topics)


def test_a_pm_deferral_does_not_cover_but_an_answer_does():
    """Before (review round 4): "Let me check ... and get back to you" shares the card's words, so it marked the topic
    answered and the client's next question on it got no card, right when the PM needs one."""
    for line in ("Let me check the Ledgerly price sync with Bluebird for March and get back to you.",
                 "I am not sure about the Ledgerly price sync with Bluebird in March, I will check.",
                 "Я уточню синхронізацію цін Ledgerly з Bluebird і повернуся до вас."):
        g = tg.TopicGate()
        g.record(COVERED_CARD, "Can we sync the Ledgerly prices with Bluebird?", 0.0, "a")
        g.cover(line, 10.0)
        assert all(t.covered_at is None for t in g.topics), line
    g = tg.TopicGate()
    g.record(COVERED_CARD, "Can we sync the Ledgerly prices with Bluebird?", 0.0, "a")
    g.cover("The Ledgerly price sync with Bluebird ships on 14 March.", 10.0)
    assert g.topics[0].covered_at == 10.0


def test_a_new_direct_question_on_a_covered_topic_gets_its_heard_card(tmp_path):
    """Before (review round 4): the heard card called the gate without "direct", so a new direct question to the PM on
    a topic answered aloud lost its "heard, searching" card and its search (topic_covered)."""
    from livetips_m0.transcript import parse_line
    eng, _ = _meeting_engine(tmp_path, _resp())
    with eng.lock:
        eng.topic_gate.record(dict(COVERED_CARD, kind="tip"), "Can we sync the Ledgerly prices with Bluebird?", 36001.0, "t1")
        eng.topic_gate.cover("The Ledgerly price sync with Bluebird ships on 14 March.", 36010.0)
    started = []
    eng._start_deep = lambda q, kind, auto=False: started.append((q, kind))
    q = "Who approves the refund policy for the Ledgerly prices"
    line = parse_line("[10:00:30] Other [S2] (en): Alex, " + q.lower(), 3, "Me")
    span = {"line_id": 3, "src": line.t, "to_pm": True}
    eng._heard({"skip": True, "heard": q}, span, line)
    assert span["heard"] == q and started, span
    # the same question to anyone is still covered
    q2 = q + " now"
    span2 = {"line_id": 4, "src": line.t, "to_pm": False}
    eng.cd_heard.clear()
    eng._heard({"skip": True, "heard": q2}, span2, parse_line("[10:00:31] Other [S2] (en): " + q2, 4, "Me"))
    assert span2["heard"] == "topic_covered", span2


# ---------- review round 5: a not-found answer is not a "no", a warning does not use up its topic ----------
YES_TIP = {"kind": "tip", "topic": "Ledgerly sync scope", "phrase": "Yes, Ledgerly sync was in Stage 4."}


def test_only_a_stand_alone_yes_or_no_is_a_verdict():
    """Before: the first word alone decided, so "No direct answer...", "No information...", "No problem" read as a
    no and "Так само", "Так що" as a yes."""
    def tip(p):
        return {"kind": "tip", "topic": "Ledgerly sync", "phrase": p}
    for p in ("No, it moved to Stage 5.", "No.", "Nope - it moved.", "Ні, його перенесли.", "Ні"):
        assert tg.verdict(tip(p)) == -1, p
    for p in ("Yes, it was in Stage 4.", "Yes!", "Так, це було в Stage 4.", "Так"):
        assert tg.verdict(tip(p)) == 1, p
    for p in ("No information on Ledgerly sync timing yet.", "No problem, we can sync it.", "No ready answer, searching",
              "Так само, як у Stage 4.", "Так що синхронізація пізніше.", "Yesterday it was in Stage 4."):
        assert tg.verdict(tip(p)) == 0, p
    assert tg.verdict({"kind": "answer", "q": "x", "gist": "🎯 Mike asks if Ledgerly was in Stage 4: no, it moved."}) == -1


def _not_found(uk, near):
    from livetips_m0 import codriver
    body = codriver.not_found_card({"gist": near} if near else {}, uk)
    return dict(body, kind="answer", q=YES["q"], uid="h1", trigger="heard_answer")


NEAR = ["", "Ledgerly sync was not in Stage 4 of the old plan"]


def test_a_not_found_heard_answer_does_not_take_its_heard_card_away(tmp_path):
    """Before (review round 5): with a "yes" tip on screen, the English not-found answer to a heard card read as a "no",
    was held and took the heard card away with nothing in its place. Its "Nearest: ..." with a negation did too."""
    for uk in (False, True):
        for i, near in enumerate(NEAR):
            d = tmp_path / "{}{}".format(int(uk), i)
            d.mkdir()
            eng, _ = _meeting_engine(d, _resp())
            with eng.lock:
                eng.topic_gate.record(dict(YES_TIP, uid="t1"), YES["q"], 36001.0, "t1")
            assert eng._answer_held(_not_found(uk, near), YES["q"], "heard", 36010.0) is False, (uk, near)
            assert _retracts(d) == [], (uk, near)


def test_a_not_found_answer_on_screen_does_not_hold_a_yes(tmp_path):
    """The reverse order: the not-found answer is shown first, then a valid "yes" tip within a minute is not held."""
    for uk in (False, True):
        for i, near in enumerate(NEAR):
            d = tmp_path / "{}{}".format(int(uk), i)
            d.mkdir()
            eng, _ = _meeting_engine(d, _resp())
            assert eng._answer_held(_not_found(uk, near), YES["q"], "heard", 36001.0) is False
            with eng.lock:
                assert eng.topic_gate.contradiction(YES_TIP, 36010.0, "t2") is None, (uk, near)


def test_a_typed_no_information_answer_does_not_take_a_yes_away(tmp_path):
    eng, _ = _meeting_engine(tmp_path, _resp())
    with eng.lock:
        eng.topic_gate.record(dict(YES_TIP, uid="t1"), YES["q"], 36001.0, "t1")
    for gist in ("🔎 No information on Ledgerly sync timing in Stage 4 yet.",
                 "🔎 Немає інформації про терміни синхронізації Ledgerly у Stage 4."):
        typed = {"kind": "answer", "q": YES["q"], "gist": gist}
        assert eng._answer_held(typed, YES["q"], "ask", 36010.0) is False
        assert _retracts(tmp_path) == [], gist
        # nor a "no" tip: knowing nothing says neither yes nor no
        assert not tg.contradicts(NO, typed) and not tg.contradicts(typed, NO), gist
    # a real "no" still takes it away
    no = {"kind": "answer", "q": YES["q"], "gist": "🔎 No, Ledgerly sync was not in Stage 4."}
    assert eng._answer_held(no, YES["q"], "ask", 36011.0) is False
    assert _retracts(tmp_path) == ["t1"]


WARN = "[10:00:00] Other [S2] (en): We also need the Ledgerly export to go to Boxwell."
ASK = "[10:00:25] Other [S2] (en): Alex, when will the Ledgerly export to Boxwell ship?"


def _warn_then_ask_resp():
    n = {"i": 0}

    def resp(model, user):
        if "ROLE classify" in user:
            return json.dumps({"need_tip": True, "level": "orange", "trigger": "question_any", "topic": "export"})
        n["i"] += 1
        first = n["i"] == 1
        return json.dumps({"gist": ("🟠 New ask: Ledgerly export to Boxwell" if first else
                                    "🎯 Mike asks when the Ledgerly export to Boxwell ships"),
                           "level": "orange" if first else "red",
                           "topic": "Ledgerly export to Boxwell" if first else "Boxwell export ship date",
                           "trigger": "new_requirement" if first else "direct_question",
                           "phrase": "Ledgerly export to Boxwell is not in the current scope." if first else
                                     "The Ledgerly export to Boxwell ships with the next release."})
    return resp


def test_a_warning_does_not_use_up_its_topic(tmp_path):
    """Before (review round 5): a warning is never held but was recorded as the topic's card, so a direct question
    on it 25 s later was judged a re-ask with too few new words and got no card at all."""
    eng, clock = _meeting_engine(tmp_path, _warn_then_ask_resp(), answer_any=True)
    _feed(eng, clock, WARN, 1, 36001)
    _feed(eng, clock, ASK, 2, 36026)
    tips, timing = _out(tmp_path)
    full = _shown(tips)
    assert len(full) == 2, (full, [s.get("outcome") for s in timing])
    assert full[1]["level"] == "red", full[1]


def test_a_streamed_gist_of_a_warning_leaves_its_topic(tmp_path):
    """Live the first line streams before the trigger, so it is recorded as opening its topic; once the full card
    turns out a warning, that record goes, and the direct question after it is new."""
    from livetips_m0.engine import TipRun
    from livetips_m0.transcript import parse_line
    eng, clock = _meeting_engine(tmp_path, _resp(), answer_any=True)
    clock["t"] = 36001
    run = TipRun(parse_line(WARN, 1, "Me"), "question_any", {"line_id": 1}, None, "a1-1")
    eng._early_gist(run, '{"gist": "🟠 Ledgerly export to Boxwell", "level": "orange", '
                         '"topic": "Ledgerly export to Boxwell", "phrase": "We')
    assert run.shown is True and eng.topic_gate.topics, run.span
    with eng.diet_lock, eng.lock:
        eng._topic_record(run, {"kind": "tip", "level": "orange", "topic": "Ledgerly export to Boxwell",
                                "trigger": "new_requirement", "phrase": "Ledgerly export to Boxwell is new."}, 36003.0)
    assert not eng.topic_gate.topics, eng.topic_gate.topics
    assert eng.topic_gate.judge({"topic": "Ledgerly export to Boxwell"}, ASK, 36026.0, "a2-1",
                                direct=True) == (None, False)


def test_replay_a_warning_does_not_open_its_topic(tmp_path):
    cards = [{"kind": "tip", "engine": "app", "uid": "a1", "src": "10:00:00", "at": "10:00:02", "level": "red",
              "topic": "Ledgerly export to Boxwell", "trigger": "new_requirement", "gist": "🔴 New ask: Ledgerly export"},
             {"kind": "tip", "engine": "app", "uid": "a2", "src": "10:00:25", "at": "10:00:27", "level": "red",
              "topic": "Ledgerly export to Boxwell", "trigger": "direct_question",
              "gist": "🎯 Mike asks when the Ledgerly export to Boxwell ships"}]
    md = _saved_call(tmp_path, cards, [("10:00:00", "Other [S2] (en)", WARN.split(": ", 1)[1]),
                                       ("10:00:25", "Other [S2] (en)", ASK.split(": ", 1)[1])])
    _, _, after, dropped = tg.load_saved(md)
    assert not dropped, dropped
    assert [c["level"] for c in after if c.get("kind") == "tip"] == ["red", "red"]


def test_a_plain_true_or_false_config_switches_the_gate(tmp_path):
    """Before: "topic_gate": false left the gate on and "topic_gate": true stopped the engine at start."""
    assert tg.as_cfg(False) == {"enabled": False} and tg.as_cfg(True) == {"enabled": True}
    assert tg.as_cfg(None) == {} and tg.as_cfg({"window_s": 60}) == {"window_s": 60}
    for v in (False, True):
        d = tmp_path / str(v)
        d.mkdir()
        eng, _ = _meeting_engine(d, _resp(), topic_gate=v)
        assert eng.topic_gate.enabled is v


def test_a_teammate_answer_covers_a_topic_opened_by_a_heard_card(tmp_path):
    from livetips_m0.transcript import parse_line
    eng, _ = _meeting_engine(tmp_path, _resp())
    eng._start_deep = lambda q, kind, auto=False: None
    q = "When will the Ledgerly export to Boxwell ship"
    eng._heard({"skip": True, "heard": q}, {"line_id": 3, "src": "10:00:30"},
               parse_line("[10:00:30] Other [S2] (en): " + q, 3, "Me"))
    assert eng.topic_gate.topics and eng.topic_gate.topics[0].theirs


# ---------- review round 6: one topic per card, a question is matched by most of the topic's words ----------
CAPPED = "Quokka payment status test"           # a topic that had its 2 re-asks


def _capped_gate():
    g = tg.TopicGate({"window_s": 180})    # PB-248: the mechanism at the old window
    for i, t in enumerate((0.0, 20.0, 40.0)):
        g.record({"topic": CAPPED, "phrase": "The Quokka test payment went through."}, "Did the Quokka test payment go?",
                 t, "a" + str(i), reask=i > 0)
    assert len(g.topics) == 1 and g.topics[0].reasks == 2
    return g


def test_a_long_search_question_on_two_words_of_a_topic_is_another_topic():
    """Before (review round 6, 24.11 call): an answer of the engine's own search is keyed by its whole question, and
    2 generic words of it ("payment", "status") were half of a 4-word topic, so a new subject with a new number was
    held as a repeat of the capped topic."""
    g = _capped_gate()
    card = {"kind": "answer", "auto": True,
            "q": "Should the manual payment status of Kestrel tickets split into automatic and manual parts?",
            "gist": "🔎 Kestrel manual split is a Phase 3 row, about 40 hours."}
    assert g.judge(card, card["q"], 60.0, "s1", searched=True) == (None, False)
    # a question with most of the topic's words is still on it
    same = {"kind": "answer", "auto": True, "q": "What is the Quokka test payment status today for the vendor?",
            "gist": "🔎 The Quokka test payment is done."}
    assert g.judge(same, same["q"], 60.0, "s2", searched=True)[0] == "topic_repeat"
    # known limit, pinned: a topic of 3 words or fewer matches a question with 2 of them
    k = tg.stems
    assert tg.same_topic(k("Quokka payment status"), k(card["q"]), False) > 0.5
    assert tg.same_topic(k(CAPPED), k(card["q"]), False) == 0.0
    assert tg.same_topic(k(CAPPED), k("Kestrel split payment status"), True) == 0.5     # two labels: half is enough


def test_a_card_is_judged_on_its_best_matching_topic_not_a_capped_neighbour():
    """Before: the cap was the highest re-ask count of every topic the card matched, so a capped neighbour held a
    card whose own topic (matched fully) had 1 re-ask left."""
    g = _capped_gate()
    g.record({"topic": "Kestrel manual split", "phrase": "Kestrel split is planned."}, "Can Kestrel split it?", 50.0, "b0")
    g.record({"topic": "Kestrel manual split"}, "When does Kestrel split it?", 60.0, "b1", reask=True)
    own = [t for t in g.topics if "kestr" in t.key][0]
    assert own.reasks == 1
    card = {"kind": "answer", "auto": True, "topic": "Kestrel manual split payment status",
            "gist": "🔎 Kestrel manual split is a Phase 3 row, about 40 hours."}
    assert g.judge(card, "", 70.0, "s1", searched=True) == (None, True)
    g.record(card, "", 70.0, "s1", reask=True)
    capped = [t for t in g.topics if "quokk" in t.key][0]
    assert own.reasks == 2 and capped.reasks == 2 and "s1" not in capped.uids   # counted on its own topic only


def test_a_held_card_keeps_alive_only_its_own_topic():
    """Before: every hold moved last_at of every matched topic, so a wrongly matched neighbour stayed alive for
    minutes and kept holding cards."""
    g = _capped_gate()
    g.record({"topic": "Kestrel manual split", "phrase": "Kestrel split is planned."}, "Can Kestrel split it?", 50.0, "b0")
    capped = [t for t in g.topics if "quokk" in t.key][0]
    own = [t for t in g.topics if "kestr" in t.key][0]
    why, _ = g.judge({"topic": "Kestrel manual split payment status"}, "The Kestrel split stays as it is.", 120.0, "b1")
    assert why == "topic_repeat"
    assert own.last_at == 120.0 and capped.last_at == 40.0


def test_the_full_card_after_its_gist_joins_only_the_gists_topic():
    """The streamed gist and its full card share a uid: the full card must not also join a neighbour it matches
    (the best match outside its own topic), or the neighbour gets a re-ask and a fresh window from it."""
    g = _capped_gate()
    capped = g.topics[0]
    g.record({"topic": "Kestrel manual split"}, "Can Kestrel split it?", 50.0, "b0")
    own = [t for t in g.topics if "kestr" in t.key][0]
    g.record({"topic": "Kestrel manual split payment status", "phrase": "Kestrel split is a Phase 3 row."},
             "Can Kestrel split it?", 51.0, "b0", reask=True)
    assert "b0" not in capped.uids and capped.last_at == 40.0 and capped.reasks == 2
    assert own.last_at == 51.0 and own.reasks == 0                    # its own uid: no re-ask of its own topic


def test_replay_a_card_takes_the_other_sides_line_when_the_pm_spoke_in_the_same_second(tmp_path):
    """Before: the replay matched a card's line by the second only and took the first line of that second, the PM's,
    so a repeat on the other side's question was read as a tip on the PM's own line and never held."""
    q = "So can the Ledgerly prices match Bluebird?"
    lines = [("10:00:00", "Other [S2] (en)", "Can we sync the Ledgerly prices with Bluebird?"),
             ("10:00:20", "Me (en)", "Okay, one moment."), ("10:00:20", "Other [S2] (en)", q)]
    cards = [{"kind": "tip", "engine": "app", "uid": "u" + str(i), "src": src, "at": at, "level": "orange",
              "topic": TOPICS[i], "trigger": "question_any", "gist": GISTS[i], "phrase": "Price sync is planned."}
             for i, (src, at) in enumerate((("10:00:00", "10:00:04"), ("10:00:20", "10:00:24")))]
    md = _saved_call(tmp_path, cards, lines)
    _, _, after, dropped = tg.load_saved(md)
    assert [c["uid"] for c in dropped] == ["u1"], dropped


# ---------- review round 8: the cap never holds a new direct question with new facts, held cards do not keep it ----------
def test_a_capped_topic_lets_through_a_direct_question_with_new_numbers():
    """Before (review round 8): a topic that had its 3 cards held every later card, a direct question to the PM with
    new numbers too, and each held card restarted its window, so the topic was held for as long as it was asked."""
    g = _capped_gate()
    t = 60.0
    for i in range(15):
        q = "Mike, is the Quokka test payment {} dollars for {} seats?".format(40 + i, 100 + i)
        assert g.judge({"topic": CAPPED}, q, t, "d" + str(i), direct=True) == (None, True), (i, q)
        g.record({"topic": CAPPED, "phrase": "Not confirmed yet."}, q, t, "d" + str(i), reask=True)
        # the same numbers asked again: held
        assert g.judge({"topic": CAPPED}, q, t + 20, "e" + str(i), direct=True)[0] == "topic_repeat"
        t += 60
    # not to the PM, a teammate's line, or the same wording without a new fact: still held at the cap
    assert g.judge({"topic": CAPPED}, "Is the Quokka test payment 99 dollars?", t, "x1")[0] == "topic_repeat"
    g.topics[0].theirs = True                   # a teammate on the other side's topic asks nothing again
    assert g.judge({"topic": CAPPED}, "Is the Quokka test payment 98 dollars?", t, "x2", direct=True, ours=True)[0] == "topic_repeat"
    g.topics[0].theirs = False                  # an internal call (a teammate's own topic): the new number passes
    assert g.judge({"topic": CAPPED}, "Is the Quokka test payment 98 dollars?", t, "x2", direct=True, ours=True) == (None, True)
    assert g.judge({"topic": CAPPED}, "Mike, did the Quokka test payment go through?", t, "x3", direct=True)[0] == "topic_repeat"
    # a remark the model labelled a direct question is no question: an "I'll" or a capitalised word is no new name
    for line in ("The Quokka test payment is fine, and later I’ll send the receipt.",
                 "The Quokka test payment went to Harbor yesterday."):
        assert g.judge({"topic": CAPPED}, line, t, "x4", direct=True)[0] == "topic_repeat", line
    assert g.judge({"topic": CAPPED}, "The Quokka test payment went to Harbor yesterday.", t, "x5",
                   direct=True, question=True) == (None, True)      # the router's question signal counts
    assert "i'll" not in {a for _, x in tg.clauses("Fine, and later I’ll send it.") for a in x}
    # the answer of a search it starts is still held at the cap: the shown card answers that question
    ans = {"kind": "answer", "auto": True, "topic": CAPPED, "gist": "🔎 The Quokka test payment is 77 dollars."}
    assert g.judge(ans, "", t, "s1", searched=True)[0] == "topic_repeat"


def test_a_capped_topic_asked_without_a_break_gets_one_card_per_window_as_a_re_ask():
    """Before: every held repeat restarted the capped topic's window, so a topic asked about once a minute was held
    for good. Now it gets one card 3 minutes after its last shown one, as a re-ask (orange, never red), and the topic
    stays capped: it does not come back as a new topic with a red card and 3 fresh cards."""
    g = _capped_gate()
    for t in (60.0, 120.0, 180.0, 210.0):
        assert g.judge({"topic": CAPPED}, "Did the Quokka test payment go?", t, "h" + str(t))[0] == "topic_repeat"
    assert g.topics[0].last_at == 210.0 and g.topics[0].shown_at == 40.0      # held cards keep it alive
    assert g.judge({"topic": CAPPED}, "Did the Quokka test payment go?", 221.0, "late") == (None, True)
    card = tg.demote({"topic": CAPPED, "level": "red", "gist": "🎯 Quokka test payment"})
    g.record(card, "Did the Quokka test payment go?", 221.0, "late", reask=True)
    assert card["level"] == "orange" and len(g.topics) == 1 and g.topics[0].shown_at == 221.0
    assert g.judge({"topic": CAPPED}, "Did the Quokka test payment go?", 281.0, "h2")[0] == "topic_repeat"
    # the answer of a search the engine starts is not one of those cards
    ans = {"kind": "answer", "auto": True, "topic": CAPPED, "gist": "🔎 The Quokka test payment is done."}
    assert g.judge(ans, "", 410.0, "s1", searched=True)[0] == "topic_repeat"
    # nor a teammate's line, nor a topic the PM answered aloud
    g.topics[0].theirs = True
    assert g.judge({"topic": CAPPED}, "Did the Quokka test payment go?", 410.0, "t1", ours=True)[0] == "topic_repeat"
    g.topics[0].theirs = False                  # a teammate's own topic (an internal call): the once-per-window card
    assert g.judge({"topic": CAPPED}, "Did the Quokka test payment go?", 410.0, "t2", ours=True) == (None, True)
    g.topics[0].covered_at = 300.0
    assert g.judge({"topic": CAPPED}, "Did the Quokka test payment go?", 410.0, "c1")[0] == "topic_repeat"
    # a topic under its cap asked in the same words without a break: one card per window too
    g2 = tg.TopicGate({"window_s": 180})
    g2.record({"topic": CAPPED, "phrase": "The Quokka test payment went through."}, "Did the Quokka test payment go?", 0.0, "a")
    for t in (60.0, 120.0, 170.0):
        assert g2.judge({"topic": CAPPED}, "Did the Quokka test payment go?", t, "b")[0] == "topic_repeat"
    assert g2.judge({"topic": CAPPED}, "Did the Quokka test payment go?", 180.0, "b") == (None, True)


def test_engine_the_same_red_question_on_a_capped_topic_comes_back_orange_after_the_window(tmp_path):
    eng, clock = _meeting_engine(tmp_path, _resp(level="red", trigger="red_direct_question"), answer_any=True,
                                 topic_gate={"window_s": 180})
    lines = ["Alex, can the Ledgerly prices match Bluebird at 40?", "Alex, can the Ledgerly prices match Bluebird at 41?",
             "Alex, can the Ledgerly prices match Bluebird at 42?"] + ["Alex, can the Ledgerly prices match Bluebird at 42?"] * 6
    for i, q in enumerate(lines):
        _feed(eng, clock, "[10:{:02d}:00] Other [S2] (en): {}".format(i, q), i + 1, 36001 + 60 * i)
    tips, timing = _out(tmp_path)
    shown = _shown(tips)
    assert eng.topic_gate.topics and len(eng.topic_gate.topics) == 1, eng.topic_gate.topics
    assert shown[0]["level"] == "red" and all(s["level"] == "orange" for s in shown[1:]), [s["level"] for s in shown]
    # asked in the same words every minute: one card per 3 minutes, never held for good, never red again
    late = [s["at"] for s in shown if s["at"] >= "10:03:00"]
    assert late == ["10:05:01", "10:08:01"], ([s.get("outcome") for s in timing], [s["at"] for s in shown])


def test_engine_a_red_direct_question_with_new_numbers_on_a_capped_topic_is_shown_orange(tmp_path):
    eng, clock = _meeting_engine(tmp_path, _resp(level="red", trigger="red_direct_question"), answer_any=True)
    for i in range(6):
        raw = "[10:{:02d}:00] Other [S2] (en): Alex, can the Ledgerly prices match Bluebird at {} for {} seats?".format(
            i, 40 + i, 100 + i)
        _feed(eng, clock, raw, i + 1, 36001 + 60 * i)
    tips, timing = _out(tmp_path)
    shown = _shown(tips)
    outcomes = [s.get("outcome") for s in timing if s.get("outcome")]
    # the red diet of its own (diet_red_repeat) may hold one; the topic gate holds none of the new numbers
    assert "topic_repeat" not in outcomes and len(shown) >= 5, (outcomes, shown)
    assert shown[0]["level"] == "red" and all(s["level"] == "orange" for s in shown[1:]), [s["level"] for s in shown]
    # the streamed first line of a re-ask past the cap is orange too
    eng.topic_gate.topics[0].reasks = 5
    run = _stream_red(eng, "[10:07:00] Other [S2] (en): Alex, can the Ledgerly prices match Bluebird at 77?", 9,
                      "red_direct_question", head_only=False)
    early = [t for t in eng.tips if t.get("uid") == run.uid]
    assert run.shown is True and early and early[0]["level"] == "orange", (run.span, early)


# ---------- review round 9: a request worded as a command asks too ----------
def test_engine_a_new_request_worded_as_a_command_is_shown_orange(tmp_path):
    """Before (review round 9): a new ask needed a "?" or a question word, so the client's "Please walk us through
    the rollback plan..." on a topic with a card 90 s before was held as topic_repeat (main shows it)."""
    for i, (line, shown) in enumerate([
            ("Please walk us through the rollback plan for the Ledgerly migration.", 2),
            ("The Ledgerly data migration works well for us.", 1)]):     # a remark on the topic is still held
        d = tmp_path / str(i)
        d.mkdir()
        eng, clock = _meeting_engine(d, _resp(level="red", trigger="red_direct_question"), answer_any=True)
        _feed(eng, clock, "[10:00:00] Other [S2] (en): Alex, how does the data migration from Ledgerly work?", 1, 36001)
        _feed(eng, clock, "[10:01:30] Other [S2] (en): " + line, 2, 36091)
        tips, timing = _out(d)
        full = _shown(tips)
        assert len(full) == shown, (line, full, [s.get("outcome") for s in timing])
        assert full[0]["level"] == "red" and all(c["level"] == "orange" for c in full[1:]), (line, full)
        if shown == 1:
            assert "topic_repeat" in [s.get("outcome") for s in timing], timing


def test_is_request_reads_a_command_after_a_name_filler_or_please():
    for q in ("Please walk us through the rollback plan", "Alex, please explain the rollback plan",
              "So tell me about the rollback plan", "Show us the rollback plan", "Поясніть, будь ласка, план відкату",
              "Mike, будь ласка, покажіть план відкату", "Розкажи про план відкату"):
        assert tg.is_request(q) and tg.is_ask(q), q
    for s in ("It is planned for the next phase", "Alex, it was in Phase 2", "The rollback plan is ready",
              "Це заплановано на наступну фазу", "We will show it next week"):
        assert not tg.is_ask(s), s
    # the request word itself is no new wording: the same subject asked as a command again is held
    g = tg.TopicGate()
    g.record({"topic": "Ledgerly data migration", "phrase": "Ledgerly data moves in two steps."},
             "How does the Ledgerly data migration work?", 0.0, "a")
    assert g.judge({"topic": "Ledgerly data migration"}, "Please explain the Ledgerly data migration", 60.0, "b")[0] \
        == "topic_repeat"
    assert g.judge({"topic": "Ledgerly data migration"}, "Please walk us through the rollback plan for the migration",
                   60.0, "c") == (None, True)
    # only the opener is dropped: a question's own words that share a stem with a request verb stay new words
    assert g.judge({"topic": "Ledgerly data migration"}, "What about reminders and sharing for the migration?",
                   60.0, "d") == (None, True)
    assert tg.ask_body("Alex, please walk us through the rollback plan") == "the rollback plan"
    # UK polite forms without "чи" are requests too
    for q in ("Можете пояснити план відкату", "Поясните план відкату", "Розкажете про план відкату"):
        assert tg.is_request(q), q


def test_a_pm_answer_opening_with_a_request_word_still_covers():
    g = tg.TopicGate()
    g.record(COVERED_CARD, "Can we sync the Ledgerly prices with Bluebird?", 0.0, "a")
    g.cover("Give me a second, the Ledgerly price sync with Bluebird ships on 14 March.", 10.0)
    assert g.topics[0].covered_at == 10.0


def test_a_name_after_a_filler_is_no_new_fact_on_a_capped_topic():
    """Before (review round 9): on a capped topic "So Mike, did..." read Mike as a new name, so a repeat got through."""
    g = _capped_gate()
    assert g.judge({"topic": CAPPED}, "So Mike, did the Quokka test payment go?", 50.0, "x", direct=True)[0] \
        == "topic_repeat"
    # a name after the addressee is still a new fact
    assert g.judge({"topic": CAPPED}, "So Mike, did the Quokka test payment go to Harbor?", 50.0, "y", direct=True) \
        == (None, True)
    assert tg.unaddressed("So Mike, what is it") == "So you, what is it"
    assert tg.unaddressed("It is fine, Mike") == "It is fine, Mike"
    assert tg.unaddressed("500, is that the seat count?") == "500, is that the seat count?"
    # the same on a topic the PM answered aloud
    g = tg.TopicGate()
    g.record(COVERED_CARD, "Can we sync the Ledgerly prices with Bluebird?", 0.0, "a")
    g.cover("The Ledgerly price sync with Bluebird ships on 14 March.", 10.0)
    assert g.judge({"topic": "Ledgerly and Bluebird prices"}, "So Mike, can we sync the Ledgerly prices with Bluebird?",
                   20.0, "b", direct=True)[0] == "topic_covered"


def test_a_search_answer_after_a_card_that_only_put_it_off_is_shown():
    """Before (review round 9): a topic whose shown card only said "let me confirm and get back to you" held the
    search's plain answer as topic_repeat, so the question was never answered on screen."""
    g = tg.TopicGate()
    g.record({"topic": "Ledgerly SSO with Okta", "phrase": "Let me confirm and get back to you."},
             "Does Ledgerly support SSO with Okta?", 0.0, "a")
    ans = {"kind": "answer", "auto": True, "topic": "Ledgerly SSO with Okta",
           "gist": "🔎 No, Ledgerly does not support SSO with Okta."}
    assert g.judge(ans, "", 20.0, "s", searched=True) == (None, True)
    g.record(ans, "", 20.0, "s")
    # once answered, the same answer again is held
    assert g.judge(dict(ans), "", 40.0, "s2", searched=True)[0] == "topic_repeat"
    # live order: the streamed first line (no claim) is recorded first, then the full card under the same uid
    g = tg.TopicGate()
    g.record({"topic": "Ledgerly SSO with Okta", "gist": "🟠 Ledgerly SSO with Okta"}, "Does Ledgerly support SSO?", 0.0, "a")
    g.record({"topic": "Ledgerly SSO with Okta", "phrase": "Let me confirm and get back to you."},
             "Does Ledgerly support SSO?", 1.0, "a")
    assert g.judge(dict(ans), "", 20.0, "s", searched=True) == (None, True)
    # a topic with a real answer, or one the PM answered aloud, still holds it
    g = tg.TopicGate()
    g.record({"topic": "Ledgerly SSO with Okta", "phrase": "Ledgerly has no SSO with Okta yet."}, "Does Ledgerly support SSO?",
             0.0, "a")
    assert g.judge(dict(ans), "", 20.0, "s", searched=True)[0] == "topic_repeat"


# ---------- review round 11 (fixed in round 12): the contradiction check is held to one question on both of its paths ----------
TWO_FACTS = [("[10:00:00] Other [S2] (en): Was the Ledgerly sync in Stage 4?", "Stage 4",
              "Ledgerly sync was in Stage 4."),
             ("[10:00:20] Other [S2] (en): Is the export to Bluebird in Stage 4?", "Stage 4 export to Bluebird",
              "Export to Bluebird is not in Stage 4.")]


def _two_facts_resp(model, user):
    if "ROLE classify" in user:
        return json.dumps({"need_tip": True, "level": "orange", "trigger": "question_any", "topic": "stage 4"})
    i = 1 if user.rfind("export to Bluebird") > user.rfind("Ledgerly sync in") else 0
    return json.dumps({"gist": "🟠 " + TWO_FACTS[i][1], "level": "orange", "topic": TWO_FACTS[i][1],
                       "trigger": "question_any", "phrase": TWO_FACTS[i][2]})


def test_two_questions_that_name_one_stage_both_show(tmp_path):
    """Before (review round 11, blocker 1): "Ledgerly sync was in Stage 4" and "Export to Bluebird is not in Stage 4"
    answer two questions, and main shows both (their topic labels "Stage 4" and "Stage 4 export to Bluebird" are two
    topics for main). The gate joined the labels, read the shared "Stage 4" as one fact and dropped the 2nd card as a
    contradiction. A clause names one fact only when both cards answer one question."""
    got = {}
    for on in (True, False):
        d = tmp_path / str(on)
        d.mkdir()
        eng, clock = _meeting_engine(d, _two_facts_resp, answer_any=True, topic_gate={"enabled": on})
        for n, (raw, _, _) in enumerate(TWO_FACTS):
            _feed(eng, clock, raw, n + 1, 36001 + 20 * n)
        tips, timing = _out(d)
        assert not [t for t in tips if t.get("kind") == "retract"], tips
        assert not [s for s in timing if s.get("outcome") == "contradicts"], timing
        got[on] = [t.get("phrase") for t in _shown(tips)]
    assert got[True] == got[False] == [p for _, _, p in TWO_FACTS], got


def test_a_clause_contradiction_is_not_read_across_two_questions():
    a = {"kind": "tip", "topic": "Stage 4", "phrase": "Ledgerly sync was in Stage 4."}
    b = {"kind": "tip", "topic": "Stage 4 export to Bluebird", "phrase": "Export to Bluebird is not in Stage 4."}
    assert not tg.contradicts(a, b, qa=TWO_FACTS[0][0].split(": ", 1)[1], qb=TWO_FACTS[1][0].split(": ", 1)[1])
    # one question (asked again in other words): the clause path still holds the flip
    n = dict(a, phrase="Ledgerly sync was not in Stage 4.")
    assert tg.contradicts(a, n, qa="Was the Ledgerly sync in Stage 4?", qb="Did the Ledgerly sync make it into Stage 4?")
    # a question not known (a card recorded without its line): the anchors alone decide, as before
    assert tg.contradicts(a, n)
    # a later line that names nothing is no other question: the flip on one fact is still held (acceptance 5)
    flip = {"kind": "tip", "topic": "Ledgerly sync scope", "phrase": "Ledgerly sync was in Stage 4."}
    assert tg.contradicts(dict(n, topic="Ledgerly sync"), flip, qa="I thought the Ledgerly sync was in Stage 4", qb="So when did it ship?")
    assert tg.other_names(TWO_FACTS[0][0].split(": ", 1)[1], TWO_FACTS[1][0].split(": ", 1)[1])
    assert not tg.other_names("Was the Ledgerly sync in Stage 4?", "So when did it ship?")


def test_a_line_of_two_sentences_still_asks_one_question():
    """Before (review round 13, blocker 1): _names read the word that opens a later sentence as a name ("Thank",
    "Was"), so two lines with one question in two or three sentences were two questions, and the flip on one fact
    ("Ledgerly sync was in Stage 4" and "... was not in Stage 4") showed both cards (acceptance 5)."""
    qa = "Was the Ledgerly sync in Stage 4? Thank you."
    qb = "Because we planned it. Was the Ledgerly sync in Stage 4?"
    assert not tg.other_names(qa, qb)
    assert tg.same_question(qa, qb)
    a = {"kind": "tip", "topic": "Ledgerly sync", "phrase": "Ledgerly sync was in Stage 4."}
    n = dict(a, phrase="Ledgerly sync was not in Stage 4.")
    assert tg.contradicts(a, n, qa=qa, qb=qb)                       # the "not" check
    y = {"kind": "answer", "q": "x", "gist": "🔎 Yes, Ledgerly sync was in Stage 4."}
    no = {"kind": "answer", "q": "x", "gist": "🎯 Mike asks if Ledgerly sync was in Stage 4: no, it moved."}
    assert tg.contradicts(y, no, qa=qa, qb=qb)                      # the yes/no check
    # a request keeps its sentence marks too ("... in Stage 4. Thanks." gives no name "Thanks")
    assert not tg.other_names("Please walk us through the Ledgerly sync in Stage 4. Thanks.",
                              "Sorry. Was the Ledgerly sync in Stage 4?")
    # two questions still are two: a name of its own on each side
    assert tg.other_names("Thanks. Was the Ledgerly sync in Stage 4?", "Sure. Is the Bluebird export in Stage 4?")
    # a name that opens a later sentence is still a name: a yes on Okta and a no on Azure both show
    qo, qz = "Okay. Okta SSO, is that supported?", "Okay. Azure SSO, is that supported?"
    assert tg.other_names(qo, qz)
    assert not tg.contradicts({"kind": "tip", "topic": "SSO support", "phrase": "Yes, it is supported."},
                              {"kind": "tip", "topic": "SSO support", "phrase": "No, not yet."}, qa=qo, qb=qz)


# ---------- review round 13 (fixed in round 14): a new name on a fresh topic is a new fact, as on a capped or covered one ----------
SSO = {"topic": "Ledgerly SSO", "phrase": "Ledgerly supports SSO with Okta."}


def _sso_gate(line="Does Ledgerly support SSO with Okta?"):
    g = tg.TopicGate()
    g.record(SSO, line, 0.0, "a")
    return g


def test_a_new_system_name_on_a_fresh_topic_passes_as_a_re_ask():
    """Before (review round 13, blocker 2): on a topic with re-asks left and nobody's answer aloud, only a new number
    was a new fact (new_ask), so "And does Ledgerly SSO support Azure?" was held as a repeat, while the same line
    passed on a capped or a covered topic (_new_fact reads names too)."""
    for q in ("And does Ledgerly SSO support Azure?", "Ledgerly SSO with Azure as well?", "And does it support Azure?",
              "So Mike, Ledgerly SSO with Azure?", "Does Ledgerly SSO support Okta, Azure?"):
        g = _sso_gate()
        assert g.judge({"topic": "Ledgerly SSO"}, q, 20.0, "b", direct=True) == (None, True), q   # a re-ask: orange
        g.record({"topic": "Ledgerly SSO", "phrase": "Azure works too."}, q, 20.0, "b", reask=True)
        assert g.topics[0].reasks == 1
        # the same name asked again is a repeat
        assert g.judge({"topic": "Ledgerly SSO"}, "Does Ledgerly SSO support Azure?", 40.0, "c")[0] == "topic_repeat", q
    g = _sso_gate()
    # a statement with the new name is talk, a teammate on the other side's question asks nothing again
    assert g.judge({"topic": "Ledgerly SSO"}, "Ledgerly SSO with Azure is what we use.", 20.0, "b")[0] == "topic_repeat"
    g.topics[0].theirs = True
    assert g.judge({"topic": "Ledgerly SSO"}, "Does Ledgerly SSO support Azure?", 20.0, "b", ours=True)[0] == "topic_repeat"
    # the names the topic had are no new fact, wherever the line says them, and who is asked is none either
    for first, again in (("Ledgerly SSO with Okta?", "Does Ledgerly support SSO with Okta?"),
                         ("Does Ledgerly support SSO with Okta?", "Okta SSO for Ledgerly, is that there?"),
                         ("Does Ledgerly support SSO with Okta?", "So Mike, does Ledgerly support SSO with Okta?"),
                         ("Does Ledgerly support SSO with Okta?", "I’d like to know, does Ledgerly SSO support Okta?"),
                         ("Does Ledgerly support SSO with Okta?", "Mike, please explain the Ledgerly SSO with Okta."),
                         ("Does Ledgerly support SSO with Okta?", "Support for Ledgerly SSO with Okta?"),
                         # known limit: a new name that opens the line is read as an ordinary first word
                         ("Does Ledgerly support SSO with Okta?", "Azure for Ledgerly SSO?")):
        assert _sso_gate(first).judge({"topic": "Ledgerly SSO"}, again, 20.0, "b", direct=True)[0] == "topic_repeat", again
    # a word that opens a sentence is no new name on a capped topic, a covered one or a search's answer either
    for q in ("Mike, did the Quokka test payment go? Customers keep asking.", "Quick one, did the Quokka test payment go?"):
        assert _capped_gate().judge({"topic": CAPPED}, q, 50.0, "x", direct=True)[0] == "topic_repeat", q
    g = _sso_gate()
    g.cover("Yes, Ledgerly supports SSO with Okta on every plan we sell.", 10.0)
    assert g.judge({"topic": "Ledgerly SSO"}, "Support for Ledgerly SSO with Okta?", 20.0, "b", direct=True)[0] == "topic_covered"
    assert g.judge({"topic": "Ledgerly SSO"}, "And does it support Azure?", 20.0, "b", direct=True) == (None, True)
    ans = {"kind": "answer", "auto": True, "topic": "Ledgerly SSO", "gist": "🔎 Is supported with Okta. Works on every plan."}
    assert _sso_gate().judge(ans, "", 20.0, "s", searched=True)[0] == "topic_repeat"
    # the cap still holds: 1 + reask_max cards, then a name the topic had is held
    g = _sso_gate()
    for i, name in enumerate(("Azure", "Duo")):
        q = "Does Ledgerly SSO support {}?".format(name)
        assert g.judge({"topic": "Ledgerly SSO"}, q, 20.0 + i, "r" + str(i)) == (None, True), q
        g.record({"topic": "Ledgerly SSO", "phrase": name + " works."}, q, 20.0 + i, "r" + str(i), reask=True)
    assert g.judge({"topic": "Ledgerly SSO"}, "Does Ledgerly SSO support Azure?", 30.0, "x", direct=True)[0] == "topic_repeat"


def _sso_resp(model, user):
    """A forced-red direct question on Ledgerly SSO (it skips the orange rate diet, as in the capped engine test);
    its two topic labels share two words, one topic for the gate."""
    name = "Azure" if user.rfind("Azure") > user.rfind("with Okta") else "Okta"
    if "ROLE classify" in user:
        return json.dumps({"need_tip": True, "level": "orange", "trigger": "question_any",
                           "topic": "Ledgerly SSO with " + name})
    return json.dumps({"gist": "🎯 Ledgerly SSO with " + name, "level": "red",
                       "topic": "Ledgerly SSO with " + name, "trigger": "red_direct_question",
                       "phrase": "Ledgerly supports SSO with " + name + "."})


def test_engine_a_new_system_name_on_a_fresh_topic_is_shown_orange(tmp_path):
    eng, clock = _meeting_engine(tmp_path, _sso_resp, answer_any=True)
    _feed(eng, clock, "[10:00:00] Other [S2] (en): Alex, does Ledgerly support SSO with Okta?", 1, 36001)
    _feed(eng, clock, "[10:00:20] Other [S2] (en): And does Ledgerly SSO support Azure?", 2, 36021)
    tips, timing = _out(tmp_path)
    shown = _shown(tips)
    assert len(shown) == 2 and "topic_repeat" not in [s.get("outcome") for s in timing], (shown, timing)
    assert [s["level"] for s in shown] == ["red", "orange"], [s["level"] for s in shown]


# ---------- review round 15 (fix round 9): a short follow-up question is a new ask ----------
def _one_label_resp(trigger):
    """Every card on one topic label, as the model labels a follow-up on the subject of the first card."""
    def resp(model, user):
        if "ROLE classify" in user:
            return json.dumps({"need_tip": True, "level": "orange", "trigger": "question_any", "topic": "Ledgerly SSO"})
        red = trigger == "red_direct_question"
        return json.dumps({"gist": ("🎯" if red else "🟠") + " Ledgerly SSO", "level": "red" if red else "orange",
                           "topic": "Ledgerly SSO", "trigger": trigger, "phrase": "Ledgerly supports SSO with Okta."})
    return resp


def test_engine_a_short_follow_up_question_is_shown_orange(tmp_path):
    """Before (review round 15, blocker): a new wording needed 2 stems the topic had not had, so a short follow-up
    with one content word ("How much does it cost?", "When can we start?", "And the timeline?") was held as
    topic_repeat, direct to the PM or not, while its Ukrainian twin passed by its question word ("Скільки..."). A
    restatement of the answer stays a repeat ("So SSO works with Okta, right?", "Okta SSO is supported then?")."""
    cases = [(t, line, shown) for t in ("red_direct_question", "question_any") for line, shown in (
        ("How much does it cost?", 2), ("When can we start?", 2), ("And the timeline?", 2),
        ("So SSO works with Okta, right?", 1), ("Okta SSO is supported then?", 1))]
    for i, (trigger, line, shown) in enumerate(cases):
        d = tmp_path / str(i)
        d.mkdir()
        eng, clock = _meeting_engine(d, _one_label_resp(trigger), answer_any=True)
        _feed(eng, clock, "[10:00:00] Other [S2] (en): Alex, does Ledgerly support SSO with Okta?", 1, 36001)
        _feed(eng, clock, "[10:01:30] Other [S2] (en): " + line, 2, 36091)
        tips, timing = _out(d)
        full = _shown(tips)
        assert len(full) == shown, (trigger, line, full, [s.get("outcome") for s in timing])
        assert all(c["level"] == "orange" for c in full[1:]), (line, full)
        if shown == 1:
            assert "topic_repeat" in [s.get("outcome") for s in timing], (line, timing)


def test_engine_two_short_follow_ups_in_quick_succession_are_shown_orange(tmp_path):
    """The reviewer's second case: "And the timeline?" and "How much does it cost?" 20 s apart, not direct to the PM,
    were both held as topic_repeat; each is a new question on the topic. The topic gate holds neither; the third
    orange card in 40 s still meets the usual orange rate limit (diet_meeting_rate), not this gate."""
    eng, clock = _meeting_engine(tmp_path, _one_label_resp("question_any"), answer_any=True)
    _feed(eng, clock, "[10:00:00] Other [S2] (en): Does Ledgerly support SSO with Okta?", 1, 36001)
    _feed(eng, clock, "[10:00:20] Other [S2] (en): And the timeline?", 2, 36021)
    _feed(eng, clock, "[10:00:40] Other [S2] (en): How much does it cost?", 3, 36041)
    tips, timing = _out(tmp_path)
    outcomes = [s.get("outcome") for s in timing]
    assert outcomes == ["emitted", "emitted", "diet_meeting_rate"], outcomes
    assert len(_shown(tips)) == 2 and all(c["level"] == "orange" for c in _shown(tips)), (_shown(tips), outcomes)


def test_new_ask_takes_one_new_word_in_a_short_question_only():
    g = _sso_gate()
    for q in ("How much does it cost?", "When can we start?", "And the timeline?", "Скільки це коштує?",
              "Коли можемо почати?", "А терміни?", "What about the price?"):
        assert g.new_ask(q, g.topics), q
    for q in ("So SSO works with Okta, right?", "Okta SSO is supported then?", "Does Ledgerly support SSO with Okta?",
              "And SSO?", "Are you sure?", "Is that correct?", "Mike, is that true?", "Ви впевнені?", "Точно?",
              # a remark is talk, however short
              "Sounds good.", "Timeline is fine.", "Would be great.", "Should work.", "Is fine."):
        assert not g.new_ask(q, g.topics), q
    # known limit: a short question with one new word of two passes ("Does SSO work?", one more orange card at most,
    # within the topic's cap), and one that names a new subject with one new word of three is held
    assert g.new_ask("Does SSO work?", g.topics)
    assert not g.new_ask("How much does Ledgerly SSO cost?", g.topics)
    # a covered topic: "Are you sure?" after the PM answered aloud asks nothing new, a short new question does
    g.cover("Yes, Ledgerly supports SSO with Okta on every plan we sell.", 10.0)
    assert g.judge({"topic": "Ledgerly SSO"}, "Are you sure?", 20.0, "b", direct=True)[0] == "topic_covered"
    assert g.judge({"topic": "Ledgerly SSO"}, "How much does it cost?", 20.0, "c", direct=True) == (None, True)


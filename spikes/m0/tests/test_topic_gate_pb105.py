"""PB-105 (owner 25.11): one answer per topic. Tips repeated the same answer every 10-30 s on a client call: the same
topic and the same answer at most once per window unless the other side asks again with new wording or new facts,
no follow-ups once the PM or a teammate answered aloud, a re-ask never red, and no two cards a minute apart that say
the opposite of each other (livetips_m0.topic_gate, rules/diet.yaml > topic_gate)."""
import json

from livetips_m0 import call_layout, topic_gate as tg
from test_engine import _feed, _meeting_engine, _out

Q1 = "[10:00:00] Other [S2] (en): Can we sync the Stripe prices with Facebook?"
Q2 = "[10:00:20] Other [S2] (en): So can the Stripe prices match Facebook?"
Q3 = "[10:00:40] Other [S2] (en): The Stripe prices and Facebook prices, can they match?"

GISTS = ["🟠 Mike asks if Stripe prices can follow Facebook", "🟠 Price sync question about the store listing",
         "🟠 Another word on matching the subscription amounts", "🟠 The billing difference comes up again"]
TOPICS = ["Stripe and Facebook prices", "Stripe prices vs Facebook", "Price sync of Stripe with Facebook",
          "Stripe and Facebook prices again"]


def _resp(level="orange", trigger="question_any"):
    n = {"i": 0}

    def resp(model, user):
        if "ROLE classify" in user:
            return json.dumps({"need_tip": True, "level": "orange", "trigger": "question_any", "topic": "prices"})
        i = n["i"] % len(GISTS)
        n["i"] += 1
        return json.dumps({"gist": GISTS[i] if level != "red" else "🎯" + GISTS[i][1:], "level": level,
                           "topic": TOPICS[i], "trigger": trigger,
                           "phrase": "Price sync with Facebook to match Stripe is planned for the next phase, case {}.".format(i)})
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
    eng, clock = _meeting_engine(tmp_path, _resp(), answer_any=True)
    _feed(eng, clock, Q1, 1, 36001)
    _feed(eng, clock, "[10:03:30] Other [S2] (en): So can the Stripe prices match Facebook?", 2, 36211)
    tips, _ = _out(tmp_path)
    assert len(_shown(tips)) == 2


def test_a_new_question_on_the_topic_passes_and_the_cap_holds():
    g = tg.TopicGate()
    card = {"topic": "Stripe and Facebook prices", "phrase": "Price sync is planned for the next phase."}
    g.record(card, "Can we sync the Stripe prices with Facebook?", 0.0, "a")
    # new wording: a question with stems the topic has not had
    q = "What does the vendor contract say about refunds for annual plans?"
    assert g.judge({"topic": "Stripe prices"}, q, 10.0, "b") == (None, True)
    # a statement on the topic is talk, not a new ask
    assert g.judge({"topic": "Stripe prices"}, "Vendor contracts and refunds for annual plans differ.", 10.0, "b")[0] == "topic_repeat"
    # new facts: a number the topic has not had
    assert g.judge({"topic": "Stripe prices"}, "Is it 49 per month now?", 10.0, "b") == (None, True)
    g.record({"topic": "Stripe prices"}, q, 10.0, "b", reask=True)
    g.record({"topic": "Stripe prices"}, "Is it 49 per month now?", 20.0, "c", reask=True)
    assert g.judge({"topic": "Stripe price sync"}, "Who signs the invoice templates for Canada?", 30.0, "d")[0] == "topic_repeat"


def test_topic_matcher_reads_inflection_and_two_languages():
    k = tg.topic_key
    assert tg.overlap(k({"topic": "Ціни Stripe і Facebook"}), k({"topic": "Синхронізація цін Stripe і Facebook"})) >= 0.5
    assert tg.overlap(k({"topic": "NGINX risk"}), k({"topic": "Ризики Nginx і Java"})) >= 0.5
    assert tg.overlap(k({"topic": "Розділення ручних оплат"}), k({"topic": "Nginx and Java status"})) < 0.5
    assert k({"kind": "answer", "q": "find: release date"}) == tg.stems("release date")


# ---------- acceptance 2: the PM's or a teammate's speech covers the answer ----------
def test_pm_answer_aloud_suppresses_follow_ups(tmp_path):
    eng, clock = _meeting_engine(tmp_path, _resp(), answer_any=True)
    _feed(eng, clock, Q1, 1, 36001)
    _feed(eng, clock, "[10:00:10] Me (en): The Stripe price sync with Facebook is planned for the next phase.", 2, 36011)
    _feed(eng, clock, "[10:00:30] Other [S2] (en): Why can the vendor not change the Stripe prices on Facebook today?", 3, 36031)
    tips, timing = _out(tmp_path)
    assert len(_shown(tips)) == 1
    assert [s for s in timing if s.get("outcome") == "topic_covered"], timing


def test_teammate_answer_aloud_suppresses_follow_ups(tmp_path):
    spk = tmp_path / "speakers.json"
    spk.write_text(json.dumps({"clusters": {"S1": {"name": "Emily R."}, "S2": {"name": "David K."}},
                               "roster": [{"name": "Emily R.", "side": "team"}, {"name": "David K.", "side": None}]}))
    eng, clock = _meeting_engine(tmp_path, _resp(), answer_any=True, speakers_file=str(spk))
    _feed(eng, clock, Q1, 1, 36001)
    _feed(eng, clock, "[10:00:10] Other [S1] (en): The Stripe price sync with Facebook is planned for the next phase.", 2, 36011)
    _feed(eng, clock, "[10:00:30] Other [S2] (en): Why can the vendor not change the Stripe prices on Facebook today?", 3, 36031)
    tips, timing = _out(tmp_path)
    assert len(_shown(tips)) == 1
    assert [s for s in timing if s.get("outcome") == "topic_covered"], timing


def test_a_client_voice_does_not_cover():
    from livetips_m0.engine import SpeakerNames
    from livetips_m0.transcript import parse_line
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "s.json"
        p.write_text(json.dumps({"clusters": {"S1": {"name": "Emily R.", "side": None}, "S2": {"name": "David K.", "side": "client"}},
                                 "roster": [{"name": "Emily R.", "side": "team"}]}))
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
    _feed(eng, clock, "[10:00:00] Other [S2] (en): Alex, can we sync the Stripe prices with Facebook?", 1, 36001)
    _feed(eng, clock, "[10:01:10] Other [S2] (en): Alex, what does the vendor contract say about refunds there?", 2, 36071)
    tips, _ = _out(tmp_path)
    full = _shown(tips)
    assert len(full) == 2, full
    assert full[0]["level"] == "red"
    assert full[1]["level"] == "orange" and full[1]["gist"].startswith("🟠"), full[1]
    early = [t for t in tips if t.get("partial") and t.get("uid") == full[1]["uid"]]
    assert all(t["level"] == "orange" for t in early), early


def test_demote_keeps_other_levels():
    assert tg.demote({"level": "red", "gist": "🎯 X"}) == {"level": "orange", "gist": "🟠 X"}
    assert tg.demote({"level": "info", "gist": "📌 X"}) == {"level": "info", "gist": "📌 X"}


# ---------- acceptance 5: no two cards a minute apart that contradict ----------
def test_contradiction_on_one_fact():
    a = {"kind": "tip", "topic": "Stripe sync", "phrase": "Stripe sync was not in Phase 2."}
    b = {"kind": "tip", "topic": "Stripe sync scope", "phrase": "Stripe sync was in Phase 2."}
    assert tg.contradicts(a, b) and tg.contradicts(b, a)
    # two facts, not one: "not in Phase 2" and "planned for Phase 3"
    c = {"kind": "tip", "topic": "Stripe sync", "phrase": "It is planned for Phase 3, the change is small."}
    assert not tg.contradicts(a, c)
    # the same fact said twice agrees
    assert not tg.contradicts(a, dict(a, phrase="Sync with Stripe was not part of Phase 2 either."))
    # a negation far from the fact is not about it
    d = {"kind": "tip", "topic": "Stripe sync", "phrase": "Not started yet, it is an item of Phase 2 now."}
    assert not tg.contradicts(b, d)
    # answers that open with opposite yes and no to one question
    y = {"kind": "answer", "q": "Was Stripe in Phase 2?", "gist": "🔎 Yes, Stripe for subscriptions was in it."}
    n = {"kind": "answer", "q": "Was Stripe in Phase 2?", "gist": "🎯 Mike asks if Stripe was in Phase 2: no, it moved."}
    assert tg.verdict(y) == 1 and tg.verdict(n) == -1 and tg.contradicts(n, y)
    # other topic: no contradiction
    assert not tg.contradicts(a, {"kind": "tip", "topic": "Audit logs", "phrase": "Audit logs were in Phase 2."})


def test_contradiction_window_is_60_s():
    g = tg.TopicGate()
    g.record({"kind": "tip", "topic": "Stripe sync", "phrase": "Stripe sync was not in Phase 2."}, "", 0.0, "a")
    b = {"kind": "tip", "topic": "Stripe sync scope", "phrase": "Stripe sync was in Phase 2."}
    assert g.contradiction(b, 59.0, "b") == "contradicts"
    assert g.contradiction(b, 61.0, "b") is None


def test_a_search_answer_that_contradicts_the_card_on_screen_is_held(tmp_path, monkeypatch):
    """Before: a search's answer passed no check at all; on the 24.11 call two answers 6 s apart said "not in
    Phase 2" and "in Phase 2"."""
    from livetips_m0 import deep

    def tip(model, user):
        if "ROLE classify" in user:
            return json.dumps({"need_tip": True, "level": "orange", "trigger": "question_any", "topic": "scope"})
        return json.dumps({"gist": "🟠 Mike asks if Stripe sync was in Phase 2", "level": "orange", "topic": "Stripe sync scope",
                           "phrase": "Stripe sync was not in Phase 2, it is planned later."})
    eng, clock = _meeting_engine(tmp_path, tip, answer_any=True)
    _feed(eng, clock, "[10:00:00] Other [S2] (en): Was the Stripe sync in Phase 2?", 1, 36001)
    eng._lookup_ok = lambda: True
    eng._prep_provider = lambda: None
    eng._project_snippets = lambda *a, **k: []
    answers = iter([{"answered": True, "gist": "Yes, Stripe sync was in Phase 2.", "phrase": "Stripe sync was in Phase 2."},
                    {"answered": True, "gist": "The audit log export ships on Friday.", "phrase": "Audit log export ships Friday."}])
    monkeypatch.setattr(deep, "local_lookup", lambda *a, **k: next(answers))
    clock["t"] = 36010
    eng.topic_gate.cfg["window_s"] = 0                 # no topic repeat: only the contradiction check is left
    eng._run_deep("Stripe sync scope in Phase 2", "quiet", [])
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
        eng.topic_gate.record({"topic": "Stripe and Facebook prices"}, "Can we sync the Stripe prices?", 36000.0, "u1")
    for i, n in enumerate(("19", "99")):        # each brings a number the topic has not had: shown
        out = {"kind": "answer", "uid": "s{}".format(i), "q": "Stripe and Facebook prices",
               "gist": "🔎 The Stripe price is {} per month.".format(n)}
        assert eng._answer_held(out, "Stripe and Facebook prices", "quiet", 36010.0 + i) is False
    assert [t.reasks for t in eng.topic_gate.topics] == [2]
    out = {"kind": "answer", "uid": "s9", "q": "Stripe and Facebook prices", "gist": "🔎 The Stripe price is 49 now."}
    assert eng._answer_held(out, "Stripe and Facebook prices", "quiet", 36020.0) is True


def test_retract_frees_the_topic(tmp_path):
    eng, clock = _meeting_engine(tmp_path, _resp(), answer_any=True)
    with eng.lock:
        eng.topic_gate.record({"topic": "Stripe and Facebook prices"}, "Can we sync them?", 36000.0, "u1")
    eng._retract("u1")
    assert eng.topic_gate.judge({"topic": "Stripe prices"}, "Can we sync them?", 36010.0, "u2") == (None, False)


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
    lines = [("10:00:{:02d}".format(i * 10), "Other [S2] (en)", "The Stripe prices still differ from Facebook, right?")
             for i in range(6)]
    cards = [{"kind": "tip", "engine": "app", "uid": "u{}".format(i), "src": "10:00:{:02d}".format(i * 10),
              "at": "10:00:{:02d}".format(i * 10 + 5), "level": "red" if i == 3 else "orange", "topic": TOPICS[i % 4],
              "gist": GISTS[i % 4], "phrase": "Price sync is planned, case {}.".format(i)} for i in range(6)]
    cards.append({"kind": "answer", "engine": "app", "q": "Was Stripe in Phase 2?", "gist": "🎯 Mike asks: no, it moved.",
                  "src": "10:00:58", "at": "10:00:59", "level": "red"})
    md = _saved_call(tmp_path, cards, lines)
    res = tg.compare(md)
    assert res["before"]["tips_and_answers"] == 7
    assert res["after"]["tips_and_answers"] == 2            # the first card and the PM's typed question
    assert res["after"]["per_topic_top"][0] <= 3
    assert res["dropped"] == {"topic_repeat": 5}
    assert res["after"]["cq2"]["repeats"] < res["before"]["cq2"]["repeats"]


def test_rules_carry_the_gate_defaults():
    r = tg.load_rules()
    assert r["window_s"] == 180 and r["contradiction_window_s"] == 60 and r["enabled"] is True
    assert set(tg.DEFAULTS) <= set(r)

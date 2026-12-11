"""PB-248 (owner 11.12): no repeats and nothing stale, project risks only, "❓" only for questions, project search
only for work questions and never "No direct answer". Synthetic lines only (Mike, Emily, invented products)."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

from livetips_m0 import tip_filter, tip_replay, topic_gate

from test_codriver_0100 import _resp
from test_engine import _feed, _meeting_engine, _out

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="module")
def transcriber():
    """The recorder module under its own name and without a sys.path change at collection time (round 2: the gate's
    xdist workers must collect the same tests; the other recorder tests load it the same way)."""
    spec = importlib.util.spec_from_file_location("lt_transcriber_pb248", ROOT / "recorder" / "src" / "transcriber.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["lt_transcriber_pb248"] = mod          # dataclasses look their module up while it loads
    spec.loader.exec_module(mod)
    return mod


# criterion 3: risks
def test_risk_area_project_only():
    assert tip_filter.risk_area("A refund for the Quokka overcharge may cost us the renewal") == "money"
    assert tip_filter.risk_area("The release may slip past Friday") == "deadline"
    assert tip_filter.risk_area("Stage 4 scope may grow without a change request") == "scope"
    assert tip_filter.risk_area("Без доступу до продакшену не перевіримо") == "access"
    assert tip_filter.risk_area("Depends on the vendor approval") == "dependency"
    assert tip_filter.risk_area("Mike's phone may run out of battery") is None
    assert tip_filter.risk_area("The office coffee machine may break again") is None


def test_risk_gate_one_per_topic_per_5_min_and_none_on_standups():
    g = tip_filter.RiskGate()
    meta = {"title": "Ledgerly roadmap review"}
    assert g.why_not("The Ledgerly price sync may slip past the release", 0, meta) is None
    assert g.why_not("Release slip of the Ledgerly price sync", 120, meta) == "risk_repeat"
    assert g.why_not("Release slip of the Ledgerly price sync", 400, meta) is None
    assert g.why_not("Mike's phone may run out of battery", 500, meta) == "risk_not_project"
    for title in ("PM stand-up", "Internal daily", "Дейлі команди"):
        assert tip_filter.RiskGate().why_not("The release may slip", 0, {"title": title}) == "risk_notes_only"
    assert tip_filter.RiskGate().why_not("The release may slip", 0, {"preset": "standup"}) == "risk_notes_only"


# criterion 4: the "❓" marker (recorder) asks only
def test_question_marker_only_for_questions(transcriber):
    q = lambda s: transcriber.question_item(s, "10:00:00", "10:00:01", ["Mike"])
    assert q("Mike, what is the price for Stage 4?")
    assert q("When will the release go out?")
    assert q("So what is the estimate for the export now")
    assert q("Hello Mike, what is the release status?")
    assert q("Коли реліз?")
    for s in ("Hi Mike, how are you?", "Can you hear me?", "The budget is great!", "The estimate for the...",
              "Price?", "The status of the release is fine", "Добрий день, як справи?"):
        assert q(s) is None, s


def test_small_talk_lists_in_step(transcriber):
    """The recorder keeps its own copy of the greeting list (it does not import the engine)."""
    assert transcriber.QCARD_SMALL_TALK.pattern == tip_filter.SMALL_TALK.pattern


# criterion 5: project search only for a work question
def test_work_question():
    assert tip_filter.work_question("Can you send the invoice for Stage 2?")
    assert tip_filter.work_question("whether the Bluebird app needs a minimum version")
    assert tip_filter.work_question("Hi Emily, can you send the Quokka invoice?")
    assert not tip_filter.work_question("How are you doing today?")
    assert not tip_filter.work_question("Can you hear me?")
    assert not tip_filter.work_question("The invoice was sent yesterday.")


# criterion 6: names from the speaker map, the call's alphabet
def test_who_label_and_script():
    assert tip_filter.who_label("Emily", ["Emily"], False) == "Emily"
    assert tip_filter.who_label("Співрозмовник [S4]", [], True) == "Клієнт"
    assert tip_filter.who_label("Speaker 4", ["Emily"], False) == "The client"
    assert tip_filter.who_label("Mike", ["Emily"], False) == "The client"
    assert tip_filter.wrong_script("The client asks about the refund policy", "uk")
    assert not tip_filter.wrong_script("Клієнт питає про повернення коштів через Quokka", "uk")
    assert tip_filter.wrong_script("Клієнт питає про повернення коштів", "en")


# criterion 2 and 1b: the talk moved on
def test_topic_left():
    assert tip_filter.topic_left("Quokka refund policy", "Quokka overcharge", "Bluebird mobile release")
    assert not tip_filter.topic_left("Quokka refund policy", "Quokka overcharge", "Quokka refunds and credit note")
    assert not tip_filter.topic_left("Quokka refund", "Quokka overcharge", "")


# criterion 1: one card per topic in 10 minutes, a re-ask of the same question updates it
def _card(topic, gist="🟠 x", trigger="question_to_others"):
    return {"kind": "tip", "topic": topic, "gist": gist, "trigger": trigger, "level": "orange"}


def test_same_point_within_10_minutes_is_held():
    g = topic_gate.TopicGate()
    c = _card("Ledgerly price sync")
    assert g.judge(c, "Emily: what about the Ledgerly price sync?", 0, "u1")[0] is None
    g.record(c, "Emily: what about the Ledgerly price sync?", 0, "u1", theirs=True)
    why, _ = g.judge(_card("Price sync in Ledgerly"), "And the Ledgerly price sync?", 400, "u2")
    assert why == "topic_repeat"           # 400 s later: inside the 10 minute window (was 3 minutes)


def test_reask_updates_the_card_of_the_same_question_only():
    g = topic_gate.TopicGate()
    g.record(_card("Ledgerly price sync"), "What about the Ledgerly price sync?", 0, "u1", theirs=True)
    g.record(_card("Ledgerly price sync"), "So what about the Ledgerly price sync now?", 200, "u2", reask=True)
    assert g.replaced("u2") == ["u1"]                      # the same question again: one card, updated
    g.record(_card("Ledgerly price sync"), "When will the price sync reach Bluebird for Emily?", 260, "u3", reask=True)
    assert g.replaced("u3") == []                          # another question on the topic keeps its own card


# engine paths that change what the window gets
def test_engine_small_talk_gets_no_project_search(tmp_path):
    eng, clock = _meeting_engine(tmp_path, _resp({"skip": True, "reason": "small talk", "heard": "How are you doing today?",
                                                  "who": "Mike"}), deep_lookup=True, answer_any=True)
    started = []
    eng._start_deep = lambda q, kind: started.append((q, kind))
    _feed(eng, clock, "[10:00:00] Other [S1] (en): Emily, how are you doing today?", 1, 36001)
    tips, _ = _out(tmp_path)
    assert not [t for t in tips if t.get("trigger") == "heard"] and started == []


def test_engine_search_without_answer_takes_the_heard_card_away(tmp_path):
    eng, clock = _meeting_engine(tmp_path, _resp({"skip": True, "reason": "not in context", "heard": "When does Quokka start?",
                                                  "search": "Quokka start date"}), deep_lookup=True, answer_any=True)
    eng._start_deep = lambda q, kind: None
    _feed(eng, clock, "[10:00:00] Other [S1] (en): Emily, when does the Quokka work start?", 1, 36001)
    heard = [t for t in _out(tmp_path)[0] if t.get("trigger") == "heard"]
    assert len(heard) == 1

    class Agent:
        def ask(self, q, tail, lang):
            return {"answered": False, "gist": "🔎 Quokka waits for the sandbox"}
    eng._call_agent = lambda: Agent()
    eng._run_deep(next(iter(eng.cd_heard_uid)), "heard", [])
    tips, timing = _out(tmp_path)
    assert not any(topic_gate.NOT_FOUND.match(str(t.get("gist") or "")) for t in tips)
    assert any(t.get("kind") == "retract" and t.get("uid") == heard[0]["uid"] for t in tips)
    assert "search_not_found" in {s.get("outcome") for s in timing}


def test_engine_risk_cards_on_a_standup_go_to_notes_only(tmp_path):
    eng, clock = _meeting_engine(tmp_path, _resp({"skip": True, "reason": "none"}))
    eng.meta = lambda: {"title": "Team stand-up"}
    eng._risk_cards({"risks": [{"what": "The release may slip past Friday", "who": "Mike", "t": "10:00:05"}]})
    eng.meta = lambda: {"title": "Ledgerly roadmap review"}
    eng._risk_cards({"risks": [{"what": "The Bluebird release may slip past Friday", "who": "Mike", "t": "10:00:06"},
                               {"what": "Mike's phone may run out of battery", "who": "Mike", "t": "10:00:07"}]})
    tips, timing = _out(tmp_path)
    risks = [t for t in tips if t.get("kind") == "risk"]
    assert len(risks) == 1 and "Bluebird" in risks[0]["gist"]
    assert {"risk_notes_only", "risk_not_project"} <= {s.get("outcome") for s in timing}


# fix round 3
def test_everyday_risks_are_no_project_risks():
    """Review r3: "hours", "late", "waiting", "block..." let everyday risks through (SIM card, UPS, LTE, the power)."""
    for s in ("Mike cannot use his bank until the SIM card is restored", "Mike may lose access while his SIM is blocked",
              "The UPS batteries last only about 2 hours", "LTE may go down after a few hours on the generator",
              "A power outage may stop the work until the generator starts", "Emily may be late, she is sick",
              "Відключення світла може зірвати роботу на кілька годин", "Роутери не підключені до ДБЖ",
              "Mike is waiting for the doctor", "Ми чекаємо, поки увімкнуть світло", "The weather may delay Emily's flight"):
        assert tip_filter.risk_area(s) is None, s
        assert tip_filter.RiskGate().why_not(s, 0, {"title": "Ledgerly roadmap review"}) == "risk_not_project", s
    for s, area in (("Stripe may keep charging the Quokka customers after a cancel", "money"),
                    ("Оплата інвойсу залежить від погодження скоупу", "money"),
                    ("The go-live depends on the Bluebird approval", "deadline"),
                    ("Production access for Emily is still pending", "access"),
                    # everyday words that are also project words do not veto a project risk
                    ("The webhook router change may delay the Quokka release", "deadline"),
                    ("Відключення старого API залежить від Bluebird", "dependency"),
                    ("У зв'язку з новими вимогами скоуп може зрости", "scope"),
                    ("The report generator may slip past the milestone", "deadline")):
        assert tip_filter.risk_area(s) == area, s


def test_marker_on_work_questions_after_a_greeting(transcriber):
    """Review r3: the greeting cut left too few words, so real questions lost their marker."""
    q = lambda s: transcriber.question_item(s, "10:00:00", "10:00:01", ["Mike"])
    for s in ("Як справи з релізом?", "Як ви оцінюєте бюджет?", "Hello, what's the status?"):
        assert q(s), s
        assert tip_filter.work_question(s), s
    for s in ("Hi Mike, how are you today?", "How are you doing, guys?", "Як ви там?", "Привіт, як справи?"):
        assert q(s) is None, s
        assert not tip_filter.work_question(s), s
    for s in ("Як справи з релізом?", "Hi Mike, how are you today?", "Hello, what's the status?", "Як ви там?"):
        assert transcriber.only_small_talk(s) == tip_filter.only_small_talk(s), s
    assert transcriber.QCARD_SMALL_REST == tip_filter.SMALL_REST


def test_same_point_updates_the_earlier_card_by_words_or_meaning():
    """Criterion 1: the same point (not the same topic label) updates the earlier card, a third one the second."""
    g = topic_gate.TopicGate()
    gist = "🟠 Ledgerly price sync with Bluebird ships in release 2.4"
    g.record(_card("Ledgerly pricing", gist), "Mike, can the Ledgerly prices sync?", 0, "u1", theirs=True)
    g.record(_card("Bluebird integration", gist.replace("ships", "goes out")), "And with Bluebird?", 30, "u2", theirs=True)
    assert g.updates("u2") == ["u1"]
    g.record(_card("Bluebird release", gist), "So when?", 60, "u3", theirs=True)
    assert g.updates("u3") == ["u2"]                        # u1 is gone already: the third card updates the second
    g.record(_card("Quokka onboarding", "🟠 Quokka onboarding needs two admin seats"), "And Quokka?", 90, "u4", theirs=True)
    assert g.updates("u4") == []                            # another point keeps its own card
    # meaning: other words, the embedding model (engine._same_point) found the same point
    g.record(_card("Seat cost", "🟠 Each seat costs 12 dollars a month"), "How much per seat?", 100, "u5", theirs=True)
    g.record(_card("Pricing", "🟠 Monthly price per user is twelve"), "And per user?", 120, "u6", theirs=True)
    assert g.updates("u6") == [] and g.updates("u6", ["u5"]) == ["u5"]


def test_two_relayed_questions_on_one_thing_keep_two_cards():
    """Replay follow-up: a useful card that passes on one question was replaced by a card that passes on another
    question about the same thing, by shared words (the asker, the thing, a word prefix such as "late"/"lateness")."""
    g = topic_gate.TopicGate()
    g.record(_card("Bluebird nightly report", "🎯 Mike asks who reads the Bluebird nightly report; Emily's team uses it for lateness."),
             "Emily, who reads the Bluebird nightly report?", 0, "u1", theirs=True)
    g.record(_card("Bluebird nightly report", "🟠 Mike asks: what happens to the invoices if the Bluebird nightly report arrives late?"),
             "And what happens to the invoices if the Bluebird nightly report arrives late?", 20, "u2", theirs=True)
    assert g.updates("u2") == []
    g.record(_card("Bluebird nightly report", "🟠 Mike asks: what happens to the invoices if the Bluebird nightly report arrives late again?"),
             "Sorry, what happens to the invoices if that Bluebird nightly report arrives late?", 40, "u3", theirs=True)
    assert g.updates("u3") == ["u2"]                         # the same question passed on again: one card
    assert topic_gate.relayed("Emily питає: коли реліз?") == "коли реліз?" and topic_gate.relayed("Release is on Friday") == ""


def test_primer_from_the_pm_line_is_updated_on_the_same_point_only():
    """Criterion 1: a "what is going on" card (topic_primer) from the PM's own line opens no topic, but a later card on
    the same point takes its place; a card on another point of the subject leaves it, and it never updates others."""
    def run(second):
        g = topic_gate.TopicGate()
        p = _card("Quokka trial seats", "📌 Emily wants the Quokka trial extended to forty seats for March", trigger="topic_primer")
        g.record(p, "So, the Quokka trial seats", 0, "p1", opens=False)
        g.record(_card("Quokka trial seats", second), "Mike?", 30, "u2", theirs=True)
        return g.updates("u2")
    assert run("🟠 Emily asks to extend the Quokka trial to forty seats for March") == ["p1"]
    assert run("🟠 Mike asks: who signs the Quokka order form?") == []
    g = topic_gate.TopicGate()
    g.record(_card("Quokka trial seats", "🟠 Quokka trial extended to forty seats for March"), "Emily?", 0, "u1", theirs=True)
    g.record(_card("Quokka trial seats", "📌 Quokka trial extended to forty seats for March", trigger="topic_primer"),
             "Right, the Quokka trial", 20, "p2", opens=False)
    assert g.updates("p2") == []                          # the PM's own card takes no other card's place


def test_direct_question_after_the_pm_answer_still_gets_its_card():
    """Review r3 (useful tip lost to topic_covered): the PM answered one question aloud; another direct question on the
    topic within cover_window_s passes, the same question again is held."""
    g = topic_gate.TopicGate()
    c = _card("Ledgerly price sync", trigger="direct_question")
    c["phrase"] = "The Ledgerly price sync ships in release 2.4 next Tuesday"
    g.record(c, "Mike, does the price sync work?", 0, "u1", theirs=True)
    g.cover("Yes, the Ledgerly price sync ships in release 2.4 next Tuesday", 20)
    q2 = "Mike, and if Bluebird changes the currency rate during the month, how does the price sync handle the invoices?"
    assert g.judge(_card("Ledgerly price sync"), q2, 80, "u2", direct=True, question=True)[0] is None
    assert g.judge(_card("Ledgerly price sync"), "Mike, does the price sync work?", 90, "u3", direct=True,
                   question=True)[0] == "topic_covered"


def test_old_question_is_not_repeated_once_the_topic_changed():
    """Criterion 1b: a re-ask of a question first asked more than 2 minutes ago passes while the call is still on it
    and is held (topic_old_question) once the call picture's topic is another one."""
    line = "Mike, how will the currency rounding work for overdue invoices?"
    for now_topic, want in (("Ledgerly price sync", None), ("Hiring plan for January", "topic_old_question")):
        g = topic_gate.TopicGate()
        g.record(_card("Ledgerly price sync"), "Emily: what about the Ledgerly price sync?", 0, "u1", theirs=True)
        assert g.judge(_card("Ledgerly price sync"), line, 150, "u2", now_topic=now_topic)[0] == want
    g = topic_gate.TopicGate()
    g.record(_card("Ledgerly price sync"), "Emily: what about the Ledgerly price sync?", 0, "u1", theirs=True)
    assert g.judge(_card("Ledgerly price sync"), line, 60, "u2", now_topic="Hiring plan for January")[0] is None


def _left_engine(tmp_path, trigger, age):
    from test_help_now_speed_pb119 import moved_on_engine, run_of
    eng, clock, q = moved_on_engine(tmp_path)
    eng.moved_on = dict(eng.moved_on, enabled=False)
    eng.topic_meaning = None
    from livetips_m0.transcript import parse_line
    eng.history.append(parse_line("[10:00:20] Other (en): Who joins the team in January?", 2, "Me"))
    eng.sit_topics = [(35990.0, "Billing export"), (36015.0, "Hiring plan for January")]
    clock["t"] = 36000.0 + age
    return eng, run_of(q, trigger, {"gist": "Billing export ships in 2.4", "level": "orange", "topic": "billing export",
                                    "trigger": trigger})


def test_engine_tip_dropped_or_late_when_the_topic_changed(tmp_path):
    """Criteria 1b and 2 on the engine path (_tip_stale > _topic_left)."""
    eng, r = _left_engine(tmp_path / "a", "question_any", 30)
    assert eng._topic_left(r, r.obj) == "topic_changed"
    eng, r = _left_engine(tmp_path / "b", "direct_question", 30)
    assert eng._topic_left(r, r.obj) is None and r.span.get("late_topic")       # still open: shown, marked late
    eng, r = _left_engine(tmp_path / "c", "direct_question", 130)
    assert eng._topic_left(r, r.obj) == "topic_changed"                         # older than 2 minutes: not repeated
    eng, r = _left_engine(tmp_path / "d", "question_any", 30)
    eng.sit_topics = [(35990.0, "Billing export"), (36015.0, "Billing export and invoices")]
    assert eng._topic_left(r, r.obj) is None                                    # still on the subject


def test_engine_meaning_keeps_a_tip_the_words_call_left(tmp_path):
    from livetips_m0 import topic_meaning
    eng, r = _left_engine(tmp_path, "question_any", 30)
    eng.topic_meaning = topic_meaning.MeaningCheck({}, embedder=lambda texts: [[1.0, 0.0] for _ in texts])
    assert eng._topic_left(r, r.obj) is None and r.span["topic_left_meaning"]["verdict"] == "same"
    eng.topic_meaning = topic_meaning.MeaningCheck({}, embedder=lambda texts: [[1.0, 0.0]] + [[0.0, 1.0]] * (len(texts) - 1))
    assert eng._topic_left(r, r.obj) == "topic_changed"


def test_engine_same_point_retracts_the_earlier_card(tmp_path):
    """Criterion 1 on the engine path: the second card on the same point takes the first one's place (retract)."""
    from test_help_now_speed_pb119 import moved_on_engine, rows
    from livetips_m0.engine import TipRun
    from livetips_m0.transcript import parse_line
    eng, clock, q = moved_on_engine(tmp_path)
    eng.topic_meaning = None
    q2 = parse_line("[10:01:00] Other (en): So the billing export, when exactly?", 2, "Me")
    eng.history.append(q2)
    for line, uid, at in ((q, "a1-1", 36005.0), (q2, "a2-2", 36065.0)):
        r = TipRun(line, "question_any", {}, None, uid)
        r.obj = {"gist": "🟠 Billing export to Quokka ships in release 2.4", "level": "orange", "topic": "billing export",
                 "trigger": "question_any"}
        r.done = at
        same = eng._same_point(r)                  # outside the lock, as _tip_diet calls it
        with eng.lock:
            eng._topic_record(r, r.obj, at, final=True, same=same)
    tips = rows(tmp_path / "o", "tips")
    assert [t for t in tips if t.get("kind") == "retract"] == [
        {"schema_version": 1, "engine": "app", "kind": "retract", "uid": "a1-1", "replaced_by": "a2-2"}]


def _same_point_runs(tmp_path, embedder, gists):
    """Two full tips through _same_point and _topic_record; the retract rows written."""
    from test_help_now_speed_pb119 import moved_on_engine, rows
    from livetips_m0 import topic_meaning
    from livetips_m0.engine import TipRun
    from livetips_m0.transcript import parse_line
    eng, clock, q = moved_on_engine(tmp_path)
    eng.topic_meaning = topic_meaning.MeaningCheck({}, embedder=embedder)
    q2 = parse_line("[10:01:00] Other (en): And the price per user?", 2, "Me")
    eng.history.append(q2)
    for line, uid, at, gist in ((q, "a1-1", 36005.0, gists[0]), (q2, "a2-2", 36065.0, gists[1])):
        r = TipRun(line, "question_any", {}, None, uid)
        r.obj = {"gist": gist, "level": "orange", "topic": "pricing", "trigger": "question_any"}
        r.done = at
        same = eng._same_point(r)
        with eng.lock:
            eng._topic_record(r, r.obj, at, final=True, same=same)
    return [t for t in rows(tmp_path / "o", "tips") if t.get("kind") == "retract"]


def test_engine_same_point_by_meaning(tmp_path):
    """Criterion 1 by meaning on the engine path: other words, the embedding model finds the same point."""
    other = ("🟠 Each seat costs 12 dollars a month", "🟠 Monthly price per user is twelve")
    same = _same_point_runs(tmp_path / "a", lambda texts: [[1.0, 0.0] for _ in texts], other)
    assert [(t["uid"], t["replaced_by"]) for t in same] == [("a1-1", "a2-2")]
    apart = _same_point_runs(tmp_path / "b", lambda texts: [[1.0, 0.0]] + [[0.0, 1.0]] * (len(texts) - 1), other)
    assert apart == []

    def down(texts):
        raise OSError("model down")
    # the model down: the gists' words decide (the same words update, other words do not)
    assert _same_point_runs(tmp_path / "c", down, other) == []
    words = ("🟠 Billing export to Quokka ships in release 2.4", "🟠 Billing export to Quokka ships in release 2.4")
    assert [t["uid"] for t in _same_point_runs(tmp_path / "d", down, words)] == ["a1-1"]


def test_engine_search_error_is_told_apart_from_not_found(tmp_path):
    """Review r3: a failed search is logged as search_error, not search_not_found; the heard card goes away too."""
    eng, clock = _meeting_engine(tmp_path, _resp({"skip": True, "reason": "not in context", "heard": "When does Quokka start?",
                                                  "search": "Quokka start date"}), deep_lookup=True, answer_any=True)
    eng._start_deep = lambda q, kind: None
    _feed(eng, clock, "[10:00:00] Other [S1] (en): Emily, when does the Quokka work start?", 1, 36001)
    heard = [t for t in _out(tmp_path)[0] if t.get("trigger") == "heard"]

    class Agent:
        def ask(self, q, tail, lang):
            return {"answered": False, "error": "timeout"}
    eng._call_agent = lambda: Agent()
    eng._run_deep(next(iter(eng.cd_heard_uid)), "heard", [])
    tips, timing = _out(tmp_path)
    assert any(t.get("kind") == "retract" and t.get("uid") == heard[0]["uid"] for t in tips)
    outcomes = {s.get("outcome") for s in timing}
    assert "search_error" in outcomes and "search_not_found" not in outcomes


def test_names_on_cards():
    assert tip_filter.plain_names("Speaker 4 asks about the S3 bucket", False) == "The client asks about the S3 bucket"
    assert tip_filter.plain_names("🎯 Other [S2] питає про реліз", True) == "🎯 Клієнт питає про реліз"
    assert tip_filter.plain_names("Mike asks what Speaker 3 said", False) == "Mike asks what the client said"
    assert tip_filter.plain_who("Speaker 4", False) == "The client" and tip_filter.plain_who("Emily", False) == "Emily"


# criterion 7: the replay on a synthetic call
CALL = """# Live transcript: Ledgerly roadmap review

- Start: 2026-12-01 10:00:00
- Channels: Me = microphone, Other side = system audio

[10:00:00] Other side [S1] (en): Mike, can the Ledgerly prices sync with Bluebird?
[10:00:30] Other side [S1] (en): Hi Mike, how are you?
[10:01:00] Other side [S1] (en): And can the Ledgerly prices sync with Bluebird?
[10:02:00] Other side [S1] (en): The office coffee machine broke again!
"""


def test_replay_counts_before_and_after(tmp_path):
    md = tmp_path / "2026-12-01-1000-ledgerly.app.md"
    md.write_text(CALL, encoding="utf-8")
    rows = [
        {"kind": "situation", "topic": "Ledgerly price sync", "t": "10:00:01", "at": "10:00:01"},
        {"kind": "tip", "uid": "a1", "src": "10:00:00", "at": "10:00:10", "t": "10:00:10", "trigger": "question_to_others",
         "level": "orange", "topic": "Ledgerly price sync", "gist": "🟠 Mike asks whether Ledgerly prices sync with Bluebird"},
        {"kind": "question", "src": "10:00:30", "at": "10:00:31", "t": "10:00:30", "gist": "❓ Hi Mike, how are you?"},
        {"kind": "tip", "uid": "a2", "src": "10:01:00", "at": "10:01:10", "t": "10:01:10", "trigger": "question_to_others",
         "level": "orange", "topic": "Ledgerly price sync", "gist": "🟠 Mike asks again whether Ledgerly prices sync with Bluebird"},
        {"kind": "risk", "level": "info", "src": "10:02:00", "at": "10:02:05", "t": "10:02:05",
         "gist": "Risk: the office coffee machine may break again"},
    ]
    from livetips_m0 import call_layout
    call_layout.sidecar_of(md, ".tips.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    r = tip_replay.one_call(md, ["10:00:10"])
    assert r["before"]["cards"] == 4 and r["after"]["cards"] == 1
    assert r["before"]["repeats"] == 1 and r["after"]["repeats"] == 0
    assert r["keep_lost"] == {}
    assert r["dropped"].get("question_not_a_question") == 1 and r["dropped"].get("risk_not_project") == 1
    text = json.dumps(r)
    assert "coffee" not in text and "Bluebird" not in text        # numbers only, never the call's words

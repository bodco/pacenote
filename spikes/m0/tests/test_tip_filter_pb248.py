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

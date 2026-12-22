"""PB-316: a tip repeated the previous answer when the model reworded the topic, marked the repeat red, or wrote the
trigger with a space ("red direct_question")."""
import json

from livetips_m0 import topic_gate as tg
from test_engine import _feed, _meeting_engine, _out


def _shown(tips):
    return [t for t in tips if t.get("kind") == "tip" and not t.get("partial")]


def _engine(tmp_path, cards):
    left = list(cards)

    def resp(model, user):
        if "ROLE classify" in user:
            return json.dumps({"need_tip": True, "level": "red", "trigger": "direct_question", "topic": "exports"})
        return json.dumps(left.pop(0) if len(left) > 1 else left[0])
    return _meeting_engine(tmp_path, resp, answer_any=True)


def _card(gist, topic, level="red", trigger="direct_question", phrase="The export to Boxwell is planned for the spring release."):
    return {"gist": gist, "level": level, "topic": topic, "trigger": trigger, "phrase": phrase}


def test_the_same_question_red_the_second_time_is_held(tmp_path):
    eng, clock = _engine(tmp_path, [
        _card("🎯 Boxwell export ships with spring release", "Boxwell export"),
        _card("🎯 Boxwell export ships with the spring release", "Delivery calendar",
              phrase="We will have it ready for you around March or April, so plan the rollout after that.")])
    _feed(eng, clock, "[10:00:00] Other [S2] (en): Mike, when does the Boxwell export ship?", 1, 36001)
    _feed(eng, clock, "[10:02:30] Other [S2] (en): Mike, what month should our warehouse team plan the rollout for?", 2, 36151)
    tips, timing = _out(tmp_path)
    assert len(_shown(tips)) == 1, _shown(tips)
    assert any(str(s.get("outcome")).endswith(("gist_repeat", "topic_repeat")) for s in timing), timing


def test_a_shown_red_card_counts_for_the_gist_check(tmp_path):
    eng, _ = _engine(tmp_path, [_card("x", "y")])
    eng.tips.append({"gist": "🎯 Boxwell export ships with spring release", "level": "red", "_at": 36000.0})
    again = {"gist": "🟠 Boxwell export ships with spring release", "level": "orange"}
    assert eng._gist_repeat(again, 36100)
    assert eng._diet(dict(again, level="red"), 36100, reask=True) == "gist_repeat"
    assert eng._diet(dict(again, level="red"), 36100) != "gist_repeat"      # a first red answer keeps its own diet


def test_a_red_answer_on_another_system_is_no_repeat(tmp_path):
    eng, _ = _engine(tmp_path, [_card("x", "y")])
    eng.tips.append({"gist": "🎯 Ledgerly sign-in works with Okta today", "level": "red", "_at": 36000.0})
    assert not eng._gist_repeat({"gist": "🟠 Ledgerly sign-in works with Azure today", "level": "orange"}, 36100)


def test_topics_named_apart_are_one_when_the_gists_say_the_same():
    g = tg.TopicGate()
    g.record({"topic": "Delivery calendar", "gist": "🟠 Mike asks if the warehouse export ships in spring"},
             "When does the warehouse export ship?", 0.0, "a")
    same = {"topic": "Logistics roadmap", "gist": "🎯 Emily asks if the warehouse export is shipping by spring"}
    assert g.judge(same, "So the warehouse export ships, when?", 60.0, "b")[0] == "topic_repeat"
    # a new question passes as a re-ask, and a gist on another subject is another topic
    assert g.judge(same, "Who pays for the customs papers in Canada?", 60.0, "b") == (None, True)
    other = {"topic": "Support hours", "gist": "🟠 Emily asks who answers tickets at night"}
    assert g.judge(other, "Who answers tickets at night?", 60.0, "c") == (None, False)


def test_topics_named_apart_with_their_own_names_or_numbers_stay_two():
    g = tg.TopicGate()
    g.record({"topic": "Sign-in", "gist": "🟠 Mike asks if company sign-in works with Okta"}, "Does sign-in work with Okta?", 0.0, "a")
    assert g.judge({"topic": "Access setup", "gist": "🟠 Mike asks if company sign-in works with Azure"},
                   "Does sign-in work with Azure?", 30.0, "b") == (None, False)
    # the asker is no subject: three shared words are needed besides "Mike asks"
    g.record({"topic": "Rates", "gist": "🟠 Mike asks: monthly rates for teams?"}, "What are the monthly rates?", 40.0, "c")
    assert g.judge({"topic": "Holidays", "gist": "🟠 Mike asks: who covers the holidays for teams?"},
                   "Who covers the holidays?", 50.0, "d") == (None, False)


def test_a_trigger_with_a_space_is_gated():
    g = tg.TopicGate()
    assert g.gated("red direct_question") and g.gated("Red Direct-Question") and g.gated(None)
    assert not g.gated("pm commitment") and not g.gated("new_requirement")


def test_the_words_every_relayed_question_has_make_no_topic():
    """Replay of a Pacenote call: "asks whether she already ..." held a question on another subject."""
    g = tg.TopicGate()
    g.record({"topic": "Prep rules", "gist": "🟠 Emily asks whether she already asked about the preparation and whether it is ready"},
             "Did I ask about the preparation already?", 0.0, "a")
    assert g.judge({"topic": "Sales mode", "gist": "🎯 Emily asks whether the Sales mode is switched on for the preparation already"},
                   "Is the Sales mode on?", 60.0, "b") == (None, False)

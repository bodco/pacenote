import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tests"))
sys.path.insert(0, str(HERE.parent))
from test_engine import _feed, _meeting_engine, _out  # noqa: E402


def _resp():
    n = {"i": 0}
    cards = [("Mike asks how the Ledgerly data migration works", "Ledgerly data migration",
              "We export the data and import it in two steps."),
             ("Mike asks for the rollback plan of the migration", "Ledgerly migration rollback",
              "If the import fails we switch back to the old Ledgerly account within an hour.")]

    def resp(model, user):
        if "ROLE classify" in user:
            return json.dumps({"need_tip": True, "level": "orange", "trigger": "direct_question",
                               "topic": "rollback plan" if "rollback" in user else "data migration"})
        i = min(n["i"], len(cards) - 1)
        n["i"] += 1
        g, t, p = cards[i]
        return json.dumps({"gist": "🎯 " + g, "level": "red", "topic": t, "trigger": "red_direct_question", "phrase": p})
    return resp


import pytest  # noqa: E402


@pytest.mark.parametrize("gate", [True, False])
def test_imperative_request_after_a_card(tmp_path, gate):
    eng, clock = _meeting_engine(tmp_path, _resp(), answer_any=True, topic_gate=gate)
    print("GATE", gate)
    _feed(eng, clock, "[10:00:00] Other [S2] (en): Alex, how does the data migration from Ledgerly work?", 1, 36001)
    _feed(eng, clock, "[10:01:30] Other [S2] (en): Please walk us through the rollback plan for the Ledgerly migration.", 2, 36091)
    tips, timing = _out(tmp_path)
    shown = [t for t in tips if t.get("kind") == "tip" and not t.get("partial")]
    print("SHOWN", [s.get("gist") for s in shown])
    print("OUTCOMES", [(s.get("outcome"), s.get("route"), s.get("signals"), s.get("topic_gate")) for s in timing])


def test_auto_answer_after_deferral(tmp_path):
    from test_topic_gate_pb105 import _resp as r2
    eng, _ = _meeting_engine(tmp_path, r2())
    q = "Alex, does Ledgerly support SSO with Okta?"
    with eng.lock:
        eng.topic_gate.record({"kind": "tip", "topic": "Ledgerly SSO support", "gist": "🎯 Mike asks if Ledgerly supports SSO",
                               "phrase": "Let me confirm SSO support and get back to you."}, q, 36001.0, "t1", theirs=True)
    ans = {"kind": "answer", "q": "Ledgerly SSO with Okta", "gist": "🔎 No, Ledgerly does not support SSO with Okta."}
    print("HELD", eng._answer_held(dict(ans), ans["q"], "auto_ask", 36010.0))

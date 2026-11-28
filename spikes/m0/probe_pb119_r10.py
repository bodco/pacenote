import sys, pathlib, tempfile
sys.path.insert(0, "tests")
from test_help_now_speed_pb119 import _card_then_update
d = pathlib.Path(tempfile.mkdtemp())
eng, clock, prov, out, tips = _card_then_update(d)
for t in eng.topic_gate.topics:
    print(sorted(t.key), t.uids, t.answered, t.label)
for s in eng.topic_gate.shown:
    print("shown", s.uid, s.card.get("gist"))

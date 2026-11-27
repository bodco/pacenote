import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from livetips_m0.topic_gate import TopicGate  # noqa: E402

random.seed(1)
WORDS = ("ledgerly bluebird pricing roadmap migration rollback payment status phase invoice seats sso okta "
         "integration permissions drive google release pilot users retention budget scope timeline").split()
g = TopicGate({"window_s": 100000, "contradiction_window_s": 100000})
for i in range(50):
    t = " ".join(random.sample(WORDS, 3)) + " " + str(i)
    c = {"kind": "tip", "topic": t, "gist": "Mike asks about " + t, "phrase": "Phase %d costs %d for Ledgerly." % (i, i * 10),
         "items": ["Fact %d about Bluebird" % i]}
    g.record(c, "What about " + t + "?", float(i), "u%d" % i, theirs=True)
lat = []
for k in range(500):
    t = " ".join(random.sample(WORDS, 3))
    c = {"kind": "tip", "topic": t, "gist": "Mike asks about " + t, "phrase": "No, Phase 2 is not in Ledgerly scope."}
    s = time.perf_counter()
    g.judge(c, "So what about " + t + " now?", 60.0, "x%d" % k)
    g.contradiction(c, 60.0, "x%d" % k)
    g.cover("We already agreed the " + t + " goes in Phase 2 next month", 60.0)
    lat.append((time.perf_counter() - s) * 1000)
lat.sort()
print("topics", len(g.topics), "shown", len(g.shown), "p50 ms %.3f p95 ms %.3f max ms %.3f" % (lat[250], lat[475], lat[-1]))

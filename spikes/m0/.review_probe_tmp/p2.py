import sys
sys.path.insert(0, sys.argv[1])
from livetips_m0.topic_gate import TopicGate, is_question

g = TopicGate()
c1 = {"kind": "tip", "topic": "Ledgerly data migration", "gist": "Mike asks how migration works",
      "phrase": "We export the data and import it in two steps.", "trigger": "direct_question"}
g.record(c1, "Mike, how does the data migration from Ledgerly work?", 100, "a1", theirs=True)
for line in ("Walk me through the migration timeline and the downtime.",
             "Tell me about the Ledgerly migration costs and the downtime window.",
             "Explain the rollback plan for the Ledgerly migration.",
             "I'd like to understand the migration downtime for our users."):
    c = {"kind": "tip", "topic": "Ledgerly migration timeline", "gist": "x", "trigger": "direct_question"}
    print(is_question(line), g.judge(c, line, 140, "b" + line[:4], direct=True), line)

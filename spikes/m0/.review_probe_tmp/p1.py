import sys
sys.path.insert(0, sys.argv[1])
from livetips_m0.topic_gate import TopicGate

g = TopicGate()
tip = {"kind": "tip", "topic": "Ledgerly SSO support", "gist": "🎯 Mike asks if Ledgerly supports SSO",
       "phrase": "Let me confirm SSO support and get back to you.", "trigger": "direct_question", "level": "red"}
line = "Does Ledgerly support SSO with Okta?"
print("tip:", g.judge(tip, line, 100, "a1", direct=True))
g.record(tip, line, 100, "a1", theirs=True)
for gist in ("Yes, Ledgerly supports SSO with Okta through SAML.", "No, Ledgerly does not support SSO with Okta.",
             "Yes, SSO with Okta is in the Enterprise plan."):
    ans = {"kind": "answer", "q": line, "gist": gist, "auto": True}
    print("auto answer:", gist, "->", g.judge(ans, line, 108, "", searched=True))

# continuous asking: does due ever let a plain remark through every 3 min?
g2 = TopicGate()
t = {"kind": "tip", "topic": "Ledgerly pricing", "gist": "Pricing", "phrase": "Ledgerly costs 40 per seat", "trigger": "question_any"}
g2.record(t, "What is Ledgerly pricing?", 0, "u0", theirs=True)
res = []
for i in range(1, 40):
    now = i * 10
    c = dict(t)
    why, rep = g2.judge(c, "Ledgerly pricing is high for us, honestly.", now, "u%d" % i)
    if not why:
        g2.record(c, "Ledgerly pricing is high for us, honestly.", now, "u%d" % i, reask=rep, theirs=True)
        res.append((now, rep))
print("shown over 390s of remarks:", res)

import pathlib
import sys
import tempfile

sys.path.insert(0, "recorder/src")
import transcriber as T

T0, PRE, R = 1_800_000_000.0, 0.3, 2.6


def secs(s):
    return len(s.split()) / R


def run(lines, order):
    md = pathlib.Path(tempfile.mkdtemp()) / "c.md"
    w = T.Writer(md, dict(T.DEFAULTS, mic_hold=3600), "", them_speech=lambda: T.now() + 10 ** 9)
    rows = []
    w.on_row = rows.append
    for i in order:
        w.add(lines[i])
    w.close("")
    return [(r.channel, round(r.t - T0, 2), r.text) for r in rows]


# 1) their line split in two segments, mic echo of both then the reply
a1, a2, own = "We want to start in March.", "Our budget is $12,000.", "Okay, great."
d1, d2 = secs(a1), secs(a2)
A1 = T.Line("them", T0 - PRE, "en", a1, end=T0 + d1)
A2 = T.Line("them", T0 + d1 + 0.1 - PRE, "en", a2, end=T0 + d1 + 0.1 + d2)
rep = d1 + 0.1 + d2 + 0.06 + 0.4
M = T.Line("me", T0 + 0.06 - PRE, "en", f"{a1} {a2} {own}", end=T0 + rep + secs(own))
for order in ([0, 1, 2], [2, 0, 1], [0, 2, 1]):
    print("split", order, run([A1, A2, M], order))

# 2) own words before the echo ends (owner interjects a 3-word sentence that also ends with their last word)
a = "Can you send the questionnaire by Friday?"
d = secs(a)
A = T.Line("them", T0 - PRE, "en", a, end=T0 + d)
M = T.Line("me", T0 + 0.06 - PRE, "en", f"{a} Yes, by Friday. I will.", end=T0 + d + 0.46 + secs("Yes, by Friday. I will."))
print("own-end", run([A, M], [0, 1]), run([A, M], [1, 0]))

# 3) owner repeats their whole line right after them (not an echo) and adds words
M = T.Line("me", T0 + d + 0.3 - PRE, "en", f"{a} Sure, I can.", end=T0 + d + 0.3 + secs(a + " Sure, I can."))
print("repeat", run([A, M], [0, 1]), run([A, M], [1, 0]))

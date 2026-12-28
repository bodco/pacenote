import itertools
import pathlib
import sys
import tempfile

sys.path.insert(0, "recorder/src")
import transcriber as T

T0, PRE = 1_800_000_000.0, 0.3
THEM = ["Our budget for the pilot is $12,000.", "We want to start in March.", "Can you send it by Friday?",
        "Наш бюджет на пілот дванадцять тисяч доларів.", "Ми хочемо почати у березні."]
OWN = ["Okay, great.", "Yes, I will send the full security questionnaire and the pricing sheet to Emily before Thursday.",
       "Sure. We can also start in March if the contract is signed by then, Mike said that is fine.",
       "Our budget is smaller, around eight thousand.", "Добре, я надішлю все до четверга і ще подзвоню Майку.",
       "The pilot is fine. Okay."]
lost = cut = whole = 0
for them, own, rate_t, rate_m, pause, late, path in itertools.product(
        THEM, OWN, (1.8, 2.6, 3.5), (1.5, 2.6, 4.0), (0.2, 0.4, 0.65), (0.0, 0.06, 0.15), ("add", "held")):
    lang = "uk" if any("Ѐ" <= ch <= "ӿ" for ch in them + own) else "en"
    d = len(them.split()) / rate_t
    a = T.Line("them", T0 - PRE, lang, them, end=T0 + d)
    e = d * rate_t / rate_m if False else d                 # the echo lasts as long as their line
    reply_at = e + late + pause
    b = T.Line("me", T0 + late - PRE, lang, f"{them} {own}", end=T0 + reply_at + len(own.split()) / rate_m)
    md = pathlib.Path(tempfile.mkdtemp()) / "c.md"
    w = T.Writer(md, dict(T.DEFAULTS, mic_hold=3600), "", them_speech=lambda: T.now() + 10 ** 9)
    rows = []
    w.on_row = rows.append
    for ln in ([a, b] if path == "add" else [b, a]):
        w.add(ln)
    w.close("")
    me = [r.text for r in rows if r.channel == "me"]
    if me == [own]:
        cut += 1
    elif me == [f"{them} {own}"]:
        whole += 1
    else:
        lost += 1
        print("LOST", path, rate_t, rate_m, pause, late, repr(them), "->", me)
print("cut", cut, "whole", whole, "lost", lost)

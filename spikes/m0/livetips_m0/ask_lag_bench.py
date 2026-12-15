"""PB-174 (lag): how late answers to asks come, on a synthetic sales call, in four modes: before (the answer waits
for the whole picture, and a line said before the picture's interval is over waits for the next line), stream (the
picture's asks are read from its stream, situation_stream_asks), stream+tick-pace (also Engine.tick: a strong
waiting line's round starts 3 s after the last round, situation_tick; every round still restarts the interval) and
stream+tick (also a round started early by a strong line does not restart the picture's interval,
situation_early_off_pace). stream+tick is the default config. picture_rounds counts the paid picture calls.

    python -m livetips_m0.ask_lag_bench [--speed 10] [--dense] [--busy] [--out <dir>]

No real call and no network: an invented 9-minute sales call (16 asks) (Mike is the PM, Emily and Jordan the client) goes
through livetips_m0.replay at --speed, and a fake model streams its answers at a fixed rate (MODEL below: first
token and tokens per second, scaled by --speed). The call picture of a sales call is long (actions, decisions, the
deal blocks), so it streams for seconds after its asks are complete; that tail is what this measures.

Prints, per mode, the card lag of quality.py (every shown card, as call_quality: lag_p50, lag_p90, late) and the
ask stages of latency_audit.asks (where an answer to an ask from the picture spends its time). The numbers depend on
MODEL; they compare the modes, they are not a measurement of a real model.
"""
import argparse
import json
import re
import shutil
import tempfile
import time
from pathlib import Path

from . import latency_audit, quality
from .providers import Completion, gist_closed
from .report import jl, pct

# An assumed Haiku-class model: first token after ttft_s, then tok_s output tokens a second (about 4 characters each).
MODEL = {"situation": {"ttft_s": 0.9, "tok_s": 110.0}, "classify": {"ttft_s": 0.5, "tok_s": 110.0},
         "tip": {"ttft_s": 0.7, "tok_s": 110.0}}
CHUNK = 24          # characters per streamed piece

# (offset s, speaker, text, ask): speaker me = Mike (the PM), S1 = Emily, S2 = Jordan; ask = what the picture lists
CALL = [
    (1, "me", "Hi Emily, hi Jordan, thanks for the time today. I lead delivery at Northwind Labs.", None),
    (9, "S1", "Thanks Mike. We run a field service team of about forty technicians and scheduling is a mess.", None),
    (22, "me", "Understood. Walk me through a normal morning for the dispatchers.", None),
    (31, "S1", "They re-plan routes by hand every morning and a third of the visits move anyway.", None),
    (46, "S2", "Before we go deep, we would need a rough price range for the budget meeting on Friday.", "rough price range for Friday's budget meeting"),
    (60, "me", "Sure, let me understand the scope first and then I can give a range.", None),
    (70, "S1", "The current vendor only re-plans single days. Parts availability is the real bottleneck.", None),
    (86, "S1", "Someone on your side should confirm whether the parts module works offline in the trucks.", "confirm the parts module works offline"),
    (101, "me", "Good point, I will check that with our product team.", None),
    (112, "S2", "Finance will also want the payment terms in writing before anything is signed.", "send payment terms in writing"),
    (126, "S1", "And the pilot timeline matters, the region manager asked for a date.", "a pilot start date for the region manager"),
    (139, "me", "For one region a pilot usually takes eight to ten weeks.", None),
    (150, "S1", "That works if the training is included for the dispatchers.", None),
    (162, "S2", "We also need the security questionnaire filled in by the end of the month.", "fill in the security questionnaire by month end"),
    (178, "me", "We do that often, it should not be a problem.", None),
    (188, "S1", "The other vendor quoted six weeks and a lower price, so the difference needs a reason.", "explain the price and timeline difference"),
    (205, "me", "Their six weeks covers the standard module only, the parts module is extra.", None),
    (219, "S1", "True, we noticed the parts module is a separate line on their quote.", None),
    (232, "S2", "Our IT lead will want to know which data leaves our network.", "which data leaves the client's network"),
    (247, "me", "Only the schedule data, the audio and personal data stay with you.", None),
    (259, "S1", "Good. The dispatch lead also asked for a reference customer in field service.", "a reference customer in field service"),
    (274, "me", "I can arrange a call with one of our logistics clients.", None),
    (286, "S1", "We would like to see the reporting screens before the next meeting.", "show the reporting screens before the next meeting"),
    (300, "me", "I can send a short demo recording this week.", None),
    (311, "S2", "Support hours matter too, our technicians start at six in the morning.", "support hours from six in the morning"),
    (325, "me", "Our support starts at seven, we can discuss an early shift for the pilot.", None),
    (338, "S1", "The integration with our inventory system is the other open point for the team.", "the inventory system integration"),
    (353, "me", "We have connectors for the common inventory systems, which one do you use?", None),
    (364, "S1", "A custom one built in house, it has a REST interface.", None),
    (375, "S2", "Then the integration effort has to be in the estimate, not a surprise later.", "include the integration effort in the estimate"),
    (391, "me", "Agreed, it will be a separate line in the estimate.", None),
    (402, "S1", "Who on your side would be the day to day contact during the pilot.", "the day to day contact for the pilot"),
    (416, "me", "That would be me for the first month, then a project manager from my team.", None),
    (428, "S2", "The contract length is the last thing finance will look at.", "the contract length"),
    (442, "me", "We usually start with twelve months after the pilot.", None),
    (455, "S1", "Fine. Let us also agree when we meet next with the region manager.", "a date for the next meeting with the region manager"),
    (470, "me", "How about next Thursday at ten?", None),
    (480, "S1", "Thursday works for us.", None),
    (492, "S2", "Send the estimate a day before so I can read it first.", "send the estimate a day before Thursday"),
    (506, "me", "Will do, the estimate comes on Wednesday.", None),
    (518, "S1", "Thanks Mike, this was useful.", None),
]
START = 10 * 3600


def _hms(s: float, ms: bool = False) -> str:
    s = max(0.0, s)
    h, m, x = int(s // 3600), int(s % 3600 // 60), s % 60
    return "{:02d}:{:02d}:{:06.3f}".format(h, m, x) if ms else "{:02d}:{:02d}:{:02d}".format(h, m, int(x))


FILLER = ("Right, and that is the same for the second region.", "Okay, that makes sense to me.",
          "We saw the same thing last quarter.", "Let me note that down.")


BUSY = "Does that sound right to everyone?"


def call_lines(dense: bool, busy: bool = False) -> list:
    """CALL, or with dense a short line of the same speaker in every gap of 8 s or more (talk every few seconds).
    With busy, a strong line (a question to the room) 4 s before each ask: it starts a picture round, so the
    ask comes while that round still runs and waits for it (wait_for_picture)."""
    base = list(CALL)
    if busy:
        base = []
        for row in CALL:
            if row[3]:
                base.append((row[0] - 4, row[1], BUSY, None))
            base.append(row)
    if not dense:
        return base
    out = []
    for i, row in enumerate(base):
        out.append(row)
        nxt = base[i + 1][0] if i + 1 < len(base) else row[0] + 12
        words = len(row[2].split()) / 2.6
        at = row[0] + max(2.0, words) + 1.5
        if nxt - at >= 3:
            out.append((int(round(at)), row[1], FILLER[i % len(FILLER)], None))
    return out


def write_call(folder: Path, dense: bool = False, busy: bool = False) -> Path:
    """The invented call as the recorder writes it: <stem>.md plus its .md.timing.jsonl (segment end, written)."""
    md = folder / "bench-ask-lag.md"
    rows, timing = ["# Live transcript: bench-ask-lag", "", "- Project: bench", "- Start: 2026-01-05 10:00:00", ""], []
    for off, who, text, _ in call_lines(dense, busy):
        t = START + off
        dur = max(2.0, len(text.split()) / 2.6)              # about 2.6 words a second
        label = "Me" if who == "me" else "Other [{}]".format(who)
        rows.append("[{}] {} (en): {}".format(_hms(t), label, text))
        timing.append({"t": _hms(t), "ch": "me" if who == "me" else "them", "lang": "en", "dur": round(dur, 1),
                       "seg_end": _hms(t + dur, True), "asr_s": 0.8, "written": _hms(t + dur + 0.8, True)})
    md.write_text("\n".join(rows) + "\n", encoding="utf-8")
    (folder / "bench-ask-lag.md.timing.jsonl").write_text("\n".join(json.dumps(r) for r in timing) + "\n", encoding="utf-8")
    (folder / "bench-ask-lag.brief.md").write_text("# Brief\n\nNorthwind Labs pilot for a field service team.\n",
                                                  encoding="utf-8")
    return md


ASKS = {_hms(START + off): (who, ask) for off, who, _, ask in CALL if ask}
WHO = {"S1": "Emily", "S2": "Jordan"}


def _new_lines(user: str) -> list:
    part = user.split("NEW LINES:", 1)[-1]
    return re.findall(r"^\[(\d\d:\d\d:\d\d)\]", part, re.M)


def situation_answer(user: str, seen: dict) -> str:
    """A sales call picture: the asks of the new lines (an ask stays open about a minute), then the long rest."""
    new = _new_lines(user)
    for t in new:
        if t in ASKS:
            seen["asks"][t] = ASKS[t]
    seen["rounds"] += 1
    last = new[-1] if new else "10:00:00"
    open_ = [(t, w) for t, w in seen["asks"].items() if 0 <= quality._secs(last) - quality._secs(t) <= 60]
    asks = [{"id": "a{}".format(i), "t": t, "who": WHO[w[0]], "what": w[1], "type": "request"}
            for i, (t, w) in enumerate(open_[-4:], 1)]
    n = min(20, 2 + seen["rounds"] // 2)
    head = {"topic": "pilot scope and price", "owner": "Emily", "mine": True, "floor": "Emily", "asks": asks}
    tail = {"actions": [{"id": "m{}".format(i), "what": "send the pilot estimate with the integration line {}".format(i),
                         "due": "Wednesday", "from": "Jordan"} for i in range(1, n // 2 + 2)],
            "decisions": ["pilot in one region first, decision point number {}".format(i) for i in range(1, n)],
            "speech_done": [],
            "deal": [{"criterion": c, "state": "partly", "evidence": "the client described it in the call"}
                     for c in ("budget", "authority", "need", "timeline", "decision process", "paper process")],
            "objections": [{"what": "the other vendor quoted a lower price and six weeks", "state": "open"}],
            "signals": [{"what": "asked for a reference customer and a demo", "kind": "buying"}],
            "next_step": {"what": "meeting with the region manager", "when": "Thursday 10:00"},
            "stakeholders": [{"name": n_, "role": r} for n_, r in (("Emily", "operations"), ("Jordan", "finance"))]}
    return json.dumps(dict(head, **tail))


def tip_answer(user: str) -> str:
    m = re.search(r"Open (?:request|question) to the PM from \w+: (.+?)\. Give the PM", user)
    if m:                                   # an ask of the picture: an answer on the ask's own topic
        what = m.group(1)
        return json.dumps({"gist": "Answer: " + what, "level": "red", "topic": what,
                           "phrase": "Yes, I will come back on {} with the details this week.".format(what),
                           "why": "the client asked"})
    return json.dumps({"skip": True, "reason": "nothing new"})


class StreamingFake:
    """A fake model that streams like the real one: CHUNK characters at MODEL's rate, on a clock --speed times fast."""
    name = "fake"

    def __init__(self, speed: float):
        self.speed = speed
        self.seen = {"asks": {}, "rounds": 0}

    def describe(self, model):
        return {"route": "fake", "model": model}

    def complete(self, *, model, system, user, max_tokens, cache_ttl, on_text=None, extra=None):
        from .providers import user_text
        user = user_text(user)
        if "PREVIOUS STATE" in user:
            role, text = "situation", situation_answer(user, self.seen)
        elif "ROLE classify" in user:
            role, text = "classify", json.dumps({"need_tip": False, "level": "none", "trigger": "none", "topic": "x"})
        else:
            role, text = "tip", tip_answer(user)
        m = MODEL[role]
        c = Completion(model=model, t_start=time.monotonic())
        time.sleep(m["ttft_s"] / self.speed)
        c.t_first_token = time.monotonic()
        per_chunk = CHUNK / 4.0 / m["tok_s"] / self.speed
        for i in range(0, len(text), CHUNK):
            c.text += text[i:i + CHUNK]
            if on_text:
                on_text(c.text)
            if c.t_gist is None and gist_closed(c.text):
                c.t_gist = time.monotonic()
            time.sleep(per_chunk)
        c.t_done = time.monotonic()
        c.input_tokens, c.output_tokens = 2000, len(text) // 4
        return c


CFG = {"variant": "pb174-bench", "models": {"classify": "fake-haiku", "tip": "fake-haiku"}, "cache_ttl": "1h",
       "me_label": "Me", "them_label": "Other", "name_aliases": ["Mike"], "langs": ["en"], "tips_lang": "en",
       "call_type": "sales", "hedge": {"enabled": False}, "lookup_prewarm": False, "deep_lookup": False,
       "speech_card": False, "max_parallel_calls": 4}


# (stream asks, tick and an early round off the interval): "stream+tick" is the default config
MODES = {"before": (False, False, False), "stream": (True, False, False), "stream+tick-pace": (True, True, False),
         "stream+tick": (True, True, True)}


def run_once(folder: Path, md: Path, mode: str, speed: float) -> dict:
    from .replay import replay
    stream, tick, off_pace = MODES[mode]
    out = folder / mode.replace("+", "_")
    cfg = dict(CFG, situation_stream_asks=stream, situation_tick=tick, situation_early_off_pace=off_pace, budget={"ledger": str(folder / "spend.json"), "call_soft_usd": 50,
                                                          "call_hard_usd": 100, "monthly_hard_usd": 1000})
    fake = StreamingFake(speed)
    replay(cfg, md, out, speed=speed, provider=fake, verbose=False)
    stem = md.name[:-3]
    every = jl(out / (stem + ".app.timing.jsonl"))
    timing = [r for r in every if r.get("outcome") == "emitted"]
    outcomes: dict = {}
    for r in every:                         # what became of each ask of the picture (emitted, or why not)
        if r.get("route") == "situation":
            outcomes[r.get("outcome")] = outcomes.get(r.get("outcome"), 0) + 1
    tips = out / (stem + ".app.tips.jsonl")
    q = quality.compute(md, tips=tips, inbox=out / "none.jsonl", actions=out / "none.jsonl")["local"]
    recs = jl(tips)
    first = quality.first_shown(recs)
    sit_rows = [r for r in timing if r.get("route") == "situation"]
    # the answers to the picture's asks only: their lag as quality.py counts it (src to first shown)
    ask_lags = [x for x in (quality._lag(r.get("src"), first.get(_uid(recs, r)), 600) for r in sit_rows) if x is not None]
    return {"mode": mode, "picture_rounds": fake.seen["rounds"], "cards": {k: q[k] for k in ("tips_shown", "lag_n", "lag_p50_s",
                                                                                   "lag_p90_s", "late")},
            "answers_to_asks": {"n": len(ask_lags), "p50_s": pct(ask_lags, .5), "p90_s": pct(ask_lags, .9),
                                "outcomes": dict(sorted(outcomes.items()))},
            "stages": latency_audit.asks(timing)}


def _uid(recs: list, row: dict):
    """The uid of the card a timing row emitted: the full tip of its line written at its emit time."""
    for r in recs:
        if r.get("src") == row.get("src") and r.get("kind") == "tip" and not r.get("partial") and r.get("uid"):
            return r["uid"]
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--speed", type=float, default=10.0)
    ap.add_argument("--dense", action="store_true", help="a short line in every longer gap (a busy call)")
    ap.add_argument("--busy", action="store_true", help="a strong line 4 s before each ask (a running picture)")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    folder = a.out or Path(tempfile.mkdtemp(prefix="pb174-"))
    folder.mkdir(parents=True, exist_ok=True)
    md = write_call(folder, a.dense, a.busy)
    res = [run_once(folder, md, m, a.speed) for m in MODES]
    print(json.dumps({"speed": a.speed, "dense": a.dense, "busy": a.busy, "model": MODEL, "runs": res}, indent=1))
    if not a.out:
        shutil.rmtree(folder, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

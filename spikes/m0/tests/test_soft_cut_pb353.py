"""PB-353 (P-15): the segmenter's soft cut is a rule value (rules/asr.yaml > segment soft_segment, 6 s by default) and
6 s is measured against 10 s on the reference calls (Fixtures/bench, the sets of tools/asr_model_wer.py).

The measurement runs the real Segmenter. The audio is a timing model, not a recording: each line of a reference call
is spoken from its timestamp at SPEECH_WPS words a second, a comma is a 0.2 s pause and the end of a sentence a 0.45 s
pause (longer than soft_silence 0.35, shorter than end_silence 0.7, so only the soft cut can close a phrase there).
"as written" speaks every line alone; "dense" joins the consecutive lines of one speaker into one turn (a monologue,
the case the soft cut is about). The VAD is a deterministic stand-in (loud frame = speech), like the other segmenter
tests. Only numbers come out, never the words of a line. Print the table with

    python -m pytest -q -s -k pb353_table spikes/m0/tests/test_soft_cut_pb353.py
"""
import importlib.util
import queue
import re
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).absolute().parents[3]
SRC = REPO / "recorder" / "src" / "transcriber.py"
BENCH = REPO / "Fixtures" / "bench"
CALLS = ("bench-incident-uk", "bench-status-sync", "bench-sales-discovery", "bench-planning-mixed")
SPEECH_WPS = 2.6           # words a second of conversational speech (a model value)
COMMA_S, SENTENCE_S = 0.2, 0.45
CONFIGS = (("6/9 today", 6.0, 9.0), ("10/9", 10.0, 9.0), ("10/13", 10.0, 13.0))


@pytest.fixture(scope="module")
def T():
    spec = importlib.util.spec_from_file_location("lt_transcriber_pb353", SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["lt_transcriber_pb353"] = mod
    spec.loader.exec_module(mod)
    return mod


def segment(T, speech, total_s, soft, hard):
    """Feed one channel's speech intervals [(start, end)] through the real Segmenter -> [(t_start, t_end)] relative to
    the start of the call; t_end is the moment the phrase was cut (the decode can start then)."""
    sr = T.SR
    audio = np.zeros(int((total_s + 2.0) * sr), dtype=np.float32)
    for a, b in speech:
        audio[int(a * sr):int(b * sr)] = 0.05
    q = queue.Queue()
    sg = T.Segmenter("them", dict(T.DEFAULTS, soft_segment=soft, max_segment=hard), q)
    sg.vad.is_speech = lambda f: float(np.sqrt(np.mean(f * f))) > 0.002
    sg.feed(audio)
    sg.flush()
    out = []
    while not q.empty():
        s = q.get_nowait()
        out.append((s.t_start - sg.t0, s.t_end - sg.t0))
    return out


def lines(name):
    """[(t, channel, speaker, text)] of a reference call, t in s from its first line."""
    rows = []
    for ln in (BENCH / f"{name}.md").read_text(encoding="utf-8").splitlines():
        m = re.match(r"\[(\d\d):(\d\d):(\d\d)\] (Me|Other(?: \[\w+\])?) \(\w+\): (.*)", ln)
        if m:
            h, mi, s, who, text = m.groups()
            rows.append((int(h) * 3600 + int(mi) * 60 + int(s), "me" if who == "Me" else "them", who, text))
    t0 = rows[0][0]
    return [(t - t0 + 1.0, ch, who, text) for t, ch, who, text in rows]


def speak(text, t):
    """Speech intervals and word end times of `text` from `t` -> (intervals, word_ends, end)."""
    intervals, words, start = [], [], t
    for w in text.split():
        t += 1.0 / SPEECH_WPS
        words.append(t)
        pause = SENTENCE_S if re.search(r"[.?!]$", w) else COMMA_S if re.search(r"[,;:]$", w) else 0.0
        if pause:
            intervals.append((start, t))
            t += pause
            start = t
    if t > start:
        intervals.append((start, t))
    return intervals, words, words[-1]           # the end is the last word, not the pause after it


def timeline(name, dense):
    """Per channel: speech intervals, word end times, and the end times of the other side's questions (tip triggers)."""
    chans = {"me": {"speech": [], "words": [], "questions": [], "free": 0.0},
             "them": {"speech": [], "words": [], "questions": [], "free": 0.0}}
    prev = None
    for t, ch, who, text in lines(name):
        c = chans[ch]
        start = c["free"] + SENTENCE_S if dense and prev == who else max(t, c["free"] + 1.0)
        iv, words, end = speak(text, start)
        c["speech"] += iv
        c["words"] += words
        if ch == "them" and text.rstrip().endswith("?"):
            c["questions"].append(end)
        c["free"] = end
        prev = who
    return chans


def measure(T, name, dense, soft, hard):
    chans = timeline(name, dense)
    total = max(c["free"] for c in chans.values()) + 1.0
    segs, waits, qwaits, speech_s, lost = 0, [], [], 0.0, 0
    for c in chans.values():
        cut = segment(T, c["speech"], total, soft, hard)
        segs += len(cut)
        speech_s += sum(b - a for a, b in c["speech"])
        for key, sink in (("words", waits), ("questions", qwaits)):
            for w in c[key]:
                end = next((b for a, b in cut if a - 0.05 <= w <= b + 0.05), None)
                if end is not None:
                    sink.append(max(0.0, end - w))
                elif key == "words":
                    lost += 1         # in no segment: the piece was dropped by the noise gate (today's cut too)
    return {"decodes": segs, "minutes": total / 60.0, "speech_min": speech_s / 60.0, "waits": waits,
            "qwaits": qwaits, "lost": lost, "words": len(chans["me"]["words"]) + len(chans["them"]["words"])}


def table(T, calls=CALLS):
    rows = []
    for dense in (False, True):
        for label, soft, hard in CONFIGS:
            ms = [measure(T, n, dense, soft, hard) for n in calls]
            dec = sum(m["decodes"] for m in ms)
            mins = sum(m["minutes"] for m in ms)
            sp = sum(m["speech_min"] for m in ms)
            w = np.array(sum((m["waits"] for m in ms), []))
            q = np.array(sum((m["qwaits"] for m in ms), []))
            rows.append({"mode": "dense" if dense else "as written", "cut": label, "decodes": dec,
                         "per_min": dec / mins, "per_speech_min": dec / sp, "word_mean": float(w.mean()),
                         "word_p90": float(np.percentile(w, 90)), "word_max": float(w.max()),
                         "q_n": len(q), "q_mean": float(q.mean()) if len(q) else 0.0,
                         "q_max": float(q.max()) if len(q) else 0.0,
                         "lost": sum(m["lost"] for m in ms), "words": sum(m["words"] for m in ms)})
    return rows


# ---------------------------------------------------------------- the rule

def test_rule_mirrors_the_yaml(T):
    yaml = pytest.importorskip("yaml")
    doc = yaml.safe_load((REPO / "rules" / "asr.yaml").read_text(encoding="utf-8"))
    assert doc["segment"]["soft_segment"] == T.DEFAULTS["soft_segment"]


def test_the_default_stays_6_s_until_the_owner_decides(T):
    assert T.DEFAULTS["soft_segment"] == 6.0
    assert T.DEFAULTS["max_segment"] == 9.0
    assert T.DEFAULTS["soft_silence"] == 0.35 and T.DEFAULTS["end_silence"] == 0.7


# ---------------------------------------------------------------- the segmenter follows the value

PHRASE = [(0.0, 3.5), (3.95, 7.5), (7.95, 11.5)]      # 11.5 s of speech with two 0.45 s sentence pauses


def test_6_s_cuts_at_the_first_sentence_pause_after_6_s(T):
    cut = segment(T, PHRASE, 12.0, 6.0, 9.0)
    assert len(cut) == 2
    assert cut[0][1] == pytest.approx(7.5 + 0.35, abs=0.06)        # 7.5 s of speech + soft_silence


def test_10_s_with_a_hard_cut_above_it_keeps_the_phrase_whole_until_10_s(T):
    cut = segment(T, PHRASE, 12.0, 10.0, 13.0)
    assert len(cut) == 1


def test_10_s_under_todays_9_s_hard_cut_is_cut_by_the_hard_cut(T):
    """The proposal as written (soft 10 s, hard 9 s) never reaches the soft cut: the hard cut takes the phrase at 9 s,
    in the middle of a sentence."""
    cut = segment(T, PHRASE, 12.0, 10.0, 9.0)
    assert cut[0][1] - cut[0][0] == pytest.approx(9.0, abs=0.06)


# ---------------------------------------------------------------- the measurement

def test_a_longer_soft_cut_never_adds_decodes_on_the_reference_calls(T):
    rows = {(r["mode"], r["cut"]): r for r in table(T)}
    for mode in ("as written", "dense"):
        assert rows[(mode, "10/13")]["decodes"] <= rows[(mode, "6/9 today")]["decodes"]
        assert rows[(mode, "10/13")]["lost"] <= rows[(mode, "6/9 today")]["lost"]
        assert rows[(mode, "6/9 today")]["q_n"] > 0


def test_pb353_table(T):
    for calls in (CALLS,) + tuple((n,) for n in CALLS):
        rows = table(T, calls)
        print_table(rows, "all four" if len(calls) > 1 else calls[0])
        assert len(rows) == 2 * len(CONFIGS)


def print_table(rows, title):
    print()
    print(title)
    print("mode       cut        decodes /min call /min speech  word wait mean/p90/max s  question wait mean/max s (n)  words lost")
    for r in rows:
        print(f"{r['mode']:<11} {r['cut']:<10} {r['decodes']:>7} {r['per_min']:>9.2f} {r['per_speech_min']:>11.2f}"
              f"  {r['word_mean']:>6.2f} / {r['word_p90']:>5.2f} / {r['word_max']:>5.2f}"
              f"      {r['q_mean']:>5.2f} / {r['q_max']:>5.2f} ({r['q_n']})  {r['lost']}/{r['words']}")

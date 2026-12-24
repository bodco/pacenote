"""PB-355 (research P-17, rules/asr.yaml > speakers): voices named after the call on a computer without headroom.

- With a measured real-time factor over live_max_rtf no voice print is computed during the call: the other side's
  lines are held, and tagged after End call (before named.md), within after_call_s.
- A computer with headroom (or never measured) keeps the live voice prints, as before.
Synthetic audio and voice prints only (Mike, Emily); no call text."""
import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "recorder/src/transcriber.py"
sys.path.insert(0, str(ROOT / "spikes/m0"))


@pytest.fixture(scope="module")
def T():
    spec = importlib.util.spec_from_file_location("lt_transcriber_pb355", SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["lt_transcriber_pb355"] = mod
    spec.loader.exec_module(mod)
    return mod


def vec(i):
    v = np.zeros(16)
    v[i] = 1.0
    return v


MIKE, EMILY = 0.5, -0.5       # the fake audio's level says whose voice it is


class FakeEmbedder:
    """Counts its calls; Mike's audio gives one print, Emily's another. `tick` advances a fake clock per print."""

    def __init__(self, clock=None, tick=0.0):
        self.calls = 0
        self.clock, self.tick = clock, tick

    def __call__(self, audio):
        self.calls += 1
        if self.clock is not None:
            self.clock[0] += self.tick
        return vec(0) if float(np.mean(audio)) > 0 else vec(1)


def audio(level, seconds):
    return np.full(int(seconds * 16000), level, dtype=np.float32)


# (time, speaker level, seconds of speech); a 0.6 s line has too little speech for a voice print
LINES = [("10:00:00", MIKE, 6.0), ("10:00:08", MIKE, 5.0), ("10:00:15", EMILY, 7.0), ("10:00:24", EMILY, 4.0),
         ("10:00:29", EMILY, 0.6), ("10:00:31", MIKE, 12.0)]


def secs(t):
    h, m, s = (int(x) for x in t.split(":"))
    return 3600 * h + 60 * m + s


def hold_all(T, v):
    for t, level, dur in LINES:
        v.hold(t, secs(t), secs(t) + dur, audio(level, dur) if dur >= 1.0 else None, dur, "words")


def tracker(T, tmp_path, library=False, emit=None):
    if not library:
        return T.SpeakerTracker({}, tmp_path / "call.speakers.json", emit=emit)
    p = tmp_path / "voices.json"
    people = {"Mike T.": {"embeddings": [list(vec(0))] * 3, "calls": 2, "side": "client", "where": ["all"]},
              "Emily R.": {"embeddings": [list(vec(1))] * 3, "calls": 2, "side": "client", "where": ["all"]}}
    p.write_text(json.dumps({"people": people}), encoding="utf-8")
    cfg = {"participants": ["Mike T.", "Emily R."], "name_aliases": ["Chris K."]}
    return T.SpeakerTracker(cfg, tmp_path / "call.speakers.json", library=T.VoiceLibrary(p), emit=emit)


# ---------------------------------------------------------------- the bar

def test_rules_mirror_the_yaml(T):
    yaml = pytest.importorskip("yaml")
    doc = yaml.safe_load((ROOT / "rules" / "asr.yaml").read_text(encoding="utf-8"))
    assert doc["speakers"] == T.VOICE_RULES
    assert T.VOICE_RULES["live_max_rtf"] == 0.3        # the bar of the acceptance criteria


def test_voice_prints_live_only_with_headroom(T):
    assert T.voices_live(None)          # never measured: as before
    assert T.voices_live(0.2)
    assert T.voices_live(0.3)           # "over 0.3" is strict
    assert not T.voices_live(0.31)
    assert not T.voices_live(1.4)


def test_stored_rtf_reads_the_measure_of_this_model_and_power_state(T, tmp_path):
    repo = "mlx-community/whisper-large-v3-turbo"
    (tmp_path / "asr_model.json").write_text(json.dumps({"measured": {repo: {"power": 2.0, "battery": 1.25}}}),
                                             encoding="utf-8")
    assert T.stored_rtf({"model": repo, "on_battery": False}, tmp_path) == pytest.approx(0.5)
    assert T.stored_rtf({"model": repo, "on_battery": True}, tmp_path) == pytest.approx(0.8)
    assert T.stored_rtf({"model": "other/model"}, tmp_path) is None
    assert T.stored_rtf({"model": repo}, tmp_path / "missing") is None


def test_the_call_own_measure_switches_once_it_holds_enough_speech(T):
    v = T.AfterCallVoices(False)
    assert not v.check({"audio_s": 30.0, "decode_s": 30.0})      # under call_min_audio_s: not measured yet
    assert v.check({"audio_s": 120.0, "decode_s": 60.0})         # RTF 0.5
    assert v.check({"audio_s": 120.0, "decode_s": 1.0})          # one way: no flapping back


def test_headroom_keeps_the_live_path(T):
    v = T.AfterCallVoices(not T.voices_live(0.2))
    assert not v.deferred
    assert not v.check({"audio_s": 600.0, "decode_s": 150.0})    # RTF 0.25 for the whole call
    assert v.items == []


# ---------------------------------------------------------------- after the call

def test_no_voice_print_during_the_call_and_names_after_end_call(T, tmp_path):
    v = T.AfterCallVoices(not T.voices_live(0.6))
    sp = tracker(T, tmp_path)
    emb = FakeEmbedder()
    hold_all(T, v)
    assert emb.calls == 0 and not sp.clusters             # during the call: nothing computed, no speaker yet
    v.start(emb)
    assert v.finish(sp) == len(LINES)
    assert emb.calls == 5                                 # every line with enough speech, once
    mike, emily = sp.label("10:00:00", None), sp.label("10:00:15", None)
    assert mike and emily and mike != emily
    assert [sp.label(t, None) for t, _, _ in LINES] == [mike, mike, emily, emily, emily, mike]   # the short line inherits
    transcript = tmp_path / "call.md"
    transcript.write_text("".join(f"[{t}] Them (en): words\n" for t, _, _ in LINES), encoding="utf-8")
    named = sp.finalize(transcript, "Them")
    rows = named.read_text(encoding="utf-8").splitlines()
    assert rows[0].startswith(f"[10:00:00] {mike} (en)") and rows[2].startswith(f"[10:00:15] {emily} (en)")


def test_known_voices_get_their_names_after_the_call_without_a_card(T, tmp_path):
    items = []
    v = T.AfterCallVoices(True)
    sp = tracker(T, tmp_path, library=True, emit=items.append)
    hold_all(T, v)
    v.start(FakeEmbedder())
    v.finish(sp)
    assert sp.label("10:00:00", None) == "Mike T." and sp.label("10:00:31", None) == "Mike T."
    assert sp.label("10:00:15", None) == "Emily R."
    assert not [i for i in items if i.get("kind") == "speaker_ask"]      # nobody is asked after the call
    transcript = tmp_path / "call.md"
    transcript.write_text("".join(f"[{t}] Them (en): words\n" for t, _, _ in LINES), encoding="utf-8")
    rows = sp.finalize(transcript, "Them").read_text(encoding="utf-8").splitlines()
    assert rows[0].startswith("[10:00:00] Mike T. (en)") and rows[2].startswith("[10:00:15] Emily R. (en)")


def test_the_choice_is_final_at_end_call(T):
    v = T.AfterCallVoices(False)
    v.start(FakeEmbedder())
    assert v.thread is None                               # with headroom nothing runs after the call
    assert not v.check({"audio_s": 120.0, "decode_s": 60.0})   # the tail never switches a live call


def test_the_tail_is_free_time_for_voice_prints(T, tmp_path):
    clock = [0.0]
    rules = dict(T.VOICE_RULES, after_call_s=3)
    v = T.AfterCallVoices(True, rules, clock=lambda: clock[0])
    emb = FakeEmbedder(clock, tick=1.0)
    hold_all(T, v)
    v.start(emb)                                          # the tail is still being transcribed: no budget yet
    for _ in range(200):
        if emb.calls == 5:
            break
        v.closed.wait(0.02)
    assert emb.calls == 5
    assert v.finish(tracker(T, tmp_path)) == len(LINES)


def test_the_budget_bounds_the_time_after_end_call(T, tmp_path):
    clock = [0.0]
    rules = dict(T.VOICE_RULES, after_call_s=3)
    v = T.AfterCallVoices(True, rules, clock=lambda: clock[0])
    emb = FakeEmbedder(clock, tick=1.0)                   # one second per print on this slow computer
    hold_all(T, v)
    v.closed.set()                                        # the tail is done at once
    v.start(emb)
    v.thread.join(5)
    assert emb.calls == 3                                 # the budget ends after three prints
    durs = sorted(x["dur"] for x in v.items if x["emb"] is not None)
    assert durs == [6.0, 7.0, 12.0]                       # the longest lines first: most of the speech is covered
    sp = tracker(T, tmp_path)
    assert v.finish(sp) >= 3
    assert clock[0] <= rules["after_call_s"]


def test_lines_of_the_tail_are_still_tagged(T, tmp_path):
    v = T.AfterCallVoices(True)
    emb = FakeEmbedder()
    v.hold("10:00:00", 0.0, 6.0, audio(MIKE, 6.0), 6.0, "words")
    v.start(emb)
    v.hold("10:00:08", 8.0, 13.0, audio(EMILY, 5.0), 5.0, "words")    # transcribed after End call
    sp = tracker(T, tmp_path)
    assert v.finish(sp) == 2
    assert emb.calls == 2
    assert sp.label("10:00:00", None) != sp.label("10:00:08", None)


def test_held_audio_is_bounded(T):
    rules = dict(T.VOICE_RULES, keep_max_s=20)
    v = T.AfterCallVoices(True, rules)
    hold_all(T, v)
    assert v.kept_s <= 20
    kept = sorted(x["dur"] for x in v.items if x["audio"] is not None)
    assert kept == [7.0, 12.0]                            # the shortest lines lose their audio first
    assert all(x["audio"] is None or len(x["audio"]) <= 10 * 16000 for x in v.items)   # only the middle 10 s
    assert len(v.items) == len(LINES)                     # every line is still tagged after the call

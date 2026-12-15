"""PB-275: Whisper's subtitle-credit lines ("Дякую за перегляд!", "Thanks for watching", "Продовження буде") still
filled Ukrainian transcripts after PB-30 and PB-246: on room noise (speech RMS 0.004-0.02) with a confident decode none
of the old rules fired. A credit-only line is now dropped on any short segment whatever its loudness, on a longer one
when the decode is unsure, and when it repeats within silence_repeat_s on the same channel. Short real words ("Дякую.",
"Bye.") keep the loudness rule, and a clear 3 s "Дякую за увагу" is kept.
The audio is synthetic (Gaussian noise at the RMS values measured on real calls, fed through the real Segmenter); the
repo holds no recorded call audio."""
import dataclasses
import importlib.util
import queue
import sys
from pathlib import Path

import numpy as np
import pytest
import yaml

REPO = Path(__file__).absolute().parents[3]
SRC = REPO / "recorder" / "src" / "transcriber.py"

CREDITS = ["Дякую за перегляд!", "Дякуємо за перегляд.", "Дякую за перегляд цього відео!", "Продовження буде...",
           "Thanks for watching!", "Thank you for watching.", "Спасибо за просмотр!"]
ROOM_RMS = [0.004, 0.008, 0.012, 0.02]


@pytest.fixture(scope="module")
def T():
    spec = importlib.util.spec_from_file_location("lt_transcriber_pb275", SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["lt_transcriber_pb275"] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(autouse=True)
def fresh_call(T, monkeypatch):
    """Every test is a new call: no counts, no credit seen before; the log goes to a list, not to the logs folder."""
    getattr(T, "reset_stop_counts", lambda: T.STOP_DROPPED.update(me=0, them=0))()
    logged: list[str] = []
    monkeypatch.setattr(T, "log", logged.append)
    return logged


class FakeMlx:
    """mlx_whisper.transcribe stand-in that says `text` with the given no_speech_prob and avg_logprob."""

    def __init__(self, text, nsp=0.01, lp=-0.2):
        self.text, self.nsp, self.lp = text, nsp, lp

    def transcribe(self, audio, path_or_hf_repo=None, language=None, **kw):
        return {"language": language or "uk", "segments": [{"text": self.text, "no_speech_prob": self.nsp,
                                                             "avg_logprob": self.lp, "compression_ratio": 1.0}]}


def whisper(T, text, nsp=0.01, lp=-0.2):
    w = object.__new__(T.Whisper)
    w.mlx_whisper = FakeMlx(text, nsp, lp)
    w.repo, w.langs = "fake", ["uk"]
    w.bias, w.foreign_min, w.max_no_speech = 2.0, 0.5, 0.85
    w.detector = None
    return w


def replay(T, channel, amplitude, seconds=1.2, seed=7, at=None):
    """Silence, `seconds` of noise at about `amplitude` RMS, silence, through the real Segmenter: the segment it emits.
    `at` moves the segment to that call time (for the repeat rule)."""
    rng = np.random.default_rng(seed)
    noise = (rng.standard_normal(int(seconds * T.SR)) * amplitude).astype(np.float32)
    q = queue.Queue()
    sg = T.Segmenter(channel, dict(T.DEFAULTS), q)
    sg.vad.is_speech = lambda f: float(np.sqrt(np.mean(f * f))) > 0.002      # deterministic stand-in for webrtcvad
    sg.feed(np.concatenate([np.zeros(T.SR, dtype=np.float32), noise, np.zeros(2 * T.SR, dtype=np.float32)]))
    assert not q.empty(), "the noise must pass the segmenter gate for the test to mean anything"
    seg = q.get_nowait()
    if at is not None:
        seg = dataclasses.replace(seg, t_start=at, t_end=at + seg.duration)
    return seg


def run(T, seg, text, nsp=0.01, lp=-0.2):
    cfg = dict(T.DEFAULTS, langs=["uk"], me_langs=[])
    share = T.LangShare(["uk"], warmup_s=0.0)
    return T.asr_segment(whisper(T, text, nsp, lp), seg, cfg, share, {"me": "uk", "them": "uk"}, None, set())


# ---- the real case: room noise, confident decode -------------------------------------------------------------------

@pytest.mark.parametrize("channel", ["me", "them"])
@pytest.mark.parametrize("rms", ROOM_RMS)
def test_room_noise_decoded_as_a_subtitle_credit_is_dropped(T, channel, rms):
    seg = replay(T, channel, rms, seconds=2.0)      # 2 s: at 0.004 a shorter burst is under the segmenter's min_rms
    assert seg.speech_s <= T.DEFAULTS["silence_max_s"]
    assert 0.0035 < seg.voiced_rms < 0.025                  # above the old silence_rms: PB-30 alone never fired
    assert run(T, seg, "Дякую за перегляд!") is None


@pytest.mark.parametrize("phrase", CREDITS)
def test_every_credit_on_a_short_segment_is_dropped_whatever_its_loudness(T, phrase):
    for rms in (0.006, 0.05):
        assert run(T, replay(T, "them", rms), phrase) is None, (phrase, rms)


def test_subtitle_credit_lines_removed_by_the_hallucination_patterns_are_counted_and_logged(T, fresh_call):
    # "Субтитри ..." and "Subtitles by ..." are removed by clean_text's patterns at any length; they still count
    long = replay(T, "them", 0.05, seconds=4.0)
    for phrase in ("Субтитри зроблені спільнотою", "Субтитри зроблені спільнотою Amara.org", "Subtitles by",
                   "Subtitles by the Amara.org community"):
        assert run(T, replay(T, "them", 0.05), phrase) is None, phrase
        assert run(T, long, phrase) is None, phrase
    assert T.CREDIT_DROPPED["them"] == 8 and T.STOP_DROPPED["them"] == 8
    debug = [m for m in fresh_call if m.startswith("debug: dropped subtitle credit (pattern)")]
    assert len(debug) == 8 and all("rms 0.0" in m and "субтитр" not in m.lower() for m in debug)


def test_a_credit_with_a_goodbye_is_one_credit(T):
    assert T.is_credit("Дякую за перегляд! До зустрічі!")
    assert not T.is_credit("Дякую за перегляд! Тепер про бюджет.")
    assert run(T, replay(T, "them", 0.008, seconds=2.0), "Дякую за перегляд! До зустрічі!") is None


# ---- what stays ---------------------------------------------------------------------------------------------------

def test_a_clear_three_second_thanks_for_the_attention_is_kept(T):
    seg = replay(T, "them", 0.05, seconds=3.0)
    assert seg.speech_s > T.DEFAULTS["silence_max_s"]
    res = run(T, seg, "Дякую за увагу.")
    assert res is not None and res[0] == "Дякую за увагу."


@pytest.mark.parametrize("reply", ["Дякую.", "Thank you.", "Thanks.", "Bye."])
def test_short_real_words_keep_the_loudness_rule(T, reply):
    res = run(T, replay(T, "them", 0.006), reply)
    assert res is not None and res[0] == reply
    assert T.silence_stop(reply, 0.6, 0.001, dict(T.DEFAULTS))           # near-silence: still dropped


@pytest.mark.parametrize("line", ["Дякую за перегляд вашої презентації, Mike", "Thanks for watching the demo, Emily",
                                  "Дякую за перегляд! Тепер про бюджет."])
def test_a_real_sentence_with_the_credit_words_is_kept(T, line):
    res = run(T, replay(T, "them", 0.05), line)
    assert res is not None and res[0] == line


# ---- longer segments: only an unsure decode -----------------------------------------------------------------------

def test_a_longer_credit_is_dropped_only_when_the_decode_is_unsure(T):
    long = replay(T, "them", 0.01, seconds=4.0)
    assert long.speech_s > T.DEFAULTS["silence_max_s"]
    assert run(T, long, "Дякую за перегляд!", lp=-1.1) is None              # avg logprob under LOW_CONF_LOGPROB
    T.reset_stop_counts()
    assert run(T, long, "Дякую за перегляд!", nsp=0.7) is None              # Whisper says no speech
    T.reset_stop_counts()
    res = run(T, long, "Дякую за перегляд!")                                 # confident: kept the first time
    assert res is not None


# ---- a repeat on the same channel -----------------------------------------------------------------------------------

def test_a_credit_that_repeats_within_a_minute_on_the_same_channel_is_dropped(T):
    phrase = "Дякую за перегляд!"
    assert run(T, replay(T, "them", 0.01, seconds=4.0, at=100.0), phrase) is not None    # first one, confident: kept
    assert run(T, replay(T, "me", 0.01, seconds=4.0, at=110.0), phrase) is not None      # other channel: its first
    assert run(T, replay(T, "them", 0.01, seconds=4.0, at=150.0), phrase) is None        # 50 s later, same channel
    assert run(T, replay(T, "them", 0.01, seconds=4.0, at=215.0), phrase) is not None    # 65 s after the last one
    assert run(T, replay(T, "them", 0.05, seconds=4.0, at=230.0), "Дякую за увагу.") is not None   # not a credit


# ---- logged and counted, without the text ---------------------------------------------------------------------------

def test_each_drop_is_logged_with_its_signals_and_the_call_summary_has_the_count(T, fresh_call):
    assert run(T, replay(T, "them", 0.008), "Дякую за перегляд!") is None
    assert run(T, replay(T, "me", 0.008), "Thanks for watching!", lp=-0.4) is None
    debug = [m for m in fresh_call if m.startswith("debug: dropped")]
    assert len(debug) == 2
    for m in debug:
        assert " s," in m and "rms 0.0" in m and "logprob -0." in m
        assert "перегляд" not in m.lower() and "watching" not in m.lower()      # no transcript text in the log
    assert T.STOP_DROPPED == {"me": 1, "them": 1}
    summary = T.stop_summary()
    assert "2" in summary and "subtitle credits 2" in summary


# ---- one list: rules/asr_filters.yaml and the code stay in step -----------------------------------------------------

def test_rules_file_and_code_are_in_step(T):
    rules = yaml.safe_load((REPO / "rules" / "asr_filters.yaml").read_text(encoding="utf-8"))
    assert list(rules["subtitle_credits"]) == list(T.SUBTITLE_CREDITS)
    assert set(rules["silence_stop_phrases"]) == T.SILENCE_STOP_PHRASES
    assert rules["silence_repeat_s"] == T.DEFAULTS["silence_repeat_s"]

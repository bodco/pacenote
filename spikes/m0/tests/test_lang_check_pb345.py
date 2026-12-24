"""PB-345 (P-7): on a call with two languages the language detector runs per side only on the first segments, after a
pause over 20 s, on every recheck_every-th segment and when the decode in the side's language was unsure, empty or in
another language; off (the default until the Mac measured it) it runs on every segment as before. Whisper is a
scripted fake."""
import importlib.util
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).absolute().parents[3]
SRC = REPO / "recorder" / "src" / "transcriber.py"
ON = {"sparse": True, "first_segments": 3, "pause_s": 20.0, "recheck_every": 0}


@pytest.fixture(scope="module")
def T():
    spec = importlib.util.spec_from_file_location("lt_transcriber_pb345", SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["lt_transcriber_pb345"] = mod
    spec.loader.exec_module(mod)
    return mod


class FakeMlx:
    """mlx_whisper.transcribe stand-in: the text and confidence depend on the forced language and on what is spoken."""

    def __init__(self, spoken):
        self.spoken = spoken          # a list with one item: the language actually spoken now
        self.calls = []

    def transcribe(self, audio, path_or_hf_repo=None, language=None, **kw):
        self.calls.append(language)
        said = self.spoken[0]
        lang = language or said
        ok = lang == said
        text = {"uk": "Добре, домовились на завтра", "en": "Okay, we agreed on tomorrow"}[said if ok else lang]
        return {"language": lang, "segments": [{"text": text, "no_speech_prob": 0.01,
                                                   "avg_logprob": -0.2 if ok else -1.1, "compression_ratio": 1.0}]}


def make(T, langs=("uk", "en")):
    spoken = ["uk"]
    w = object.__new__(T.Whisper)
    w.mlx_whisper = FakeMlx(spoken)
    w.repo, w.langs = "fake", list(langs)
    w.bias, w.foreign_min, w.max_no_speech = 2.0, 0.5, 0.85
    w.detected = 0
    w.probs = None                    # set: what the detector hears whatever is spoken

    def detector(audio):
        w.detected += 1
        if w.probs is not None:
            return w.probs
        return {"uk": 0.9, "en": 0.05} if spoken[0] == "uk" else {"uk": 0.05, "en": 0.9}
    w.detector = detector
    return w, spoken


def cfg(rule=None, me_lang="auto"):
    c = {"model": "fake", "langs": ["uk", "en"], "me_lang": me_lang, "me_langs": [], "sticky_short": 1.5,
         "lang_bias": 2.0, "max_no_speech": 0.85}
    if rule is not None:
        c["lang_check"] = rule
    return c


def run(T, w, c, share, last, t, ch="them", dur=3.0):
    seg = T.Segment(ch, t, t + dur, np.ones(int(16000 * dur), dtype=np.float32) * 0.1)
    res = T.asr_segment(w, seg, c, share, last, None, set())
    if res is not None:
        last[ch] = res[1]
    return res


def call(T, c, n=12, gap=1.0):
    w, spoken = make(T)
    share = T.LangShare(["uk", "en"], warmup_s=60)
    last = {"me": "uk", "them": "uk"}
    out = [run(T, w, c, share, last, 1000.0 + i * (3.0 + gap)) for i in range(n)]
    return w, spoken, share, last, out


def test_rule_mirrors_the_yaml(T):
    yaml = pytest.importorskip("yaml")
    doc = yaml.safe_load((REPO / "rules" / "asr.yaml").read_text(encoding="utf-8"))
    assert doc["lang_check"] == T.LANG_CHECK
    assert doc["lang_check"]["sparse"] is False            # off until the mixed set was measured on the Mac
    assert doc["lang_check"]["pause_s"] == 20.0


def test_off_the_detector_runs_on_every_segment(T):
    w, _, _, _, out = call(T, cfg())
    assert w.detected == 12
    assert all(r[1] == "uk" for r in out)


def test_on_the_detector_runs_only_on_the_first_segments_of_a_side(T):
    w, _, share, _, out = call(T, cfg(ON))
    assert w.detected == 3
    assert all(r[1] == "uk" for r in out)
    assert w.mlx_whisper.calls.count("uk") == 12               # one decode per segment, no retries
    assert share.secs["uk"] == pytest.approx(36.0)            # skipped segments still count as heard in uk
    assert share.check.ran == 3 and share.check.skipped == 9


def test_each_side_has_its_own_first_segments(T):
    w, _ = make(T)
    share = T.LangShare(["uk", "en"], warmup_s=60)
    last = {"me": "uk", "them": "uk"}
    for i in range(5):
        run(T, w, cfg(ON), share, last, 1000.0 + i * 4, "them")
    for i in range(5):
        run(T, w, cfg(ON), share, last, 1020.0 + i * 4, "me")
    assert w.detected == 6


def test_a_pause_over_20_s_runs_the_detector(T):
    w, _ = make(T)
    share = T.LangShare(["uk", "en"], warmup_s=60)
    last = {"me": "uk", "them": "uk"}
    t = 1000.0
    for _ in range(4):
        run(T, w, cfg(ON), share, last, t)
        t += 4.0
    assert w.detected == 3
    run(T, w, cfg(ON), share, last, t + 19.0)                 # 20 s after the last end, not over
    assert w.detected == 3
    run(T, w, cfg(ON), share, last, t + 4.0 + 19.0 + 25.0)    # more than 20 s of silence on this side
    assert w.detected == 4


def test_a_switch_mid_call_is_caught_by_the_unsure_decode_and_decoded_again(T):
    w, spoken = make(T)
    share = T.LangShare(["uk", "en"], warmup_s=60)
    last = {"me": "uk", "them": "uk"}
    for i in range(4):
        run(T, w, cfg(ON), share, last, 1000.0 + i * 4)
    assert w.detected == 3
    spoken[0] = "en"                                          # the other side goes on in English, no pause
    res = run(T, w, cfg(ON), share, last, 1016.0)
    assert res[0] == "Okay, we agreed on tomorrow" and res[1] == "en"
    assert w.detected == 4                                    # the unsure uk decode asked the detector
    assert w.mlx_whisper.calls[-2:] == ["uk", "en"]           # and the segment was decoded again in English
    res = run(T, w, cfg(ON), share, last, 1020.0)             # the next one is forced in English, no detector
    assert res[1] == "en" and w.detected == 4


def test_a_language_outside_the_set_after_the_first_segments_is_still_marked(T):
    w, spoken = make(T)
    share = T.LangShare(["uk", "en"], warmup_s=60)
    last = {"me": "uk", "them": "uk"}
    for i in range(4):
        run(T, w, cfg(ON), share, last, 1000.0 + i * 4)
    spoken[0] = "fr"                                          # French: forced uk decodes unsure
    w.probs = {"fr": 0.9, "uk": 0.05, "en": 0.02}
    res = run(T, w, cfg(ON), share, last, 1016.0)
    assert res[1] == "uk" and res[2] == "fr"                  # decoded in the main language and marked, as before
    assert w.detected == 4


def test_unclear_first_segments_do_not_settle_the_side(T):
    w, _ = make(T)
    share = T.LangShare(["uk", "en"], warmup_s=60)
    last = {"me": "uk", "them": "uk"}
    w.probs = {"uk": 0.40, "en": 0.45}                        # noise or a mumble: the bias keeps uk, nothing heard
    for i in range(3):
        run(T, w, cfg(ON), share, last, 1000.0 + i * 4)
    w.probs = None
    for i in range(5):
        run(T, w, cfg(ON), share, last, 1012.0 + i * 4)
    assert w.detected == 3 + 3                                # three clear ones still settle the side


def test_recheck_every_n_segments(T):
    w, _, _, _, _ = call(T, cfg(dict(ON, recheck_every=4)), n=13)
    assert w.detected == 3 + 2                                # segments 1-3, then 8 and 13 (4 skipped between)


def test_a_language_switch_in_the_window_starts_the_checks_again(T):
    w, _ = make(T)
    share = T.LangShare(["uk", "en"], warmup_s=60)
    last = {"me": "uk", "them": "uk"}
    for i in range(5):
        run(T, w, cfg(ON), share, last, 1000.0 + i * 4)
    assert w.detected == 3
    share.reset(["uk", "en"])
    run(T, w, cfg(ON), share, last, 1020.0)
    assert w.detected == 4


def test_a_fixed_mic_language_never_asks_the_detector(T):
    w, _ = make(T)
    share = T.LangShare(["uk", "en"], warmup_s=60)
    last = {"me": "uk", "them": "uk"}
    for i in range(5):
        run(T, w, cfg(ON, me_lang="uk"), share, last, 1000.0 + i * 4, "me")
    assert w.detected == 0
    assert share.check.ran == share.check.skipped == 0


def test_one_language_call_is_unchanged(T):
    w, _ = make(T, ("uk",))
    share = T.LangShare(["uk"], warmup_s=60)
    last = {"me": "uk", "them": "uk"}
    for i in range(5):
        run(T, w, cfg(ON), share, last, 1000.0 + i * 4)
    assert w.detected == 0

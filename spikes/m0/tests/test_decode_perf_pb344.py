"""PB-344 (research P-6 point 3): the recorder logs the speech model's minute as counters only: decode seconds, decodes,
retries by kind (temperature, language, script), language detector passes, mean phrase length and model duty. Whisper
is a scripted fake; nothing here touches real audio or a model."""
import importlib.util
import re
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).absolute().parents[3]
SRC = REPO / "recorder" / "src" / "transcriber.py"
NUMBERS_ONLY = re.compile(
    r"^perf 1m: decode \d+\.\d s, decodes \d+, retries temperature (\d+|n/a) language \d+ script \d+, "
    r"language detector \d+ \(\d+\.\d s\), phrases \d+ mean \d+\.\d s, model duty \d+%$")


@pytest.fixture(scope="module")
def T():
    spec = importlib.util.spec_from_file_location("lt_transcriber_pb344", SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["lt_transcriber_pb344"] = mod
    spec.loader.exec_module(mod)
    return mod


class FakeMlx:
    """mlx_whisper.transcribe stand-in: returns the scripted answers in order (the last one repeats)."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = []

    def transcribe(self, audio, path_or_hf_repo=None, language=None, **kw):
        self.calls.append(language)
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        seg = {"text": a["text"], "no_speech_prob": 0.01, "avg_logprob": -0.2, "compression_ratio": 1.0}
        if "temperature" in a:
            seg["temperature"] = a["temperature"]
        return {"language": a.get("lang") or language, "segments": [seg]}


def make(T, answers, langs=("uk", "en"), probs=None):
    w = object.__new__(T.Whisper)
    w.mlx_whisper = FakeMlx(answers)
    w.repo, w.langs = "fake", list(langs)
    w.bias, w.foreign_min, w.max_no_speech = 2.0, 0.5, 0.85
    w.detector = (lambda audio: dict(probs)) if probs else None
    return w


@pytest.fixture
def perf(T, monkeypatch):
    p = T.DecodePerf()
    monkeypatch.setattr(T, "PERF", p)
    p.tick(0.0)                       # starts the clock
    return p


def minute(p, t=60.0):
    line = p.tick(t)
    assert line is not None and NUMBERS_ONLY.match(line), line
    return line


UK = {"text": "Добре, домовились на завтра", "temperature": 0.0}


def test_plain_decode_counts_one_decode_and_no_retry(T, perf):
    w = make(T, [UK])
    w.decode(np.zeros(16000, dtype=np.float32), "uk", None)
    line = minute(perf)
    assert "decodes 1," in line and "retries temperature 0 language 0 script 0" in line


def test_temperature_fallback_is_read_from_the_segments(T, perf):
    w = make(T, [dict(UK, temperature=0.4)])
    w.decode(np.zeros(16000, dtype=np.float32), "uk", None)
    w.mlx_whisper.answers = [dict(UK, temperature=0.2)]
    w.decode(np.zeros(16000, dtype=np.float32), "uk", None)
    line = minute(perf)
    assert "decodes 2," in line and "retries temperature 3 " in line     # 0.4 = two more decodes, 0.2 = one


def test_no_temperature_in_the_segments_is_not_a_false_zero(T, perf):
    w = make(T, [{"text": "Добре, домовились на завтра"}])      # faster-whisper shim: no temperature key
    w.decode(np.zeros(16000, dtype=np.float32), "uk", None)
    assert "retries temperature n/a " in minute(perf)


def test_language_retry_when_auto_picks_a_language_outside_the_set(T, perf):
    w = make(T, [{"text": "Dostup do pliku", "lang": "pl", "temperature": 0.0}, UK])
    w.decode(np.zeros(16000, dtype=np.float32), None, None, "uk")
    line = minute(perf)
    assert "decodes 2," in line and "language 1 script 0" in line


def test_script_retry_for_russian_text(T, perf):
    w = make(T, [{"text": "Это был очень хороший разговор", "temperature": 0.0}, UK])
    w.decode(np.zeros(16000, dtype=np.float32), "uk", None, "uk")
    line = minute(perf)
    assert "decodes 2," in line and "language 0 script 1" in line


def test_language_retry_when_a_forced_decode_comes_back_outside_the_set(T, perf):
    w = make(T, [{"text": "Dostep do pliku jest gotowy", "lang": "pl", "temperature": 0.0}, UK])
    w.decode(np.zeros(16000, dtype=np.float32), "en", None, "uk")
    line = minute(perf)
    assert "decodes 2," in line and "language 1 script 0" in line


def test_script_retry_for_english_with_letters_english_never_has(T, perf):
    w = make(T, [{"text": "Dostęp do pliku jest gotowy", "lang": "en", "temperature": 0.0}, UK])
    w.decode(np.zeros(16000, dtype=np.float32), "en", None, "uk")
    line = minute(perf)
    assert "decodes 2," in line and "language 0 script 1" in line


def test_redecode_after_a_skipped_check_is_a_language_retry(T, perf):
    """PB-345 on: the side keeps uk without the detector; a decode that comes back English runs the detector and is
    decoded again in English."""
    en = {"text": "Okay, we agreed on tomorrow", "lang": "en", "temperature": 0.0}
    probs = {"uk": 0.9, "en": 0.05}
    w = make(T, [UK, UK, UK, en, en], probs=probs)
    w.detector = lambda audio: dict(probs)
    c = {"model": "fake", "langs": ["uk", "en"], "me_lang": "auto", "me_langs": [], "sticky_short": 1.5,
         "lang_bias": 2.0, "max_no_speech": 0.85,
         "lang_check": {"sparse": True, "first_segments": 3, "pause_s": 20.0, "recheck_every": 0}}
    share = T.LangShare(["uk", "en"], warmup_s=60)
    last = {"me": "uk", "them": "uk"}
    for i in range(4):
        if i == 3:
            probs.update({"uk": 0.05, "en": 0.9})
        t = 1000.0 + i * 4
        seg = T.Segment("them", t, t + 3.0, np.ones(16000 * 3, dtype=np.float32) * 0.1)
        res = T.asr_segment(w, seg, c, share, last, None, set())
        last["them"] = res[1]
    line = minute(perf)
    assert last["them"] == "en"
    assert "decodes 5," in line and "language 1 script 0" in line and "language detector 4 " in line


def test_an_idle_minute_logs_nothing(T, perf):
    assert perf.tick(60.0) is None                     # standby or nobody talking: no line
    perf.add(decodes=1, decode_s=3.0, temp_seen=1)
    assert "model duty 5%" in minute(perf, 120.0)     # the clock moved on: only the second minute counts


def test_detector_pass_and_phrase_length_in_asr_segment(T, perf):
    w = make(T, [UK], probs={"uk": 0.9, "en": 0.05})
    c = {"model": "fake", "langs": ["uk", "en"], "me_lang": "auto", "me_langs": [], "sticky_short": 1.5,
         "lang_bias": 2.0, "max_no_speech": 0.85}
    share = T.LangShare(["uk", "en"], warmup_s=60)
    last = {"me": "uk", "them": "uk"}
    for i, dur in enumerate((2.0, 4.0)):
        t = 1000.0 + i * 10
        seg = T.Segment("them", t, t + dur, np.ones(int(16000 * dur), dtype=np.float32) * 0.1)
        T.asr_segment(w, seg, c, share, last, None, set())
    line = minute(perf)
    assert "language detector 2 " in line and "phrases 2 mean 3.0 s" in line and "decodes 2," in line


def test_the_line_is_a_minute_delta_with_duty(T, perf):
    perf.add(decode_s=24.0, decodes=10, detect_s=6.0, detects=10, temp_seen=10)
    assert perf.tick(30.0) is None                     # not a minute yet
    line = minute(perf)
    assert "decode 24.0 s" in line and "model duty 50%" in line     # (24 + 6) s of 60 s
    perf.add(decodes=1, decode_s=6.0, temp_seen=1)
    line = minute(perf, 120.0)
    assert "decodes 1," in line and "model duty 10%" in line     # only the second minute


def test_wrapped_detector_keeps_none(T):
    assert T.DecodePerf().detector(None) is None

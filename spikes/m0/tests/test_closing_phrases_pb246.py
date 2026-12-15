"""PB-246: closing and credit phrases Whisper invents on silence or room noise ("Дякую за увагу!", "Thank you for
watching", "До зустрічі", ...) are dropped by a phrase FAMILY plus loudness, speech share and Whisper's own signals
(no_speech_prob, confidence), not by one more exact string. The same words said in a normal voice are kept.
The audio here is synthetic (noise and silence built in the test), not recorded calls."""
import importlib.util
import queue
import sys
from pathlib import Path

import numpy as np
import pytest
import yaml

REPO = Path(__file__).absolute().parents[3]
SRC = REPO / "recorder" / "src" / "transcriber.py"

CLOSING = {
    "uk": ["Дякую за увагу!", "Дякую за перегляд", "Дякуємо за увагу.", "До зустрічі!", "Всього найкращого!",
           "До побачення.", "Всім дякую за увагу!"],
    "en": ["Thank you for watching", "Thanks for watching!", "Thank you for listening.", "See you next time.",
           "Goodbye."],
    "ru": ["Спасибо за внимание", "Спасибо за просмотр!", "До свидания.", "Всего доброго!"],
    "de": ["Vielen Dank fürs Zuschauen", "Danke fürs Zuschauen!", "Auf Wiedersehen.", "Bis zum nächsten Mal"],
    "es": ["Gracias por ver el vídeo", "Gracias por ver", "Hasta luego.", "Nos vemos pronto"],
    "it": ["Grazie per la visione", "Grazie per l'attenzione", "Arrivederci.", "Alla prossima"],
}
ALL_CLOSING = [(lang, p) for lang, ps in CLOSING.items() for p in ps]

NOT_CLOSING = ["Дякую за вашу відповідь", "Дякую, до зустрічі", "Так.", "Добре", "Okay", "Thank you for the invoice",
               "Please send the report by Friday", "Mike, thank you for the update on the budget",
               "Давайте зустрінемось у п'ятницю", "Emily will present next time", "Thanks for the video call"]


@pytest.fixture(scope="module")
def T():
    spec = importlib.util.spec_from_file_location("lt_transcriber_pb246", SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["lt_transcriber_pb246"] = mod
    spec.loader.exec_module(mod)
    return mod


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


def replay(T, channel, amplitude, seconds=1.2, seed=7):
    """Feed silence, then `seconds` of noise at about `amplitude` RMS, then silence through the real Segmenter and return
    the segment it emits (None when the noise gate drops it before Whisper)."""
    rng = np.random.default_rng(seed)
    noise = (rng.standard_normal(int(seconds * T.SR)) * amplitude).astype(np.float32)
    q = queue.Queue()
    sg = T.Segmenter(channel, dict(T.DEFAULTS), q)
    sg.vad.is_speech = lambda f: float(np.sqrt(np.mean(f * f))) > 0.002      # deterministic stand-in for webrtcvad
    sg.feed(np.concatenate([np.zeros(T.SR, dtype=np.float32), noise, np.zeros(2 * T.SR, dtype=np.float32)]))
    return None if q.empty() else q.get_nowait()


def run(T, seg, text, nsp=0.01, lp=-0.2):
    cfg = dict(T.DEFAULTS, langs=["uk"], me_langs=[])
    share = T.LangShare(["uk"], warmup_s=0.0)
    return T.asr_segment(whisper(T, text, nsp, lp), seg, cfg, share, {"me": "uk", "them": "uk"}, None, set())


# ---- the family, not one string ---------------------------------------------------------------------------------

@pytest.mark.parametrize("lang,phrase", ALL_CLOSING)
def test_every_closing_phrase_of_the_family_is_recognised(T, lang, phrase):
    assert T.stop_kind(phrase) == "family", phrase


@pytest.mark.parametrize("phrase", NOT_CLOSING)
def test_ordinary_sentences_are_not_closing_phrases(T, phrase):
    assert T.stop_kind(phrase) != "family", phrase


def test_a_line_made_only_of_closing_sentences_is_one_closing_phrase(T):
    assert T.stop_kind("Дякую за увагу! До зустрічі!") == "family"
    assert T.stop_kind("Дякую за увагу! Тепер про бюджет.") is None


def test_the_gate_uses_loudness_speech_share_and_whisper_signals(T):
    cfg = dict(T.DEFAULTS)
    phrase = "Дякую за увагу!"
    # near-silence (old rule) and room noise that Whisper itself calls non-speech
    assert T.silence_stop(phrase, 1.2, 0.002, cfg)
    assert T.silence_stop(phrase, 1.2, 0.006, cfg, no_speech=0.7)
    assert T.silence_stop(phrase, 1.2, 0.006, cfg, low_conf=True, share=0.2)
    # a small share or an unsure decode alone is not enough (a quick real farewell has both by construction)
    assert not T.silence_stop(phrase, 1.2, 0.006, cfg, low_conf=True, share=0.7)
    assert not T.silence_stop(phrase, 0.5, 0.006, cfg, low_conf=True)
    assert not T.silence_stop(phrase, 0.5, 0.006, cfg, share=0.2)
    # said in a normal voice, or quiet but confidently decoded with a real share of speech: kept
    assert not T.silence_stop(phrase, 1.2, 0.05, cfg, no_speech=0.9)
    assert not T.silence_stop(phrase, 1.2, 0.006, cfg, no_speech=0.01, share=0.7)
    assert not T.silence_stop(phrase, 1.2, 0.006, cfg)                       # nothing says it is noise
    assert not T.silence_stop(phrase, 6.0, 0.002, cfg)                       # long: not this kind of hallucination


def test_plain_short_replies_keep_the_loudness_only_rule(T):
    cfg = dict(T.DEFAULTS)
    for reply in ("Thanks.", "Дякую.", "Bye."):
        assert T.silence_stop(reply, 0.6, 0.001, cfg)
        assert not T.silence_stop(reply, 0.6, 0.006, cfg, no_speech=0.9, low_conf=True, share=0.1)


# ---- replay on silence and room noise, both channels ---------------------------------------------------------------

@pytest.mark.parametrize("channel", ["me", "them"])
def test_pure_silence_gives_no_segment_and_no_text(T, channel):
    q = queue.Queue()
    sg = T.Segmenter(channel, dict(T.DEFAULTS), q)
    sg.vad.is_speech = lambda f: False
    sg.feed(np.zeros(10 * T.SR, dtype=np.float32))
    sg.flush()
    assert q.empty()


@pytest.mark.parametrize("channel", ["me", "them"])
@pytest.mark.parametrize("lang,phrase", ALL_CLOSING)
def test_room_noise_never_becomes_a_closing_phrase(T, channel, lang, phrase):
    seg = replay(T, channel, 0.006)
    assert seg is not None, "the noise must pass the segmenter gate for this test to mean anything"
    # Whisper hears noise and writes the phrase, with the signals it gives on noise: no-speech or unsure
    assert run(T, seg, phrase, nsp=0.75) is None
    short = replay(T, channel, 0.006, seconds=0.5)          # a small share of speech and an unsure decode together
    assert short is not None
    assert run(T, short, phrase, nsp=0.05, lp=-1.1) is None


@pytest.mark.parametrize("channel", ["me", "them"])
@pytest.mark.parametrize("lang,phrase", ALL_CLOSING)
def test_the_phrase_said_in_a_normal_voice_is_kept(T, channel, lang, phrase):
    seg = replay(T, channel, 0.05)
    assert seg is not None
    res = run(T, seg, phrase)
    if T.is_credit(phrase):          # PB-275: a short subtitle credit goes at any loudness (test_subtitle_credits_pb275.py)
        assert res is None, phrase
        return
    assert res is not None and res[0] == phrase


@pytest.mark.parametrize("channel", ["me", "them"])
def test_a_quick_quiet_real_farewell_with_a_confident_decode_is_kept(T, channel):
    seg = replay(T, channel, 0.008, seconds=0.5)            # about 0.5 s of voice in a padded line: small share by construction
    assert seg is not None and seg.speech_s / seg.duration < T.DEFAULTS["silence_share"]
    for phrase in ("До зустрічі.", "Goodbye.", "Всього найкращого!"):
        res = run(T, seg, phrase, nsp=0.01, lp=-0.2)
        assert res is not None and res[0] == phrase


def test_a_long_real_sentence_is_never_touched(T):
    seg = replay(T, "them", 0.006, seconds=1.2)
    res = run(T, seg, "Дякую за вашу відповідь, продовжимо з бюджетом", nsp=0.75)
    assert res is not None


# ---- the count per call -----------------------------------------------------------------------------------------

def test_dropped_stop_phrases_are_counted_per_channel(T):
    before = dict(T.STOP_DROPPED)
    assert run(T, replay(T, "them", 0.006), "Дякую за увагу!", nsp=0.8) is None
    assert run(T, replay(T, "me", 0.006), "Thank you for watching", nsp=0.8) is None
    assert run(T, replay(T, "me", 0.05), "Thank you for listening") is not None     # kept: not counted
    assert T.STOP_DROPPED["them"] == before["them"] + 1
    assert T.STOP_DROPPED["me"] == before["me"] + 1


# ---- one list: rules/asr_filters.yaml and the code stay in step -----------------------------------------------------

def test_rules_file_and_code_are_in_step(T):
    rules = yaml.safe_load((REPO / "rules" / "asr_filters.yaml").read_text(encoding="utf-8"))
    assert set(rules["silence_stop_phrases"]) == T.SILENCE_STOP_PHRASES
    assert list(rules["silence_stop_families"]) == list(T.SILENCE_STOP_FAMILIES)
    for key in ("silence_max_s", "silence_rms", "silence_family_rms", "silence_nsp", "silence_share"):
        assert rules[key] == T.DEFAULTS[key], key

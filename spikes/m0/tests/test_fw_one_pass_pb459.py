"""PB-459: with two or more languages a phrase runs the speech model's encoder once on Windows, not twice.

whisper_fw.Shim.language_probs encodes the phrase exactly as the decode will (the first 30 s window of its frames) and
keeps that one result; Shim.transcribe hands it to faster-whisper's own encode call only when the frames are the same
frames, on the same thread. A fake WhisperModel copies faster-whisper 1.2.1's shape (feature_extractor, encode called
per window from a lazy generator, model.detect_language on the encoded frames), counts the passes and checks that every
decode window got the frames of its own sound. No faster-whisper and no model needed; the last test uses the real
model only where one is installed (the line's venv on Windows), otherwise it is skipped.
"""
import os
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

REPO = Path(__file__).absolute().parents[3]
sys.path.insert(0, str(REPO / "recorder" / "src"))
import whisper_fw as FW  # noqa: E402

SR = 16000
WIN = 3000          # frames of one 30 s window (nb_max_frames)
HOP = 160


def _pad(x, n=WIN):
    if x.shape[-1] > n:
        x = x[..., :n]
    if x.shape[-1] < n:
        x = np.pad(x, [(0, 0)] * (x.ndim - 1) + [(0, n - x.shape[-1])])
    return x


class FE:
    """Frames that depend on the sound and its length; one frame more than the content, like the real extractor."""
    nb_max_frames = WIN
    n_samples = 30 * SR

    def __call__(self, waveform, padding=160, chunk_length=None):
        n = len(waveform) // HOP + 1
        v = np.pad(waveform, (0, n * HOP - len(waveform)))[: n * HOP].reshape(n, HOP).mean(axis=1)
        return (np.tile(v, (4, 1)) + np.arange(4)[:, None]).astype(np.float32)


class Enc:
    def __init__(self, features):
        self.features = np.array(features)


class InnerModel:
    seen = None                     # the encoded frames of the last detection

    def detect_language(self, enc):
        assert isinstance(enc, Enc)
        self.seen = enc.features
        return [[("<|uk|>", 0.7), ("<|en|>", 0.25), ("<|ru|>", 0.05)]]


class FakeWM:
    """faster-whisper 1.2.1 in miniature."""

    def __init__(self):
        self.feature_extractor = FE()
        self.model = InnerModel()
        self.encodes = 0
        self.decodes = []           # (temperature, frames the decode was given)

    def encode(self, features):
        self.encodes += 1
        return Enc(features)

    def detect_language(self, audio=None, features=None, **_):
        audio = audio[: self.feature_extractor.n_samples]
        feats = self.feature_extractor(audio)
        enc = self.encode(_pad(feats[..., :WIN]))          # today's detector keeps the extra last frame
        probs = [(t[2:-2], p) for t, p in self.model.detect_language(enc)[0]]
        return probs[0][0], probs[0][1], probs

    def transcribe(self, audio, language=None, temperature=(0.0,), fail_temps=0, **_):
        features = self.feature_extractor(audio)
        content = features.shape[-1] - 1
        temps = list(temperature)

        def gen():
            seek = 0
            while seek < content:
                size = min(WIN, content - seek)
                segment = _pad(features[:, seek:seek + size])
                enc = self.encode(segment)
                assert np.array_equal(enc.features, segment), "a decode got the frames of another sound"
                for i, t in enumerate(temps):       # temperature retries reuse the same encoded frames
                    self.decodes.append((t, enc.features))
                    if i >= self.fail:
                        break
                yield SimpleNamespace(text=f"w{seek}", no_speech_prob=0.1, avg_logprob=-0.2, compression_ratio=1.2)
                seek += size

        self.fail = fail_temps
        info = SimpleNamespace(language=language or "uk", all_language_probs=[("uk", 0.7), ("en", 0.25)])
        return gen(), info


class Older:
    """Before 1.0: neither detect_language nor encode on the model object."""

    def __init__(self):
        self.calls = 0

    def transcribe(self, audio, **_):
        self.calls += 1
        info = SimpleNamespace(language="uk", all_language_probs=[("uk", 0.6), ("en", 0.4)])
        return iter([SimpleNamespace(text="x", no_speech_prob=0.1, avg_logprob=-0.2, compression_ratio=1.2)]), info


def _speech(seconds, seed=1, level=2.0):
    rng = np.random.default_rng(seed)
    return (level + 0.5 * rng.standard_normal(int(seconds * SR))).astype(np.float32)


def _fresh(model=None):
    m = model or FakeWM()
    shim = FW.Shim(m)
    m.encodes = 0
    m.decodes.clear()
    return m, shim


def test_two_languages_one_encoder_pass():
    m, shim = _fresh()
    a = _speech(6)
    probs = shim.language_probs(a)
    assert probs["uk"] == pytest.approx(0.7) and set(probs) >= {"uk", "en"}
    res = shim.transcribe(a, language="uk")
    assert m.encodes == 1, "the detector's frames were not used by the decode"
    assert res["language"] == "uk" and res["segments"][0]["text"] == "w0"


def test_detector_encodes_what_the_decode_encodes():
    """The kept frames are the decode's first window (the content frames, not the extractor's extra last frame)."""
    m, shim = _fresh()
    a = _speech(6)
    shim.language_probs(a)
    shim.transcribe(a, language="uk")
    feats = m.feature_extractor(a)
    assert np.array_equal(m.decodes[0][1], _pad(feats[:, :feats.shape[-1] - 1]))


def test_every_phrase_in_a_row_one_pass_each():
    m, shim = _fresh()
    for i in range(5):
        a = _speech(4 + i, seed=i)
        shim.language_probs(a)
        shim.transcribe(a, language="en")
    assert m.encodes == 5


def test_another_phrase_never_gets_the_frames():
    m, shim = _fresh()
    a, b = _speech(6, seed=1), _speech(6, seed=2)        # same length, another sound (another phrase or channel)
    shim.language_probs(a)
    shim.transcribe(b, language="uk")                   # the fake asserts the decode got b's own frames
    assert m.encodes == 2
    assert shim._kept is None                           # dropped at the first encode of the decode
    shim.transcribe(a, language="uk")                   # a's frames are gone: encoded again
    assert m.encodes == 3


def test_another_channel_same_moment_never_gets_the_frames():
    m, shim = _fresh()
    me, them = _speech(5, seed=3, level=2.0), _speech(5, seed=3, level=1.0)
    shim.language_probs(me)
    shim.transcribe(them, language="en")
    assert m.encodes == 2
    assert np.array_equal(m.decodes[-1][1], _pad(m.feature_extractor(them)[:, :-1]))


def test_changed_length_never_gets_the_frames():
    m, shim = _fresh()
    a = _speech(8)
    shim.language_probs(a)
    shim.transcribe(a[:-SR // 10], language="uk")       # the same sound, 0.1 s shorter
    assert m.encodes == 2
    shim.language_probs(a)
    shim.transcribe(np.concatenate([a, np.zeros(SR // 10, np.float32)]), language="uk")
    assert m.encodes == 4


def test_a_second_thread_never_gets_the_frames():
    m, shim = _fresh()
    a = _speech(6)
    shim.language_probs(a)
    t = threading.Thread(target=lambda: shim.transcribe(a, language="uk"))
    t.start()
    t.join()
    assert m.encodes == 2                               # the other thread encoded on its own
    shim.transcribe(a, language="uk")                   # the detecting thread still gets its own frames
    assert m.encodes == 2
    assert shim._kept is None


def test_long_phrase_over_one_window():
    m, shim = _fresh()
    a = _speech(70)                                     # three 30 s windows
    shim.language_probs(a)
    res = shim.transcribe(a, language="uk")
    assert [s["text"] for s in res["segments"]] == ["w0", "w3000", "w6000"]
    assert m.encodes == 3                               # the first window shared, the other two encoded
    feats = m.feature_extractor(a)
    assert np.array_equal(m.decodes[0][1], feats[:, :WIN])


def test_temperature_retries_use_the_shared_frames():
    m, shim = _fresh()
    a = _speech(6)
    shim.language_probs(a)
    m_tr = m.transcribe

    def failing(*args, **kw):
        return m_tr(*args, fail_temps=2, **kw)

    m.transcribe = failing
    res = shim.transcribe(a, language="uk", temperature=(0.0, 0.2, 0.4))
    assert [t for t, _ in m.decodes] == [0.0, 0.2, 0.4]
    assert m.encodes == 1 and len(res["segments"]) == 1


def test_at_most_one_phrase_kept_and_dropped_after_the_decode():
    m, shim = _fresh()
    for i in range(50):                                 # a long call: detections without decodes never pile up
        shim.language_probs(_speech(3, seed=i))
    last = _pad(m.feature_extractor(_speech(3, seed=49))[:, :-1])
    assert np.array_equal(shim._kept[1], last)          # one slot (thread, frames, encoded): the last phrase only
    shim.transcribe(_speech(3, seed=49), language="uk")
    assert shim._kept is None and m.encodes == 50


def test_failed_decode_drops_the_frames():
    m, shim = _fresh()
    a = _speech(4)
    shim.language_probs(a)

    def broken(*a_, **k_):
        raise RuntimeError("decode failed")

    m.transcribe = broken
    with pytest.raises(RuntimeError):
        shim.transcribe(a, language="uk")
    assert shim._kept is None


def test_one_language_as_before():
    m, shim = _fresh()
    a = _speech(6)
    shim.transcribe(a, language="uk")
    assert m.encodes == 1 and shim._kept is None


def test_auto_language_still_decodes_its_own_frames():
    m, shim = _fresh()
    a = _speech(6)
    shim.language_probs(a)
    res = shim.transcribe(a, language=None)             # the real library detects on its own frames first here
    assert res["language"] == "uk" and shim._kept is None
    assert np.array_equal(m.decodes[-1][1], _pad(m.feature_extractor(a)[:, :-1]))


def test_release_frees_the_model_at_once():
    """transcriber.release_whisper sets shim.model = None: the model must go without a garbage collection run."""
    import gc
    import weakref
    m, shim = _fresh()
    a = _speech(4)
    shim.language_probs(a)                              # frames kept
    ref = weakref.ref(m)
    gc.disable()
    try:
        del m
        shim.model = None
        assert ref() is None and shim._kept is None
    finally:
        gc.enable()


def test_detection_after_the_decode_of_that_sound_runs_as_before():
    """The language offer (PB-267, also with one language) and the PB-345 check detect a phrase after its decode: the
    library's own detector on its own frames, as before PB-459, and nothing is kept for a later decode."""
    m, shim = _fresh()
    a = _speech(6)
    shim.transcribe(a, language="uk")
    m.encodes = 0
    probs = shim.language_probs(a)
    assert probs["uk"] == pytest.approx(0.7) and m.encodes == 1
    feats = m.feature_extractor(a)
    assert np.array_equal(m.model.seen, _pad(feats[..., :WIN]))       # today's frames, the extra last one included
    assert shim._kept is None


def test_a_new_phrase_after_a_decode_still_shares_the_pass():
    m, shim = _fresh()
    a, b = _speech(6, seed=1), _speech(6, seed=2)
    shim.transcribe(a, language="uk")
    m.encodes = 0
    shim.language_probs(b)
    shim.transcribe(b, language="en")
    assert m.encodes == 1


def test_reference_decode_on_a_copy_then_one_pass():
    """The shape of the real-model test: a decode of a copy first, then detect and decode the phrase: one pass."""
    m, shim = _fresh()
    a = _speech(6)
    ref = shim.transcribe(a.copy(), language="en")
    m.encodes = 0
    shim.language_probs(a)
    out = shim.transcribe(a, language="en")
    assert m.encodes == 1 and out["text"] == ref["text"]


def test_another_thread_decode_does_not_mark_this_thread():
    m, shim = _fresh()
    a = _speech(6)
    t = threading.Thread(target=lambda: shim.transcribe(a, language="uk"))
    t.start()
    t.join()
    m.encodes = 0
    shim.language_probs(a)                              # not this thread's decode: the shared way, one pass in all
    shim.transcribe(a, language="uk")
    assert m.encodes == 1


def test_release_gives_the_model_its_own_encode_back():
    m, shim = _fresh()
    shim.language_probs(_speech(4))
    shim.model = None
    assert "encode" not in vars(m)                      # the class's encode again, no hand-over left on the model
    m.encodes = 0
    m.encode(np.zeros((4, WIN), np.float32))
    assert m.encodes == 1


def test_release_puts_back_an_encode_set_on_the_object():
    m = FakeWM()
    own = m.encode

    def counted(f):
        return own(f)

    m.encode = counted
    shim = FW.Shim(m)
    shim.model = None
    assert vars(m)["encode"] is counted


def test_older_faster_whisper_without_detect_language_as_before():
    m = Older()
    shim = FW.Shim(m)
    probs = shim.language_probs(np.zeros(SR, np.float32))
    shim.transcribe(np.zeros(SR, np.float32), language="uk")
    assert probs == {"uk": 0.6, "en": 0.4} and m.calls == 2
    assert shim._kept is None


def test_model_without_encoder_call_is_left_alone():
    m = FakeWM()
    del_attrs = SimpleNamespace(detect_language=m.detect_language, transcribe=m.transcribe)
    shim = FW.Shim(del_attrs)                           # detect_language but no encode / feature_extractor
    assert "encode" not in vars(del_attrs)
    m.encodes = 0
    shim.language_probs(_speech(3))
    shim.transcribe(_speech(3), language="uk")
    assert m.encodes == 2                               # today's two passes, untouched


class _Broken(Exception):
    pass


@pytest.mark.parametrize("where", ["extractor", "inner_detect", "pad"])
def test_shared_detector_failure_falls_back_to_the_old_way(where):
    """Review round 6: if the shared pass does not fit the installed library, the detector must still answer (the
    recorder's warm-up would otherwise drop restricted language detection, transcriber._init_detector), and from then
    on every phrase runs as before PB-459: two passes, the model's own encode, nothing kept."""
    m, shim = _fresh()
    if where == "extractor":
        real_fe = m.feature_extractor
        calls = {"n": 0}

        class BadFE:
            nb_max_frames = WIN
            n_samples = 30 * SR

            def __call__(self, waveform, **k):
                calls["n"] += 1
                if calls["n"] == 1:
                    raise _Broken("extractor")
                return real_fe(waveform, **k)
        m.feature_extractor = BadFE()
    elif where == "inner_detect":
        real_det = m.model.detect_language
        calls = {"n": 0}

        def bad(enc):
            calls["n"] += 1
            if calls["n"] == 1:
                raise _Broken("inner")
            return real_det(enc)
        m.model.detect_language = bad
    else:
        def bad_pad(frames, n):
            raise _Broken("pad")
        FW_pad = FW._pad_or_trim
        FW._pad_or_trim = bad_pad
    try:
        probs = shim.language_probs(_speech(1))         # the warm-up of transcriber._init_detector
    finally:
        if where == "pad":
            FW._pad_or_trim = FW_pad
    assert probs.get("uk") == 0.7                       # the library's own detector answered
    assert "encode" not in vars(m)                      # the model's own encode is back
    assert shim._kept is None
    m.encodes = 0
    a = _speech(3, seed=4)
    shim.language_probs(a)
    shim.transcribe(a, language="uk")
    assert m.encodes == 2                               # today's two passes from then on


def test_frames_numpy_cannot_read_get_the_models_own_pass():
    """Review round 6: frames that numpy cannot read never break an encode while a detection is kept: the model's own
    pass runs and the slot is emptied."""
    m, shim = _fresh()
    shim.language_probs(_speech(3, seed=5))
    assert shim._kept is not None

    class Unreadable:
        def __array__(self, *a, **k):
            raise _Broken("array")
    x = Unreadable()
    own = []
    shim._encode = lambda f: own.append(f) or "own pass"   # a model encode that takes any object
    assert m.encode(x) == "own pass"                    # the hand-over set on the model
    assert own == [x] and shim._kept is None


def test_measure_script_counts_on_a_fake_model(tmp_path, monkeypatch, capsys):
    """The measurement (perf_pb459_measure.py) runs end to end: the before leg is really two passes a phrase."""
    import json
    import wave
    sys.path.insert(0, str(Path(__file__).parent))
    import perf_pb459_measure as M
    path = tmp_path / "phrases.wav"
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(_speech(18) / 4, -1, 1) * 32767).astype(np.int16).tobytes())
    monkeypatch.setattr(M.FW, "load_model", lambda *a, **k: FakeWM())
    assert M.main(["--wav", str(path), "--hub", str(tmp_path), "--langs", "uk,en", "--seg-s", "6"]) == 0
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out["phrases"] == 3 and out["before"]["passes"] == 6 and out["shared"]["passes"] == 3
    assert out["same_text"] == 3 and out["same_language"] == 3


def _real_model():
    pytest.importorskip("faster_whisper")
    import asr_choice as ASR
    hub = os.environ.get("PACENOTE_WHISPER_HUB") or str(ASR.hub_dir())
    try:
        return FW.load_model("Systran/faster-whisper-small", hub)
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"no local model ({type(e).__name__})")


def test_real_model_one_pass_same_text():
    """The real library: one encoder pass for detect + decode, and the same text as a decode without the detector."""
    model = _real_model()
    rng = np.random.default_rng(7)
    t = np.arange(int(6 * SR)) / SR
    a = (0.1 * np.sin(2 * np.pi * 220 * t) * (1 + np.sin(2 * np.pi * 3 * t)) + 0.01 * rng.standard_normal(t.size))
    a = a.astype(np.float32)
    real = model.encode
    count = {"n": 0}

    def counted(f):
        count["n"] += 1
        return real(f)

    model.encode = counted                              # counts true passes, under the Shim's own hand-over
    shim = FW.Shim(model)
    ref = shim.transcribe(a.copy(), language="en")      # one language: no detector (a copy: not "just decoded")
    count["n"] = 0
    probs = shim.language_probs(a)
    out = shim.transcribe(a, language="en")
    assert count["n"] == 1 and probs and out["text"] == ref["text"]

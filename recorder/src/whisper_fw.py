"""W4 step 3: Whisper on faster-whisper (CTranslate2, CPU int8), the speech backend of the core on Windows.

transcriber.Whisper drives `self.mlx_whisper.transcribe(audio, path_or_hf_repo=..., language=..., initial_prompt=...,
temperature=..., no_speech_threshold=..., logprob_threshold=..., compression_ratio_threshold=..., verbose=None)` and
reads `language` and `segments[*].{text, no_speech_prob, avg_logprob, compression_ratio}`. Shim gives the same call on
faster-whisper, so every decode rule of the recorder (language set, Russian retry, low-confidence drops) runs unchanged.
The model and its settings come from rules/asr.yaml > windows (asr_choice.RULES_WIN); the files from the speech model
cache (asr_choice.hub_dir(), the shell sets PACENOTE_WHISPER_HUB). A call never downloads a model (local_files_only).
The core's copy of the W2 spike adapter (the spike itself stays in the branch win/w3, not in main).
"""
from __future__ import annotations

import os
import sys
import threading
import time
import weakref

import numpy as np

SR = 16000
# Measured 04.12 (W2): the hf-xet transport stalled at 0 bytes on this network; plain HTTPS downloads at ~7 MB/s.
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")


# PB-356 (P-22): the speech model's threads in a call: physical cores minus 2, at least 3 (2 fall behind) and at most 4
# (never more than the library default). Mirror of rules/asr.yaml > windows > call_threads
# (spikes/m0/tests/test_asr_threads_pb356.py keeps them in step).
CALL_THREADS = {"reserve_cores": 2, "min_threads": 3, "max_threads": 4}


def physical_cores() -> int:
    """Physical cores of this computer (Windows: GetLogicalProcessorInformationEx, no psutil in the core). Where that
    is not available the logical count is used; with max_threads that can only reach the cap of 4 a little early."""
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            n = wintypes.DWORD(0)
            k32.GetLogicalProcessorInformationEx(0, None, ctypes.byref(n))   # RelationProcessorCore, size probe
            buf = ctypes.create_string_buffer(n.value)
            if n.value and k32.GetLogicalProcessorInformationEx(0, buf, ctypes.byref(n)):
                off = count = 0
                while off + 8 <= n.value:
                    rel = int.from_bytes(buf.raw[off:off + 4], "little")
                    size = int.from_bytes(buf.raw[off + 4:off + 8], "little")
                    if size <= 0:
                        break
                    count += 1 if rel == 0 else 0
                    off += size
                if count:
                    return count
        except Exception:
            pass
    return os.cpu_count() or 4


def call_threads(cores: int | None = None, rule: dict | None = None) -> int:
    """CTranslate2 threads for a call: physical cores minus the reserve, between min_threads and max_threads."""
    r = rule or CALL_THREADS
    n = physical_cores() if cores is None else int(cores)
    return min(int(r["max_threads"]), max(int(r["min_threads"]), n - int(r["reserve_cores"])))


def load_model(repo: str, hub, compute: str = "int8", threads: int = 0, local_only: bool = True):
    from faster_whisper import WhisperModel  # type: ignore
    if int(threads) <= 0:    # 0 used to mean the library default; now the call rule decides
        threads = call_threads()
    return WhisperModel(repo, device="cpu", compute_type=compute, cpu_threads=int(threads),
                        download_root=str(hub), local_files_only=local_only)


class Shim:
    """Looks like the mlx_whisper module to transcriber.Whisper (transcribe and the restricted language detector).

    PB-459: with two or more languages the detector and the decode of a phrase share one encoder pass. The detector
    encodes the frames the decode encodes first (the phrase's first 30 s window, as faster-whisper's generate_segments
    cuts it) and keeps that one result; the model's encode hands it back only for exactly those frames on the same
    thread. There is one slot: the next detection replaces it, the next decode on that thread empties it at its first
    encode and again at its end. A detection of the sound this thread has just decoded (the language offer after a
    line, PB-267; the PB-345 check after a decode) runs the library's own detector as before and keeps nothing. Where
    the library lacks a piece of this (an older faster-whisper), everything runs as before: two passes. If the shared
    detection raises on the installed library, the model gets its own encode back, that detection is answered by the
    library's own detector and every later phrase runs as before, so restricted detection is never lost to it."""

    def __init__(self, model, beam: int = 1):
        self._model = model
        self.beam = int(beam)
        self._kept = None           # (thread id, encoder input frames, encoder output) of the last detected phrase
        self._done = None           # (thread id, weak reference to the sound) of the last decode
        self._lock = threading.Lock()
        self._encode = None         # the model's own encode, when the pass can be shared
        self._off = False           # the shared pass failed once on this library: two passes, as before
        fe, inner = getattr(model, "feature_extractor", None), getattr(model, "model", None)
        if (callable(getattr(model, "detect_language", None)) and callable(getattr(model, "encode", None))
                and callable(fe) and getattr(fe, "nb_max_frames", None)
                and callable(getattr(inner, "detect_language", None))):
            self._encode = model.encode
            self._own = "encode" in vars(model)     # an encode set on the object itself (not the class's) is put back
            model.encode = self._shared_encode

    def _unhook(self, model) -> None:
        """Give the model its own encode back (only when the hand-over is still the one set there)."""
        d = getattr(model, "__dict__", None)
        if self._encode is None or d is None or d.get("encode") != self._shared_encode:
            return
        if self._own:
            d["encode"] = self._encode
        else:
            del d["encode"]         # the class's encode again; no reference from the model to itself

    @property
    def model(self):
        return self._model

    @model.setter
    def model(self, value) -> None:
        """transcriber.release_whisper sets None: the kept frames go, and the old model gets its own encode back, so
        nothing in the Shim holds the model, the model does not hold the Shim, and its memory is freed at once."""
        with self._lock:
            if value is not self._model:
                self._unhook(self._model)
                self._encode = None     # another model (or none): two passes, as before
            self._model, self._kept, self._done = value, None, None

    def _shared_encode(self, features):
        """The model's encode with the hand-over: the kept output only for the same frames on the same thread."""
        me = threading.get_ident()
        with self._lock:
            kept = self._kept
            if kept is not None and kept[0] == me:
                self._kept = None   # a decode takes the slot at its first encode, used or not
            else:
                kept = None
        if kept is not None:
            try:
                f = np.asarray(features)
                if kept[1].shape == f.shape and np.array_equal(kept[1], f):
                    return kept[2]
            except Exception:   # noqa: BLE001  (frames numpy cannot read: the model's own pass, as before)
                pass
        return self._encode(features)

    def _give_up(self, err: Exception) -> None:
        """The shared pass raised: the model gets its own encode back and nothing is kept, so every later phrase runs
        the library's own detector and decode (two passes). One log line with the error type only, never call text."""
        with self._lock:
            self._off = True
            self._kept = None
            self._unhook(self._model)
        try:                        # a closed stderr must not cost the detector
            print(f"[whisper_fw] shared encoder pass off ({type(err).__name__}); two passes per phrase",
                  file=sys.stderr)
        except Exception:   # noqa: BLE001
            pass

    def _drop(self) -> None:
        with self._lock:
            if self._kept is not None and self._kept[0] == threading.get_ident():
                self._kept = None

    def _mark_done(self, audio) -> None:
        """Remember which sound this thread decoded last: a weak reference only, the sound itself is never kept."""
        try:
            ref = weakref.ref(audio)
        except TypeError:           # a list or another object without weak references: never matched
            ref = None
        with self._lock:
            self._done = (threading.get_ident(), ref) if ref is not None else None

    def _just_decoded(self, audio) -> bool:
        with self._lock:
            done = self._done
        return done is not None and done[0] == threading.get_ident() and done[1]() is audio

    def transcribe(self, audio, path_or_hf_repo=None, language=None, initial_prompt=None,
                   condition_on_previous_text=False, temperature=(0.0, 0.2, 0.4), no_speech_threshold=0.6,
                   logprob_threshold=-1.0, compression_ratio_threshold=2.4, verbose=None, **_):
        temps = list(temperature) if isinstance(temperature, (list, tuple)) else [float(temperature)]
        try:
            segs, info = self.model.transcribe(
                np.asarray(audio, dtype=np.float32), language=language, initial_prompt=initial_prompt or None,
                condition_on_previous_text=condition_on_previous_text, temperature=temps,
                no_speech_threshold=no_speech_threshold, log_prob_threshold=logprob_threshold,
                compression_ratio_threshold=compression_ratio_threshold, beam_size=self.beam, vad_filter=False,
                without_timestamps=True)
            out = [{"text": s.text, "no_speech_prob": s.no_speech_prob, "avg_logprob": s.avg_logprob,
                    "compression_ratio": s.compression_ratio} for s in segs]   # the generator decodes here
        finally:
            self._drop()            # PB-459: never kept past the decode, even when it failed
            self._mark_done(audio)
        return {"language": info.language, "segments": out, "text": " ".join(s["text"] for s in out)}

    def language_probs(self, audio) -> dict:
        a = np.asarray(audio, dtype=np.float32)
        if self._encode is not None and not self._off and not self._just_decoded(audio):
            try:
                # PB-459: the decode's first window (content frames, the extractor's extra last frame left out)
                features = self.model.feature_extractor(a)
                n = int(self.model.feature_extractor.nb_max_frames)
                first = np.array(_pad_or_trim(features[:, :min(n, features.shape[-1] - 1)], n))   # own copy
                enc = self._encode(first)
                probs = [(token[2:-2], p) for token, p in self.model.model.detect_language(enc)[0]]
                with self._lock:
                    self._kept = (threading.get_ident(), first, enc)
                return dict(probs)
            except Exception as e:  # noqa: BLE001
                self._give_up(e)    # the installed library does not fit: the old way from now on, never no detector
        if hasattr(self.model, "detect_language"):
            _, _, probs = self.model.detect_language(a)
        else:   # older faster-whisper: the probabilities come with a transcribe call
            _, info = self.model.transcribe(a, beam_size=1, without_timestamps=True)
            probs = info.all_language_probs or []
        return dict(probs)


def _pad_or_trim(frames: np.ndarray, n: int) -> np.ndarray:
    """faster_whisper.audio.pad_or_trim on the last axis (kept here so the shared pass needs no private import)."""
    if frames.shape[-1] > n:
        frames = frames[..., :n]
    if frames.shape[-1] < n:
        frames = np.pad(frames, [(0, 0)] * (frames.ndim - 1) + [(0, n - frames.shape[-1])])
    return frames


def warm(shim: Shim, lang: str) -> float:
    """One second of silence through the model (loads it into memory) -> seconds it took."""
    t0 = time.perf_counter()
    shim.transcribe(np.zeros(SR, dtype=np.float32), language=lang)
    return time.perf_counter() - t0

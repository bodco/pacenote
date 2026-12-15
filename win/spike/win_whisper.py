"""W2 spike: Whisper on Windows behind the recorder's own Whisper class.

transcriber.Whisper calls `self.mlx_whisper.transcribe(audio, path_or_hf_repo=..., language=..., initial_prompt=...,
temperature=..., no_speech_threshold=..., logprob_threshold=..., compression_ratio_threshold=..., verbose=None)` and
reads `language` and `segments[*].{text, no_speech_prob, avg_logprob, compression_ratio}`. FasterWhisperShim gives the
same call on faster-whisper (CTranslate2, CPU int8), so all of the recorder's decode rules (language set, Russian
retry, low-confidence drops) run unchanged. The restricted language detector uses faster-whisper's detect_language.

Environment:
  PN_WIN_MODEL    faster-whisper model: tiny | base | small | medium | large-v3-turbo | large-v3 (default small)
  PN_WIN_COMPUTE  int8 (default) | int8_float32 | float32
  PN_WIN_THREADS  CPU threads (default: 0 = CTranslate2 picks)
  PN_WIN_BEAM     beam size (default 1, greedy, as mlx_whisper)
"""
from __future__ import annotations

import os
import time

import numpy as np

# Measured 04.12: the hf-xet transport stalled at 0 bytes on this network; plain HTTPS downloads at ~7 MB/s.
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")


def load_model(name: str | None = None, compute: str | None = None, threads: int | None = None):
    from faster_whisper import WhisperModel
    name = name or os.environ.get("PN_WIN_MODEL", "small")
    compute = compute or os.environ.get("PN_WIN_COMPUTE", "int8")
    threads = int(os.environ.get("PN_WIN_THREADS", "0") if threads is None else threads)
    return WhisperModel(name, device="cpu", compute_type=compute, cpu_threads=threads)


class FasterWhisperShim:
    """Looks like the mlx_whisper module to transcriber.Whisper."""

    def __init__(self, model, beam: int | None = None):
        self.model = model
        self.beam = int(os.environ.get("PN_WIN_BEAM", "1") if beam is None else beam)
        self.calls = 0
        self.busy_s = 0.0
        self.audio_s = 0.0

    def transcribe(self, audio, path_or_hf_repo=None, language=None, initial_prompt=None,
                   condition_on_previous_text=False, temperature=(0.0, 0.2, 0.4), no_speech_threshold=0.6,
                   logprob_threshold=-1.0, compression_ratio_threshold=2.4, verbose=None, **_):
        t0 = time.perf_counter()
        segs, info = self.model.transcribe(
            np.asarray(audio, dtype=np.float32), language=language, initial_prompt=initial_prompt or None,
            condition_on_previous_text=condition_on_previous_text, temperature=list(temperature),
            no_speech_threshold=no_speech_threshold, log_prob_threshold=logprob_threshold,
            compression_ratio_threshold=compression_ratio_threshold, beam_size=self.beam, vad_filter=False,
            without_timestamps=True)
        out = [{"text": s.text, "no_speech_prob": s.no_speech_prob, "avg_logprob": s.avg_logprob,
                "compression_ratio": s.compression_ratio} for s in segs]   # the generator decodes here
        self.calls += 1
        self.busy_s += time.perf_counter() - t0
        self.audio_s += len(audio) / 16000
        return {"language": info.language, "segments": out, "text": " ".join(s["text"] for s in out)}

    def language_probs(self, audio) -> dict:
        a = np.asarray(audio, dtype=np.float32)
        if hasattr(self.model, "detect_language"):
            _, _, probs = self.model.detect_language(a)
        else:   # older faster-whisper: the probabilities come with a transcribe call
            _, info = self.model.transcribe(a, beam_size=1, without_timestamps=True)
            probs = info.all_language_probs or []
        return dict(probs)


def make_whisper_class(T):
    """A subclass of transcriber.Whisper (module T) that runs on faster-whisper."""

    class WinWhisper(T.Whisper):
        def __init__(self, cfg: dict):   # noqa: D401  (replaces the MLX setup only)
            self.repo = os.environ.get("PN_WIN_MODEL", "small")
            self.langs = [l for l in cfg["langs"] if l] or ["uk"]
            self.bias = float(cfg.get("lang_bias") or 1.0)
            self.foreign_min = float(cfg.get("lang_foreign_min") or 0.5)
            self.max_no_speech = float(cfg.get("max_no_speech") or 0.85)
            t0 = time.perf_counter()
            self.mlx_whisper = FasterWhisperShim(load_model(self.repo))
            self.mlx_whisper.transcribe(np.zeros(T.SR, dtype=np.float32), language=self.langs[0])
            T.log(f"faster-whisper {self.repo} ({os.environ.get('PN_WIN_COMPUTE', 'int8')}) ready in "
                  f"{time.perf_counter() - t0:.1f} s")
            self._init_detector()

        def _init_detector(self) -> None:
            shim = self.mlx_whisper
            try:
                shim.language_probs(np.zeros(T.SR, dtype=np.float32))
                self.detector = shim.language_probs
                T.log("language detection: restricted to " + "+".join(self.langs) + " (faster-whisper)")
            except Exception as e:  # noqa: BLE001
                self.detector = None
                T.log(f"restricted language detection unavailable ({e!r}); using whisper auto + check")

    return WinWhisper

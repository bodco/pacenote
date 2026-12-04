"""W3 spike: whisper.cpp (pywhispercpp) behind the recorder's own Whisper class.

Same pattern as win_whisper.py: transcriber.Whisper calls `self.mlx_whisper.transcribe(audio, path_or_hf_repo=...,
language=..., initial_prompt=..., temperature=..., no_speech_threshold=..., logprob_threshold=...,
compression_ratio_threshold=..., verbose=None)` and reads `language` and
`segments[*].{text, no_speech_prob, avg_logprob, compression_ratio}`. WhisperCppShim gives that call on whisper.cpp, so
the recorder's decode rules (language set, Russian retry, low-confidence drops) run unchanged.

Why whisper.cpp: faster-whisper always pays the full 30 s encoder window per phrase (~4-4.5 s for small on an
i7-10700). whisper.cpp can shrink the encoder context (audio_ctx), so the encoder cost follows the phrase length.
Per phrase: audio_ctx = min(1500, max(512, ceil((dur_s * 50 + 64) / 64) * 64)). The 512 floor is deliberate: an
audio_ctx equal to the exact phrase length broke Ukrainian (repetition loops) in the W2 offline benchmark.

What pywhispercpp 1.5.1 gives and what it does not (fields the recorder reads):
  avg_logprob        exact enough: mean of the per-token log probabilities (whisper_token_data.plog) over the text
                     tokens of the segment (special and timestamp tokens excluded; Whisper also counts the end token).
  compression_ratio  exact: zlib over the UTF-8 text, as Whisper computes it.
  no_speech_prob     NOT available. whisper.cpp computes it internally but neither the C API of this version nor
                     the binding exposes it, the logits-filter callback receives a single float instead of the logits
                     row, and whisper_get_logits returns only the first logit. Proxy: 1.0 when the whole segment is a
                     non-speech marker whisper.cpp writes for silence ("[BLANK_AUDIO]", "(music)", ...), else 0.0.
                     whisper.cpp still applies its own no-speech rule inside whisper_full (no_speech_thold together
                     with logprob_thold), which covers the recorder's "nsp > 0.6 and logprob < -0.8" drop in spirit.
  language           whisper_full_lang_id after the decode (auto when the recorder passes language=None).
  detector           whisper_lang_auto_detect gives the probabilities of all languages (an extra encoder pass on the
                     full 30 s window, only used when the language set has more than one language; with one
                     language detector = None, as the recorder supports).
  known issue        the shared whisper.cpp context is not fully stateless between calls: the same 9 s Ukrainian
                     segment looped at audio_ctx 576 inside the live run but not when decoded alone, and a detector
                     pass before a decode changed its punctuation. The retry ladder below absorbs the loops.
  temperature        whisper.cpp's own fallback is switched off (temperature_inc = 0) and emulated here like
                     mlx_whisper: an attempt fails when it has compression_ratio > 2.4 or avg_logprob < -1.0 (unless
                     it looks like silence) or hits the token cap. Ladder: adaptive context at 0.0, then the full
                     30 s window (audio_ctx 1500) at 0.0, then the full window at 0.2 and 0.4. Each retry pays the
                     encoder again; the last attempt is kept.
  token cap          a decode is aborted after MAX_TOKENS_PER_S * dur + CAP_BASE decoder steps (repetition loops ran
                     to the 220-token limit, 20-100 s per attempt on the loaded CPU); still aborted at the last rung:
                     no text.
                     With PN_WCPP_LOG set, the audio of a call with an aborted attempt is saved next to the log.
  suppress_nst       off (whisper.cpp default, as in the W2 benchmark), so silence comes out as a marker such as
                     "[BLANK_AUDIO]" that feeds the no_speech_prob proxy above.

Environment:
  PN_WIN_MODEL          ggml model name: tiny | base | small | medium | large-v3-turbo ... (default small)
  PN_WCPP_MODEL_DIR     folder with ggml-<model>.bin (default: see model_dir(); downloads only when missing)
  PN_WIN_THREADS        CPU threads (default: half of the logical CPUs)
  PN_WCPP_AUDIO_CTX     fixed encoder context instead of the adaptive one (0 = adaptive, 1500 = full window)
  PN_WCPP_LOG           file to append one JSON line per call to (attempts, steps, aborts); run_live.py sets it
"""
from __future__ import annotations

import json
import math
import os
import re
import threading
import time
import zlib
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
SR = 16000
# whisper.cpp writes these for silence or noise; a segment that is only such a marker is treated as no speech
# decoder steps allowed per second of audio (fast speech is ~3 words/s, ~3 tokens/word in Ukrainian)
MAX_TOKENS_PER_S = 6   # 9 s Ukrainian phrases took 43-50 steps; a loop hits the cap at 70
CAP_BASE = 16
NON_SPEECH = re.compile(r"^\s*([\[\(][^\]\)]*[\]\)]\s*)+$")


def model_dir(name: str) -> Path:
    """The folder with ggml-<name>.bin: env, this folder's models/ggml, or the main checkout's (W2 downloaded there)."""
    env = os.environ.get("PN_WCPP_MODEL_DIR")
    if env:
        return Path(env)
    candidates = [HERE / "models" / "ggml",
                  Path.home() / "code" / "Bodco" / "Pacenote" / "app" / "win" / "spike" / "models" / "ggml"]
    for d in candidates:
        if (d / f"ggml-{name}.bin").exists():
            return d
    return candidates[0]   # pywhispercpp downloads the model there


def audio_ctx_for(n_samples: int) -> int:
    fixed = int(os.environ.get("PN_WCPP_AUDIO_CTX", "0"))
    if fixed:
        return fixed
    dur = n_samples / SR
    return min(1500, max(512, math.ceil((dur * 50 + 64) / 64) * 64))


def compression_ratio(text: str) -> float:
    b = text.encode("utf-8")
    return len(b) / len(zlib.compress(b)) if b else 0.0


def load_model(name: str | None = None, threads: int | None = None):
    from pywhispercpp.model import Model
    name = name or os.environ.get("PN_WIN_MODEL", "small")
    threads = int(os.environ.get("PN_WIN_THREADS", "0") if threads is None else threads) or max(1, (os.cpu_count() or 2) // 2)
    d = model_dir(name)
    d.mkdir(parents=True, exist_ok=True)
    return Model(name, models_dir=str(d), n_threads=threads, print_realtime=False, print_progress=False,
                 redirect_whispercpp_logs_to=None)


class WhisperCppShim:
    """Looks like the mlx_whisper module to transcriber.Whisper."""

    def __init__(self, model):
        import _pywhispercpp as pw
        self.pw = pw
        self.model = model
        self.ctx = model._ctx
        self.eot = pw.whisper_token_eot(self.ctx)
        self.lock = threading.Lock()   # one whisper.cpp context: one call at a time
        self.calls = 0
        self.retries = 0
        self.aborts = 0
        self.busy_s = 0.0
        self.audio_s = 0.0
        self.langs = model.available_languages()

    def _segments(self) -> list[dict]:
        pw, ctx = self.pw, self.ctx
        out = []
        for i in range(pw.whisper_full_n_segments(ctx)):
            text = pw.whisper_full_get_segment_text(ctx, i).decode("utf-8", errors="replace")
            lps = []
            for j in range(pw.whisper_full_n_tokens(ctx, i)):
                if pw.whisper_full_get_token_id(ctx, i, j) < self.eot:   # text tokens only
                    lps.append(pw.whisper_full_get_token_data(ctx, i, j).plog)
            out.append({"text": text, "avg_logprob": float(np.mean(lps)) if lps else -10.0,
                        "compression_ratio": compression_ratio(text.strip()),
                        "no_speech_prob": 1.0 if (not text.strip() or NON_SPEECH.match(text)) else 0.0,
                        "n_tokens": len(lps)})
        return out

    def _decode_once(self, a: np.ndarray, language: str | None, prompt: str | None, temperature: float,
                     no_speech_threshold: float, logprob_threshold: float,
                     audio_ctx: int) -> tuple[str, list[dict], bool, int]:
        # A repetition loop runs to the decoder's 220-token limit: 30-100 s per attempt on a loaded CPU (seen on a
        # 9 s Ukrainian phrase). The abort callback is polled about once per decoder step, so it caps the tokens at
        # a speech-plausible count for the phrase; the aborted attempt (no segments) is retried (see transcribe).
        steps, cap = [0], int(len(a) / SR * MAX_TOKENS_PER_S) + CAP_BASE

        def abort() -> bool:
            steps[0] += 1
            return steps[0] > cap

        self.model.transcribe(
            a, language=language or "auto", initial_prompt=prompt or "", no_context=True, no_timestamps=True,
            temperature=float(temperature), temperature_inc=0.0, greedy={"best_of": 1},
            no_speech_thold=float(no_speech_threshold), logprob_thold=float(logprob_threshold),
            suppress_blank=True, suppress_nst=False, audio_ctx=audio_ctx, abort_callback=abort)
        aborted = steps[0] > cap
        self.aborts += aborted
        lang_id = self.pw.whisper_full_lang_id(self.ctx)
        lang = self.langs[lang_id] if 0 <= lang_id < len(self.langs) else (language or "?")
        return lang, self._segments(), aborted, steps[0]   # an aborted decode leaves no segments

    def transcribe(self, audio, path_or_hf_repo=None, language=None, initial_prompt=None,
                   condition_on_previous_text=False, temperature=(0.0, 0.2, 0.4), no_speech_threshold=0.6,
                   logprob_threshold=-1.0, compression_ratio_threshold=2.4, verbose=None, **_):
        a = np.ascontiguousarray(audio, dtype=np.float32)
        temps = list(temperature) if isinstance(temperature, (list, tuple)) else [float(temperature)]
        ctx = audio_ctx_for(len(a))
        # Retry ladder. W3 live run (UK, file mode): the recorder's 9.0 s cuts (a phrase cut mid-word at the segment
        # limit) looped at the adaptive context at every temperature, while the same speech in the full 30 s window
        # does not. So a failed first attempt is redone with the full window at the first temperature, then the
        # remaining temperatures follow, also with the full window.
        ladder = [(temps[0], ctx)] + ([(temps[0], 1500)] if ctx < 1500 else []) + [(t, 1500) for t in temps[1:]]
        t0 = time.perf_counter()
        tries = []
        with self.lock:
            for k, (t, c) in enumerate(ladder):
                t1 = time.perf_counter()
                lang, segs, aborted, steps = self._decode_once(a, language, initial_prompt, t, no_speech_threshold,
                                                               logprob_threshold, c)
                n = sum(s["n_tokens"] for s in segs)
                text = " ".join(s["text"].strip() for s in segs).strip()
                avg = (sum(s["avg_logprob"] * s["n_tokens"] for s in segs) / n) if n else 0.0
                cr = compression_ratio(text)
                silent = all(s["no_speech_prob"] > no_speech_threshold for s in segs) if segs else True
                needs = (compression_ratio_threshold is not None and cr > compression_ratio_threshold) or \
                        (logprob_threshold is not None and avg < logprob_threshold)
                tries.append({"t": t, "ctx": c, "s": round(time.perf_counter() - t1, 2), "steps": steps, "aborted": aborted,
                              "avg_logprob": round(avg, 3), "cr": round(cr, 2), "text": text[:120]})
                if not aborted and (silent or not needs):
                    break
                if k + 1 < len(ladder):
                    self.retries += 1
        self.calls += 1
        self.busy_s += time.perf_counter() - t0
        self.audio_s += len(a) / SR
        if any(x["aborted"] for x in tries) and os.environ.get("PN_WCPP_LOG"):   # keep the audio for offline checks
            np.save(Path(os.environ["PN_WCPP_LOG"]).with_name(f"wcpp_abort_{self.calls:03d}.npy"), a)
        self._log({"dur": round(len(a) / SR, 2), "ctx": ctx, "lang": language,
                   "prompt": bool(initial_prompt), "s": round(time.perf_counter() - t0, 2), "tries": tries})
        for s in segs:
            s.pop("n_tokens", None)
        return {"language": lang, "segments": segs, "text": " ".join(s["text"] for s in segs)}

    def _log(self, row: dict) -> None:
        path = os.environ.get("PN_WCPP_LOG")   # one JSON line per call, for the spike's analysis
        if path:
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")

    def language_probs(self, audio) -> dict:
        a = np.ascontiguousarray(audio, dtype=np.float32)
        with self.lock:
            _, probs = self.model.auto_detect_language(a)
        return {k: float(v) for k, v in probs.items()}


def make_whisper_class(T):
    """A subclass of transcriber.Whisper (module T) that runs on whisper.cpp."""

    class WinWhisperCpp(T.Whisper):
        def __init__(self, cfg: dict):   # noqa: D401  (replaces the MLX setup only)
            self.repo = os.environ.get("PN_WIN_MODEL", "small")
            self.langs = [l for l in cfg["langs"] if l] or ["uk"]
            self.bias = float(cfg.get("lang_bias") or 1.0)
            self.foreign_min = float(cfg.get("lang_foreign_min") or 0.5)
            self.max_no_speech = float(cfg.get("max_no_speech") or 0.85)
            t0 = time.perf_counter()
            model = load_model(self.repo)
            self.mlx_whisper = WhisperCppShim(model)
            self.mlx_whisper.transcribe(np.zeros(T.SR, dtype=np.float32), language=self.langs[0])
            T.log(f"whisper.cpp {self.repo} ({model.model_path}, {model._params.n_threads} threads, adaptive "
                  f"audio_ctx) ready in {time.perf_counter() - t0:.1f} s")
            self._init_detector()

        def _init_detector(self) -> None:
            shim = self.mlx_whisper
            if len(self.langs) == 1:
                # one language: the recorder forces it and never asks the detector; skipping the probe also keeps
                # the context untouched (a detector pass changed the next decode's text slightly in a W3 check)
                self.detector = None
                T.log(f"language detection: not needed, one language ({self.langs[0]})")
                return
            try:
                probs = shim.language_probs(np.zeros(T.SR, dtype=np.float32))
                if not probs:
                    raise ValueError("no language probabilities")
                self.detector = shim.language_probs
                T.log("language detection: restricted to " + "+".join(self.langs) + " (whisper.cpp)")
            except Exception as e:  # noqa: BLE001
                self.detector = None
                T.log(f"restricted language detection unavailable ({e!r}); using whisper auto + check")

    return WinWhisperCpp

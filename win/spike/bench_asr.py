"""W2 spike: offline ASR benchmark on the synthetic calls, per backend and model size.

Every reference turn is cut from its own track (me.wav / them.wav) and decoded alone, the way the recorder sends a
phrase. Reports real-time factor (decode seconds / audio seconds; below 1 is faster than real time), p90 seconds per
phrase, load time and WER per language.

  python bench_asr.py --calls out/en out/uk --backend fw --models tiny base small medium large-v3-turbo
  python bench_asr.py --calls out/en out/uk --backend ov --models small --device GPU      (openvino-genai)
  python bench_asr.py --calls out/en out/uk --backend wcpp --models small                 (whisper.cpp, pywhispercpp)

Results are appended to out/bench.jsonl (one line per backend/model/language).
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import time
import wave
from pathlib import Path

import numpy as np

from score import norm, pct, wer

HERE = Path(__file__).resolve().parent
SR = 16000


def read(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        return np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32) / 32768.0


def phrases(call: Path) -> tuple[str, list[tuple[np.ndarray, str]]]:
    ref = json.loads((call / "reference.json").read_text(encoding="utf-8"))
    tracks = {"me": read(call / "me.wav"), "them": read(call / "them.wav")}
    out = []
    for t in ref["turns"]:
        a = tracks[t["ch"]][int((t["start"] - 0.15) * SR): int((t["end"] + 0.15) * SR)]
        out.append((a, t["text"]))
    return ref["lang"], out


class FW:
    def __init__(self, model: str, compute: str, threads: int, chunk: int = 0):
        from win_whisper import load_model
        self.m = load_model(model, compute, threads)
        self.chunk = chunk or None

    def __call__(self, a, lang):
        segs, _ = self.m.transcribe(a, language=lang, beam_size=1, vad_filter=False, without_timestamps=True,
                                    condition_on_previous_text=False, chunk_length=self.chunk)
        return " ".join(s.text for s in segs)


class OV:
    """openvino-genai WhisperPipeline on a pre-converted model (OpenVINO/whisper-<size>-<int8|fp16>-ov on Hugging Face)."""

    def __init__(self, model: str, device: str):
        import openvino_genai as ov
        from huggingface_hub import snapshot_download
        repo = model if "/" in model else f"OpenVINO/whisper-{model}-int8-ov"
        path = snapshot_download(repo, local_dir=str(HERE / "models" / "ov" / repo.split("/")[-1]))
        self.p = ov.WhisperPipeline(path, device)

    def __call__(self, a, lang):
        r = self.p.generate(a.tolist(), language=f"<|{lang}|>", task="transcribe", return_timestamps=False)
        return str(r)


class WCPP:
    """audio_ctx: encoder positions to use (1500 = the full 30 s window; 0 = full). A phrase of d seconds needs
    about d * 50 positions; a smaller context makes the encoder cost follow the phrase length."""

    def __init__(self, model: str, threads: int, audio_ctx: int = 0):
        from pywhispercpp.model import Model
        (HERE / "models" / "ggml").mkdir(parents=True, exist_ok=True)
        self.m = Model(model, models_dir=str(HERE / "models" / "ggml"), n_threads=threads or os.cpu_count() // 2,
                       print_realtime=False, print_progress=False, redirect_whispercpp_logs_to=None)
        self.audio_ctx = audio_ctx

    def __call__(self, a, lang):
        kw = {}
        if self.audio_ctx < 0:      # per phrase: its own length plus a margin
            kw["audio_ctx"] = min(1500, int(len(a) / SR * 50) + 64)
        elif self.audio_ctx:
            kw["audio_ctx"] = self.audio_ctx
        segs = self.m.transcribe(a, language=lang, greedy={"best_of": 1}, **kw)
        return " ".join(s.text for s in segs)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--calls", nargs="+", type=Path, required=True)
    ap.add_argument("--backend", choices=["fw", "ov", "wcpp"], default="fw")
    ap.add_argument("--models", nargs="+", default=["small"])
    ap.add_argument("--compute", default="int8")
    ap.add_argument("--threads", type=int, default=0)
    ap.add_argument("--device", default="CPU", help="ov: CPU | GPU")
    ap.add_argument("--limit", type=int, default=0, help="first N phrases per call (quick runs)")
    ap.add_argument("--chunk", type=int, default=0, help="fw: chunk_length seconds (default 30)")
    ap.add_argument("--audio-ctx", type=int, default=0, help="wcpp: encoder context, -1 = per phrase length")
    a = ap.parse_args()
    sets = [phrases(c.resolve()) for c in a.calls]
    for model in a.models:
        t0 = time.perf_counter()
        if a.backend == "fw":
            asr = FW(model, a.compute, a.threads, a.chunk)
        elif a.backend == "ov":
            asr = OV(model, a.device)
        else:
            asr = WCPP(model, a.threads, a.audio_ctx)
        load_s = time.perf_counter() - t0
        asr(np.zeros(SR, np.float32), sets[0][0])   # warm-up
        for lang, ph in sets:
            if a.limit:
                ph = ph[: a.limit]
            per, refw, hypw, audio, busy = [], [], [], 0.0, 0.0
            for audio_i, text in ph:
                t = time.perf_counter()
                hyp = asr(audio_i, lang)
                d = time.perf_counter() - t
                per.append(d)
                busy += d
                audio += len(audio_i) / SR
                refw += norm(text)
                hypw += norm(hyp)
            row = {"backend": a.backend, "model": model, "compute": a.compute if a.backend == "fw" else a.device,
                   "threads": a.threads, "chunk": a.chunk, "audio_ctx": a.audio_ctx, "lang": lang, "phrases": len(ph), "audio_s": round(audio, 1),
                   "rtf": round(busy / audio, 3), "phrase_s_p50": pct(per, .5), "phrase_s_p90": pct(per, .9),
                   "wer": round(wer(refw, hypw), 3), "load_s": round(load_s, 1),
                   "cpu": platform.processor(), "when": time.strftime("%Y-%m-%d %H:%M")}
            print(json.dumps(row, ensure_ascii=False), flush=True)
            (HERE / "out").mkdir(exist_ok=True)
            with open(HERE / "out" / "bench.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()

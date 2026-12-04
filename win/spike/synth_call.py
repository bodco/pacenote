"""W2 spike: build a synthetic call from a script (calls/call_<lang>.json) with Piper TTS.

Writes into out/<name>/:
  me.wav       the "me" track (what the microphone would hear), 16 kHz mono int16
  them.wav     the "them" track (what the call app plays to the speakers), 16 kHz mono int16
  mix.wav      both, for a one-channel check (fromfile path)
  reference.json  every turn with channel, speaker, start/end seconds and the exact text (WER reference)

No real recordings are used. Voices come from rhasspy/piper-voices on Hugging Face (downloaded once into models/piper).

  python synth_call.py calls/call_en.json [--out out/en]
"""
from __future__ import annotations

import argparse
import json
import random
import urllib.request
import wave
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
MODELS = HERE / "models" / "piper"
SR = 16000
HF = "https://huggingface.co/rhasspy/piper-voices/resolve/main"

# speaker -> (voice name, speaker name inside a multi-speaker model or None)
VOICES = {
    "en": {"mike": ("en_US-ryan-medium", None), "emily": ("en_US-amy-medium", None),
           "david": ("en_US-joe-medium", None)},
    "uk": {"mike": ("uk_UA-ukrainian_tts-medium", "mykyta"), "emily": ("uk_UA-ukrainian_tts-medium", "tetiana"),
           "sarah": ("uk_UA-ukrainian_tts-medium", "lada")},
}


def voice_files(name: str) -> Path:
    lang_region, base, quality = name.split("-", 2)
    lang = lang_region.split("_")[0]
    MODELS.mkdir(parents=True, exist_ok=True)
    onnx = MODELS / f"{name}.onnx"
    for suffix in (".onnx", ".onnx.json"):
        dst = MODELS / f"{name}{suffix}"
        if not dst.exists():
            url = f"{HF}/{lang}/{lang_region}/{base}/{quality}/{name}{suffix}"
            print(f"download {url}", flush=True)
            tmp = dst.with_suffix(dst.suffix + ".part")
            urllib.request.urlretrieve(url, tmp)
            tmp.replace(dst)
    return onnx


_loaded: dict[str, object] = {}


def synth(name: str, speaker: str | None, text: str) -> np.ndarray:
    """-> float32 mono at 16 kHz."""
    from piper import PiperVoice
    try:
        from piper import SynthesisConfig
    except ImportError:  # older piper-tts
        SynthesisConfig = None
    if name not in _loaded:
        _loaded[name] = PiperVoice.load(str(voice_files(name)))
    v = _loaded[name]
    sid = None
    if speaker is not None:
        sid = v.config.speaker_id_map[speaker]
    cfg = SynthesisConfig(speaker_id=sid) if SynthesisConfig else None
    if v.config.phoneme_type != "espeak" or name.startswith("uk_UA-ukrainian_tts"):
        # uk_UA-ukrainian_tts maps characters, not phonemes, and has no capital letters: "Добрий" came out as
        # "обрий" (every sentence lost its first sound; WER on UK was 0.33 because of the voice, not the ASR).
        text = text.lower()
    chunks, rate = [], v.config.sample_rate
    for ch in v.synthesize(text, syn_config=cfg):
        chunks.append(ch.audio_float_array.astype(np.float32))
        rate = ch.sample_rate
    a = np.concatenate(chunks) if chunks else np.zeros(1, np.float32)
    return resample(a, rate, SR)


def resample(a: np.ndarray, src: int, dst: int) -> np.ndarray:
    if src == dst:
        return a
    try:
        from scipy.signal import resample_poly
        from math import gcd
        g = gcd(src, dst)
        return resample_poly(a, dst // g, src // g).astype(np.float32)
    except ImportError:
        x = np.arange(0, len(a), src / dst)
        return np.interp(x, np.arange(len(a)), a).astype(np.float32)


def write_wav(path: Path, a: np.ndarray, sr: int = SR) -> None:
    pcm = (np.clip(a, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())


def build(script: dict, seed: int = 7) -> tuple[np.ndarray, np.ndarray, list[dict]]:
    rnd = random.Random(seed)
    lang = script["lang"]
    lo, hi = script.get("pause_s", [0.6, 1.4])
    me, them, ref = [], [], []
    t = 1.0
    me.append(np.zeros(int(t * SR), np.float32))
    them.append(np.zeros(int(t * SR), np.float32))
    for i, (who, text) in enumerate(script["turns"]):
        name, spk = VOICES[lang][who]
        a = synth(name, spk, text) * 0.8
        ch = script["people"][who]
        silence = np.zeros(len(a), np.float32)
        (me if ch == "me" else them).append(a)
        (them if ch == "me" else me).append(silence)
        ref.append({"i": i, "ch": ch, "speaker": who, "start": round(t, 3), "end": round(t + len(a) / SR, 3),
                    "text": text})
        t += len(a) / SR
        gap = np.zeros(int(rnd.uniform(lo, hi) * SR), np.float32)
        me.append(gap)
        them.append(gap)
        t += len(gap) / SR
        print(f"[{i + 1}/{len(script['turns'])}] {who}: {len(a) / SR:.1f}s", flush=True)
    return np.concatenate(me), np.concatenate(them), ref


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("script", type=Path)
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    script = json.loads(a.script.read_text(encoding="utf-8"))
    out = a.out or HERE / "out" / script["lang"]
    out.mkdir(parents=True, exist_ok=True)
    me, them, ref = build(script)
    # A real microphone never gives exact zeros: the recorder's watchdog restarts a mic that sends 10 s of digital
    # silence (measured on the first run 04.12). Room noise at about -60 dBFS on the "me" track; "them" stays clean,
    # as a call app's output often is.
    me = me + np.random.default_rng(1).normal(0, 0.001, len(me)).astype(np.float32)
    write_wav(out / "me.wav", me)
    write_wav(out / "them.wav", them)
    write_wav(out / "mix.wav", me + them)
    (out / "reference.json").write_text(json.dumps(
        {"lang": script["lang"], "title": script["title"], "people": script["people"], "duration_s": round(len(me) / SR, 2),
         "turns": ref}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"out": str(out), "duration_s": round(len(me) / SR, 1), "turns": len(ref)}))


if __name__ == "__main__":
    main()

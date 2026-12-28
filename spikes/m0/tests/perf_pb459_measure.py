"""PB-459: encoder passes, seconds, text and chosen language with the detector's pass shared (this branch) and not
shared (before), on the same phrases with the real faster-whisper model.

Not a pytest test (no test_ prefix): a one-command measurement with the line's venv Python, which has faster-whisper.

    <data>/venv/Scripts/python.exe spikes/m0/tests/perf_pb459_measure.py --wav <phrases.wav> --hub <data>/models
    <data>/venv/Scripts/python.exe spikes/m0/tests/perf_pb459_measure.py --wav a.wav --wav b.wav --langs uk,en

Every --wav is one phrase (16 kHz mono 16-bit); a single long --wav is cut into --seg-s pieces. For each phrase the
recorder's own choice (transcriber.Whisper.choose over the restricted detector) picks the language of --langs and the
phrase is decoded in it, as the recorder does with two languages. Both ways run on every phrase after one warm-up and
take turns going first. One JSON line with numbers only goes to stdout: never the text of a phrase, only how many of
the texts and of the chosen languages (with the foreign mark) are equal.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np

REPO = Path(__file__).absolute().parents[3]
sys.path.insert(0, str(REPO / "recorder" / "src"))
import whisper_fw as FW  # noqa: E402


def read_wav(path: str) -> np.ndarray:
    with wave.open(path, "rb") as w:
        if w.getframerate() != FW.SR or w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise SystemExit("every WAV must be 16 kHz mono 16-bit (ffmpeg -i in -ar 16000 -ac 1 out.wav)")
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0


def one_phrase(shim: FW.Shim, langs, a, count, leg: dict) -> None:
    """The recorder's own choice (transcriber.Whisper.choose, the bias and the foreign threshold at their defaults),
    then the decode in the chosen language, as with two languages in a call."""
    import transcriber as T
    probs = {}

    def detector(x):
        probs.update(shim.language_probs(x))
        return probs

    me = SimpleNamespace(langs=list(langs), detector=detector, bias=float(T.DEFAULTS["lang_bias"]),
                         foreign_min=float(T.DEFAULTS["lang_foreign_min"]))
    n0, t0 = count["n"], time.perf_counter()
    lang, _heard, foreign = T.Whisper.choose(me, a, list(langs), langs[0])
    text = shim.transcribe(a, language=lang)["text"]
    leg["seconds"] += time.perf_counter() - t0
    leg["passes"] += count["n"] - n0
    leg["rows"].append((lang, foreign, text, dict(probs)))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--wav", action="append", required=True)
    ap.add_argument("--repo", default="Systran/faster-whisper-small")
    ap.add_argument("--hub", default="")
    ap.add_argument("--langs", default="uk,en")
    ap.add_argument("--seg-s", type=float, default=6.0, help="cut a single long WAV into phrases of this length")
    a = ap.parse_args(argv)
    hub = a.hub
    if not hub:
        import asr_choice as ASR
        hub = str(ASR.hub_dir())
    langs = [x.strip() for x in a.langs.split(",") if x.strip()]
    audio = [read_wav(p) for p in a.wav]
    if len(audio) == 1:
        step = int(a.seg_s * FW.SR)
        audio = [audio[0][i:i + step] for i in range(0, len(audio[0]), step)]
    model = FW.load_model(a.repo, hub)
    real = model.encode
    count = {"n": 0}

    def counted(f):
        count["n"] += 1
        return real(f)

    model.encode = counted
    before = FW.Shim(model)
    before._unhook(model)               # the code before PB-459: the library's own detector on its own encode
    before._encode = None
    shared = FW.Shim(model)             # this branch: the detector's pass is handed to the decode
    FW.warm(before, langs[0])           # the model in memory before any timing
    w = audio[0].copy()                 # a copy: a just-decoded sound would be detected the old way (PB-267 path)
    shared.language_probs(w)
    shared.transcribe(w, language=langs[0])
    old = {"passes": 0, "seconds": 0.0, "rows": []}
    new = {"passes": 0, "seconds": 0.0, "rows": []}
    for i, a in enumerate(audio):       # the two ways take turns going first, so neither gets a warmer start
        legs = [(before, old), (shared, new)]
        for shim, leg in (legs if i % 2 == 0 else legs[::-1]):
            one_phrase(shim, langs, a, count, leg)
    pairs = list(zip(old["rows"], new["rows"]))
    diff = max((abs(o[3].get(x, 0.0) - n[3].get(x, 0.0)) for o, n in pairs for x in langs), default=0.0)
    print(json.dumps({
        "phrases": len(audio), "audio_s": round(sum(len(x) for x in audio) / FW.SR, 1), "langs": langs,
        "before": {"passes": old["passes"], "seconds": round(old["seconds"], 1)},
        "shared": {"passes": new["passes"], "seconds": round(new["seconds"], 1)},
        "same_text": sum(o[2] == n[2] for o, n in pairs),
        "same_language": sum(o[:2] == n[:2] for o, n in pairs),     # the chosen language and the foreign mark
        "max_prob_diff": round(diff, 4),
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

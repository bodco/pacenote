"""PB-459: encoder passes, seconds, text and chosen language with the detector's pass shared (this branch) and not
shared (before), on the same phrases with the real faster-whisper model.

Not a pytest test (no test_ prefix): a one-command measurement with the line's venv Python, which has faster-whisper.

    <data>/venv/Scripts/python.exe spikes/m0/tests/perf_pb459_measure.py --wav <phrases.wav> --hub <data>/models
    <data>/venv/Scripts/python.exe spikes/m0/tests/perf_pb459_measure.py --wav a.wav --wav b.wav --langs uk,en

Every --wav is one phrase (16 kHz mono 16-bit); a single long --wav is cut into --seg-s pieces. For each phrase the
restricted detector picks the most likely of --langs and the phrase is decoded in it, as the recorder does with two
languages. Both ways run on every phrase (before first, then shared). One JSON line with numbers only goes to stdout:
never the text of a phrase, only whether the two texts and languages are equal.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import wave
from pathlib import Path

import numpy as np

REPO = Path(__file__).absolute().parents[3]
sys.path.insert(0, str(REPO / "recorder" / "src"))
import whisper_fw as FW  # noqa: E402


def read_wav(path: str) -> np.ndarray:
    with wave.open(path, "rb") as w:
        if w.getframerate() != FW.SR or w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise SystemExit("every WAV must be 16 kHz mono 16-bit (ffmpeg -i in -ar 16000 -ac 1 out.wav)")
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0


def one_way(shim: FW.Shim, phrases, langs, count) -> dict:
    count["n"] = 0
    t0 = time.perf_counter()
    rows = []
    for a in phrases:
        probs = shim.language_probs(a)
        lang = max(langs, key=lambda x: probs.get(x, 0.0))
        rows.append((lang, shim.transcribe(a, language=lang)["text"], probs))
    return {"passes": count["n"], "seconds": round(time.perf_counter() - t0, 1), "rows": rows}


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
    before._encode = None               # the code before PB-459: the library's own detector, its own encode
    model.encode = counted
    FW.warm(before, langs[0])
    old = one_way(before, audio, langs, count)
    shared = FW.Shim(model)             # this branch: the detector's pass is handed to the decode
    new = one_way(shared, audio, langs, count)
    diff = max((abs(o[2].get(x, 0.0) - n[2].get(x, 0.0)) for o, n in zip(old["rows"], new["rows"]) for x in langs),
               default=0.0)
    print(json.dumps({
        "phrases": len(audio), "audio_s": round(sum(len(x) for x in audio) / FW.SR, 1), "langs": langs,
        "before": {"passes": old["passes"], "seconds": old["seconds"]},
        "shared": {"passes": new["passes"], "seconds": new["seconds"]},
        "same_text": sum(o[1] == n[1] for o, n in zip(old["rows"], new["rows"])),
        "same_language": sum(o[0] == n[0] for o, n in zip(old["rows"], new["rows"])),
        "max_prob_diff": round(diff, 4),
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

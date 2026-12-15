#!/usr/bin/env python3
"""PB-271 (AC 3): accuracy and speed of each speech model of rules/asr.yaml on our reference calls, on a Mac.

The reference calls are the anonymized bench transcripts (Fixtures/bench); the Mac's voices speak each line (`say`,
16 kHz, no other tool), each model transcribes every line the way a call does (one short phrase per decode), and the
word error rate is counted per set: uk (bench-incident-uk), en (bench-status-sync, bench-sales-discovery), mixed
(bench-planning-mixed, language detected per line as in a mixed call). Only numbers are printed and written, never
the words of a line.

Run on the Mac with the recorder's Python (<app folder>/.venv, setup.sh VENV; it has mlx_whisper and
huggingface_hub), from the repo root:

    "<app folder>/.venv/bin/python" tools/asr_model_wer.py --out /tmp/pb271-wer

Expected output shape (one line per model, then the file; <x> are the measured numbers, none measured yet; a repo
that does not exist on Hugging Face prints "not downloaded" and is left unverified):

    mlx-community/whisper-large-v3-turbo: wer uk <x> en <x> mixed <x>, rtf <x> (reference)
    mlx-community/whisper-large-v3-turbo-q8: wer uk <x> en <x> mixed <x>, rtf <x>, offer yes|no
    mlx-community/whisper-large-v3-turbo-q4: wer uk <x> en <x> mixed <x>, rtf <x>, offer yes|no
    mlx-community/whisper-small-mlx: wer uk <x> en <x> mixed <x>, rtf <x>, offer yes|no
    written /tmp/pb271-wer/asr_wer.json

Then copy each model's wer into rules/asr.yaml (and recorder/src/asr_choice.py RULES), set verified: true for the
repos that downloaded, and put the table in the PR.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "recorder" / "src"))

import asr_choice as AC  # noqa: E402

SETS = {"uk": ["bench-incident-uk"], "en": ["bench-status-sync", "bench-sales-discovery"],
        "mixed": ["bench-planning-mixed"]}
VOICES = {"uk": "Lesya", "en": "Samantha"}
LINE = re.compile(r"^\[\d\d:\d\d:\d\d\] [^()]*\((uk|en)\): (.+)$")


def _asr_bench():
    """livetips_m0/asr_bench.py by path: its norm_words and wer, without importing the engine package."""
    p = ROOT / "spikes" / "m0" / "livetips_m0" / "asr_bench.py"
    spec = importlib.util.spec_from_file_location("pb271_asr_bench", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def reference_sets(root: Path = ROOT) -> dict:
    """{set: [(lang, text), ...]} from the bench transcripts."""
    out = {}
    for name, files in SETS.items():
        rows = []
        for f in files:
            for line in (root / "Fixtures" / "bench" / f"{f}.md").read_text(encoding="utf-8").splitlines():
                m = LINE.match(line.strip())
                if m:
                    rows.append((m.group(1), m.group(2).strip()))
        out[name] = rows
    return out


def report(rows: dict, rtf: dict, default: str, rules: dict | None = None) -> dict:
    """rows {repo: {set: (errors, words)}} -> {repo: {"wer": {set: percent}, "rtf", "offer"}}; offer = within
    max_wer_loss points of the default on every set (asr_choice.offerable with these numbers)."""
    r = json.loads(json.dumps(rules or AC.RULES))
    out = {}
    for repo, per in rows.items():
        out[repo] = {"wer": {k: round(100.0 * e / n, 1) if n else None for k, (e, n) in per.items()},
                     "rtf": rtf.get(repo)}
    for m in r["models"]:
        if m["repo"] in out:
            m["wer"] = dict(out[m["repo"]]["wer"])
            m["verified"] = True
    for repo in out:
        out[repo]["offer"] = repo != default and AC.offerable(repo, r)
    return out


def _say(text: str, lang: str, path: Path):
    import numpy as np
    import wave
    subprocess.run(["say", "-v", VOICES[lang], "-o", str(path), "--file-format=WAVE", "--data-format=LEI16@16000", text],
                   check=True, capture_output=True, timeout=120)
    with wave.open(str(path), "rb") as w:
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0


def run(out_dir: Path, models: list[str]) -> dict:
    import mlx_whisper  # type: ignore
    from huggingface_hub import snapshot_download  # type: ignore
    B = _asr_bench()
    sets = reference_sets()
    out_dir.mkdir(parents=True, exist_ok=True)
    audio = {k: [(lang, text, _say(text, lang, out_dir / f"{k}-{i:02d}.wav")) for i, (lang, text) in enumerate(v)]
             for k, v in sets.items()}
    rows, rtf, missing = {}, {}, []
    for repo in models:
        try:
            snapshot_download(repo, cache_dir=str(AC.hub_dir()))
        except Exception as e:  # noqa: BLE001
            print(f"{repo}: not downloaded ({type(e).__name__})")
            missing.append(repo)
            continue
        mlx_whisper.transcribe(audio["en"][0][2], path_or_hf_repo=repo, language="en", verbose=None)   # warm-up
        per, dec, secs = {}, 0.0, 0.0
        for k, items in audio.items():
            e = n = 0
            for lang, text, a in items:
                t0 = time.perf_counter()
                res = mlx_whisper.transcribe(a, path_or_hf_repo=repo, language=None if k == "mixed" else lang,
                                             condition_on_previous_text=False, temperature=(0.0, 0.2, 0.4), verbose=None)
                dec += time.perf_counter() - t0
                secs += len(a) / 16000
                de, dn = B.wer(text, res.get("text") or "")
                e, n = e + de, n + dn
            per[k] = (e, n)
        rows[repo], rtf[repo] = per, round(dec / max(secs, 1e-6), 3)
    rep = report(rows, rtf, AC.default_repo())
    for repo, v in rep.items():
        w = v["wer"]
        tail = " (reference)" if repo == AC.default_repo() else f", offer {'yes' if v['offer'] else 'no'}"
        print(f"{repo}: wer uk {w['uk']} en {w['en']} mixed {w['mixed']}, rtf {v['rtf']}{tail}")
    doc = {"models": rep, "missing": missing, "sets": {k: len(v) for k, v in sets.items()},
           "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    (out_dir / "asr_wer.json").write_text(json.dumps(doc, indent=2), encoding="utf-8")
    for f in out_dir.glob("*.wav"):
        f.unlink()
    print(f"written {out_dir / 'asr_wer.json'}")
    return doc


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="PB-271: WER and RTF of each speech model on the reference calls")
    ap.add_argument("--out", required=True)
    ap.add_argument("--models", nargs="*", default=None, help="repos (default: every model of rules/asr.yaml)")
    a = ap.parse_args(argv)
    run(Path(a.out), a.models or AC.repos())
    return 0


if __name__ == "__main__":
    sys.exit(main())

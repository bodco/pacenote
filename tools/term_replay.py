#!/usr/bin/env python3
"""PB-255 criterion 3: replay one recording through fromfile.py twice, without and with the call's terms in Whisper's
prompt, and count how often each expected term comes out right. Runs on the Mac, where the recording and the models
live; the owner session or the gate runs it.

  python3 tools/term_replay.py --wav <recording.wav> --md <the call's transcript .md> --langs uk+en
      --term Moov=Move,Mu --term Plaid=plate --term DRB=ERD
      [--root <the installed recorder folder>] [--model M] [--keep-dictionary] [--json]

Run it with the app's Python (the recorder's .venv, which has mlx-whisper), from a checkout of this branch. --root is
the installed recorder folder (the one holding config.json and heard-suggestions.json): the code stays this branch's,
the settings, the model choice and the project's waiting suggestions are the owner's. Without --root it is the
checkout's recorder/ folder.

The output is counts per term only (expected term, hits, misses, in the prompt or not), never transcript text:
both runs write into a temporary folder that is deleted at the end, the progress lines of fromfile.py (which carry
the text) go to nowhere, and the recorder's log is not written. Nothing is saved in the repo.

Counting: a hit is a whole-word, any-case match of the expected term in the output; a miss is a match of one of its
listed misheard variants (Move, Mu, ...). A real "move" in the talk counts as a miss too, the same in both runs, so
compare the two tables rather than reading one alone.

Terms of the "with" run: what a recording transcribed after this call gets (transcriber.recording_terms: the
project's waiting "heard as" suggestions, the Meeting Sheet's glossary, the brief's terms) from --md; without --md,
the expected terms themselves. The PM dictionary is left out of both runs (its "heard as" replacements would hide the
recognizer's own result), unless --keep-dictionary. A term that is not in the second run's prompt (also one cut off
at the prompt's room) reads "not tested" and a term heard 0 times "no data"; neither counts toward the share, and the
verdict is "met" or "not met" only when every expected term was measured, otherwise "incomplete". Exit code: 0 done, 2 the "with" run had no
terms to add (the two runs would be the same), 1 a run failed (only the stage and the error type are printed)."""
from __future__ import annotations

import argparse
import contextlib
import importlib.util
import io
import json
import re
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parents[1]
TARGET = 0.8


def parse_term(spec: str) -> tuple[str, list[str]]:
    """"Moov=Move,Mu" -> ("Moov", ["Move", "Mu"])."""
    word, _, heard = spec.partition("=")
    word = word.strip()
    if not word:
        raise argparse.ArgumentTypeError(f"empty term in {spec!r}")
    return word, [h.strip() for h in heard.split(",") if h.strip()]


def _rx(phrase: str) -> re.Pattern:
    body = r"\s+".join(re.escape(p) for p in phrase.split())
    return re.compile(r"(?<!\w)" + body + r"(?!\w)", re.IGNORECASE)


def count_terms(texts: list[str], terms: list[tuple[str, list[str]]]) -> list[dict]:
    """Per expected term: hits (the term itself) and misses (its misheard variants), in the given lines."""
    rows = []
    for word, heard in terms:
        hit_rx = _rx(word)
        hits = sum(len(hit_rx.findall(t)) for t in texts)
        misses = 0
        for h in heard:
            if h.casefold() == word.casefold():
                continue
            misses += sum(len(_rx(h).findall(t)) for t in texts)
        rows.append({"term": word, "hits": hits, "misses": misses})
    return rows


def share(rows: list[dict]) -> float | None:
    hits = sum(r["hits"] for r in rows)
    total = hits + sum(r["misses"] for r in rows)
    return round(hits / total, 3) if total else None


def load_transcriber(recorder: Path, root: Path | None = None):
    sys.path.insert(0, str(recorder))
    spec = importlib.util.spec_from_file_location("lt_transcriber_term_replay", recorder / "transcriber.py")
    T = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = T
    spec.loader.exec_module(T)
    T.log = lambda _msg: None          # the recorder's log could carry text; this replay writes none
    if root is not None:
        T.ROOT = Path(root)            # config.json, the model choice and heard-suggestions.json of the installed app
    return T


LINE_RX = re.compile(r"^\[\d{2}:\d{2}:\d{2}\]\s+.+?\s+\([\w+-]+\):\s?(.*)$")


def one_run(T, F, wav: Path, args, prompt_terms: list[str], keep_dictionary: bool,
            fitted: list | None = None) -> list[str]:
    """fromfile.run on the recording with these prompt terms; the transcript lines, read back from a temporary
    folder that is gone when this returns. `fitted` gets the terms the prompt really held (after the PM dictionary,
    within the prompt's room)."""
    real_terms, real_dict, real_wg = T.recording_terms, T.dictionary_entries, T.with_glossary
    T.recording_terms = lambda _out: list(prompt_terms)

    def with_glossary(prompt, terms):
        if fitted is not None:
            fitted[:] = T.fitted_terms(terms)
        return real_wg(prompt, terms)
    T.with_glossary = with_glossary
    if not keep_dictionary:
        T.dictionary_entries = lambda _v: []
    try:
        with tempfile.TemporaryDirectory(prefix="term-replay-") as tmp:
            out = Path(tmp) / "replay.md"
            ns = SimpleNamespace(from_file=str(wav), out=str(out), langs=args.langs, model=args.model or None,
                                 slug="", people="", title="replay", prompt=None, ui_lang="en",
                                 fake_whisper=args.fake_whisper, no_speakers=True, speakers=0, workspace="",
                                 when="2000-01-01 00:00:00", source="file", source_ref="replay")
            sink = io.StringIO()
            with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
                rc = F.run(ns, T)
            sink.close()
            if rc != 0:
                raise RuntimeError(f"fromfile.run returned {rc}")
            texts = []
            for line in out.read_text(encoding="utf-8").splitlines():
                m = LINE_RX.match(line)
                if m:
                    texts.append(m.group(1))
            return texts
    finally:
        T.recording_terms, T.dictionary_entries, T.with_glossary = real_terms, real_dict, real_wg


def table(title: str, rows: list[dict], scored: list[dict]) -> str:
    out = [title, f"{'term':<16}{'hits':>6}{'misses':>8}{'right':>10}  in prompt"]
    for r in rows:
        n = r["hits"] + r["misses"]
        pct = f"{100 * r['hits'] / n:.0f}%" if n else "no data"
        out.append(f"{r['term']:<16}{r['hits']:>6}{r['misses']:>8}{pct:>10}  {'yes' if r['in_prompt'] else 'no'}")
    s = share(scored)
    total = f"{100 * s:.0f}%" if s is not None else "no data"
    out.append(f"{'tested':<16}{sum(r['hits'] for r in scored):>6}{sum(r['misses'] for r in scored):>8}{total:>10}")
    return "\n".join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--wav", required=True, help="the recording (16 kHz mono WAV, as the app writes it)")
    ap.add_argument("--md", help="the call's transcript; its sheet, brief and project give the terms of the second run")
    ap.add_argument("--term", action="append", type=parse_term, required=True, metavar="WORD=HEARD,HEARD")
    ap.add_argument("--langs", default="uk")
    ap.add_argument("--model", default="")
    ap.add_argument("--recorder", default=str(REPO / "recorder" / "src"), help=argparse.SUPPRESS)
    ap.add_argument("--root", default="", help="the installed recorder folder (config.json, heard-suggestions.json)")
    ap.add_argument("--keep-dictionary", action="store_true", help="keep the PM dictionary in both runs")
    ap.add_argument("--json", action="store_true", help="print one JSON object instead of the tables")
    ap.add_argument("--fake-whisper", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    recorder = Path(args.recorder)
    stage = "load"
    try:
        T = load_transcriber(recorder, Path(args.root) if args.root else None)
        spec = importlib.util.spec_from_file_location("lt_fromfile_term_replay", recorder / "fromfile.py")
        F = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = F
        spec.loader.exec_module(F)
        terms = args.term
        with_terms = T.recording_terms(Path(args.md)) if args.md else [w for w, _ in terms]
        if not with_terms:
            print("the second run has no terms to add (no sheet glossary, brief or suggestions for --md)")
            return 2
        runs = {}
        for name, pt in (("without", []), ("with", with_terms)):
            stage = f"run {name} the terms"
            fitted: list = []
            texts = one_run(T, F, Path(args.wav), args, pt, args.keep_dictionary, fitted)
            rows = count_terms(texts, terms)
            have = {t.casefold() for t in fitted}       # a term cut off at the prompt's room was not in it
            for r in rows:
                r["in_prompt"] = r["term"].casefold() in have
            runs[name] = rows
    except Exception as e:  # noqa: BLE001
        print(f"replay failed at {stage} ({type(e).__name__})")
        return 1
    # only the terms the second run really had in its prompt are scored, in both runs
    tested = {r["term"] for r in runs["with"] if r["in_prompt"]}
    scored = {k: [r for r in v if r["term"] in tested] for k, v in runs.items()}
    result = {"prompt_terms": {"without": 0, "with": len(with_terms)}, "target": TARGET,
              "not_tested": [r["term"] for r in runs["with"] if not r["in_prompt"]],
              "runs": {k: {"rows": v, "right": share(scored[k])} for k, v in runs.items()}}
    s = result["runs"]["with"]["right"]
    measured = [r["term"] for r in scored["with"] if r["hits"] + r["misses"]]
    result["no_data"] = [r["term"] for r in scored["with"] if not r["hits"] + r["misses"]]
    result["measured"] = {"terms": len(measured), "of": len(terms)}
    # met or not met only when every expected term was in the prompt and heard; otherwise the replay is incomplete
    if s is None or len(measured) < len(terms):
        result["meets_target"], result["verdict"] = None, "incomplete"
    else:
        result["meets_target"] = s >= TARGET
        result["verdict"] = "met" if result["meets_target"] else "not met"
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(table("without the call's terms (0 prompt terms)", runs["without"], scored["without"]))
        print()
        print(table(f"with the call's terms ({len(with_terms)} prompt terms)", runs["with"], scored["with"]))
        print()
        if result["not_tested"]:
            print("not tested (not in the second run's prompt): " + ", ".join(result["not_tested"]))
        verdict = result["verdict"]
        if verdict == "incomplete":
            verdict += f", {len(measured)} of {len(terms)} terms measured"
        print(f"criterion 3 (>= {TARGET:.0%} right with the terms): {verdict}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

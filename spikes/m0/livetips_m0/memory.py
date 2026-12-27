"""Call memory (Pacenote 0.8, F6, idea 05): a question in plain words over every transcript of one project.

The project's own local index (lt search: bge-m3 with Local AI on, text search otherwise) finds the passages; a plain
word match over the transcripts and the summaries (notes) in <project>/live/ fills in when the index has none or is
older than the call. Claude answers in 1-2 sentences with one quote and the moment it was said. Only the chosen folder
is read: a project's own calls, or for a workspace its own calls plus the calls of its projects (PB-195). The app gives a
workspace's projects as --also <project folder>, because the workspace's call folder (WorkspaceScanner.callFolder) may be
its "* General" folder or the target of a live/ link, with the projects beside it; without --also the projects directly
inside the folder are read. The index is asked for the chosen folder only; the projects' calls come by word match.

  python -m livetips_m0.memory --root <folder> --q "<question>" [--also <project folder>]... [--lt <python> <lt>] [--model ...]
Prints JSON {"ok", "answer", "quote", "file", "t", "title", "date", "found"}.
"""
import argparse
import collections
import fnmatch
import os
import re
import sys
from pathlib import Path
from typing import List, Optional

from . import call_language
from . import call_layout
from . import callinfo
from . import prepfail
from . import rehearsal_memory as RM
from .context import index_snippets
from .oneshot import ask_json, emit

WORD = re.compile(r"[^\W_]{3,}", re.U)
CALL_MD = re.compile(r"^(\d{4}-\d{2}-\d{2})-(\d{4})-.+\.md$")
INDEX_SLOTS = 5                                       # of the 8 passages the model reads, the index takes at most 5 first
SUMMARY_SUFFIXES =(".notes.md", ".brief.md")        # the call's summary and brief: the call's text, not a call of their own

SYSTEM = """You answer a project manager's question about their own past calls, from transcript passages of ONE project.
Answer in {LANG}, 1-2 short sentences, plain words, no long dashes. Use only the passages; never invent.
Return JSON only: {{"answer": "...", "quote": "<the most relevant words exactly as in a passage, max 25 words>",
"passage": <number of that passage>, "found": true|false}}. When the passages do not answer, found = false and the
answer says what is missing."""


def live_folders(root: Path, also: Optional[List[Path]] = None) -> List[Path]:
    """The live/ folders to read: the folder's own, plus the given projects' (a workspace's, from the app's registry).
    Without projects given, a folder with no live/ of its own reads the projects directly inside it."""
    own = root / "live"
    out = [own] if own.is_dir() else []
    if also:
        out += [Path(a) / "live" for a in also if (Path(a) / "live").is_dir()]
    elif not out:
        try:
            kids = sorted(root.iterdir())
        except OSError:
            kids = []
        ignore = _ignored_names(root)
        out = [d / "live" for d in kids if not skipped_project(d.name, ignore) and (d / "live").is_dir()]
    seen, uniq = set(), []
    for d in out:                                                # one folder once (a project root given twice, a link)
        key = str(d.resolve())
        if key not in seen:
            seen.add(key)
            uniq.append(d)
    return uniq


# The folders the project index never enters (recorder/src/semantic.py SKIP_DIRS, SKIP_DIR_GLOBS, .livetipsignore): a
# workspace scan leaves them out too, so what the model reads is what the search reads.
SKIP_PROJECTS = {"node_modules", "repos", "_archived", "_archive", "_Archive", "_to_delete", "Secrets", "secrets", "runs",
                 "_judge", "worktrees", "__pycache__", "venv"}


def _ignored_names(root: Path) -> List[str]:
    try:
        lines = (root / ".livetipsignore").read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return []
    return [l.strip().rstrip("/") for l in lines if l.strip() and not l.strip().startswith(("#", "!"))]


def skipped_project(name: str, ignore: List[str]) -> bool:
    return (name.startswith(".") or name in SKIP_PROJECTS or fnmatch.fnmatchcase(name, "wt-*")
            or any(fnmatch.fnmatchcase(name, pat.lstrip("/")) for pat in ignore))


def is_transcript(name: str) -> bool:
    return bool(CALL_MD.match(name)) and not name.endswith(SUMMARY_SUFFIXES)


def transcripts(root: Path, also: Optional[List[Path]] = None) -> List[Path]:
    files = [p for live in live_folders(root, also) for p in call_layout.files(live) if is_transcript(p.name)
             and not RM.is_rehearsal(p)]                 # PB-247: a rehearsal is not what happened on the project
    seen, out = set(), []
    for p in sorted(files, key=lambda x: x.name, reverse=True):          # newest first; the app's and the skill's once
        key = (str(p.parent), p.name.replace(".app.md", ".md"))
        if key in seen:
            continue
        seen.add(key)
        out.append(p)
    return out


def summary_of(md: Path) -> Optional[Path]:
    """The call's summary next to its transcript: <stem>.app.notes.md or <stem>.notes.md."""
    base = md.name[:-len(".app.md")] if md.name.endswith(".app.md") else md.name[:-len(".md")]
    for n in (base + ".app.notes.md", base + ".notes.md"):
        if (md.parent / n).is_file():
            return md.parent / n
    return None


def transcript_of(path: Path) -> Optional[Path]:
    """The transcript a summary or brief file belongs to, in its folder; None when the call has none."""
    base = path.name
    for suf in SUMMARY_SUFFIXES:
        if base.endswith(suf):
            base = base[:-len(suf)]
            break
    base = base[:-len(".app")] if base.endswith(".app") else base
    for n in (base + ".app.md", base + ".md"):
        if (path.parent / n).is_file():
            return path.parent / n
    return None


def _score(text: str, terms) -> int:
    low = text.lower()
    return sum(low.count(t) for t in terms) + 2 * sum(1 for t in terms if t in low)


def word_passages(root: Path, q: str, k: int = 8, window: int = 6, also: Optional[List[Path]] = None) -> List[dict]:
    terms = {w.lower() for w in WORD.findall(q)}
    if not terms:
        return []
    scored = []
    for md in transcripts(root, also)[:80]:
        ls = callinfo.lines(md, 200000)
        for i in range(0, len(ls), window // 2 or 1):
            chunk = ls[i:i + window]
            s = _score(" ".join(l["text"] for l in chunk), terms)
            if s:
                scored.append((s, md, "", "\n".join("[{}] {}: {}".format(l["t"], l["who"], l["text"]) for l in chunk), chunk[0]["t"]))
        notes = summary_of(md)                                   # PB-195: the summary is part of the call
        if notes is not None:
            body = notes.read_text(encoding="utf-8", errors="replace")[:60000].splitlines()
            for i in range(0, len(body), window // 2 or 1):
                text = "\n".join(body[i:i + window]).strip()
                s = _score(text, terms) if text else 0
                if s:
                    scored.append((s, md, "", text, ""))
    scored.sort(key=lambda x: -x[0])
    return [{"file": md, "t": t, "text": text} for _, md, _x, text, t in scored[:k]]


def index_passages(root: Path, q: str, lt: List[str], k: int = 8) -> List[dict]:
    out = []
    for h in index_snippets(lt, root, q, k=k * 2, timeout=25.0):
        p = call_file(root, h.get("path"))
        if p is None:
            continue                                             # transcripts only
        prev = str(h.get("preview") or h.get("text") or "")
        out.append({"file": p, "t": moment(p, lambda text: bool(text) and text[:40] in prev), "text": prev[:1500]})
        if len(out) >= k:
            break
    return out


def call_file(root: Path, path) -> Optional[Path]:
    """The index hit's call transcript in <project>/live/ (a summary or brief hit gives its call), else None."""
    p = Path(str(path or ""))
    if not p.is_absolute():
        p = root / p
    if call_layout.live_folder(p).name != "live" or not CALL_MD.match(p.name):
        return None
    if p.name.endswith(SUMMARY_SUFFIXES):                        # PB-195: a summary hit opens the call it belongs to
        return transcript_of(p) or p
    return p


def moment(md: Path, match, default: str = "") -> str:
    """The time of the first transcript line whose text matches."""
    return next((l["t"] for l in callinfo.lines(md, 400000) if match(l["text"])), default)


def _key(p: dict):
    """One passage once: a transcript passage by its call and moment, a summary passage (no moment) by its text."""
    return str(p["file"]), p["t"] or p["text"][:200]


def gather(root: Path, q: str, lt=None, also: Optional[List[Path]] = None) -> List[dict]:
    """Index passages first (at most INDEX_SLOTS), word matches fill in up to 8, spare room goes back to the index.
    PB-195: the index may be older than the last call and has no score floor, so it must not fill every slot."""
    idx = index_passages(root, q, lt or []) if lt else []
    ps = idx[:INDEX_SLOTS]
    seen = {_key(p) for p in ps}
    for p in word_passages(root, q, also=also) + idx[INDEX_SLOTS:]:
        if _key(p) not in seen and len(ps) < 8:
            ps.append(p)
            seen.add(_key(p))
    return ps


def passages_prompt(q: str, ps: List[dict]) -> str:
    return "QUESTION: " + q + "\n\n" + "\n\n".join(
        "PASSAGE {} (call \"{}\", {}):\n{}".format(i, callinfo.header(p["file"])["title"], p["file"].name[:10], p["text"])
        for i, p in enumerate(ps))


def best_passage(ps: List[dict], obj: dict) -> dict:
    try:
        return ps[int(obj.get("passage", 0))]
    except (TypeError, ValueError, IndexError):
        return ps[0]


def answer_lang(ps: List[dict], lang: str = "auto") -> str:
    """PB-381: the language of an answer: an explicit code, else (`auto`) the output language of the calls the passages
    come from (the most passages; a tie: the first found), never the interface language."""
    c = call_language.normalize(lang)
    if c:
        return c
    by_file: dict = {}
    votes: collections.Counter = collections.Counter()
    for p in ps:
        f = p["file"]
        if f not in by_file:
            try:
                text = Path(f).read_text(encoding="utf-8", errors="replace")
            except OSError:
                text = ""
            by_file[f] = call_language.output_language(f, text)
        votes[by_file[f]] += 1
    return votes.most_common(1)[0][0] if votes else call_language.DEFAULT


NOT_FOUND = {"ok": True, "found": False, "answer": "", "quote": "", "file": "", "t": "", "title": "", "date": ""}


def ask(root: Path, q: str, lt=None, model: str = "claude-haiku-5-5", lang: str = "auto", provider=None,
        also: Optional[List[Path]] = None) -> dict:
    ps = gather(root, q, lt, also)
    if not ps:
        return dict(NOT_FOUND)
    obj, usd = ask_json(SYSTEM.format(LANG=call_language.language_name(answer_lang(ps, lang))), passages_prompt(q, ps), model, 600, provider)
    obj = obj or {}
    best = best_passage(ps, obj)
    quote = str(obj.get("quote") or "")
    t = best["t"]
    if quote:                                                    # the moment of the quote, when it is a real line
        t = moment(best["file"], lambda text: quote[:30].lower() in text.lower(), t)
    return {"ok": True, "found": bool(obj.get("found", True)), "answer": str(obj.get("answer") or "").replace(chr(0x2014), "-"),
            "quote": quote, "file": str(best["file"]), "t": t, "title": callinfo.header(best["file"])["title"],
            "date": best["file"].name[:10], "cost_usd": usd}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True, type=Path)
    ap.add_argument("--q", required=True)
    ap.add_argument("--also", action="append", type=Path, default=[])   # PB-195: a workspace's project folders
    ap.add_argument("--lt", nargs=2)
    ap.add_argument("--model", default="claude-haiku-5-5")
    ap.add_argument("--lang", default="auto", help="auto: the language of the calls found; or a code such as uk, en, pl")
    a = ap.parse_args(argv)
    try:
        extra = {"also": a.also} if a.also else {}               # without --also the call stays as before PB-195
        emit(ask(a.root, a.q, list(a.lt) if a.lt else None, a.model, a.lang, **extra))
    except Exception as e:  # noqa: BLE001
        # PB-430: no AI signed in is its own answer (the app says so with Settings > AI); the raw text goes to the log
        if prepfail.no_ai(str(e), os.environ.get("LT_AI_ROUTE", "")):
            print("memory: no AI signed in: " + str(e)[:300], file=sys.stderr)
            emit({"ok": False, "error": "", "code": prepfail.NO_AI_CODE})
            return 1
        emit({"ok": False, "error": str(e)[:300]})
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

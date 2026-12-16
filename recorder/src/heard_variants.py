"""PB-255 (owner 15.12): suggested "heard as" variants for the PM dictionary, found in the project's past transcripts.

A call's terms (the PM dictionary words, the Meeting Sheet glossary, the brief) are compared with the words Whisper
wrote in earlier calls of the same project. A word that sounds like a term but is spelled differently, seen at least
twice, becomes a suggestion: Moov written as "Move" or "Mu", Plaid as "plate", DRB as "ERD".

Owner rule: a suggestion never changes transcript text. While it waits for the PM, only its correct word goes into
the recognizer prompt (pending_words). It enters the PM dictionary (config.json "dictionary", whose variants are
replaced in the transcript) only when the PM says yes in Settings > Transcription; the app then removes the row
from <app folder>/heard-suggestions.json. A dismissed pair stays in "dismissed" and is never suggested again.
Nothing here logs or stores transcript lines: the file holds the term, the variants and a count."""
from __future__ import annotations

import functools
import json
import os
import re
from pathlib import Path

SCHEMA = "pacenote.heard-suggestions/1"
FILE = "heard-suggestions.json"
PER_WORD = 3          # variants per term, the most frequent first
MIN_SEEN = 2          # a variant seen once is a slip, not a pattern
MAX_FILES = 30        # the newest transcripts of the project
MAX_ROWS = 60         # rows kept for one project
LINE_RX = re.compile(r"^\[\d{2}:\d{2}:\d{2}\]\s+.+?\s+\([\w+-]+\):\s?(.*)$")
_CALL = re.compile(r"^\d{4}-\d{2}-\d{2}-\d{4}-[^.]+(\.app)?\.md$")
_WORD = re.compile(r"(?<![\w'-])([A-Za-z][A-Za-z0-9]*)(?![\w'-])")

# Short function words: at the start of a sentence they are capitalized and would pass as a clipped name ("Not" for
# Notion, "So" for Soap). Real mishearings such as "Move" or "plate" are content words and stay.
_FUNCTION = frozenset("""a an and are as at be but by can did do does for from had has have he her him his how i if in
is it its just me my no not now of off on one or our out so than that the them then there they this to too up us was
we were what when who why will with yet you your""".split())

# Letters by the sound of their English name: B, D, E, P, T sound alike ("bee", "dee", "ee"), and so on.
_LETTER = {**{c: "E" for c in "BCDEGPTVZ"}, **{c: "A" for c in "AJK"}, **{c: "S" for c in "FLMNSX"},
           **{c: "I" for c in "IY"}, "O": "O", **{c: "U" for c in "QUW"}, "R": "R", "H": "H"}


def is_acronym(w: str) -> bool:
    return 2 <= len(w) <= 5 and w.isupper() and w.isalpha()


@functools.lru_cache(maxsize=8192)
def sound_key(w: str) -> str:
    """The consonant outline: voiced and voiceless pairs merged, vowels and y, w, h dropped, doubles collapsed."""
    s = w.lower()
    for a, b in (("ph", "f"), ("ck", "k"), ("x", "ks"), ("qu", "k"), ("q", "k"), ("c", "k"), ("g", "k"), ("z", "s"),
                 ("d", "t"), ("b", "p"), ("v", "f")):
        s = s.replace(a, b)
    s = re.sub(r"[^a-z]|[aeiouyhw]", "", s)
    return re.sub(r"(.)\1+", r"\1", s)


def first_vowel(w: str) -> str:
    m = re.search(r"[aeiouy]", w.lower())
    if not m:
        return ""
    return {"o": "o", "u": "o", "a": "a"}.get(m.group(0), "e")


def letter_key(w: str) -> str:
    return "".join(_LETTER.get(c, c) for c in w.upper())


def sounds_like(term: str, cand: str) -> bool:
    """True when `cand` (as written in a transcript) is a likely mishearing of `term`."""
    if cand.casefold() == term.casefold():
        return False
    if is_acronym(term):
        return is_acronym(cand) and len(cand) == len(term) and letter_key(cand) == letter_key(term)
    if not cand.isalpha() or len(cand) < 2:
        return False
    kt, kc = sound_key(term), sound_key(cand)
    if len(kt) < 2 or not kc or first_vowel(term) != first_vowel(cand) or kc[0] != kt[0]:
        return False
    if kc == kt:
        return abs(len(cand) - len(term)) <= 2
    # a clipped short form ("Mu" for Moov): one sound less at the end, written as a name and not longer than the term
    return len(kt) - len(kc) == 1 and kt.startswith(kc) and cand[0].isupper() and len(cand) <= len(term)


def line_texts(text: str) -> list[str]:
    """The spoken text of every transcript line ("[hh:mm:ss] Name (lang): text"); headers and speaker labels are not."""
    out = []
    for ln in text.splitlines():
        m = LINE_RX.match(ln.strip())
        if m:
            out.append(m.group(1))
    return out


def suggest(terms, lines, known: dict | None = None) -> list[dict]:
    """[{"word", "heard": [...], "count"}] for the terms with variants seen MIN_SEEN times or more. `lines` are
    transcript lines (labels are dropped) or plain texts; `known` = {term casefold: {variant casefold}} already in the
    dictionary or dismissed."""
    known = known or {}
    words: dict = {}
    for ln in lines:
        m = LINE_RX.match(ln.strip())
        txt = m.group(1) if m else ln
        for w in _WORD.findall(txt):
            k = w.casefold()
            forms = words.setdefault(k, {})
            forms[w] = forms.get(w, 0) + 1
    term_keys = {t.casefold() for t in terms}
    out = []
    seen_terms: set = set()
    for t in terms:
        t = (t or "").strip()
        if not t or " " in t or t.casefold() in seen_terms or not re.fullmatch(r"[A-Za-z][A-Za-z0-9]*", t):
            continue
        seen_terms.add(t.casefold())
        skip = known.get(t.casefold(), set())
        found = []
        for k, forms in words.items():
            n = sum(forms.values())
            if n < MIN_SEEN or k in term_keys or k in skip or k in _FUNCTION:
                continue
            form = max(forms, key=lambda f: (forms[f], f))      # the spelling Whisper used most
            if sounds_like(t, form):
                found.append((n, form))
        found.sort(key=lambda x: (-x[0], x[1]))
        if found:
            found = found[:PER_WORD]
            out.append({"word": t, "heard": [f for _, f in found], "count": sum(n for n, _ in found)})
    out.sort(key=lambda r: -r["count"])
    return out


def past_transcripts(project_dir, exclude=None, limit: int = MAX_FILES) -> list[Path]:
    """The project's call transcripts (<project>/live/<folder>/<stem>.md, and old flat ones in live/), newest first.
    Notes, briefs, sheets and the service folder are not transcripts; <stem>.app.md counts only without <stem>.md."""
    live = Path(project_dir) / "live"
    if not live.is_dir():
        return []
    ex = Path(exclude).resolve() if exclude else None
    found: dict = {}
    for d in [live] + [p for p in live.iterdir() if p.is_dir() and not p.name.startswith(".")]:
        try:
            names = list(d.iterdir())
        except OSError:
            continue
        for p in names:
            if not p.is_file() or not _CALL.match(p.name):
                continue
            if ex is not None and p.resolve() == ex:
                continue
            stem = p.name[:-len(".app.md")] if p.name.endswith(".app.md") else p.name[:-3]
            if stem not in found or not p.name.endswith(".app.md"):
                found[stem] = p
    return [found[k] for k in sorted(found, reverse=True)][:limit]


def mine(project_dir, terms, known: dict | None = None, exclude=None) -> list[dict]:
    lines: list[str] = []
    for p in past_transcripts(project_dir, exclude):
        try:
            lines += line_texts(p.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
    return suggest(terms, lines, known)


def load(path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"schema": SCHEMA, "suggestions": [], "dismissed": []}
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        return {"schema": SCHEMA, "suggestions": [], "dismissed": []}
    data["suggestions"] = [r for r in data.get("suggestions") or [] if isinstance(r, dict) and isinstance(r.get("word"), str)]
    data["dismissed"] = [d for d in data.get("dismissed") or [] if isinstance(d, dict)]
    return data


def dismissed_pairs(data: dict) -> set:
    return {(str(d.get("word", "")).casefold(), str(d.get("heard", "")).casefold()) for d in data.get("dismissed") or []}


def save(path, project: str, rows: list[dict]) -> dict:
    """This project's rows for the terms in `rows` replaced (dismissed pairs left out); its rows for other terms, other
    projects and "dismissed" kept."""
    data = load(path)
    gone = dismissed_pairs(data)
    new_rows = []
    for r in rows:
        heard = [h for h in r.get("heard") or [] if (r["word"].casefold(), h.casefold()) not in gone]
        if heard:
            new_rows.append({"project": project, "word": r["word"], "heard": heard, "count": int(r.get("count") or 0)})
    words = {r["word"].casefold() for r in rows}
    old = [r for r in data["suggestions"] if r.get("project") == project and r["word"].casefold() not in words]
    others = [r for r in data["suggestions"] if r.get("project") != project]
    data["suggestions"] = others + (new_rows + old)[:MAX_ROWS]
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)
    return data


def known_variants(entries: list[dict], data: dict | None = None) -> dict:
    """{term casefold: {variant casefold}} from the PM dictionary entries and the dismissed pairs."""
    out: dict = {}
    for e in entries or []:
        out.setdefault(e["word"].casefold(), set()).update(h.casefold() for h in e.get("heard") or [])
    for w, h in dismissed_pairs(data or {}):
        out.setdefault(w, set()).add(h)
    return out


def pending_words(path, project: str) -> list[str]:
    """The correct words of this project's waiting suggestions, for the recognizer prompt only."""
    out, seen = [], set()
    for r in load(path)["suggestions"]:
        if r.get("project") == project and r.get("heard") and r["word"].casefold() not in seen:
            seen.add(r["word"].casefold())
            out.append(r["word"])
    return out

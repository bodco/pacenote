"""PB-247 (call review 11.12): a rehearsal is a practice call (a role play with an AI client and a coach). What the AI
client "decided" or "promised" there never happened, so a rehearsal never feeds the project's memory: not the
commitments register, the decision register, the evidence store, What changed, the live search index or the sources of
the next preparation. Only the coach's debrief is kept, as lessons for the next preparation of the call it rehearsed.

Pure standard library, no model call. recorder/src/rehearsal_memory.py is an identical copy (pytest compares them), so
the recorder (`lt`, the search index) and the engine read one rule.

A call is a rehearsal when the first or the last word of its title (its slug in the file or call folder name) is
"rehearsal" (also "rehearse", "репетиція", "репетиції"). A real call about a rehearsal ("Plan the release rehearsal
review") is not one: the word has to open or close the title.

The lessons store, the small interface PB-249 builds on:
  <project>/live/rehearsal-lessons.jsonl, append only, one JSON line per debrief:
    {"schema": 1, "call": "<rehearsal call file name>", "title": "<rehearsal title>", "at": "<ISO time>",
     "lessons": ["..."], "drop": ["<a phrase the coach asked to stop saying>"], "say": ["<a better phrase>"]}
  A later line of the same call replaces the earlier one (notes rewritten), an empty one clears it.
  load(live) -> the entries; for_call(live, title, ...) -> the entries of a rehearsal of that call;
  prompt_block(entries) -> the text for a preparation prompt; drops(entries) -> the phrases to drop;
  scrub_speech(brief, phrases) -> (brief, removed sentences of its speech section).
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

WORDS = {"rehearsal", "rehearse", "репетиція", "репетиції"}
LESSONS = "rehearsal-lessons.jsonl"
DAYS = 14                     # a rehearsal older than this no longer shapes a preparation
MAX_ENTRIES = 3
_KEY = re.compile(r"^(?:prep-)?\d{4}-\d{2}-\d{2}(?:-\d{4})?-([^.]+)")
_TOK = re.compile(r"[^\W_]+", re.U)
# words that say nothing about which call it is
_STOP = WORDS | {"call", "calls", "meeting", "with", "the", "a", "an", "and", "of", "for", "to", "on", "in", "about",
                 "дзвінок", "дзвінка", "зустріч", "з", "і", "та", "для", "про"}


def tokens(s) -> list:
    return _TOK.findall(str(s or "").lower().replace("’", "'"))


def is_rehearsal_title(title) -> bool:
    t = tokens(title)
    return bool(t) and (t[0] in WORDS or t[-1] in WORDS)


def is_rehearsal(path) -> bool:
    """A call file, a call key, a call folder or any file inside one (its .work/ too): by the slug of the first of the
    file name, its folder and that folder's parent that is named like a call."""
    p = Path(str(path or ""))
    for part in (p.name, p.parent.name, p.parent.parent.name):
        m = _KEY.match(part)
        if m:
            return is_rehearsal_title(m.group(1))
    return False


def target_words(title) -> set:
    """The words that name the call a title is about, without "rehearsal" and filler words."""
    return {t for t in tokens(title) if t not in _STOP}


def same_call(rehearsal_title, title) -> bool:
    """A rehearsal of this call: most words of the rehearsal's title are in this title (at least two), so a sibling
    meeting of the project ("Acme sync" next to "Rehearsal Acme phase 3 call") does not match."""
    a, b = target_words(rehearsal_title), target_words(title)
    if not a or not b:
        return False
    shared = len(a & b)
    return shared >= 2 and shared / len(a) >= 0.6


def lessons_path(live) -> Path:
    return Path(live) / LESSONS


def _clean_list(v) -> list:
    out = []
    for x in v if isinstance(v, list) else []:
        s = re.sub(r"\s+", " ", str(x or "")).strip().replace(chr(0x2014), "-")
        if s and s not in out:
            out.append(s[:400])
    return out[:12]


def record(live, *, call: str, title: str, lessons=None, drop=None, say=None, at: str = "") -> dict:
    """Appends one debrief (it replaces an earlier one of the same call). Returns the line written."""
    e = {"schema": 1, "call": os.path.basename(str(call)), "title": str(title or ""),
         "at": at or time.strftime("%Y-%m-%dT%H:%M:%S%z"),
         "lessons": _clean_list(lessons), "drop": _clean_list(drop), "say": _clean_list(say)}
    p = lessons_path(live)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(e, ensure_ascii=False) + "\n")
    return e


def load(live) -> list:
    """The debriefs, one per rehearsal call (its last line), newest first; a cleared one is left out."""
    by_call: dict = {}
    try:
        lines = lessons_path(live).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    for ln in lines:
        try:
            e = json.loads(ln)
        except ValueError:
            continue
        if isinstance(e, dict) and e.get("call"):
            by_call[str(e["call"])] = e
    out = [e for e in by_call.values() if e.get("lessons") or e.get("drop") or e.get("say")]
    return sorted(out, key=lambda e: str(e.get("at") or ""), reverse=True)


def _age_days(e: dict, now: float) -> float:
    m = re.match(r"(\d{4}-\d{2}-\d{2})", str(e.get("call") or "")) or re.match(r"(\d{4}-\d{2}-\d{2})", str(e.get("at") or ""))
    if not m:
        return 0.0
    try:
        return (now - time.mktime(time.strptime(m.group(1), "%Y-%m-%d"))) / 86400.0
    except (ValueError, OverflowError):
        return 0.0


def for_call(live, title, now: float | None = None, days: int = DAYS, calls=()) -> list:
    """The debriefs of a rehearsal of this call: a rehearsal in the call's series (`calls`: call file names or paths
    the PM put in the series) or one whose title names the same call; from the last `days` days, newest first."""
    now = time.time() if now is None else now
    picked = {os.path.basename(str(c)).split(".")[0] for c in calls or ()}
    out = []
    for e in load(live):
        age = _age_days(e, now)
        if age > days or age < -1:
            continue
        if str(e["call"]).split(".")[0] in picked or same_call(e.get("title") or e["call"], title):
            out.append(e)
    return out[:MAX_ENTRIES]


def prompt_block(entries) -> str:
    """The coach's lessons for a preparation prompt ("" when there are none)."""
    if not entries:
        return ""
    lines = ["Lessons from the rehearsal of this call (the coach's debrief; the rehearsal itself was a role play, never "
             "a source of facts, decisions or commitments). Apply them to the brief and to the speech:"]
    for e in entries:
        lines.append("Rehearsal {} ({}):".format(e.get("title") or e["call"], str(e.get("at") or "")[:10]))
        lines += ["- " + x for x in e.get("lessons") or []]
        lines += ['- Never say: "{}"'.format(x) for x in e.get("drop") or []]
        lines += ['- Say instead: "{}"'.format(x) for x in e.get("say") or []]
    return "\n".join(lines)


def drops(entries) -> list:
    return [p for e in entries or [] for p in e.get("drop") or []]


def _norm(s) -> str:
    return " " + " ".join(tokens(s)) + " "


_LEAD = re.compile(r"^(\s*(?:>\s*|\d+\.\s+|[-*]\s+)?(?:[A-Za-z][\w ]{0,20}:\s*)?)")


MIN_WORDS = 3
# a rule line keeps the phrase on purpose (the brief guard reads "Do not say" items to keep it out of live tips)
_RULE = re.compile(r"\b(?:do not|don't|never|avoid|не кажи|не казати|не говори|уникай)\b", re.I | re.U)
# the brief's speech, the section the call window shows (engine.SPEECH_SECTION, the same headings)
SPEECH_SECTION = re.compile(r"^##\s*(?:\d+\.\s*)?(?:Мій спіч|Твій спіч|My speech|Your speech|My update|Мій апдейт)[^\n]*\n(.*?)(?=^##\s|\Z)",
                            re.M | re.S | re.I)


def scrub_speech(brief: str, phrases) -> tuple:
    """scrub() on the speech section of a brief only; the rest of the brief is left as it is. (brief, removed)."""
    m = SPEECH_SECTION.search(brief or "")
    if not m:
        return brief, 0
    body, n = scrub(m.group(1), phrases)
    return (brief[:m.start(1)] + body + brief[m.end(1):], n) if n else (brief, 0)


def scrub(text: str, phrases) -> tuple:
    """Removes every sentence that holds one of the phrases (case, punctuation and quotes do not matter; a phrase of
    fewer than three words is ignored, too likely to hit a real sentence; a rule line such as "Do not say: ..." is
    kept). A line left with nothing is removed. Returns (text, the number of sentences removed)."""
    ph = [p for p in (_norm(x) for x in phrases or ()) if len(p.split()) >= MIN_WORDS]
    if not ph or not text:
        return text, 0
    out, n = [], 0
    for line in text.split("\n"):
        if not any(p in _norm(line) for p in ph) or _RULE.search(line):
            out.append(line)
            continue
        lead = _LEAD.match(line).group(1)
        parts = re.split(r"(?<=[.!?])\s+", line[len(lead):])
        keep = [s for s in parts if not any(p in _norm(s) for p in ph)]
        n += len(parts) - len(keep)
        rest = " ".join(keep).strip()
        if rest.count('"') % 2:              # the removed sentence took the opening quote with it
            rest = '"' + rest if rest.endswith('"') else rest.replace('"', "", 1)
        if tokens(rest):
            out.append(lead + rest)
    return "\n".join(out), n

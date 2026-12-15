"""PB-106: the language check of a phrase to say and of a tip's gist, by script (no model, no dictionary).

A phrase meant to be said to the other side is in the call's output language; the gist and helper text are in the tips
language: never wholly in the other language and never two languages in one line. Only the script is checked: Cyrillic against Latin. Two languages of
one script (English and Polish, Ukrainian and Russian) are not told apart here.

  wrong_language("Так, реліз у п'ятницю.", "en") -> True
  mixed_line("Mike питає про Phase 4 і API", "uk") -> False
  off_line("🟠 Mike asks what blocks the rollout", "uk") -> "other"
"""
from __future__ import annotations

import re
import unicodedata
from typing import Optional

CYRILLIC = {"uk", "ru", "be", "bg", "sr", "mk", "kk", "ky", "mn", "tg"}
LATIN = {"en", "pl", "de", "es", "fr", "it", "pt", "nl", "cs", "sk", "hu", "ro", "sv", "da", "no", "nb", "fi", "tr",
         "hr", "sl", "lt", "lv", "et", "ca", "id", "ms", "vi"}
TEAM_MARK = "→ "                 # a phrase to a teammate of our side starts with "→ Name: " (acceptance 5)
_QUOTED = re.compile(r"\"[^\"]*\"|“[^”]*”|«[^»]*»|„[^“”]*[“”]")
_FILEISH = re.compile(r"\S*[./\\_@]\w\S*")     # release-plan.md, docs/a.txt, a link: not words of a language
_WORD = re.compile(r"[^\W\d_]+(?:['’ʼ][^\W\d_]+)*")


def script_of(code) -> Optional[str]:
    c = str(code or "").strip().lower()[:2]
    return "cyrillic" if c in CYRILLIC else "latin" if c in LATIN else None


def _scripts(text: str):
    cyr = lat = 0
    for ch in text or "":
        if not ch.isalpha():
            continue
        n = unicodedata.name(ch, "")
        if n.startswith("CYRILLIC"):
            cyr += 1
        elif n.startswith("LATIN"):
            lat += 1
    return cyr, lat


def wrong_language(text: str, want) -> bool:
    """True when `text` is written in the other script than the language `want` (a two-letter code). A Latin-script
    language: three or more Cyrillic letters and over 40% of the letters (a name in Cyrillic is fine). A Cyrillic-script one: under 30% Cyrillic
    (names, numbers and product terms in Latin are normal in a Ukrainian sentence). Short or unknown: False."""
    s = script_of(want)
    cyr, lat = _scripts(text)
    total = cyr + lat
    if not s or total < 4:
        return False
    if s == "latin":
        return cyr >= 3 and cyr / total > 0.40
    return cyr / total < 0.30


def _word_counts(text: str):
    """Lower-case words of 3+ letters in one script (Cyrillic, Latin); names, acronyms, capitalised terms, quotes of
    what was said and file names or links do not count."""
    text = _FILEISH.sub(" ", _QUOTED.sub(" ", text or ""))
    words = [w for w in _WORD.findall(text) if w.islower()]
    cyr = sum(1 for w in words if _scripts(w)[0] >= 3 and _scripts(w)[1] == 0)
    lat = sum(1 for w in words if _scripts(w)[1] >= 3 and _scripts(w)[0] == 0)
    return cyr, lat


def mixed_line(text: str, want) -> bool:
    """True when a line in tips language `want` mixes two languages. A Cyrillic tips language: a Cyrillic word with
    4+ Latin ones (Ukrainian gists carry English terms); a Latin one: a Latin word with 2+ Cyrillic ones."""
    s = script_of(want)
    if not s or not (text or "").strip():
        return False
    cyr, lat = _word_counts(text)
    if s == "latin":
        return lat >= 1 and cyr >= 2
    return cyr >= 1 and lat >= 4


def other_line(text: str, want) -> bool:
    """True when a line meant for tips language `want` is wholly in the other script: 2+ words of it and none of
    its own ("Mike asks what blocks the rollout" for Ukrainian tips; "Phase 4 API rollout" still passes)."""
    s = script_of(want)
    if not s:
        return False
    cyr, lat = _word_counts(text)
    own, other = (lat, cyr) if s == "latin" else (cyr, lat)
    return own == 0 and other >= 2


def other_bullet(text: str, want) -> bool:
    """PB-169 r1: a bullet of an answer card wholly in the other language: not one letter of the tips language's
    script (quotes and file names aside) and 2+ lower-case words of the other one. A bullet that mixes in terms
    ("Ліміт rate limit 500 req/min", "перенести rollout на staging") is not this, it stays."""
    s = script_of(want)
    if not s:
        return False
    cyr, lat = _scripts(_FILEISH.sub(" ", _QUOTED.sub(" ", text or "")))
    if (lat if s == "latin" else cyr):
        return False
    w_cyr, w_lat = _word_counts(text)
    return (w_cyr if s == "latin" else w_lat) >= 2


def off_line(text: str, want) -> Optional[str]:
    """The helper text check (gist, detail, note): "mixed", "other" (wholly the other language) or None."""
    return "mixed" if mixed_line(text, want) else "other" if other_line(text, want) else None

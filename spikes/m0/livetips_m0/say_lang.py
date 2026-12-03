"""PB-106: the language check of a phrase to say and of a tip's gist, by script (no model, no dictionary).

A phrase meant to be said to the other side is in the call's output language; the gist and helper text are in the tips
language and never mix two languages in one line. Only the script is checked: Cyrillic against Latin. Two languages of
one script (English and Polish, Ukrainian and Russian) are not told apart here.

  wrong_language("Так, реліз у п'ятницю.", "en") -> True
  mixed_line("Mike питає про Phase 4 і API", "uk") -> False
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


def mixed_line(text: str, want) -> bool:
    """True when a gist in tips language `want` mixes two languages in one line. Only lower-case words of 3+ letters
    count (names, acronyms and capitalised terms like 'Phase 4' do not). A Cyrillic tips language: a Cyrillic word
    with 4+ Latin ones (Ukrainian gists carry English terms); a Latin one: a Latin word with 2+ Cyrillic ones.
    A line wholly in the other language is not mixed: the prompt keeps it in the tips language, a red warning in
    the other language still shows."""
    s = script_of(want)
    if not s or not (text or "").strip():
        return False
    text = _QUOTED.sub(" ", text)          # a quote of what was said ("when is the release?") is not mixing
    words = [w for w in _WORD.findall(text) if w.islower()]
    cyr_words = sum(1 for w in words if _scripts(w)[0] >= 3 and _scripts(w)[1] == 0)
    lat_words = sum(1 for w in words if _scripts(w)[1] >= 3 and _scripts(w)[0] == 0)
    if s == "latin":
        return lat_words >= 1 and cyr_words >= 2
    return cyr_words >= 1 and lat_words >= 4

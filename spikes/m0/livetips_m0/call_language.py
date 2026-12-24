"""One output language (PB-32, FB2, owner decision D56): the language of everything a call writes is the call language.
The rules are in rules/output_language.yaml; LiveTipsCore/CallLanguage.swift is the same resolver in Swift (both are
checked against Fixtures/output_language_cases.json). The interface language is never an input.

Resolution order: explicit choice for this call > dominant language of the call > first language of Start call >
project client_language (hint) > Settings > "en".

  resolve(explicit=..., dominant=..., start_langs=[...], client_language="...", settings="...") -> "uk"
  spoken(transcript_text, meta)          the adapter: the one place that reads the recorder (PB-30)
  toggle_languages(sp, start_langs, after_call)   the languages the Output language control lists (>= 2: show it)
  read_sidecar / write_sidecar / stale_artifacts  the per-call choice and the language of each artifact
"""
from __future__ import annotations

import collections
import json
import os
import re
from pathlib import Path
from typing import Iterable, Optional

from . import call_layout
from . import filelock

DEFAULT = "en"
SPOKEN_MIN_SHARE = 0.10
MAX_LANGUAGES = 3
ARTIFACTS = ("notes", "meeting_notes", "followup", "notion", "sheet")
SIDECAR_SUFFIX = ".outlang.json"

# PB-381: every language the speech model knows (app/Sources/LiveTips/Languages.swift, win/app/src/calllang.ts and
# LiveTipsCore/CallLanguage.swift hold the same list; tests/test_all_languages_pb381.py compares them). Content may be
# asked in any of them; the name is what a model is told.
NAMES = {
    "af": "Afrikaans", "sq": "Albanian", "am": "Amharic", "ar": "Arabic", "hy": "Armenian",
    "as": "Assamese", "az": "Azerbaijani", "ba": "Bashkir", "eu": "Basque", "be": "Belarusian",
    "bn": "Bengali", "bs": "Bosnian", "br": "Breton", "bg": "Bulgarian", "my": "Burmese",
    "yue": "Cantonese", "ca": "Catalan", "zh": "Chinese", "hr": "Croatian", "cs": "Czech", "da": "Danish",
    "nl": "Dutch", "en": "English", "et": "Estonian", "fo": "Faroese", "fi": "Finnish", "fr": "French",
    "gl": "Galician", "ka": "Georgian", "de": "German", "el": "Greek", "gu": "Gujarati",
    "ht": "Haitian Creole", "ha": "Hausa", "haw": "Hawaiian", "he": "Hebrew", "hi": "Hindi",
    "hu": "Hungarian", "is": "Icelandic", "id": "Indonesian", "it": "Italian", "ja": "Japanese",
    "jw": "Javanese", "kn": "Kannada", "kk": "Kazakh", "km": "Khmer", "ko": "Korean", "lo": "Lao",
    "la": "Latin", "lv": "Latvian", "ln": "Lingala", "lt": "Lithuanian", "lb": "Luxembourgish",
    "mk": "Macedonian", "mg": "Malagasy", "ms": "Malay", "ml": "Malayalam", "mt": "Maltese", "mi": "Maori",
    "mr": "Marathi", "mn": "Mongolian", "ne": "Nepali", "no": "Norwegian", "nn": "Norwegian Nynorsk",
    "oc": "Occitan", "ps": "Pashto", "fa": "Persian", "pl": "Polish", "pt": "Portuguese", "pa": "Punjabi",
    "ro": "Romanian", "ru": "Russian", "sa": "Sanskrit", "sr": "Serbian", "sn": "Shona", "sd": "Sindhi",
    "si": "Sinhala", "sk": "Slovak", "sl": "Slovenian", "so": "Somali", "es": "Spanish", "su": "Sundanese",
    "sw": "Swahili", "sv": "Swedish", "tl": "Tagalog", "tg": "Tajik", "ta": "Tamil", "tt": "Tatar",
    "te": "Telugu", "th": "Thai", "bo": "Tibetan", "tr": "Turkish", "tk": "Turkmen", "uk": "Ukrainian",
    "ur": "Urdu", "uz": "Uzbek", "vi": "Vietnamese", "cy": "Welsh", "yi": "Yiddish", "yo": "Yoruba",
}
# The list's codes of three letters (a two-letter pattern alone would drop them; "ukr" and "mix" stay no language).
_LONG_CODES = frozenset(c for c in NAMES if len(c) == 3)
CLIENT_HINTS = (("ukrain", "uk"), ("україн", "uk"), ("english", "en"), ("англій", "en"), ("spanish", "es"),
                ("español", "es"), ("german", "de"), ("deutsch", "de"), ("french", "fr"), ("polish", "pl"),
                ("polsk", "pl"))

# A language code in a transcript: two letters, or a three-letter code of the list (yue, haw), never "(you)" or "(all)".
CODE_RX = "(?:" + "|".join(sorted(_LONG_CODES)) + "|[a-z]{2})"
_TAG = re.compile(r"^\[\d\d:\d\d:\d\d\][^\n(]*\((" + CODE_RX + r")\):", re.M)
_HEADER = re.compile(r"^- (?:Languages|Мови):[^\n=]*=\s*(" + CODE_RX + r")\b", re.M)


def normalize(code) -> Optional[str]:
    """'uk', 'UK', 'uk-UA', 'uk_UA' -> 'uk'; 'yue' (a code of the list) -> 'yue';
    '', 'auto', None, 'ukr', 'Ukrainian' -> None."""
    if not isinstance(code, str):
        return None
    c = code.strip().lower().replace("_", "-").split("-")[0]
    return c if re.fullmatch(r"[a-z]{2}", c) or c in _LONG_CODES else None


def language_name(code) -> str:
    """The name given to a model ('Ukrainian'); a code without a name is written as the code."""
    c = normalize(code) or DEFAULT
    return NAMES.get(c, c)


def prompt_name(code) -> str:
    """PB-381: the language as a prompt names it, the name and the code ('Polish (pl)'), so the model writes in it."""
    c = normalize(code) or DEFAULT
    return "{} ({})".format(NAMES.get(c, c), c)


def hint_from_client_language(text) -> Optional[str]:
    """The project's client_language free text ('English', 'Ukrainian (formal)') -> code, None when not recognised."""
    t = (text or "").strip().lower()
    for key, code in CLIENT_HINTS:
        if t.startswith(key):
            return code
    return normalize(t)


def _codes(items: Optional[Iterable]) -> list:
    out: list = []
    for x in items or []:
        c = normalize(x)
        if c and c not in out:
            out.append(c)
    return out


class Spoken:
    """What the recorder says was spoken: `dominant` (code or None) and `shares` {code: share of the call}."""

    def __init__(self, dominant: Optional[str] = None, shares: Optional[dict] = None):
        self.dominant = dominant
        self.shares = shares or {}

    def languages(self) -> list:
        """The dominant language first, then those at or above the spoken threshold, the biggest share first
        (ties: first seen)."""
        ranked = sorted(self.shares.items(), key=lambda kv: -kv[1])
        out = [c for c, s in ranked if s >= SPOKEN_MIN_SHARE - 1e-9 and c != self.dominant]
        return (([self.dominant] if self.dominant else []) + out)[:MAX_LANGUAGES]



def _named_to_md(transcript) -> str:
    """'X.named.md' -> 'X.md': both names are one call and share one sidecar."""
    t = str(transcript)
    return t[:-len(".named.md")] + ".md" if t.endswith(".named.md") else t


def meta_path(transcript) -> Path:
    """<project>/video/<stem>.recording.json: where the recorder keeps a call's metadata (RecordingFiles.metaPath in Swift;
    <stem> is the transcript's name without ".named", ".md" and ".app"; the recorder writes the language fields with
    call_layout.save_spoken)."""
    return call_layout.recording_meta(transcript)


def load_meta(transcript) -> Optional[dict]:
    """The call's own metadata (the recorder's .recording.json, where PB-30 puts `dominant_language` and `languages`);
    None when absent or unreadable."""
    try:
        d = json.loads(meta_path(transcript).read_text("utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def spoken(transcript_text: str = "", meta: Optional[dict] = None) -> Spoken:
    """The adapter (the only function that knows the recorder's shape; PB-30 may change it, nothing else does).
    1. `meta` of the call, when PB-30 writes it: `dominant_language` ("uk" or empty) and `languages` ({"uk": 0.71, ...}
       shares, {"uk": 1260.5, ...} seconds of speech as the recorder's LangShare counts them, or ["uk", "en"]).
    2. Otherwise the transcript: the majority of the line tags "[13:01:04] Name (uk): ..." (the same value as
       callnotes.call_lang) and the share of each tag; no tags: the header's first language, no shares."""
    meta = meta or {}
    dom = normalize(meta.get("dominant_language"))
    shares: dict = {}
    langs = meta.get("languages")
    if isinstance(langs, dict):
        for k, v in sorted(langs.items(), key=lambda kv: str(kv[0])):      # key order, as in Swift: equal shares tie the same way
            c = normalize(k)
            if c and isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
                shares[c] = float(v)
    elif isinstance(langs, (list, tuple)):
        c_list = _codes(langs)
        shares = {c: 1.0 / len(c_list) for c in c_list}
    total = sum(shares.values())
    if total > 1.0 + 1e-9:                          # seconds of speech per language (the recorder's LangShare.secs): to shares of the call
        shares = {c: v / total for c, v in shares.items()}
    if shares and not dom:
        dom = max(shares, key=shares.get)           # no dominant field: the largest share (ties: the first code in alphabetical order; a list: first listed)
    if not shares or not dom:
        tags = _TAG.findall(transcript_text or "")
        if tags:
            counts = collections.Counter(tags)
            if not shares:
                shares = {c: n / len(tags) for c, n in counts.items()}
            if not dom:
                dom = counts.most_common(1)[0][0]
        elif not dom:
            m = _HEADER.search(transcript_text or "")
            dom = m.group(1) if m else None
    return Spoken(dom, shares)


def resolve(explicit=None, dominant=None, start_langs=None, client_language="", settings="") -> str:
    """The output language of a call. Pass `dominant` from spoken(...).dominant after the call, None before it."""
    for c in (normalize(explicit), normalize(dominant), next(iter(_codes(start_langs)), None),
              hint_from_client_language(client_language), normalize(settings)):
        if c:
            return c
    return DEFAULT


def toggle_languages(sp: Optional[Spoken], start_langs=None, after_call: bool = True) -> list:
    """The languages the Output language control lists: after the call those spoken from 10% of it, before the call
    the ones chosen in Start call (up to 3). The control is shown only when there are two or more."""
    if after_call and sp is not None and sp.languages():
        return sp.languages()
    return _codes(start_langs)[:MAX_LANGUAGES]


def is_multi(languages: list) -> bool:
    return len(languages) >= 2


def sidecar_path(transcript) -> Path:
    return call_layout.sidecar_of(_named_to_md(transcript), SIDECAR_SUFFIX)


def read_sidecar(transcript) -> dict:
    """Read the output language, artifact languages and optional client-language choice; never raises."""
    out = {"output_language": None, "set_by": None, "artifacts": {}}
    try:
        d = json.loads(sidecar_path(transcript).read_text("utf-8"))
    except (OSError, ValueError):
        return out
    if not isinstance(d, dict):
        return out
    out["output_language"] = normalize(d.get("output_language"))
    out["set_by"] = d.get("set_by") if isinstance(d.get("set_by"), str) else None
    arts = d.get("artifacts")
    if isinstance(arts, dict):
        out["artifacts"] = {k: c for k, v in arts.items() if k in ARTIFACTS and (c := normalize(v))}
    if d.get("followup_uses_client_language") is True:
        out["followup_uses_client_language"] = True
    return out


def write_sidecar(transcript, output_language=None, artifact=None, written_in=None, *,
                  followup_uses_client_language=False, set_by: str = "user") -> dict:
    """Set the PM's choice (`output_language`) and/or record the language an artifact was written in. Atomic; keeps
    what is already there; returns what was written. PB-256: `set_by` "internal" when the notes of an internal call
    chose it (the owner's language rule), not the PM."""
    p = sidecar_path(transcript)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p.with_name(p.name + ".lock"), "a", encoding="utf-8") as lk:     # one lock for the whole read-merge-replace (the app takes the same flock)
        filelock.lock(lk)
        cur = read_sidecar(transcript)
        if output_language is not None:
            c = normalize(output_language)
            if c:
                cur["output_language"], cur["set_by"] = c, set_by if set_by in ("user", "internal") else "user"
        if artifact in ARTIFACTS and normalize(written_in):
            cur["artifacts"][artifact] = normalize(written_in)
            if artifact == "followup":
                if followup_uses_client_language:
                    cur["followup_uses_client_language"] = True
                else:
                    cur.pop("followup_uses_client_language", None)
        body = {k: v for k, v in (("output_language", cur["output_language"]), ("set_by", cur["set_by"])) if v}
        body["artifacts"] = cur["artifacts"]
        if cur.get("followup_uses_client_language"):
            body["followup_uses_client_language"] = True
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(json.dumps(body, ensure_ascii=False, indent=1), "utf-8")
        os.replace(tmp, p)
        return cur


def stale_artifacts(artifacts: dict, output_language, followup_uses_client_language=False) -> list:
    """Artifacts written in another language than the output language ('out of date'), in the fixed artifact order."""
    out = normalize(output_language)
    return [a for a in ARTIFACTS if a in artifacts and out and normalize(artifacts[a]) != out
            and not (a == "followup" and followup_uses_client_language)]


def output_language(transcript, transcript_text: str = "", meta: Optional[dict] = None, start_langs=None,
                    client_language: str = "", settings: str = "") -> str:
    """The whole chain for a call with a transcript: sidecar choice > dominant (adapter) > the rest."""
    if meta is None:
        meta = load_meta(transcript)
    return resolve(read_sidecar(transcript)["output_language"], spoken(transcript_text, meta).dominant, start_langs,
                   client_language, settings)

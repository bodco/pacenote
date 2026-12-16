"""PB-255 (owner 15.12): the Meeting Sheet's glossary, the product, client, vendor and tool names the speech
recognizer should spell right. Built from the sheet itself, no model call: the companies of the participants first
(the client, then our side), then Latin-script names from the facts: CamelCase (HubSpot), short acronyms (DRB) and
capitalized words inside a sentence (the Moov payouts). People's names, weekdays, months and sentence-start words
are left out. The recorder puts these terms into Whisper's prompt (transcriber.sheet_glossary), so a call without a
brief, or with a brief that has no "Names and aliases" section, still gets them."""
import re
from typing import List

LIMIT = 24
SKIP_BLOCKS = ("gaps",)
SKIP_STATUS = ("not_found",)

_CAMEL = r"[A-Z][a-z0-9]*(?:[A-Z][a-z0-9]+)+"
_ACRO = r"[A-Z][A-Z0-9]{1,4}"
_WORD = r"[A-Z][a-z]{2,}[a-z0-9]*"
_TOKEN = re.compile(r"(?<![\w-])(%s|%s|%s)(?![\w-])" % (_CAMEL, _ACRO, _WORD))
_SENTENCE_END = re.compile(r"(?:^|[.!?:;]\s*|\n\s*|[-*]\s+)$")

COMMON = {w.casefold() for w in (
    "The This That These Those There Then They Their Them We Our Ours You Your He She His Her It Its Who What When "
    "Where Why How Which And But For With From Into Onto Over Under After Before About Also Only Just Not Yes "
    "Next Last Today Tomorrow Yesterday Week Weekly Month Monthly Year Team Client Call Meeting Sync Status Update "
    "Monday Tuesday Wednesday Thursday Friday Saturday Sunday January February March April May June July August "
    "September October November December Likely Updated Notes Note Agenda Goal Owner Open Done Item Items "
    "OK AM PM TBD FYI ASAP ETA EOD EOW").split()}


def _people(sheet: dict) -> set:
    out = set()
    parts = sheet.get("participants") if isinstance(sheet.get("participants"), dict) else {}
    for side in ("ours", "theirs"):
        for p in parts.get(side) or []:
            if isinstance(p, dict) and isinstance(p.get("name"), str):
                out.update(t.casefold() for t in re.findall(r"\w+", p["name"]))
    return out


def _companies(sheet: dict) -> List[str]:
    out = []
    parts = sheet.get("participants") if isinstance(sheet.get("participants"), dict) else {}
    for side in ("theirs", "ours"):            # the client, then the vendor (our side)
        for p in parts.get(side) or []:
            c = p.get("company") if isinstance(p, dict) else None
            if isinstance(c, str):
                c = " ".join(c.split()).strip(" .,;:")
                if 2 <= len(c) <= 28 and len(c.split()) <= 3:
                    out.append(c)
    return out


def _texts(sheet: dict) -> List[str]:
    out = []
    for b in sheet.get("blocks") or []:
        if not isinstance(b, dict) or b.get("type") in SKIP_BLOCKS:
            continue
        for f in b.get("facts") or []:
            if not isinstance(f, dict) or not isinstance(f.get("text"), str):
                continue
            if f.get("status") in SKIP_STATUS or f.get("diff") == "gone" or f.get("superseded_by"):
                continue
            out.append(f["text"])
    return out


def terms(sheet: dict, limit: int = LIMIT) -> List[str]:
    """The sheet's glossary: unique terms (any case once), at most `limit`."""
    if not isinstance(sheet, dict):
        return []
    people = _people(sheet)
    out: List[str] = []
    seen: set = set()

    def add(t: str) -> None:
        k = t.casefold()
        if k not in seen and k not in people and k not in COMMON:
            seen.add(k)
            out.append(t)

    for c in _companies(sheet):
        add(c)
    counts: dict = {}
    first: dict = {}
    for text in _texts(sheet):
        for m in _TOKEN.finditer(text):
            w = m.group(1)
            plain = re.fullmatch(_WORD, w) is not None
            if plain and _SENTENCE_END.search(text[:m.start()]):
                continue                          # "Plaid is down." could be any word at a sentence start
            counts[w] = counts.get(w, 0) + 1
            first.setdefault(w, len(first))
    for w in sorted(counts, key=lambda x: (-counts[x], first[x])):
        add(w)
    return out[:limit]

"""PB-251 (rules/diet.yaml > contested): a prepared fact someone on the call contradicts is contested for the rest of
the call.

The call picture (one model request every ~10 s) sees the Meeting Sheet's facts and what the project search found on
this call, and returns "contested" when a participant contradicts one of them ("today in live it is the same" against
"fixed on Dec 5") or when the PM said the opposite of what the search just found. The engine then:
- shows one tip at once per contested fact: the prepared version does not hold, with an honest phrase (`card`);
- tells every later tip request that the fact is contested (STATE.contested, `state_rows`);
- takes out of every later tip, risk, card and answer the items and sentences that still state it (`scrub`), and
  drops a card whose gist states it (`restates` on the gist). A PM-vs-search contest is shown once and nothing is
  taken out: the search found the likely truth.

The match is local and cheap: a date of the claim ("Dec 5", "5 грудня", "05.12" are one date) and a shared word, or
most of the claim's words. A sentence that says the claim does not hold ("the Dec 5 fix did not hold", "still the
same") states no claim and is kept.
"""
import re
import zlib
from typing import Dict, Iterable, List, Optional, Tuple

from . import topic_gate as TG

DEFAULTS = {
    "enabled": True,
    "facts_chars": 6000,          # the Sheet facts the call picture sees (id | block | label | text), at most
    "found_max": 6,               # the newest search answers of this call the call picture sees
    "found_pm_window_s": 180,     # the PM's lines of this many seconds before an answer go with it (criterion 3)
    "found_pm_lines": 4,
    "share_min": 0.6,             # a sentence without the claim's date states it with this share of its words
    "words_min": 2,
    "extra_tokens": 400,          # the call picture's max_tokens grow by this when "contested" is asked (review r2)
    "speaker_window_s": 20,       # the speaker comes from the transcript lines this close to the record's t (review r4)
    "model_rule": (
        "contested = a participant says something that contradicts one PREPARED FACT (a Sheet fact or a prepared "
        "answer), or the PM says the opposite of what the project search FOUND on this call (\"the templates are "
        "hardcoded\" against \"editable in the Admin Panel\"). A fact that says a problem was fixed, resolved or "
        "changed (often with a date: \"fixed on Dec 5\") is contradicted by a line saying that problem is still there, "
        "is the same today, still happens or came back (\"today in live it is the same\"), even when nobody repeats "
        "the fix. id = the id of the fact about the very problem the line is about (the incident, feature or number "
        "under discussion), never a fact that only shares a word such as \"fix\" or \"same\"; when no prepared fact is "
        "about it, return nothing; A<n> for a found answer. who = the speaker, t = the time of the line, what = that "
        "fact's own claim that no longer holds, as it was prepared, with its date when it has one, never with what "
        "was said against it (max 12 words, in {lang}), said = what was said against it (max 12 words), say = one "
        "honest sentence the PM can say now (in the call's language; for a PM-vs-search contest, the correction). "
        "Only a real contradiction of how things are or were, never a related topic, a question or a refinement, and "
        "never a participant disagreeing with a position, plan, estimate or scope the PM proposes (that is a "
        "negotiation, not a contradicted fact); a fact already contested stays as it is."),
}

# Only phrases that deny the claim itself ("the Dec 5 fix did not hold", "it is not fixed", "still the same"). Generic
# words ("no longer happens", "came back", "still has", "досі", "знову", "вже не") also appear in sentences that state
# the claim ("Fixed on Dec 5, the double charge no longer happens"), so they exempt nothing (review PB-251 r1).
ACK = re.compile(
    r"\bno longer\s+(?:holds?|true|valid|stands?|accurate|correct)\b|\b(?:did|does|do)\s?n[o']?t\s+(?:hold|work|stick)\b|"
    r"\bnot\s+(?:hold|holding|fixed|resolved)\b|\bstill\s+(?:the same|broken)\b|\bcontested\b|\bdisputed\b|"
    r"\bcontradict|\bне\s+(?:тримає|спрацюв|виправ)|\bоскарж|\bсуперечит", re.I)

_EN_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_UK_MONTHS = ["січ", "лют", "берез", "квіт", "трав", "черв", "лип", "серп", "верес", "жовт", "листоп", "груд"]
_MONTH = r"(?P<m>(?:jan|feb|mar|apr|may|jun|jul|aug|sept?|oct|nov|dec)[a-z]*\.?|(?:січ|лют|берез|квіт|трав|черв|лип|серп|верес|жовт|листоп|груд)\w*)"
_D1 = re.compile(r"\b(?P<d>\d{1,2})(?:st|nd|rd|th)?(?:\s+of)?\s+" + _MONTH, re.I)
_D2 = re.compile(r"\b" + _MONTH + r"\s+(?P<d>\d{1,2})(?:st|nd|rd|th)?\b", re.I)
_D3 = re.compile(r"\b(?P<d>\d{1,2})\.(?P<n>\d{1,2})(?:\.\d{2,4})?\b")
_D4 = re.compile(r"\b\d{4}-(?P<n>\d{2})-(?P<d>\d{2})\b")


def cfg(diet: Optional[dict]) -> dict:
    out = dict(DEFAULTS)
    out.update(((diet or {}).get("contested") or {}) if isinstance((diet or {}).get("contested"), dict) else {})
    return out


def _month(word: str) -> Optional[int]:
    w = word.lower().rstrip(".")
    for i, m in enumerate(_EN_MONTHS):
        if w.startswith(m):
            return i + 1
    for i, m in enumerate(_UK_MONTHS):
        if w.startswith(m):
            return i + 1
    return None


def dates(text: str) -> set:
    """The dates a text names, as "m<month>d<day>": "Dec 5", "December 5th", "5 грудня", "05.12", "2026-12-05"."""
    out = set()
    t = str(text or "")
    for rx in (_D1, _D2):
        for m in rx.finditer(t):
            mo, d = _month(m.group("m")), int(m.group("d"))
            if mo and 1 <= d <= 31:
                out.add("m{}d{}".format(mo, d))
    for rx in (_D3, _D4):
        for m in rx.finditer(t):
            d, mo = int(m.group("d")), int(m.group("n"))
            if 1 <= d <= 31 and 1 <= mo <= 12:
                out.add("m{}d{}".format(mo, d))
    return out


def _no_dates(text: str) -> str:
    t = str(text or "")
    for rx in (_D1, _D2, _D3, _D4):
        t = rx.sub(" ", t)
    return t


def words(text: str) -> set:
    """The content stems of a text without its dates (topic_gate.stems: function words out, one English ending off)."""
    return TG.stems(_no_dates(text))


def entry(raw: dict, fact_text: str, filter_on: bool = True) -> dict:
    """A contested fact as the engine keeps it: what the call picture returned plus the prepared text it points at."""
    what = " ".join(str(raw.get("what") or "").split())[:200]
    fact = " ".join(str(fact_text or "").split())[:400]
    if what and fact and unbound(what, fact):
        # review PB-251 r3 (08.12 replay, the 19:39 card): a claim in the fact's own script with no word of it is no
        # restatement of that fact; the prepared text itself is the claim
        what = ""
    claim = what or fact
    say = " ".join(str(raw.get("say") or "").split())[:300]
    return {"id": str(raw.get("id") or "").strip()[:80], "what": what, "fact": fact,
            "who": str(raw.get("who") or "")[:60], "t": str(raw.get("t") or "")[:8],
            "said": " ".join(str(raw.get("said") or "").split())[:200],
            "say": say.replace(chr(0x2014), "-"),
            # the claim's dates; a claim without one (the call picture wrote it in the tips language and left the date
            # out) takes the prepared text's (review PB-251 r1). Never both: the Sheet text names other dates too.
            # review r2 (08.12 replay): only a fact with one date lends it; with two ("Dec 5" and "Jan 4") the claim's
            # date is unknown and a Jan 4 sentence was cut
            # review r3: a claim that is the fact itself (no `what`, or an unbound one) has the date of one of its
            # sentences only, never all the Sheet text's dates
            "filter": bool(filter_on), "_dates": (dates(what) if what else set()) or _lent_date(claim, fact),
            # a sentence with the claim's date needs one word of the claim, the prepared text or the honest phrase (the
            # phrase is in the call's language, the Sheet in its own: "fixed December 5" against "виправлено 5 грудня")
            # the phrase's names ("Mike") are no word of the claim: "Mike paid on Dec 5" states another fact
            "_need": words(claim), "_all": words(claim + " " + fact) | words(_no_names(say))}


def _lent_date(claim: str, fact: str) -> set:
    """The date a claim without one takes from its prepared text: the one date of the fact's sentence that shares the
    most words with the claim. A sentence with two dates, or none shared, lends nothing (review r2: the Sheet entry
    of the 08.12 replay took both "Dec 5" and "Jan 4" and cut a Jan 4 sentence)."""
    cw = words(claim)
    best, score = set(), 0
    for p in re.split(r"(?<=[.!?…])\s+", str(fact or "")):
        n = len(words(p) & cw)
        if n > score:
            best, score = dates(p), n
    if not score:                       # nothing shared (the claim in the other language): a fact with one date only
        best = dates(fact)
    return best if len(best) == 1 else set()


_LATIN = re.compile(r"[a-z]", re.I)
_CYR = re.compile(r"[а-яіїєґё]", re.I)


def script(text: str) -> str:
    """"latin" or "cyrillic", by the letters most of the text is written in ("" without letters)."""
    t = _no_dates(text)
    la, cy = len(_LATIN.findall(t)), len(_CYR.findall(t))
    return "" if not (la or cy) else ("latin" if la >= cy else "cyrillic")


def unbound(what: str, fact: str) -> bool:
    """The claim and its prepared text are in one script and share no content word: the claim does not come from
    this fact (review PB-251 r3). A claim in the other script (an English claim of a Ukrainian Sheet) is never judged."""
    s = script(what)
    return bool(s) and s == script(fact) and bool(words(what)) and not (words(what) & words(fact))


def rebind(what: str, facts: Dict[str, str], c: Optional[dict] = None) -> Optional[str]:
    """The Sheet fact an unbound claim comes from: the one in its script that shares the most of its words (at least
    words_min and half of them; a shared date counts as one more). None when no fact is that close (review PB-251 r3,
    the 08.12 replay: the right Dec 5 claim came with the id of a Dec 7 fact)."""
    c = c or DEFAULTS
    cw, cd, s = words(what), dates(what), script(what)
    best, score = None, 0
    for fid, text in (facts or {}).items():
        if script(text) != s:
            continue
        n = len(cw & words(text))
        if n < max(int(c.get("words_min", 2)), 0.5 * len(cw)):
            continue
        n += 1 if cd & dates(text) else 0
        if n > score:
            best, score = fid, n
    return best


def _no_names(text: str) -> str:
    """The text without its capitalized words (names, the first word of a sentence)."""
    return " ".join(w for w in str(text or "").split() if not w[:1].isupper())


def restates(text: str, e: dict, share_min: float = 0.6, words_min: int = 2) -> bool:
    """The text states the contested claim as true: it names the claim's date and shares a word with it, or (no date)
    it has most of the claim's words. A text that says the claim does not hold (ACK) states nothing."""
    t = str(text or "")
    if not t.strip() or not e.get("filter", True) or ACK.search(t):
        return False
    tw = words(t)
    ds = e.get("_dates") or set()
    if ds and dates(t) & ds:
        allw = e.get("_all") or set()
        if tw & allw:
            return True
        # the claim, the Sheet and the honest phrase are all in the other script (a Ukrainian claim, an English tip):
        # no word can be shared, the claim's date alone states it (review PB-251 r1, the 08.12 replay)
        latin = any(_LATIN.search(w) for w in tw)
        return bool(tw) and not any(bool(_LATIN.search(w)) == latin for w in allw)
    # no date: at least words_min shared words, however short the claim. A one-word claim ("fixed on Dec 5" is
    # {fix}) is caught only with its date, never by "We need a fix for the export" (review PB-251 r2)
    need = e.get("_need") or set()
    shared = tw & need
    return bool(need) and len(shared) >= words_min and len(shared) >= share_min * len(need)


def restates_any(text: str, entries: Iterable[dict], c: Optional[dict] = None) -> Optional[dict]:
    c = c or DEFAULTS
    for e in entries:
        if restates(text, e, float(c.get("share_min", 0.6)), int(c.get("words_min", 2))):
            return e
    return None


def same_claim(new: dict, entries: Iterable[dict], c: Optional[dict] = None) -> Optional[dict]:
    """The entry that already holds the claim of `new` (two Sheet ids or two found answers that say the same thing);
    a PM-vs-search entry counts too (its filter is off, the claim is the same). Only the claim is compared, never the
    whole Sheet text: its other sentences share a date with unrelated facts (review PB-251 r2)."""
    c = c or DEFAULTS
    claim = new.get("what") or new.get("fact") or ""
    if not claim.strip():
        return None
    for e in entries:
        if twin_text(claim, e, c) or twin_text(e.get("what") or e.get("fact") or "", new, c):
            return e
    return None


def twin_text(text: str, e: dict, c: Optional[dict] = None) -> bool:
    """For deduplication only, stricter than `restates`: the claim's date (when it has one) AND most of the claim's
    words. "Export bug fixed on Dec 5" is no twin of "card issue fixed on Dec 5" (review PB-251 r2)."""
    c = c or DEFAULTS
    t = str(text or "")
    need = e.get("_need") or set()
    if not t.strip() or not need or ACK.search(t):
        return False
    ds = e.get("_dates") or set()
    if ds and not (dates(t) & ds):
        return False
    shared = words(t) & need
    return len(shared) >= max(1 if ds else int(c.get("words_min", 2)), float(c.get("share_min", 0.6)) * len(need))


def twin_sentence(text: str, e: dict, c: Optional[dict] = None) -> bool:
    """A Sheet fact one of whose sentences is a twin of the claim."""
    return any(twin_text(p, e, c) for p in SENT.split(str(text or "")) if p.strip())


def _item_text(x) -> str:
    if isinstance(x, dict):
        return " ".join(str(x.get(k) or "") for k in ("text", "full", "what", "fact"))
    return str(x)


SENT = re.compile(r"(?<=[.!?…])\s+")


def _cut(text: str, entries: List[dict], c: dict) -> Tuple[str, int]:
    parts = [p for p in SENT.split(str(text or "")) if p.strip()]
    keep = [p for p in parts if not restates_any(p, entries, c)]
    return " ".join(keep).strip(), len(parts) - len(keep)


def scrub(obj: dict, entries: List[dict], c: Optional[dict] = None) -> int:
    """Takes out of a tip, answer, card or risk (in place) the items and the sentences of its phrase, detail and
    details that state a contested claim. Returns how many were taken out; the gist is never changed here (a card
    whose gist states the claim is dropped by its path)."""
    c = c or DEFAULTS
    live = [e for e in entries if e.get("filter", True)]
    if not live or not isinstance(obj, dict) or obj.get("trigger") == "contested_fact":
        return 0
    n = 0
    for k in ("items", "facts"):
        v = obj.get(k)
        if isinstance(v, list):
            keep = [x for x in v if not restates_any(_item_text(x), live, c)]
            n += len(v) - len(keep)
            if len(keep) != len(v):
                obj[k] = keep
    for k in ("phrase", "detail", "details", "say", "short"):
        v = obj.get(k)
        if isinstance(v, str) and v.strip():
            new, cut = _cut(v, live, c)
            if cut:
                n += cut
                if new:
                    obj[k] = new
                else:
                    obj.pop(k, None)
    return n


def empty(obj: dict) -> bool:
    """Nothing of its own left to show beside the gist: no phrase, no detail, no items."""
    return not any(obj.get(k) for k in ("phrase", "detail", "details", "items", "facts", "say", "short"))


def _cut_lines(text: str, entries: List[dict], c: dict) -> Tuple[str, int]:
    """_cut line by line: a passage keeps its lines (a Sheet block, a table row) and loses only the sentences that
    state a contested claim."""
    out, n = [], 0
    for ln in str(text or "").split("\n"):
        new, cut = _cut(ln, entries, c) if ln.strip() else (ln, 0)
        n += cut
        if new.strip() or not cut:
            out.append(new if cut else ln)
    return "\n".join(out), n


def drop_snippets(snips: List[dict], entries: List[dict], c: Optional[dict] = None) -> List[dict]:
    """The search passages without a contested claim: the passage that is a contested Sheet fact itself (its exact
    text) goes, and every other passage loses the sentences that restate it (the same claim in the agenda block or in
    a note); a passage with nothing left goes too (review PB-251 r1)."""
    c = c or DEFAULTS
    live = [e for e in entries if e.get("filter", True)]
    if not live:
        return snips
    facts = [" ".join(e["fact"].lower().split()) for e in live if len(e.get("fact") or "") >= 12]
    out = []
    for s in snips:
        text = str(s.get("text") or "")
        flat = " ".join(text.lower().split())
        if any(f in flat for f in facts):
            continue
        new, cut = _cut_lines(text, live, c)
        if not cut:
            out.append(s)
        elif new.strip():
            out.append(dict(s, text=new))
    return out


HONEST_HEADS = ("Підготовлене вже не тримається: ", "The prepared answer no longer holds: ")


def is_honest(gist: str) -> bool:
    """r6: a gist honest_gist wrote (no search answer of its own: never in the found pool, so it is never contested)."""
    return any(h in str(gist or "") for h in HONEST_HEADS)


def honest_gist(obj: dict, entries: List[dict], uk: bool, c: Optional[dict] = None) -> Optional[dict]:
    """An answer the PM asked for (HELP NOW, a typed question, its search) is never dropped: its gist loses the
    sentences that state a contested claim, and a gist with nothing left says the prepared version does not hold
    (the card's line), with the honest phrase when the answer's own phrase is missing or states the claim. Returns the entry it
    matched, or None when the gist states no contested claim (review PB-251 r1)."""
    c = c or DEFAULTS
    live = [e for e in entries if e.get("filter", True)]
    gist = str(obj.get("gist") or "")
    if not live or not gist.strip() or obj.get("trigger") == "contested_fact":
        return None
    hit = restates_any(gist, live, c)
    if hit is None:
        return None
    lead = re.match(r"^[^\w\"'(]*", gist).group(0)        # the gist's emoji ("🆘 ", "🔎 "): kept
    new, _ = _cut(gist[len(lead):], live, c)
    if not new.strip() or restates_any(new, live, c):
        head = HONEST_HEADS[0] if uk else HONEST_HEADS[1]
        new = head + (hit.get("what") or hit.get("fact") or "")
        phrase = str(obj.get("phrase") or "")
        if hit.get("say") and (not phrase.strip() or restates_any(phrase, live, c)):
            obj["phrase"] = hit["say"]
    obj["gist"] = (lead + new)[:200]
    return hit


def state_rows(entries: List[dict]) -> List[dict]:
    """What a tip request is told (STATE.contested): the claim, who contradicted it and what they said."""
    return [{k: v for k, v in (("claim", e.get("what") or e.get("fact")), ("who", e.get("who")), ("said", e.get("said")))
             if v} for e in entries if e.get("filter", True)][-6:]


STATE_RULE = ("\nSTATE.contested are prepared facts someone on this call contradicted: never state one as true or build "
              "a tip, risk or answer on it; when the topic comes back, say the prepared version does not hold.")


def card(e: dict, uid: str, t: str, uk: bool, pm_vs_search: bool = False) -> dict:
    """The one tip shown at once for a contested fact (an ordinary tip of the window, orange, never red)."""
    what = e.get("what") or e.get("fact") or ""
    if pm_vs_search:
        head = "⚠️ Пошук знайшов інше: " if uk else "⚠️ The search found otherwise: "
    else:
        head = "⚠️ Підготовлене вже не тримається: " if uk else "⚠️ The prepared answer no longer holds: "
    out = {"schema_version": 1, "engine": "app", "kind": "tip", "level": "orange", "trigger": "contested_fact",
           "uid": uid, "t": t, "at": t, "src": e.get("t") or t, "gist": (head + what)[:200], "topic": what[:80],
           # all a later part needs to rebuild the same entry (Engine.seed_from_tips)
           "contested": {"id": e.get("id", ""), "what": e.get("what", ""), "fact": e.get("fact", ""),
                         "who": e.get("who", ""), "t": e.get("t", ""), "said": e.get("said", ""), "say": e.get("say", ""),
                         "filter": bool(e.get("filter", True))}}
    if e.get("say"):
        out["phrase"] = e["say"]
    if e.get("said"):
        out["items"] = [("{}: {}".format(e["who"], e["said"]) if e.get("who") else e["said"])[:200]]
    if e.get("who"):
        out["who"] = e["who"]
    return out


def found_key(answer: dict) -> str:
    """A found answer's id kept for the call: "A:" + a checksum of its text (A<n> restarts at A1 in part 2)."""
    text = " ".join(str((answer or {}).get("gist") or "").lower().split())
    return "A:{}".format(zlib.crc32(text.encode("utf-8")) % 100000000)


def found_block(answers: List[dict], pm_lines: Dict[int, List[str]]) -> str:
    """FOUND BY THE PROJECT SEARCH ON THIS CALL: A<n> | found at | what it says, and the PM's lines just before it."""
    rows = []
    for i, a in answers:
        rows.append("A{} | {} | {}".format(i, a.get("at") or a.get("t") or "", " ".join(str(a.get("gist") or "").split())[:200]))
        for ln in pm_lines.get(i) or []:
            rows.append("    the PM said before it: " + ln[:240])
    return "\n".join(rows)

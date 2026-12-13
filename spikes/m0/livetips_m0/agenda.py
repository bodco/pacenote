"""Agenda as a contract (Pacenote 0.8, idea 02; rules/agenda.yaml): the items come from the brief's checklist."""
import json
import re
from pathlib import Path
from typing import List, Optional, Tuple

IDENTITY = re.compile(r"<!--\s*agenda:([a-zA-Z0-9_-]{1,80})\s*-->")

CHECK = re.compile(r"^\s*[-*]\s+\[( |x|X)\]\s+(.+?)\s*$")


# 2026-11-02 (owner, a client monthly review): "RAIL: walk the open items below" became an agenda item that pointed elsewhere.
POINTER = re.compile(r"\b(below|above)\b|\b(нижче|вище)\b", re.I | re.U)
OBTAIN = re.compile(r"(decisions? (and results )?to obtain|results? to get|рішення(?: і результати)?,? які треба отримати|треба отримати)\s*:?",
                    re.I | re.U)


POINT_ID = re.compile(r"<!--\s*agenda:[a-zA-Z0-9_-]{1,80}\.\d{1,3}\s*-->")


def _indent(ln: str) -> int:
    return len(ln.expandtabs(4)) - len(ln.expandtabs(4).lstrip())


def _clean(raw: str) -> str:
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", POINT_ID.sub("", IDENTITY.sub("", raw)))
    return re.sub(r"[*_`]+", "", t).strip()


def _parse(text: str, max_items: int) -> list:
    """PB-253-B: (item, ticked, points, marker id); a check line indented deeper than the item above it is a point of
    that item ("  - [ ] point <!-- agenda:ID.k -->"), not an item; an evenly indented checklist keeps every line an
    item; a heading ends the item above."""
    out, base = [], None
    for ln in (text or "").splitlines():
        if ln.lstrip().startswith("#"):
            base = None
            continue
        m = CHECK.match(ln)
        if not m:
            continue
        t, ticked = _clean(m.group(2)), m.group(1) != " "
        if base is not None and _indent(ln) > base:
            if out and out[-1] and t:
                out[-1][2].append((t, ticked))
            continue
        base = _indent(ln)
        if not t or (POINTER.search(t) and len(t.split()) <= 8):
            out.append(None)              # a skipped line still owns its sub-lines (dropped below)
            continue
        if len([x for x in out if x]) >= max_items:
            break
        marker = IDENTITY.search(ln)
        out.append((t, ticked, [], marker.group(1) if marker else ""))
    return [x for x in out if x]


def full_items(text: str, max_items: int = 20) -> List[Tuple[str, bool]]:
    """(full item text, already ticked) for each checklist line of the brief, in order; markdown and links
    removed; a line that only points to another part of the brief ("walk the open items below") is skipped;
    PB-253-B: an indented sub-line is a point of the item above (points()), never an item."""
    return [(t, d) for t, d, _, _ in _parse(text, max_items)]


def points(text: str, max_items: int = 20) -> List[List[Tuple[str, bool]]]:
    """PB-253-B: per item of full_items, its points (text, ticked) from the indented sub-lines; [] for a plain item."""
    return [p for _, _, p, _ in _parse(text, max_items)]


def _norm(t: str) -> List[str]:
    return re.sub(r"[^\w]+", " ", str(t or "").casefold(), flags=re.U).split()


def call_words(lines: List[str]) -> List[str]:
    """The call's words normalised once, for many quote_found lookups."""
    return [w for ln in lines for w in _norm(ln)]


# review PB-253-B r1: a word that flips the outcome; a close match may never drop, add or change one
NEGATION = {"not", "no", "never", "t", "nt", "cannot", "don", "doesn", "didn", "won", "isn", "aren", "wasn", "weren",
            "shouldn", "wouldn", "couldn", "cant", "wont", "dont", "isnt", "didnt", "doesnt",
            "без", "не", "ні", "ніколи", "нема", "немає",
            "one", "two", "six", "ten", "all", "any", "few", "half", "none"}   # short amounts change the outcome too
# review PB-253-B r2: negations only (no amounts), checked in the 2 words before a quote found in the call
PURE_NEG = NEGATION - {"one", "two", "six", "ten", "all", "any", "few", "half"}


def _key_word(w: str) -> bool:
    return w in NEGATION or w in scope_words(w) or any(c.isdigit() for c in w)


def _close(q: List[str], cand: List[str], slack: int) -> bool:
    """Word level: extra short filler words in the call (3 letters or fewer, at most slack in all) and spelling
    variants (same first 3 letters); a word of the quote is never missing, a negation, a number or a time word never
    differs."""
    import difflib
    extra = 0
    for op, a1, a2, b1, b2 in difflib.SequenceMatcher(None, q, cand, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        qa, cb = q[a1:a2], cand[b1:b2]
        if any(_key_word(w) for w in qa + cb):
            return False
        if op == "replace":               # only a spelling variant (plan / plans), never another word (able / unable)
            if len(qa) == len(cb) and all(x[:3] == y[:3] and difflib.SequenceMatcher(None, x, y).ratio() >= 0.8
                                          for x, y in zip(qa, cb)):
                continue
            return False
        if qa or any(len(w) > 3 for w in cb):
            return False                  # a word of the quote is missing ("monday", "in"), or an extra word carries meaning
        extra += len(cb)
        if extra > slack:
            return False
    return True


def quote_found(quote: str, lines: List[str], min_words: int = 3, words: Optional[List[str]] = None) -> bool:
    """PB-253-B: the model's quote of an item's outcome is in the call: a normalised substring of the call's words,
    or a close match at word level (_close); a quote shorter than min_words is no evidence. words: call_words(lines)."""
    q = _norm(quote)
    if len(q) < min_words:
        return False
    words = call_words(lines) if words is None else words
    if not words:
        return False
    n = len(q)
    if q[0] not in PURE_NEG:      # review PB-253-B r2: "approved the budget" in "we have not approved the budget"
        def negated(s):
            return any(w in PURE_NEG for w in words[max(0, s - 2):s])
    else:
        def negated(s):
            return False
    if any(words[s] == q[0] and words[s:s + n] == q and not negated(s) for s in range(len(words) - n + 1)):
        return True
    slack = max(1, round(0.15 * n))
    qset, tried = set(q), 0
    for s in range(len(words)):
        if words[s] not in qset or negated(s):
            continue
        for w in range(max(1, n - slack), n + slack + 1):
            cand = words[s:s + w]
            if len(cand) < w or len(qset.intersection(cand)) < len(qset) - slack:
                continue
            if _close(q, cand, slack):
                return True
        tried += 1
        if tried > 20000:
            break
    return False


def shorten(t: str, max_chars: int = 60) -> str:
    return t if len(t) <= max_chars else t[: max_chars - 1].rstrip() + "…"


def from_brief(text: str, max_items: int = 20, max_chars: int = 60) -> List[Tuple[str, bool]]:
    """(item, already ticked) for each checklist line of the brief, in order; long items shortened for the strip
    (the full text is full_items, shown on a click and given to the model)."""
    return [(shorten(t, max_chars), d) for t, d in full_items(text, max_items)]


def to_obtain(text: str, max_chars: int = 700) -> str:
    """The brief's "Decisions to obtain" / "Рішення і результати, які треба отримати" text (one line or paragraph), or ""."""
    for ln in (text or "").splitlines():
        m = OBTAIN.search(ln)
        if m:
            rest = re.sub(r"[*_`]+", "", ln[m.end():]).strip(" :-")
            if rest:
                return rest[:max_chars]
    return ""


def states(items: List[Tuple[str, bool]], done: set, now: int, manual: dict, raised: Optional[set] = None) -> List[str]:
    """todo / now / raised / done / skip per item; the PM's state (manual, by index; skip only from the PM) wins, then
    done, then the model's now. 0.9.7 (owner, call of 11.11: all 11 items "not raised" although all were discussed):
    an item that was "now" and is not decided is "raised", not "todo"."""
    out = []
    raised = raised or set()
    for i, (_, ticked) in enumerate(items):
        s = "done" if (ticked or i in done) else ("now" if i == now else ("raised" if i in raised else "todo"))
        out.append(manual.get(i, s))
    if out.count("now") > 1:                      # at most one item is "now": the PM's choice, else the first
        keep = next((i for i, s in manual.items() if s == "now"), out.index("now"))
        out = [("todo" if (s == "now" and i != keep) else s) for i, s in enumerate(out)]
    return out


def last_from_tips(path: Path) -> Optional[List[dict]]:
    """The last agenda strip in a call's tips file: [{"text", "done", "cur", "state"?}]."""
    if not path or not Path(path).exists():
        return None
    last = None
    for ln in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        if '"agenda"' not in ln:
            continue
        try:
            o = json.loads(ln)
        except ValueError:
            continue
        if o.get("kind") == "agenda" and isinstance(o.get("items"), list):
            last = o["items"]
    return last


def status_label(it: dict, uk: bool) -> str:
    st = it.get("state") or ("done" if it.get("done") else ("now" if it.get("cur") else "todo"))
    if st == "done":
        return "обговорено" if uk else "discussed"
    if st == "skip":
        return "пропущено" if uk else "skipped"
    if st in ("now", "raised"):
        return "піднято" if uk else "raised"
    return "не піднято" if uk else "not raised"


# Conservative legacy matching: no model call on the live path. Ambiguity stays open.
def identity_words(text: str) -> set:
    return set(re.findall(r"[\w-]+", text.casefold())) - {
        "the", "a", "an", "please", "discuss", "review", "confirm", "check",
        "and", "of", "for", "to", "is", "what", "status", "оновити", "перевірити"}


def scope_words(text: str) -> set:
    guards = {"not", "no", "before", "after", "today", "tomorrow", "yesterday",
              "не", "без", "до", "після", "сьогодні", "завтра", "вчора"}
    return {w for w in identity_words(text) if w in guards or any(c.isdigit() for c in w)}


def same_question(left: str, right: str) -> bool:
    a, b = identity_words(left), identity_words(right)
    # Legacy matching allows harmless wording/order changes, not a different owner or scope.
    return len(a & b) >= 3 and a == b and scope_words(left) == scope_words(right)


def reconcile(previous: list, texts: list) -> dict:
    """Unambiguous one-to-one legacy matches only; duplicate/split/merge candidates stay open."""
    candidates = [[i for i, old in enumerate(previous)
                   if old.get("full", old["text"]) == text or same_question(old.get("full", old["text"]), text)]
                  for text in texts]
    uses = [i for group in candidates for i in group]
    return {j: previous[group[0]] for j, group in enumerate(candidates)
            if len(group) == 1 and uses.count(group[0]) == 1}


def marked_ids(brief: str, texts: list) -> list:
    """IDs accompany checklist lines, never visible text. Duplicate IDs are not trusted."""
    pairs = [(t, identity) for t, _, _, identity in _parse(brief, 10 ** 6)]   # PB-253-B: points have no item ID
    ids = [identity for _, identity in pairs]
    return [identity if identity and ids.count(identity) == 1 else "" for _, identity in pairs][:len(texts)]


def match_identities(previous: list, brief: str, full: list) -> dict:
    matches = reconcile(previous, [t for t, _ in full])
    by_id = {x["id"]: x for x in previous}
    for i, identity in enumerate(marked_ids(brief, full)):
        if identity in by_id and scope_words(by_id[identity].get("full", by_id[identity]["text"])) == scope_words(full[i][0]):
            matches[i] = by_id[identity]
    used = [x["id"] for x in matches.values()]
    return {i: x for i, x in matches.items() if used.count(x["id"]) == 1}


def assign_ids(matches: dict, count: int) -> list:
    import uuid
    return [matches[i]["id"] if i in matches else "q_" + uuid.uuid4().hex[:16] for i in range(count)]

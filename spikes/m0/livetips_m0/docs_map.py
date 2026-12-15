"""PB-193 T2: the docs map for Help > Ask about Pacenote (spec docs/specs/PB-193-ask-reasons-over-docs.md, section 3).

A short, deterministic table of contents of the English guide (docs/en/live-tips.md) and the help cards
(rules/help_cards.yaml) that the model reads in step 1 to pick what to read in step 2. Pure code: no model, no network,
built from the two files and cached until one of them changes.

- Ids are short and positional, resolved by code (the model never types an anchor): `s<N>` the Nth heading of the guide,
  `s<N>.<k>` the kth part of heading N, `c<N>` the Nth help card. Nothing outside one run stores an id.
- A heading over PART_SPLIT characters is cut into parts at line level (never inside a code fence); the heading itself
  is then `pickable: false` and only its parts can be picked. Parts of one heading concatenate back to its exact text.
- Anchors come from `docs_ask.split_docs` and `docs_ask.github_slug` (imported, never copied, so they cannot drift).
  `docs_map` imports `docs_ask` at the top; `docs_ask` may import `docs_map` only lazily, inside a function.
- The UK link: the UK guide has the same headings in the same order, so an English anchor maps to the Ukrainian one by
  heading index (`uk_anchor`); when the counts differ the English anchor is kept (`uk_aligned` is False).
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from . import docs_ask

PART_SPLIT = 6000          # a heading with more text than this is cut into parts
PART_TARGET = 4500         # a part is collected up to this size, then ends at the next good boundary
PART_CAP = int(PART_TARGET * 1.3)   # no boundary within this size: back to the last boundary, else next line break
PART_MIN = PART_TARGET // 3         # a part cut back to an earlier boundary keeps at least this much
MAP_MAX_CHARS = 24000      # the map text for the model never exceeds this (a test fails first)
MAX_SECTIONS = 10          # ids step 1 may name (used from T3a on)
EMBED_MODEL = "bge-m3"     # the name that goes into the cache key of the semantic vectors (section 8)
LABEL_CHARS = 50

_FENCE = re.compile(r"^\s*(```+|~~~+)")
_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
# a bold bullet (`- **`), a bold numbered item (`12. **`, `3) **`) or a bold paragraph lead-in
_LEAD_IN = re.compile(r"^\s*(?:(?:[-*+]|\d+[.)])\s+)?\*\*")
_BOLD = re.compile(r"\*\*(.+?)\*\*")
_ITEM_CONT = re.compile(r"^\s+\*\*")   # `   **Lead.**` inside a numbered or bulleted item
_SENTENCE = re.compile(r".*?[.!?…][\"')\]]*(?:\s+|$)", re.S)


@dataclass
class DocsMap:
    entries: List[dict]
    texts: Dict[str, str]
    text: str                       # the map as the model reads it
    key: str                        # sha256(guide text + cards file + embedding model name)
    missing: List[str] = field(default_factory=list)      # "guide", "cards"
    stats: dict = field(default_factory=dict)
    _by_id: Dict[str, dict] = field(default_factory=dict, repr=False)

    def get(self, ident: str) -> Optional[dict]:
        return self._by_id.get(ident)

    def text_of(self, ident: str) -> str:
        """The guide text of a heading or part (a card has none here: its JSON line is `docs_ask._card_json`)."""
        return self.texts.get(ident, "")


# ---------------------------------------------------------------- parts

def _units(text: str) -> List[tuple]:
    """(chunk, can_cut_before, boundary_before) for every line; a line longer than PART_CAP outside a code fence is
    pre-cut at sentence ends. A cut is allowed only when no code fence is open before the chunk."""
    out = []
    fence = None
    prev_blank = False
    for line in text.splitlines(keepends=True):
        m = _FENCE.match(line)
        open_before = fence is not None
        if m:
            tok = m.group(1)[0]
            fence = None if fence == tok else (fence or tok)
        # an indented bold lead-in without a bullet or number continues the list item above it: not a boundary
        boundary = prev_blank or (bool(_LEAD_IN.match(line)) and not _ITEM_CONT.match(line))
        chunks = _sentence_chunks(line) if (len(line) > PART_CAP and not open_before and not m) else [line]
        for k, c in enumerate(chunks):
            out.append((c, not open_before, boundary if k == 0 else False))
        prev_blank = not line.strip()
    return out


def _sentence_chunks(line: str) -> List[str]:
    """A very long line cut at sentence ends into chunks of about PART_TARGET (never shorter than a sentence; a
    sentence that alone passes the cap is cut at a space, then hard)."""
    sentences = [m.group(0) for m in _SENTENCE.finditer(line)]
    if "".join(sentences) != line:
        sentences.append(line[len("".join(sentences)):])
    pieces = []
    for s in sentences:
        while len(s) > PART_CAP:
            cut = s.rfind(" ", 0, PART_CAP)
            cut = cut + 1 if cut > 0 else PART_CAP
            pieces.append(s[:cut])
            s = s[cut:]
        if s:
            pieces.append(s)
    chunks, cur = [], ""
    for s in pieces:
        if cur and len(cur) + len(s) > PART_TARGET:
            chunks.append(cur)
            cur = ""
        cur += s
    if cur:
        chunks.append(cur)
    return chunks


def split_parts(text: str) -> List[str]:
    """Cut the text of one heading into parts at line level. After PART_TARGET characters a part ends before the next
    blank-line boundary or bold lead-in. With none before PART_CAP, it ends at the last such boundary already passed
    (when that leaves at least PART_MIN characters), else at the next line break. Never inside a code fence.
    `"".join(parts) == text`."""
    parts: List[str] = []
    cur: List[tuple] = []           # (chunk, can_cut, boundary)
    size = 0
    for unit in _units(text):
        chunk, can_cut, boundary = unit
        if cur and can_cut and size >= PART_TARGET and boundary:
            parts.append("".join(c for c, _, _ in cur))
            cur, size = [], 0
        elif cur and can_cut and size + len(chunk) > PART_CAP:
            back, run = 0, 0
            for i, (c, cc, b) in enumerate(cur):
                if i and cc and b and run >= PART_MIN:
                    back = i
                run += len(c)
            if back:
                parts.append("".join(c for c, _, _ in cur[:back]))
                cur = cur[back:]
            else:
                parts.append("".join(c for c, _, _ in cur))
                cur = []
            size = sum(len(c) for c, _, _ in cur)
            if cur and size + len(chunk) > PART_CAP:      # the carried lines and this chunk still pass the cap
                parts.append("".join(c for c, _, _ in cur))
                cur, size = [], 0
        cur.append(unit)
        size += len(chunk)
    if cur:
        tail = "".join(c for c, _, _ in cur)
        if parts and len(tail) < PART_TARGET // 5 and len(parts[-1]) + len(tail) <= PART_CAP:
            parts[-1] += tail
        else:
            parts.append(tail)
    return parts


def _plain(s: str) -> str:
    """Text without markdown markup, one line."""
    s = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"[`*_~>#|]", "", s)
    return re.sub(r"\s+", " ", s).strip()


def _label(part: str, fallback: str) -> str:
    """What the model reads to choose a part: its first bold lead-in; with none, its first LABEL_CHARS characters
    without markup plus the first bold phrase further down, if any."""
    lines = part.splitlines()
    for line in lines:
        if _LEAD_IN.match(line):
            m = _BOLD.search(line)
            if m and _plain(m.group(1)):
                return _plain(m.group(1)).rstrip(".:;,")
            break
    flat = _plain(part)
    head = flat[:LABEL_CHARS].strip()
    late = ""
    m = _BOLD.search(part)
    if m and _plain(m.group(1)):
        late = _plain(m.group(1)).rstrip(".:;,")
        if late and late in head:
            late = ""
    label = (head + (" / " + late if late else "")).strip()
    return label or fallback


# ---------------------------------------------------------------- the map

def _levels(markdown: str) -> List[int]:
    """Heading levels in document order, found like `split_docs` finds headings (outside code fences)."""
    out, fence = [], None
    for line in markdown.splitlines():
        m = _FENCE.match(line)
        if m:
            tok = m.group(1)[0]
            fence = None if fence == tok else (fence or tok)
            continue
        h = None if fence else _HEADING.match(line)
        if h:
            out.append(len(h.group(1)))
    return out


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def map_key(guide_text: str, cards_text: str, embed_model: str = EMBED_MODEL) -> str:
    h = hashlib.sha256()
    for piece in (guide_text, cards_text, embed_model):
        h.update(hashlib.sha256(piece.encode("utf-8")).digest())
    return h.hexdigest()


def _entry_line(e: dict, words: bool, second: bool, label: bool, parts_of: Dict[str, List[str]]) -> str:
    if e["kind"] == "card":
        line = "{} | {} | {}".format(e["id"], e["chars"], e["title"])
        w = e["words"] if second else e["words"][:1]
        text = " / ".join(", ".join(x) for x in w if x)
        return line + (" | " + text if words and text else "")
    if e["kind"] == "part":
        return "{} | {}".format(e["id"], e["chars"]) + (" | " + e["label"] if label else "")
    line = "{} | {} | {}".format(e["id"], e["chars"], e["title"])
    kids = parts_of.get(e["id"])
    return line + (" | parts: {}-{}".format(kids[0], kids[-1]) if kids else "")


def render_map(entries: List[dict], trim: int = 0, drop_labels: int = 0) -> str:
    """The map text, one line per entry: `id | chars | title or label`. trim 0: all; trim 1: card words of the second
    language dropped; trim 2 (with drop_labels = N): the part labels of the N smallest headings dropped as well."""
    parts_of: Dict[str, List[str]] = {}
    for e in entries:
        if e["kind"] == "part":
            parts_of.setdefault(e["parent"], []).append(e["id"])
    size = {e["id"]: e["chars"] for e in entries if e["kind"] == "guide"}
    dropped = set(sorted(parts_of, key=lambda h: (size.get(h, 0), int(h[1:])))[:drop_labels]) if trim >= 2 else set()
    lines = [_entry_line(e, True, trim < 1, not (e["kind"] == "part" and e["parent"] in dropped), parts_of)
             for e in entries]
    return "\n".join(lines)


def build_map(repo_root=None, embed_model: str = EMBED_MODEL) -> DocsMap:
    """The map of the English guide and the help cards under `repo_root` (default: the repo of docs_ask). A missing
    guide gives a cards-only map with `missing: ["guide"]`; missing cards `["cards"]`."""
    root = Path(repo_root) if repo_root is not None else docs_ask.REPO_ROOT
    guide_text = _read(root / docs_ask.DOCS_FILE.format(lang="en"))
    cards_text = _read(root / docs_ask.CARDS_FILE)
    pieces = docs_ask.split_docs(guide_text) if guide_text else []
    cards = docs_ask.load_cards(root, "en")
    cards_uk = {c["id"]: c for c in docs_ask.load_cards(root, "uk")}
    missing = (["guide"] if not pieces else []) + (["cards"] if not cards else [])

    levels = _levels(guide_text)
    if len(levels) != len(pieces):
        levels = [1] * len(pieces)
    entries: List[dict] = []
    texts: Dict[str, str] = {}
    stack: List[tuple] = []                       # (level, id, title)
    for n, p in enumerate(pieces, 1):
        gid, level = "s{}".format(n), levels[n - 1]
        while stack and stack[-1][0] >= level:
            stack.pop()
        parent = stack[-1][1] if stack else None
        path = " > ".join([t for _, _, t in stack] + [p["title"]])
        stack.append((level, gid, p["title"]))
        large = len(p["text"]) > PART_SPLIT
        entries.append({"id": gid, "kind": "guide", "title": p["title"], "anchor": p["anchor"], "path": path,
                        "chars": len(p["text"]), "level": level, "parent": parent, "label": p["title"],
                        "pickable": not large})
        texts[gid] = p["text"]
        if large:
            for k, part in enumerate(split_parts(p["text"]), 1):
                pid = "{}.{}".format(gid, k)
                entries.append({"id": pid, "kind": "part", "title": p["title"], "anchor": p["anchor"],
                                "path": path, "chars": len(part), "level": level, "parent": gid,
                                "label": _label(part, "{} part {}".format(p["title"], k)), "pickable": True})
                texts[pid] = part
    for n, c in enumerate(cards, 1):
        u = cards_uk.get(c["id"], {})
        entries.append({"id": "c{}".format(n), "kind": "card", "card_id": c["id"], "title": c["title"],
                        "anchor": c["anchor"], "path": c["title"], "chars": len(docs_ask._card_json(c)),
                        "level": 0, "parent": None, "label": c["title"], "pickable": True,
                        "words": [c["words"], u.get("words", [])]})

    trimmed, text = 0, render_map(entries)
    if len(text) > MAP_MAX_CHARS:
        trimmed, text = 1, render_map(entries, trim=1)
    if len(text) > MAP_MAX_CHARS:
        n_heads = len({e["parent"] for e in entries if e["kind"] == "part"})
        trimmed = 2
        for n in range(1, n_heads + 1):
            text = render_map(entries, trim=2, drop_labels=n)
            if len(text) <= MAP_MAX_CHARS:
                break
    stats = {"headings": len(pieces), "parts": sum(1 for e in entries if e["kind"] == "part"), "cards": len(cards),
             "trimmed": trimmed, "map_chars": len(text),
             "largest_part": max([e["chars"] for e in entries if e["kind"] == "part"] or [0])}
    return DocsMap(entries=entries, texts=texts, text=text, key=map_key(guide_text, cards_text, embed_model),
                   missing=missing, stats=stats, _by_id={e["id"]: e for e in entries})


# ---------------------------------------------------------------- references and links

def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


_CACHE: Dict[str, tuple] = {}


def _cached(root: Path) -> DocsMap:
    """One map per (repo root, files as they are now); the map is rebuilt when a file changes."""
    sig = []
    for rel in (docs_ask.DOCS_FILE.format(lang="en"), docs_ask.CARDS_FILE):
        try:
            st = (root / rel).stat()
            sig.append((st.st_mtime_ns, st.st_size))
        except OSError:
            sig.append(None)
    k = str(root)
    hit = _CACHE.get(k)
    if hit and hit[0] == sig:
        return hit[1]
    m = build_map(root)
    _CACHE[k] = (sig, m)
    return m


def _card_text(c: dict, u: dict) -> str:
    return _norm(" ".join([c["title"], c["what"], c["how"], c["where"], c["limits"], " ".join(c["words"]),
                           " ".join(u.get("words", []))]))


def resolve_ref(anchor: str, phrase: str = "", repo_root=None) -> Optional[str]:
    """The map id for a reference: a heading anchor of docs/en/live-tips.md or a help card id, plus a phrase that
    must occur in it (whitespace collapsed). A heading with parts gives the first part that holds the phrase (with no
    phrase, the heading id). None when the anchor is unknown or the phrase is absent."""
    root = Path(repo_root) if repo_root is not None else docs_ask.REPO_ROOT
    m = _cached(root)
    want = _norm(phrase)
    for e in m.entries:
        if e["kind"] == "guide" and e["anchor"] == anchor:
            if e["pickable"]:
                return e["id"] if not want or want in _norm(m.text_of(e["id"]) + " " + e["title"]) else None
            if not want:
                return e["id"]
            for part in m.entries:
                if part["kind"] == "part" and part["parent"] == e["id"] and want in _norm(m.text_of(part["id"])):
                    return part["id"]
            return None
    for e in m.entries:
        if e["kind"] == "card" and e["card_id"] == anchor:
            if not want:
                return e["id"]
            c = next((c for c in docs_ask.load_cards(root, "en") if c["id"] == anchor), None)
            u = next((c for c in docs_ask.load_cards(root, "uk") if c["id"] == anchor), {})
            return e["id"] if c and want in _card_text(c, u) else None
    return None


_UK_CACHE: Dict[str, tuple] = {}


def uk_mapping(repo_root=None) -> Optional[Dict[str, str]]:
    """EN anchor -> UK anchor by heading index, or None when the UK guide is missing or has another heading count.
    Cached per repo root until either guide file changes. The dict is shared: callers must not change it."""
    root = Path(repo_root) if repo_root is not None else docs_ask.REPO_ROOT
    sig = []
    for lang in ("en", "uk"):
        try:
            st = (root / docs_ask.DOCS_FILE.format(lang=lang)).stat()
            sig.append((st.st_mtime_ns, st.st_size))
        except OSError:
            sig.append(None)
    k = str(root)
    hit = _UK_CACHE.get(k)
    if hit and hit[0] == sig:
        return hit[1]
    en = docs_ask.load_pieces(root, "en")
    uk = docs_ask.load_pieces(root, "uk")
    mapping = {a["anchor"]: b["anchor"] for a, b in zip(en, uk)} if en and len(en) == len(uk) else None
    _UK_CACHE[k] = (sig, mapping)
    return mapping


def uk_aligned(repo_root=None) -> bool:
    return uk_mapping(repo_root) is not None


def uk_anchor(anchor: str, repo_root=None) -> str:
    """The Ukrainian anchor of an English heading anchor (same heading index); the English anchor itself when the
    guides are not aligned or the anchor is unknown. Use `uk_aligned` to decide `docs_lang`."""
    mapping = uk_mapping(repo_root)
    return mapping.get(anchor, anchor) if mapping else anchor

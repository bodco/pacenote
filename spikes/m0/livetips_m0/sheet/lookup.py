"""0.10.0 (Meeting Sheet, phase 7): the search during a call, shared by every AI way.

PM (12.11): "the point of folder search is to find info on the fly that did not get into the prep; I never saw it
work, it must work; do not tie it to Claude". This module searches, on the Mac, with no model and no Ollama:
  - the Meeting Sheet's facts (each with its source number "[2]"),
  - the files the sheet was built from (sources with a path),
  - the project folder and the folders added to the call (notes, earlier transcripts in live/, _notion/, specs).
It ranks passages by BM25 over word stems (Ukrainian and English endings share a 5-letter stem), with a small
bonus for words in the file name or heading and for newer files. The tips model of ANY route then answers from
these passages (deep.local_lookup); Claude Code is not needed. Nothing leaves the Mac but the passages sent with
the question to the route the PM chose.

    snippets(question, sheet=None, roots=[...], k=8) -> [{"src", "path", "date", "text", "score", "n"}]

Read-only. Never raises (a bad file is skipped). Time-boxed (max_seconds) for a live call.
"""
from __future__ import annotations

import json
import math
import os
import re
import threading
import time
from pathlib import Path
from .. import call_layout as CL
from .. import client_scope as CS
from .. import commitments as CM
from .. import rehearsal_memory as RM
from typing import Iterable, List, Optional

TEXT_EXT = {".md", ".txt", ".csv", ".json", ".yaml", ".yml", ".eml", ".html", ".htm", ".tsv", ".log", ".rst", ".org"}
SKIP_DIRS = {"node_modules", "__pycache__", "site-packages", "venv", ".venv", "build", "dist", "DerivedData"}
SKIP_SUFFIX = (".tips.jsonl", ".timing.jsonl", ".llm.jsonl", ".inbox.jsonl", ".fired.jsonl", ".semantic.jsonl",
               ".feedback.jsonl", ".speakers.json", ".status.json", ".semantic-summary.json", ".edits.jsonl",
               ".cards-fired.jsonl", ".sheet-live.json")
STOP = set("""the and for that this with you your are was were have has had will would could should can about from
what when where which who whom how why into there their they them then than just also only very does did doing done
been being any some much many more most our ours its it's not but all each other such here now today please tell know
let lets get got make made say said see seen need needs want right okay yes well like think thing things one two
але або щоб тому коли якщо тобто типу просто також треба можна буде було були який яка яке які цей цього цьому ця
це ці там тут вже ще дуже нам вам вони воно його йому її мені тебе тобі тоді хто що як чи скільки зараз де чому
наш наша наше наші ваш ваша ваше ваші""".split())
# 0.10.0 (Meeting Sheet, hardening): files Pacenote writes for a call (briefs, sheets, cards, logs) are derived from the
# sources searched here; they are not searched again (a stale brief must never become "the source").
GEN_SUFFIX = (".brief.md", ".brief.prev.md", ".brief.preverify.md", ".sheet.json", ".sheet.md", ".sheet.sources.json",
              ".sheet.request.json", ".cards.json", ".facts.json", ".agenda.json", ".slides.json", ".outline.json",
              ".verify.json", ".context.md", ".run.json", ".stdout", ".stderr", ".llm.jsonl", ".timing.jsonl",
              ".context-correction.txt", ".npz", ".prompts.json", ".prompts.json.lock")
GEN_RX = re.compile(r"\.sheet\.v\d+\.json$")
DATE_RX = re.compile(r"(20\d\d)-(\d\d)-(\d\d)")
WORD_RX = re.compile(r"[^\W_]+(?:['’][^\W_]+)?", re.U)


def stem(w: str) -> str:
    w = w.lower().replace("’", "'")
    if w.isdigit():
        return w
    return w[:5] if len(w) > 5 else w


def terms(text: str) -> List[str]:
    out = []
    for w in WORD_RX.findall(text or ""):
        lw = w.lower()
        if lw in STOP or (len(lw) < 3 and not lw.isdigit()):
            continue
        out.append(stem(lw))
    return out


# Common PM words across Ukrainian and English (and near synonyms), so a question in one language finds notes in the
# other without a model. Keys and values are stems (terms()); a query term adds its group.
SYN_GROUPS = [
    ["hours", "годин", "годи", "часу"], ["left", "remai", "лишил", "залиш"], ["budge", "бюдже", "cost", "price", "ціна", "варті"],
    ["deadl", "дедла", "термі", "due", "date", "дата", "коли"], ["relea", "реліз"], ["maint", "мейнт", "підтр", "suppo"],
    ["contr", "контр", "догов", "sow"], ["decis", "рішен", "decid", "виріш"], ["risk", "ризик"], ["team", "коман", "peopl", "emplo", "staff", "людей", "люди"],
    ["novem", "листо"], ["decem", "груде"], ["octob", "жовте"], ["janua", "січня", "січен"], ["sent", "send", "надіс", "відпр"],
    ["test", "тест"], ["bug", "баг", "defec"], ["sign", "підпи", "appro", "погод"], ["estim", "оцінк", "естім"],
    ["meeti", "зустр", "call", "дзвін"], ["clien", "клієн"], ["invoi", "рахун"], ["vacat", "відпу"], ["sla", "slа"],
    ["crash", "краш", "падін"], ["notes", "нотат"], ["scope", "обсяг", "скоуп"], ["pilot", "пілот"], ["produ", "прод"],
    ["guara", "гаран"], ["penal", "штраф"], ["loss", "втрат"], ["data", "дані", "даних"], ["old", "стари", "стара"],
]
SYN = {}
for _g in SYN_GROUPS:
    for _t in _g:
        SYN.setdefault(_t, set()).update(_g)


def expand(q_terms: List[str]) -> List[str]:
    out = list(q_terms)
    for t in q_terms:
        for x in sorted(SYN.get(t, ())):
            if x not in out:
                out.append(x)
    return out


def _date_of(path: Path, rel: str) -> str:
    m = DATE_RX.search(rel)
    if m:
        return m.group(0)
    try:
        return time.strftime("%Y-%m-%d", time.localtime(path.stat().st_mtime))
    except OSError:
        return ""


def chunks(text: str, width: int = 900) -> List[tuple]:
    """(heading, passage) windows: paragraphs merged up to `width` characters, the last heading kept with each."""
    out, head, buf = [], "", []
    size = 0

    def flush():
        nonlocal buf, size
        if buf:
            out.append((head, "\n".join(buf).strip()))
        buf, size = [], 0

    for para in re.split(r"\n\s*\n", text or ""):
        p = para.strip()
        if not p:
            continue
        first = p.splitlines()[0]
        if first.startswith("#"):
            flush()
            head = first.lstrip("# ").strip()[:120]
        if size + len(p) > width and buf:
            flush()
        while len(p) > width * 2:            # one huge paragraph (a transcript without blank lines)
            cut = p.rfind("\n", 0, width)
            cut = cut if cut > width // 3 else width
            buf.append(p[:cut])
            flush()
            p = p[cut:].strip()
        buf.append(p)
        size += len(p)
    flush()
    return [c for c in out if c[1]]


def chunks_at(text: str, universe=(), width: int = 900) -> List[dict]:
    """PB-52 G2 (S1): chunks with locators for the evidence store, the chunks() size rules with four changes (spec
    section 5.2): the character and line range of every chunk, the full heading path, headings found as filter_text
    finds them (client_scope.HEADING on every stripped line) and no cut inside a line. The chunk invariant: a chunk is a
    run of consecutive non-blank lines with one heading path and one line mark set (the names of `universe` the line
    carries, client_scope._names); a heading line belongs to its own section with an empty mark set. The size rules
    only split a run further, at line ends. Variant A keeps chunks() unchanged.

    -> [{"text", "lines": [first, last] (1-based), "chars": [start, end), "path": [[level, title], ...], "heading",
         "marks": {line number: [names]}}]"""
    uni = set(universe or ())
    lines = (text or "").split("\n")
    starts, pos = [], 0
    for ln in lines:
        starts.append(pos)
        pos += len(ln) + 1
    out: List[dict] = []
    path: List[list] = []
    buf: List[int] = []                 # line indexes of the current chunk
    cur = {"marks": None, "size": 0}

    def flush():
        if buf:
            a, b = buf[0], buf[-1]
            marks = {}
            for i in buf:
                h = CS.HEADING.match(lines[i].strip())
                found = set() if h else (CS._names(lines[i]) & uni)
                if found and lines[i].strip():
                    marks[i + 1] = sorted(found)
            out.append({"text": text[starts[a]:starts[b] + len(lines[b])], "lines": [a + 1, b + 1],
                        "chars": [starts[a], starts[b] + len(lines[b])], "path": [list(p) for p in path],
                        "heading": " > ".join(p[1] for p in path)[:300], "marks": marks})
        buf.clear()
        cur.update(marks=None, size=0)

    # paragraphs (consecutive non-blank lines), each cut into pieces at headings and at a change of line mark set
    pieces: List[tuple] = []            # (kind, [line indexes], mark set, heading match)
    para_start = True
    for i, ln in enumerate(lines):
        s = ln.strip()
        if not s:
            para_start = True
            continue
        h = CS.HEADING.match(s)
        if h:
            pieces.append(("head", [i], frozenset(), h))
            para_start = True           # the line under a heading opens a new piece
            continue
        m = frozenset(CS._names(ln) & uni)
        if not para_start and pieces and pieces[-1][0] == "body" and pieces[-1][2] == m and pieces[-1][1][-1] == i - 1:
            pieces[-1][1].append(i)
        else:
            pieces.append(("body", [i], m, None))
        para_start = False

    for kind, idx, m, h in pieces:
        if kind == "head":
            flush()
            level = len(h.group(1))
            while path and path[-1][0] >= level:
                path.pop()
            path.append([level, h.group(2).strip()[:120]])
            buf.append(idx[0])
            cur.update(marks=frozenset(), size=len(lines[idx[0]]))
            continue
        size = sum(len(lines[i]) + 1 for i in idx)
        if buf and cur["marks"] != m:
            flush()
        elif buf and cur["size"] + size > width:
            flush()
        if size > width * 2:            # one huge run: split at line ends, never inside a line
            for i in idx:
                n = len(lines[i]) + 1
                if buf and cur["size"] + n > width:
                    flush()
                buf.append(i)
                cur.update(marks=m, size=cur["size"] + n)
            continue
        buf.extend(idx)
        cur.update(marks=m, size=cur["size"] + size)
    flush()
    return out


def _read(path: Path, max_bytes: int) -> str:
    try:
        if path.stat().st_size > max_bytes:
            with open(path, "rb") as f:
                raw = f.read(max_bytes)
            return raw.decode("utf-8", errors="replace")
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _jsonl_text(text: str) -> str:
    """A .json / .jsonl file as its string values (keys and brackets carry no words to find)."""
    vals = []

    def walk(x):
        if isinstance(x, str):
            vals.append(x)
        elif isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    try:
        walk(json.loads(text))
    except Exception:  # noqa: BLE001
        for ln in text.splitlines():
            try:
                walk(json.loads(ln))
            except Exception:  # noqa: BLE001
                continue
    return "\n\n".join(vals) if vals else text


def walk_files(root: Path, max_files: int = 4000, exclude_prefix: str = "") -> Iterable[Path]:
    n = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d not in SKIP_DIRS
                             and not d.startswith("_to_delete") and not RM.is_rehearsal(d))
        for fn in sorted(filenames):
            if fn.startswith(".") or fn.endswith(SKIP_SUFFIX) or fn.endswith(GEN_SUFFIX) or GEN_RX.search(fn):
                continue
            if fn == RM.LESSONS or RM.is_rehearsal(os.path.join(dirpath, fn)):
                continue                       # PB-247: a rehearsal and the coach's lessons are never a fact
            if exclude_prefix and fn.startswith(exclude_prefix):
                continue
            p = Path(dirpath) / fn
            if p.suffix.lower() not in TEXT_EXT and not fn.endswith(".jsonl"):
                continue
            yield p
            n += 1
            if n >= max_files:
                return


def sheet_passages(sheet: Optional[dict]) -> List[dict]:
    """The sheet's facts as passages: "[n] label: text", src "Meeting Sheet [n]" (the source numbers of the sheet)."""
    if not isinstance(sheet, dict):
        return []
    srcs = {s.get("id"): s for s in sheet.get("sources") or [] if isinstance(s, dict)}
    out = []
    for b in sheet.get("blocks") or []:
        if not isinstance(b, dict):
            continue
        for f in b.get("facts") or []:
            if not isinstance(f, dict) or not str(f.get("text") or "").strip() or f.get("status") == "not_found":
                continue
            ns = [srcs[i].get("n") for i in f.get("source_ids") or [] if i in srcs and srcs[i].get("n") is not None]
            cite = "".join("[{}]".format(n) for n in dict.fromkeys(ns))
            label = str(f.get("label") or b.get("title") or b.get("type") or "")
            text = "{}: {} {}".format(label, f.get("text"), cite).strip() if label else "{} {}".format(f.get("text"), cite)
            out.append({"src": "Meeting Sheet " + (cite or "(" + str(b.get("title") or b.get("type")) + ")"),
                        "path": "", "date": str(f.get("checked_at") or "")[:10], "head": label, "text": text,
                        "n": ns[0] if ns else None})
    return out


def sheet_source_paths(sheet: Optional[dict]) -> List[tuple]:
    """(path, number, title) of the sheet's sources that are files on this Mac."""
    out = []
    if not isinstance(sheet, dict):
        return out
    for s in sheet.get("sources") or []:
        if not isinstance(s, dict) or s.get("access") in ("denied", "unsupported"):
            continue
        p = s.get("path") or ""
        if p:
            pp = Path(os.path.expanduser(str(p)))
            if pp.is_file():
                out.append((pp, s.get("n"), str(s.get("title") or pp.name)))
    return out


def sheet_folder_roots(sheet: Optional[dict]) -> List[str]:
    """0.10.0 (Meeting Sheet, folders): the folder sources of the sheet (access ok, still a folder on this Mac). The
    preparation read only their recent files; the call searches them in full (deep)."""
    out: List[str] = []
    if not isinstance(sheet, dict):
        return out
    for s in sheet.get("sources") or []:
        if not isinstance(s, dict) or s.get("type") != "folder" or s.get("access") in ("denied", "unsupported"):
            continue
        p = os.path.expanduser(str(s.get("path") or ""))
        if p and os.path.isdir(p) and p not in out:
            out.append(p)
    return out


def deep_files(root: str) -> List[Path]:
    """0.10.0 (Meeting Sheet, folders): every file of a folder source that passes the preparation's filters (archived,
    hidden, prep-runs, generated call files, binaries, logs, older -vN versions), not only the recent ones; newest first."""
    try:
        from .sources import folder_files
        files = [Path(c["path"]) for c in folder_files(root)[0]]
    except Exception:  # noqa: BLE001
        files = list(walk_files(Path(root)))
    return [p for p in files if not rehearsal_file(p, root)]


def rehearsal_file(pp: Path, root=None) -> bool:
    """PB-247: a file of a rehearsal (its call folder at any depth under `root`) or the coach's lessons file."""
    if pp.name == RM.LESSONS:
        return True
    try:
        parts = pp.relative_to(root).parts if root else pp.parts[-3:]
    except ValueError:
        parts = pp.parts[-3:]
    return any(RM.is_rehearsal(x) for x in parts)


def drop_rehearsal_items(raw: str) -> str:
    """PB-247: commitments.jsonl without every event of an item a rehearsal added (its add, edits, ticks) and without
    any other event a rehearsal wrote (a tick of a real item); a register written before the fix keeps them until the
    owner's cleanup. Lines that are not JSON stay."""
    ids, rows, hit = set(), [], False
    for ln in raw.splitlines():
        try:
            e = json.loads(ln)
        except ValueError:
            e = None
        e = e if isinstance(e, dict) else None
        own = bool(e and e.get("call") and RM.is_rehearsal(str(e["call"])))
        rows.append((ln, e, own))
        hit = hit or own
        if own and e.get("op") == "add":
            ids.add(str(e.get("id")))
    if not hit:
        return raw
    return "\n".join(ln for ln, e, own in rows if e is None or not (own or str(e.get("id")) in ids))


def _register_scoped(pp: Path, text: str, scope: Optional[dict]) -> str:
    """PB-70: the commitments register without another client's items (the call's scope); PB-247: and without the
    items a rehearsal added, with or without a scope."""
    if pp.name != CM.FILE:
        return text
    text = drop_rehearsal_items(text)
    return CS.filter_register(scope, text) if scope else text


def scope_docs(scope: Optional[dict], docs: List[dict], sheet=None) -> List[dict]:
    """PB-70 (owner 23.11): the passages of the call's client and the project-wide ones, before ranking. A file of
    another client is left out, a shared file loses the lines and sections of another client; the sheet's facts and
    the sources the PM added to the sheet by hand stay as they are."""
    if not scope:
        return docs
    picked = {}                    # the sheet's sources: another client's one is there because the PM picked it
    for s in (sheet.get("sources") or []) if isinstance(sheet, dict) else []:
        if isinstance(s, dict) and s.get("path"):
            picked[os.path.realpath(os.path.expanduser(str(s["path"])))] = bool(s.get("auto"))
    out, sides = [], {}
    for d in docs:
        p = d.get("path") or ""
        if p not in sides:
            sides[p] = CS.side(scope, p)
            rp = os.path.realpath(p) if p else ""
            if rp in picked and (not picked[rp] or sides[p] == "other"):
                sides[p] = "hand"
        side = sides[p]
        if d["src"].startswith("Meeting Sheet") or side == "hand":
            out.append(d)
            continue
        if side == "other":
            continue
        if side is None:
            if CS.text_side(scope, d.get("head") or "") == "other":
                continue                                   # a passage under another client's heading
            text, n = CS.filter_text(scope, d["text"])
            if n:
                if not text.strip():
                    continue
                d = {k: v for k, v in d.items() if k != "_t"} | {"text": text}
        out.append(d)
    return out


def _sheet_text(pp: Path, max_bytes: int) -> Optional[str]:
    """PB-102 (review round 2): an earlier Meeting Sheet file is searched without its Verbatim copies. None: not such a
    file or no copy in it (read as before); "" when it cannot be cleaned (skipped, never read raw)."""
    try:
        from . import verbatim as V
        text = V.sheet_file_text(str(pp))
    except Exception:  # noqa: BLE001
        return ""
    if text is None:
        return None
    return (_jsonl_text(text) if pp.suffix.lower() == ".json" else text)[:max_bytes]


def _text_of(pp: Path, max_bytes: int, scope: Optional[dict] = None) -> str:
    """A text file as is; a pdf, pptx, xlsx or docx of a folder source through the shared readers."""
    clean = _sheet_text(pp, max_bytes)
    if clean is not None:
        return clean
    if pp.suffix.lower() in TEXT_EXT or pp.name.endswith(".jsonl"):
        text = _register_scoped(pp, _read(pp, max_bytes), scope)
        if pp.suffix.lower() in (".json", ".jsonl") or pp.name.endswith(".jsonl"):
            text = _jsonl_text(text)
        return text
    try:
        from . import readers
        if not readers.supported(str(pp)):
            return ""
        return (readers.read(str(pp)).get("text") or "")[: max_bytes * 2]
    except Exception:  # noqa: BLE001
        return ""


def collect(question: str, sheet=None, roots=(), max_files: int = 4000, max_bytes: int = 400_000,
            max_seconds: float = 3.0, exclude_prefix: str = "", max_docs: int = 6000, folders: bool = True,
            scope: Optional[dict] = None) -> List[dict]:
    """Every passage to rank: sheet facts, sheet source files, then the folders (newest first is not needed: BM25).
    0.10.0 (Meeting Sheet, hardening): at most `max_docs` passages, so ranking stays within the call's time budget."""
    t0 = time.time()
    docs = sheet_passages(sheet)
    seen = set()
    for pp, n, title in sheet_source_paths(sheet):
        seen.add(str(pp.resolve()))
        text = _sheet_text(pp, max_bytes)
        if text is None:
            text = _read(pp, max_bytes)
            if pp.suffix.lower() in (".json", ".jsonl"):
                text = _jsonl_text(text)
        for head, body in chunks(text):
            docs.append({"src": "[{}] {}".format(n, title) if n is not None else title, "path": str(pp),
                         "date": _date_of(pp, pp.name), "head": head, "text": body, "n": n})
    for r in roots:
        root = Path(os.path.expanduser(str(r)))
        if not root.is_dir():
            continue
        for pp in walk_files(root, max_files, exclude_prefix):
            if time.time() - t0 > max_seconds or len(docs) >= max_docs:
                break
            key = str(pp.resolve())
            if key in seen:
                continue
            seen.add(key)
            text = _register_scoped(pp, _read(pp, max_bytes), scope)
            if not text.strip():
                continue
            if pp.suffix.lower() in (".json", ".jsonl") or pp.name.endswith(".jsonl"):
                text = _jsonl_text(text)
            try:
                rel = pp.relative_to(root).as_posix()
            except ValueError:
                rel = pp.name
            date = _date_of(pp, rel)
            for head, body in chunks(text)[: max(0, max_docs - len(docs))]:
                docs.append({"src": rel, "path": str(pp), "date": date, "head": head, "text": body, "n": None})
    # 0.10.0 (Meeting Sheet, folders): the sheet's folder sources, every file (without the background index)
    for r in (sheet_folder_roots(sheet) if folders else []):
        root = Path(r)
        for pp in deep_files(r):
            if time.time() - t0 > max_seconds or len(docs) >= max_docs:
                break
            key = str(pp.resolve())
            if key in seen:
                continue
            seen.add(key)
            text = _text_of(pp, max_bytes, scope)
            if not text.strip():
                continue
            rel = root.name + "/" + pp.relative_to(root).as_posix() if str(pp).startswith(str(root)) else pp.name
            date = _date_of(pp, pp.name)
            for head, body in chunks(text)[: max(0, max_docs - len(docs))]:
                docs.append({"src": rel, "path": str(pp), "date": date, "head": head, "text": body, "n": None})
    return docs


def rank(question: str, docs: List[dict], k: int = 8, k1: float = 1.4, b: float = 0.7,
         deadline: float = 0.0, rest: tuple = (0, 0)) -> List[dict]:
    """0.10.0 (Meeting Sheet, hardening): `deadline` (time.time() value, 0 = none) stops tokenizing and scoring when
    the call's time budget is spent; what was scored so far is returned."""
    base_q = list(dict.fromkeys(terms(question)))
    if not base_q or not docs:
        return []
    q = expand(base_q)
    toks, meta = [], []
    for i, d in enumerate(docs):
        if deadline and i % 200 == 0 and time.time() > deadline:
            docs = docs[:i]
            break
        toks.append(d["_t"] if "_t" in d else terms(d["text"]))
        meta.append(d["_m"] if "_m" in d else set(terms(d.get("src", "") + " " + d.get("head", ""))))
    if not docs:
        return []
    # rest = (passages, words) of the indexed folder that hold none of the question's words: they count in N and the
    # average length (BM25 as over the whole folder) but need no scoring
    n = len(docs) + int(rest[0])
    avg = (sum(len(t) for t in toks) + int(rest[1])) / max(1, n)
    df = {t: 0 for t in q}
    for tt in toks:
        s = set(tt)
        for t in q:
            if t in s:
                df[t] += 1
    idf = {t: math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5)) for t in q}
    dates = sorted({d.get("date") or "" for d in docs if d.get("date")})
    newest = {dd: i / max(1, len(dates) - 1) for i, dd in enumerate(dates)}
    scored = []
    for i, (d, tt, mm) in enumerate(zip(docs, toks, meta)):
        if deadline and i % 500 == 0 and time.time() > deadline + 0.15:
            break
        if not tt:
            continue
        tf = {}
        for t in tt:
            if t in idf:
                tf[t] = tf.get(t, 0) + 1
        if not tf:
            continue
        s = 0.0
        for t, f in tf.items():
            s += idf[t] * f * (k1 + 1) / (f + k1 * (1 - b + b * len(tt) / avg))
        s += 0.35 * sum(idf[t] for t in q if t in mm)             # words in the file name or heading
        s *= 1 + 0.25 * min(1.0, len(tf) / len(base_q))            # more of the question's words, better
        s += 0.15 * newest.get(d.get("date") or "", 0)             # newer facts win ties
        if d["src"].startswith("Meeting Sheet"):
            s += 0.2                                               # the checked sheet first among equals
        scored.append((s, d))
    scored.sort(key=lambda x: -x[0])
    out, per_file = [], {}
    for s, d in scored:
        key = d.get("path") or d["src"]
        if per_file.get(key, 0) >= 2:                              # at most two passages of one file
            continue
        per_file[key] = per_file.get(key, 0) + 1
        out.append({kk: vv for kk, vv in d.items() if kk not in ("_t", "_m")} | {"score": round(s, 3)})
        if len(out) >= k:
            break
    return out


def snippets(question: str, sheet=None, roots=(), k: int = 8, queries=(), budget_chars: int = 14000,
             max_seconds: float = 3.0, exclude_prefix: str = "", index: "Optional[FolderIndex]" = None,
             scope: Optional[dict] = None) -> List[dict]:
    """The best passages for the question (and extra queries, e.g. from the model), within the character budget.
    Shape fits engine.passages(): src, date, text (+ path, score, n).
    PB-70: `scope` (default: the client_scope the preparation kept in the sheet) leaves out another client's passages
    before ranking (scope_docs).
    0.10.0 (Meeting Sheet, hardening): `max_seconds` is the whole budget (reading and ranking). With `index` (a
    FolderIndex built in the background at call start) the folders are not read again: only the passages that hold a
    word of the question are scored, so a question takes milliseconds, not seconds."""
    t0 = time.time()
    deadline = t0 + max(0.05, float(max_seconds))
    rest = (0, 0)
    scope = scope if scope is not None else CS.from_sheet(sheet)
    if index is not None:
        cands = index.candidates(question, list(queries), deadline)
        rest = (max(0, index.size()[0] - len(cands)), max(0, index.size()[1] - sum(len(d["_t"]) for d in cands)))
        docs = index.extra_docs(sheet) + cands
    else:
        docs = collect(question, sheet, roots, max_seconds=max_seconds * 0.6, exclude_prefix=exclude_prefix, scope=scope)
    docs = scope_docs(scope, docs, sheet)
    merged, seen = [], set()
    for q in [question] + [x for x in queries if x and x != question]:
        if time.time() > deadline and merged:
            break
        for h in rank(q, docs, k=k * 3, deadline=deadline, rest=rest):
            key = (h.get("path") or h["src"], h["text"][:60])
            if key in seen:
                continue
            seen.add(key)
            merged.append(h)
    merged.sort(key=lambda h: -h["score"])
    # the sheet holds what the prep found; the folder search is for what it did not: the sheet's short facts never
    # take more than half of the places
    cap, n_sheet, rest = max(2, k // 2), 0, []
    for h in merged:
        if h["src"].startswith("Meeting Sheet"):
            n_sheet += 1
            if n_sheet > cap:
                continue
        rest.append(h)
    out, used = [], 0
    for h in rest:
        body = (h.get("head") + "\n" if h.get("head") and not h["text"].startswith(h["head"]) else "") + h["text"]
        body = body[:1800]
        if used + len(body) > budget_chars:
            continue
        used += len(body)
        out.append({"src": h["src"], "path": h.get("path", ""), "date": h.get("date", ""), "text": body,
                    "score": h["score"], "n": h.get("n")})
        if len(out) >= k:
            break
    return out


class FolderIndex:
    """0.10.0 (Meeting Sheet, hardening): the call's folders read once, in the background, at call start.

    HELP NOW and typed questions used to walk the folder (up to 4000 files) and rank every passage on each request:
    3-6 s more than 0.9.7. The index keeps each passage's words and a word -> passages map, so a question scores only
    the passages that hold one of its words. Newest files first (a big folder is capped: `max_files`, `max_docs`).
    Built lazily again when older than `ttl` s (the old index answers meanwhile). The current call's own files
    (`exclude_prefix`, its transcript and everything named after it) and Pacenote's generated files are left out.
    Thread-safe: build() appends under a lock; readers take a snapshot of the length."""

    def __init__(self, roots, exclude_prefix: str = "", max_files: int = 1500, max_docs: int = 20000,
                 max_bytes: int = 400_000, max_seconds: float = 90.0, ttl: float = 300.0, deep=(),
                 max_deep_files: int = 5000, scope: Optional[dict] = None):
        self.roots = [str(r) for r in roots if r]
        self.scope = scope          # PB-70: the register is indexed without another client's items
        # 0.10.0 (Meeting Sheet, folders): the sheet's folder sources, indexed in full (every file that passes the
        # filters, pdf/pptx/xlsx/docx too), not capped by max_files; the preparation took only their recent files
        self.deep = [str(r) for r in deep if r]
        self.max_deep_files = max_deep_files
        self.exclude = exclude_prefix
        self.max_files, self.max_docs, self.max_bytes = max_files, max_docs, max_bytes
        if self.deep:
            self.max_docs = max(max_docs, 40000)
        self.max_seconds, self.ttl = max_seconds, ttl
        self.key = (tuple(self.roots), exclude_prefix, tuple(self.deep), (scope or {}).get("client"))
        self.docs: List[dict] = []
        self.post: dict = {}
        self.lock = threading.Lock()
        self.ready = threading.Event()
        self.started_at = 0.0
        self.built_at = 0.0
        self.files = 0
        self.words = 0
        self._extra_key = None
        self._extra: List[dict] = []

    # ---- build ----
    def start(self) -> "FolderIndex":
        """Build in a daemon thread (returns at once)."""
        self.started_at = time.time()
        threading.Thread(target=self.build, name="pacenote-folder-index", daemon=True).start()
        return self

    def stale(self) -> bool:
        return self.ready.is_set() and time.time() - self.built_at > self.ttl

    def _paths(self) -> List[tuple]:
        out, seen = [], set()
        deep = []
        for r in self.deep:                              # 0.10.0 (Meeting Sheet, folders): in full, first
            root = Path(os.path.expanduser(r))
            for pp in deep_files(str(root))[: self.max_deep_files]:
                try:
                    key = str(pp.resolve())
                    m = pp.stat().st_mtime
                except OSError:
                    continue
                if key in seen or (self.exclude and pp.name.startswith(self.exclude)):
                    continue
                seen.add(key)
                deep.append((m, pp, root))
        for r in self.roots:
            root = Path(os.path.expanduser(r))
            if not root.is_dir():
                continue
            for pp in walk_files(root, max_files=self.max_files * 6, exclude_prefix=self.exclude):
                try:
                    key = str(pp.resolve())
                    m = pp.stat().st_mtime
                except OSError:
                    continue
                if key in seen:
                    continue
                seen.add(key)
                out.append((m, pp, root))
        out.sort(key=lambda x: -x[0])                    # newest files first: a capped big folder keeps the recent
        return deep + out[: self.max_files]

    def build(self) -> "FolderIndex":
        t0 = self.started_at = self.started_at or time.time()
        try:
            for _m, pp, root in self._paths():
                if time.time() - t0 > self.max_seconds or len(self.docs) >= self.max_docs:
                    break
                text = _text_of(pp, self.max_bytes, self.scope)
                if not text.strip():
                    continue
                try:
                    rel = pp.relative_to(root).as_posix()
                    if str(root) in self.deep or str(root) in {os.path.expanduser(d) for d in self.deep}:
                        rel = root.name + "/" + rel             # a folder source: its name leads the citation
                except ValueError:
                    rel = pp.name
                date = _date_of(pp, rel)
                batch = []
                for head, body in chunks(text):
                    d = {"src": rel, "path": str(pp), "date": date, "head": head, "text": body, "n": None}
                    d["_t"] = terms(body)
                    d["_m"] = set(terms(rel + " " + head))
                    batch.append(d)
                with self.lock:
                    for d in batch:
                        i = len(self.docs)
                        self.docs.append(d)
                        self.words += len(d["_t"])
                        for t in set(d["_t"]) | d["_m"]:
                            self.post.setdefault(t, []).append(i)
                    self.files += 1
        except Exception:  # noqa: BLE001  (a partial index still answers)
            pass
        self.built_at = time.time()
        self.ready.set()
        return self

    # ---- query ----
    def size(self) -> tuple:
        with self.lock:
            return len(self.docs), self.words

    def candidates(self, question: str, queries=(), deadline: float = 0.0, cap: int = 4000) -> List[dict]:
        """The passages that hold a word of the question (or of the extra queries), best-covered first, at most `cap`."""
        q = set()
        for x in [question] + list(queries or []):
            q.update(expand(list(dict.fromkeys(terms(x)))))
        with self.lock:
            n = len(self.docs)
            lists = [self.post.get(t, ()) for t in q]
            lists = [lst[:] if len(lst) <= n else lst[:n] for lst in lists]
        hits: dict = {}
        for lst in sorted(lists, key=len):
            if deadline and time.time() > deadline:
                break
            for i in lst:
                hits[i] = hits.get(i, 0) + 1
        best = sorted(hits, key=lambda i: -hits[i])[:cap]
        return [self.docs[i] for i in best]

    def extra_docs(self, sheet) -> List[dict]:
        """The sheet's facts and the sheet's source files as passages (cached while the sheet's files do not change)."""
        if not isinstance(sheet, dict):
            return []
        paths = sheet_source_paths(sheet)
        try:
            key = (json.dumps(sheet.get("blocks"), sort_keys=True, default=str)[:200000],
                   tuple((str(p), p.stat().st_mtime) for p, _n, _t in paths))
        except (OSError, TypeError):
            key = None
        if key is not None and key == self._extra_key:
            return self._extra
        docs = collect("", sheet, (), max_bytes=self.max_bytes, folders=False)   # the folder sources are indexed
        for d in docs:
            d["_t"] = terms(d["text"])
            d["_m"] = set(terms(d.get("src", "") + " " + d.get("head", "")))
        self._extra_key, self._extra = key, docs
        return docs


def load_sheet_near(brief_path) -> Optional[dict]:
    """The call's sheet next to its brief (<base>.brief.md -> <base>.sheet.json), or None."""
    if not brief_path:
        return None
    p = Path(str(brief_path))
    name = p.name
    if name.endswith(".brief.md"):
        p = CL.place(name[: -len(".brief.md")] + ".sheet.json", p.parent)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None
    return data if isinstance(data, dict) and str(data.get("schema", "")).startswith("pacenote.sheet/") else None

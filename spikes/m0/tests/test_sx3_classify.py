"""PB-122 engine-T1: the SX3 classifier (kind and origin per file, class per sidecar suffix).

Spec: research/pacenote-server-sot-spec-2026-11-25.md 2.3 (origin), 2.4 (classes, suffix test), 8.5 (origin fixture).
Example names are American only."""
import re
from pathlib import Path

import pytest

from livetips_m0.sx3 import classify as C

APP = Path(__file__).resolve().parents[3]
SOURCE_DIRS = (("recorder/src", "*.py"), ("spikes/m0/livetips_m0", "*.py"), ("app/Sources", "*.swift"))
SKIP_PARTS = ("CoreChecks", "/tests/", "/Tests/")
DEFINITIONS = {"call_layout.py", "CallLayout.swift"}      # the helpers themselves, not writers

CALL = "2026-11-18-1512-pacenote-sync"
FOLDER = "2026-11-18-pacenote-sync"
PREP = "prep-2026-11-18-1515-pacenote-sync"


# ------------------------------------------------------------------ origin fixture (8.5)

def _touch(root: Path, rel: str, text: str = "x") -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


@pytest.fixture()
def project(tmp_path):
    pacenote = [
        f"live/{FOLDER}/{CALL}.md", f"live/{FOLDER}/{CALL}.app.md",
        f"live/{FOLDER}/{CALL}.notes.md", f"live/{FOLDER}/{CALL}.app.notes.md",
        f"live/{FOLDER}/{CALL}.brief.md", f"live/{FOLDER}/{CALL}.app.brief.md",
        f"live/{FOLDER}/{PREP}.sheet.md",
        f"live/{FOLDER}/.work/{CALL}.app.tips.jsonl", f"live/{FOLDER}/.work/{CALL}.speakers.json",
        f"live/{FOLDER}/.work/{CALL}.voices.json", f"live/{FOLDER}/.work/{PREP}.sheet.json",
        f"live/{FOLDER}/.work/{PREP}.sheet.v3.json", f"live/{FOLDER}/.work/{CALL}.semantic.npz",
        f"live/{FOLDER}/.work/web/example.com/example-com-pricing.txt",
        f"live/{FOLDER}/.work/web/example.com/example-com-pricing-2.txt",
        f"live/{FOLDER}/.work/web/www.example.org/example-org-home.txt",
        "live/2026-11-10-0900-old-flat.md", "live/2026-11-10-0900-old-flat.tips.jsonl",   # legacy flat layout
        "live/commitments.jsonl", "live/lessons.md",
        "live/sources/linkedin-com-in-emily-20261118-101500.html",
        "live/sources/linkedin-com-in-emily-20261118-101500.txt",
        "live/google/google-file-1AbC_dEf2GhIjKl3.md", "live/google/google-file-1AbC_dEf2GhIjKl3.pdf",
        "live/google/google-doc-0123456789abcdef.md",
        f"video/{CALL}.recording.mp4", f"video/{CALL}.recording.json",
    ]
    own = [
        # a document named like a call file but outside the layout
        f"docs/{CALL}.md", f"notes/{CALL}.notes.md", f"live/notes/{CALL}.md", f"live/{FOLDER}/extra/{CALL}.md",
        # a folder whose name is not the call's date and slug
        f"live/2026-11-19-other/{CALL}.md",
        # the person's own files in the Pacenote folders
        "live/sources/mike-notes.pdf", "live/sources/report.html", "live/sources/pricing-20261118.html",
        "live/sources/sub/linkedin-com-in-emily-20261118-101500.html",
        "live/google/budget.xlsx", "live/google/Emily-plan.md", "live/google/google-file-.md",
        f"live/{FOLDER}/.work/my-notes.txt", f"live/{FOLDER}/.work/{CALL}.brand-new.json",
        f"live/{FOLDER}/.work/{CALL}.md", f"live/{FOLDER}/.work/web/example.com/mike.docx",
        f"live/{FOLDER}/.work/web/mike.txt", f"live/{FOLDER}/.work/web/example.com/mike.txt",
        f"live/{FOLDER}/.work/web/example.com/acme-com-pricing.txt", f"live/{FOLDER}/{CALL}.tips.jsonl",
        "live/commitments.jsonl.bak", "live/mike.md", "live/lessons.txt", "notes/commitments.jsonl",
        "README.md", "Budget/plan.xlsx", "video/holiday.mp4", f"video/{CALL}.recording.mov",
        "video/mike-intro.recording.mp4", "video/2026-11-19-0900-lost.recording.mp4",   # no .recording.json
    ]
    for rel in pacenote + own:
        _touch(tmp_path, rel)
    return tmp_path, pacenote, own


def test_origin_fixture_known_layout_is_pacenote_everything_else_is_own(project):
    root, pacenote, own = project
    got = C.classify_tree(root)
    assert {r for r, c in got.items() if c.origin == "pacenote"} == set(pacenote)
    assert {r for r, c in got.items() if c.origin == "own"} == set(own)


def test_a_file_the_person_put_into_live_sources_is_own(tmp_path):
    _touch(tmp_path, "live/sources/mike-pricing-notes.txt")
    _touch(tmp_path, "live/sources/acme-com-pricing-20261118-101500.txt")
    got = C.classify_tree(tmp_path)
    assert got["live/sources/mike-pricing-notes.txt"].origin == "own"
    assert got["live/sources/acme-com-pricing-20261118-101500.txt"].origin == "pacenote"


def test_files_of_the_person_in_the_three_pacenote_folders_are_own():
    for rel in ("live/sources/emily.pdf", "live/google/emily.md", f"live/{FOLDER}/.work/emily.json"):
        c = C.classify(rel)
        assert (c.kind, c.origin) == ("project_file", "own"), rel


def test_kinds():
    k = lambda rel, names=None: C.classify(rel, names=names).kind
    assert k(f"live/{FOLDER}/{CALL}.md") == "transcript"
    assert k(f"live/{FOLDER}/{CALL}.app.md") == "transcript_app"
    assert k(f"live/{FOLDER}/{CALL}.notes.md") == "notes"
    assert k(f"live/{FOLDER}/{CALL}.app.notes.md") == "notes_app"
    assert k(f"live/{FOLDER}/{CALL}.brief.md") == "brief"
    assert k(f"live/{FOLDER}/{CALL}.app.brief.md") == "brief_app"
    assert k(f"live/{FOLDER}/{PREP}.sheet.md") == "sheet_md"
    assert k(f"live/{FOLDER}/.work/{CALL}.app.tips.jsonl") == "work_archive"
    assert k(f"live/{FOLDER}/.work/web/example.com/example-com-a-b.txt") == "web_pages"
    assert k("live/google/google-file-abc.md") == "google_copy"
    assert k("live/commitments.jsonl") == "register"
    assert k("live/lessons.md") == "lessons"
    assert k(f"video/{CALL}.recording.json") == "recording_meta"
    meta = {f"video/{CALL}.recording.json"}
    assert k(f"video/{CALL}.recording.m4a", meta) == "recording"
    assert k(f"video/{CALL}.recording-2.mp4", meta) == "recording"
    assert k("Budget/plan.xlsx") == "project_file"


def test_a_recording_is_pacenote_only_with_its_recording_json():
    mp4 = f"video/{CALL}.recording.mp4"
    assert C.classify(mp4, names={mp4}).origin == "own"
    assert C.classify(mp4, names={mp4, f"video/{CALL}.recording.json"}).origin == "pacenote"
    assert C.classify(f"video/{CALL}.recording-2.mp4", names={f"video/{CALL}.recording.json"}).origin == "pacenote"
    assert C.classify(mp4) == ("project_file", "own", None, False)  # without a listing a doubt stays own
    assert C.classify(f"video/{CALL}.recording-2.mp4").origin == "own"


def test_path_forms():
    assert C.classify(f"live\\{FOLDER}\\{CALL}.md").origin == "pacenote"      # Windows separators
    assert C.classify(f"./live/{FOLDER}/{CALL}.md").origin == "pacenote"
    for bad in ("", "/", f"/live/{FOLDER}/{CALL}.md", f"live/../live/{FOLDER}/{CALL}.md", f"live//{FOLDER}/{CALL}.md"):
        assert C.classify(bad).origin == "own", bad
    assert C.classify(f"LIVE/{FOLDER}/{CALL}.md").origin == "own"             # exact names only


def test_nothing_is_pacenote_by_default():
    for rel in ("a.txt", "live", "live/", ".work/x.json", "video/", "live/google", "live/sources/"):
        assert C.classify(rel).origin == "own", rel


def test_voice_prints_never_upload_and_speakers_need_the_split():
    assert C.sidecar_class(".voices.json") == "mac_only"
    assert C.classify(f"live/{FOLDER}/.work/{CALL}.voices.json").sidecar_class == "mac_only"
    assert C.sidecar_class(".speakers.json") == "upload"
    assert ".speakers.json" in C.NEEDS_SPLIT
    assert C.classify(f"live/{FOLDER}/.work/{CALL}.speakers.json").needs_split is True
    assert C.classify(f"live/{FOLDER}/.work/{CALL}.app.speakers.json").needs_split is True
    assert C.classify(f"live/{FOLDER}/.work/{CALL}.tips.jsonl").needs_split is False


def test_sidecar_class_forms():
    assert C.sidecar_class(".app.tips.jsonl") == "upload"       # the app's own copy of a suffix
    assert C.sidecar_class(".app.voices.json") == "mac_only"
    assert C.sidecar_class(".sheet.v12.json") == "upload"
    assert C.sidecar_class(".brand-new.json") is None
    assert C.sidecar_class(".sheet.vX.json") is None
    assert C.sidecar_class("") is None


def test_tables_hold_only_the_two_classes():
    assert set(C.SIDECAR_CLASS.values()) <= {"upload", "mac_only"}
    assert C.NEEDS_SPLIT <= set(C.SIDECAR_CLASS)
    assert all(s.startswith(".") for s in C.SIDECAR_CLASS)


# ------------------------------------------------------------------ the suffix test (2.4)

SIDECAR_CALL = re.compile(r"\b(?:CL\.|CallLayout\.|L\.)?(?:sidecar_of|sidecar_mk|sidecar)\(")
CONSTANT = re.compile(r"""^\s*(?:public\s+|private\s+)?(?:static\s+)?(?:let\s+)?([A-Za-z_]*(?:SUFFIX|[sS]uffix))\s*(?::\s*(?:str|String)\s*)?=\s*"(\.[^"]+)"\s*$""", re.M)
INTERP = re.compile(r"\\\([^()]*(?:\([^()]*\)[^()]*)*\)|\{[^}]*\}")
STRING = re.compile(r'^f?"([^"]*)"$')
IDENT = r"[A-Za-z_][A-Za-z0-9_]*"
QUALIFIED = re.compile(rf"^(?:{IDENT}\.)+({IDENT})$")
CLOSURE = re.compile(rf"(\]|\b{IDENT})\s*\.\s*(?:filter|map|compactMap|flatMap|contains|first|forEach|allSatisfy)\s*(?:\(\s*where:\s*)?$")


class Unreadable(Exception):
    """An argument or list element whose values the scan cannot read in its own file."""


def _args(s: str, i: int) -> list:
    depth, cur, out, quote = 0, "", [], None
    while i < len(s):
        c = s[i]
        if quote:
            cur += c
            if c == "\\" and i + 1 < len(s):
                cur += s[i + 1]
                i += 1
            elif c == quote:
                quote = None
        elif c in "\"'":
            quote = c
            cur += c
        elif c in "([{":
            depth += 1
            cur += c
        elif c in ")]}":
            if depth == 0:
                out.append(cur.strip())
                return out
            depth -= 1
            cur += c
        elif c == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            cur += c
        i += 1
    return out


def _split_plus(s: str) -> list:
    parts, depth, cur, quote, i = [], 0, "", None, 0
    while i < len(s):
        c = s[i]
        if quote:
            cur += c
            if c == "\\" and i + 1 < len(s):
                cur += s[i + 1]
                i += 1
            elif c == quote:
                quote = None
        elif c == '"':
            quote = c
            cur += c
        elif c in "([{":
            depth += 1
            cur += c
        elif c in ")]}":
            depth -= 1
            cur += c
        elif c == "+" and depth == 0:
            parts.append(cur.strip())
            cur = ""
        else:
            cur += c
        i += 1
    parts.append(cur.strip())
    return parts


def _balanced(text: str, i: int) -> int:
    """The index after the bracket that closes the one at text[i]."""
    depth, quote, j = 0, None, i
    while j < len(text):
        c = text[j]
        if quote:
            if c == "\\":
                j += 1
            elif c == quote:
                quote = None
        elif c == '"':
            quote = c
        elif c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    raise Unreadable(text[i:i + 40])


def _ends_statement(text: str, i: int) -> bool:
    """Nothing but a comment follows text[i:] on its line."""
    rest = text[i:].split("\n", 1)[0].strip()
    return rest == "" or rest.startswith("#") or rest.startswith("//")


def _param_spans(text: str) -> list:
    """(start, end) of the parameter list of every def and func in `text`, with its name and parameters."""
    out = []
    for m in re.finditer(rf"\b(?:def|func)\s+({IDENT})\s*\(", text):
        try:
            end = _balanced(text, m.end() - 1)
        except Unreadable:
            continue
        out.append((m.start(), end, m.group(1), _params(text, m.end())))
    return out


def _assignments(text: str, name: str) -> list:
    """(right-hand side, its position) of every assignment to `name` in the file, parameter defaults left out. A
    right-hand side that a bracket or a string does not cover whole (a ternary, a `+` of lists) comes back as None
    in place of the text: Unreadable once that binding is used."""
    spans = _param_spans(text)
    out = []
    for m in re.finditer(rf"(?<![\w.]){re.escape(name)}\s*(?::\s*[^=\n]+?)?\s*=(?!=)\s*", text):
        if any(s <= m.start() < e for s, e, _, _ in spans):
            continue
        i = m.end()
        try:
            if i < len(text) and text[i] in "([":
                end = _balanced(text, i)
            else:
                s = re.match(r'f?"(?:\\.|[^"\\])*"', text[i:])
                if not s:
                    out.append((text[i:].split("\n", 1)[0].strip(), i))
                    continue
                end = i + s.end()
        except Unreadable:
            end = None
        out.append((text[i:end] if end is not None and _ends_statement(text, end) else None, i))
    for m in re.finditer(rf"(?<![\w.]){re.escape(name)}\s*(?:[-+*/%|&]=|\.(?:append|extend|insert)\()", text):
        out.append((None, m.start()))                       # changed in place: the scan cannot follow it
    return out


def _rhs(rhs):
    if rhs is None:
        raise Unreadable("an assignment the scan cannot read whole")
    return rhs


def _iterable(text: str, i: int, inline: bool = False):
    """(iterable, its end) of a loop header whose iterable starts at text[i]: a bracket or a name, followed only by `:`,
    `{` or `where` (or, `inline` for a comprehension, by its closing bracket or `if`)."""
    while i < len(text) and text[i] in " \t":
        i += 1
    if i < len(text) and text[i] in "([":
        end = _balanced(text, i)
    else:
        m = re.match(rf"{IDENT}(?:\s*\.\s*{IDENT})*", text[i:])
        if not m:
            raise Unreadable(text[i:i + 40])
        end = i + m.end()
    rest = text[end:].lstrip(" \t")
    ok = rest[:1] in (":", "{", "\n", "") or re.match(r"where\b", rest)
    if inline:
        ok = rest[:1] in ("]", ")", "}") or re.match(r"if\b", rest)
    if not ok:
        raise Unreadable(text[i:].split("\n", 1)[0])
    return text[i:end], end


def _py_block_end(text: str, start: int) -> int:
    """The end of the Python block whose header line holds text[start]: the lines indented deeper than the header."""
    ls = text.rfind("\n", 0, start) + 1
    line = text[ls:]
    indent = len(line) - len(line.lstrip(" \t"))
    end = text.find("\n", start)
    if end < 0:
        return len(text)
    j = end + 1
    while j < len(text):
        nl = text.find("\n", j)
        nl = len(text) if nl < 0 else nl
        ln = text[j:nl]
        if ln.strip():
            if len(ln) - len(ln.lstrip(" \t")) <= indent:
                break
            end = nl
        j = nl + 1
    return end


def _brace_block_end(text: str, i: int) -> int:
    """The end of the first `{...}` from text[i] that is not inside a bracket (a Swift body after its header)."""
    depth, quote, j = 0, None, i
    while j < len(text):
        c = text[j]
        if quote:
            if c == "\\":
                j += 1
            elif c == quote:
                quote = None
        elif c == '"':
            quote = c
        elif c in "([":
            depth += 1
        elif c in ")]":
            depth -= 1
        elif c == "{" and depth <= 0:
            return _balanced(text, j)
        j += 1
    raise Unreadable(text[i:i + 40])


def _enclosing(text: str, pos: int) -> int:
    """The index of the bracket left open at `pos` (-1 when none)."""
    depth, j = 0, pos - 1
    while j >= 0:
        if text[j] in ")]}":
            depth += 1
        elif text[j] in "([{":
            if depth == 0:
                return j
            depth -= 1
        j -= 1
    return -1


def _elements(text: str, pos: int, expr: str, ctx: dict, depth: int, first: bool = False) -> set:
    """The values a loop over `expr` gives (`first`: the first element of each tuple). Every element must be read."""
    expr = expr.strip()
    if depth > 8:
        raise Unreadable(expr)
    if expr[:1] in "([":
        out = set()
        for item in (a for a in _args(expr, 1) if a):
            if first:
                if item[:1] != "(":
                    raise Unreadable(item)
                item = _args(item, 1)[0]
            out |= _values(text, pos, item, ctx, depth + 1)
        return out
    m = re.fullmatch(rf"({IDENT})(?:\s*\.\s*(?:filter|sorted|reversed)\b.*)?", expr, re.S)
    if m:
        found = _assignments(text, m.group(1))
        if found:
            out = set()
            for rhs, at in found:
                out |= _elements(text, at, _rhs(rhs), ctx, depth + 1, first)
            return out
    raise Unreadable(expr)


def _closure_receiver(text: str, pos: int):
    """The list a Swift `$0` at `pos` runs over: `[..].contains {`, `name.filter {` and the like."""
    depth, j = 0, pos - 1
    while j >= 0:
        if text[j] == "}":
            depth += 1
        elif text[j] == "{":
            if depth == 0:
                break
            depth -= 1
        j -= 1
    return _receiver_before(text, j)


def _receiver_before(text: str, j: int):
    """(receiver, its position) of the Swift closure whose `{` is text[j]."""
    m = CLOSURE.search(text[:max(j, 0)].rstrip())
    if j < 0 or not m:
        raise Unreadable("$0")
    if m.group(1) != "]":
        return m.group(1), m.start(1)
    k, depth = m.start(1), 0
    while k >= 0:
        if text[k] in ")]":
            depth += 1
        elif text[k] in "([":
            depth -= 1
            if depth == 0:
                return text[k:m.start(1) + 1], k
        k -= 1
    raise Unreadable("$0")


def _params(text: str, i: int) -> list:
    """[(name, default or None)] of the parameter list that starts after text[i - 1] (Python `self` left out)."""
    out = []
    for p in _args(text, i):
        head, eq, default = p.partition("=")
        words = head.split(":")[0].split()
        out.append((words[-1] if words else "", default.strip() if eq else None))
    return out[1:] if out[:1] and out[0][0] == "self" else out


def _name(text: str, pos: int, name: str, ctx: dict, depth: int) -> set:
    """The values of the bare name `name` at `pos`: from the innermost binding whose extent holds `pos` (a loop or a
    comprehension, a Swift closure `{ name in`, a parameter of a local helper), else from every assignment to it in
    the file; never from a constant of another file. A loop that ended before `pos` proves nothing."""
    n = re.escape(name)
    swift = ctx["here"].endswith(".swift")
    cands = []                                   # (extent start, how, data) for bindings whose extent holds pos

    def add(start, end, how, data):
        if start <= pos < end:
            cands.append((start, how, data))

    for how, rx in (("loop", rf"\bfor\s+{n}\s+in\s+"), ("pair", rf"\bfor\s+\(?\s*{n}\s*,\s*{IDENT}\s*\)?\s+in\s+")):
        for m in re.finditer(rx, text):
            ls = text.rfind("\n", 0, m.start()) + 1
            if swift:
                if m.start() < pos:
                    try:
                        end = _brace_block_end(text, m.end())
                    except Unreadable:
                        end = len(text)
                    add(m.start(), end, how, (m.end(), False))
            elif text[ls:m.start()].strip() == "":                    # a for statement
                if m.start() < pos:
                    add(m.start(), _py_block_end(text, m.start()), how, (m.end(), False))
            else:                                                      # a comprehension: the bracket around it
                k = _enclosing(text, m.start())
                if k >= 0:
                    add(k, _balanced(text, k), how, (m.end(), True))
    if swift:
        for m in re.finditer(rf"\{{\s*\(?\s*{n}\s*\)?\s+in\b", text[:pos]):
            add(m.start(), _balanced(text, m.start()), "closure", m.start())
    for start, end, fname, ps in _param_spans(text):
        names = [p for p, _ in ps]
        if name in names and start < pos:
            body = _brace_block_end(text, end) if swift else _py_block_end(text, start)
            add(start, body, "param", (fname, names.index(name), ps[names.index(name)][1]))
    assigns = _assignments(text, name)
    if not cands and assigns:
        cands.append((0, "assign", assigns))
    if not cands:
        raise Unreadable(f"{name} is not bound around this call in this file")
    start, how, data = max(cands, key=lambda c: c[0])
    if how != "assign" and any(start < at < pos for _, at in assigns):
        raise Unreadable(f"{name} is assigned again before this call")
    if how in ("loop", "pair"):
        expr, _end = _iterable(text, data[0], inline=data[1])
        return _elements(text, data[0], expr, ctx, depth + 1, first=how == "pair")
    if how == "closure":
        recv, rpos = _receiver_before(text, data)
        return _elements(text, rpos, recv, ctx, depth + 1)
    if how == "assign":
        out = set()
        for rhs, at in data:
            out |= _values(text, at, _rhs(rhs), ctx, depth + 1)
        return out
    fname, idx, default = data
    out, calls = set(), 0
    if default is not None:
        out |= _values(text, pos, default, ctx, depth + 1)
    for c in re.finditer(rf"(?<!def )(?<!func )\b{re.escape(fname)}\(", text):
        args = _args(text, c.end())
        if idx < len(args):
            calls += 1
            out |= _values(text, c.start(), args[idx], ctx, depth + 1)
    if not calls:
        raise Unreadable(f"parameter {name} of {fname} has no caller in this file")
    return out


def _qualified(expr: str, ctx: dict) -> set:
    """`Owner.NAME`: the value of the constant NAME declared by Owner (a Swift type in the declaring file, the Python
    module of that name, or self/Self in the same file). The same name declared elsewhere never counts."""
    owner, name = expr.rsplit(".", 1)
    owner = owner.split(".")[-1]
    # a Python module imported under another name in the referring file (`from . import build as B`)
    alias = re.search(rf"\bimport\s+({IDENT})\s+as\s+{re.escape(owner)}\b", ctx.get("text", ""))
    if alias:
        owner = alias.group(1)
    out = set()
    for f, value, ftext in ctx["decl"].get(name, []):
        if (owner in ("self", "Self") and f == ctx["here"]) or Path(f).stem == owner or \
                re.search(rf"\b(?:enum|struct|class|extension|actor)\s+{re.escape(owner)}\b", ftext):
            out.add(value)
    if not out:
        raise Unreadable(expr)
    return out


def _values(text: str, pos: int, expr: str, ctx: dict, depth: int = 0) -> set:
    """Every string the expression `expr` at `pos` can be: a literal, a concatenation, a constant of a named owner, a
    name bound in the same file, or a Swift `$0`. Anything else raises Unreadable (the suffix test then fails)."""
    expr = expr.strip()
    if depth > 8:
        raise Unreadable(expr)
    parts = _split_plus(expr)
    if len(parts) > 1:
        out = {""}
        for p in parts:
            out = {a + b for a in out for b in _values(text, pos, p, ctx, depth + 1)}
        return out
    m = STRING.match(expr)
    if m:
        return {INTERP.sub("1", m.group(1))}
    if QUALIFIED.match(expr):
        return _qualified(expr, ctx)
    if expr == "$0":
        recv, rpos = _closure_receiver(text, pos)
        return _elements(text, rpos, recv, ctx, depth + 1)
    if re.fullmatch(IDENT, expr):
        return _name(text, pos, expr, ctx, depth + 1)
    raise Unreadable(expr)


def written_suffixes(sources: dict) -> tuple:
    """(suffixes, problems): every suffix the sources pass to a sidecar helper, plus every *SUFFIX constant.
    A non-literal argument counts only when its values are read in its own file, or it names a constant of a named
    owner (`Type.name`); anything else is a problem: the author must classify it or extend the scan."""
    decl = {}
    for f, text in sources.items():
        for n, v in CONSTANT.findall(text):
            decl.setdefault(n, []).append((f, v, text))
    found, problems = set(), []
    for name, text in sources.items():
        if Path(name).name in DEFINITIONS:
            continue
        ctx = {"decl": decl, "here": name, "text": text}
        for m in SIDECAR_CALL.finditer(text):
            args = _args(text, m.end())
            if len(args) < 2:
                continue
            arg = args[-1].strip()
            try:
                found.update(_values(text, m.start(), arg, ctx))
            except Unreadable as e:
                problems.append(f"{name}: unreadable sidecar suffix {arg!r} ({e})")
    found.update(v for vs in decl.values() for _, v, _ in vs)
    return found, problems


def _real_sources() -> dict:
    out = {}
    for d, pattern in SOURCE_DIRS:
        for p in sorted((APP / d).rglob(pattern)):
            sp = p.as_posix()
            if any(part in sp for part in SKIP_PARTS):
                continue
            out[sp] = p.read_text(encoding="utf-8", errors="replace")
    return out


def _unclassified(sources: dict) -> list:
    found, problems = written_suffixes(sources)
    return sorted(s for s in found if C.sidecar_class(s) is None) + problems


def test_every_sidecar_suffix_the_code_writes_has_a_class():
    sources = _real_sources()
    assert len(sources) > 100                                  # the scan really read the code
    found, problems = written_suffixes(sources)
    assert problems == []
    for must in (".tips.jsonl", ".voices.json", ".speakers.json", ".sheet.json", ".outlang.json", ".prompts.json",
                 ".prep-usage.json", ".sheet.reuse.json", ".agenda.json", ".brief.orig.md", ".cards.json", ".analysis.json"):
        assert must in found, f"the scan lost {must}"
    assert _unclassified(sources) == [], "a suffix without a class: say in sx3/classify.py whether it holds voice data"


def test_a_new_sidecar_suffix_without_a_class_fails():
    synthetic = {
        "recorder/src/new_feature.py": 'p = sidecar_of(md, ".brand-new.json")\nq = CL.sidecar(base, ".tips.jsonl")\n',
        "app/Sources/LiveTips/NewThing.swift": 'let f = CallLayout.sidecar(of: file, ".fresh-idea.jsonl")\n',
        "spikes/m0/livetips_m0/odd.py": "p = sidecar(base, some_variable)\n",
    }
    bad = _unclassified(synthetic)
    assert ".brand-new.json" in bad and ".fresh-idea.jsonl" in bad
    assert ".tips.jsonl" not in bad
    assert any("some_variable" in b for b in bad)


def test_a_new_suffix_inside_a_scanned_list_fails():
    synthetic = {"app/Sources/LiveTips/X.swift": 'static let runFiles = ["brief.md"]\nfor ext in [".brief.md", ".mystery.json"] {\n    CallLayout.sidecar(base, ext)\n}\n'}
    assert ".mystery.json" in _unclassified(synthetic)


@pytest.mark.parametrize("src", [
    'for ext in (".mystery.json",):\n    CL.sidecar(base, ext)\n',
    'for suffix in [".mystery.json"]:\n    CL.sidecar(base, suffix)\n',
    'EXTS = (".mystery.json",)\nfor ext in EXTS:\n    CL.sidecar(base, ext)\n',
    'for ext in [".tips.jsonl", other]:\n    CL.sidecar(base, ext)\n',                 # an element the scan cannot read
    'def write(base, suffix):\n    CL.sidecar(base, suffix)\n',                        # a parameter with no caller here
    'for ext in [".tips.jsonl"]:\n    pass\nfor ext in EXTS:\n    CL.sidecar(base, ext)\n',   # an earlier list proves nothing
    'for ext in [".tips.jsonl"] + EXTRA:\n    CL.sidecar(base, ext)\n',                # a partly read iterable
    'EXTS = (".tips.jsonl",)\nfor ext in EXTS + MORE:\n    CL.sidecar(base, ext)\n',
    'ext = ".tips.jsonl" if a else ".mystery.json"\nCL.sidecar(base, ext)\n',            # a partly read assignment
    'ext = ".mystery.json"\nif a:\n    ext = ".tips.jsonl"\nCL.sidecar(base, ext)\n',    # every assignment counts
    'def write(base, ext=".tips.jsonl"):\n    CL.sidecar(base, ext)\nwrite(b, ".mystery.json")\n',  # callers beat no default
    # a binding counts only around the call: an earlier loop that ended proves nothing
    'for ext in [".tips.jsonl"]:\n    CL.sidecar(base, ext)\npaths = [CL.sidecar(base, ext) for ext in (".mystery.json",)]\n',
    'ext = ".tips.jsonl"\next += ".bak"\nCL.sidecar(base, ext)\n',
])
def test_an_indirect_suffix_counts_only_when_its_values_are_read(src):
    assert _unclassified({"spikes/m0/livetips_m0/new.py": src}), src


def test_a_swift_closure_over_a_new_suffix_fails():
    src = {"app/Sources/LiveTips/X.swift": 'let p = [".mystery.json"].map { CallLayout.sidecar(base, $0) }\n'}
    assert ".mystery.json" in _unclassified(src)
    named = {"app/Sources/LiveTips/Y.swift": 'for ext in [".tips.jsonl"] { CallLayout.sidecar(base, ext) }\n'
                                             '[".mystery.json"].forEach { ext in CallLayout.sidecar(base, ext) }\n'}
    assert _unclassified(named)


def test_a_constant_named_like_a_loop_variable_does_not_cover_it():
    src = {"app/Sources/LiveTipsCore/A.swift": 'public static let suffix = ".analysis.json"\n',
           "spikes/m0/livetips_m0/b.py": 'for suffix in (".mystery.json",):\n    CL.sidecar(base, suffix)\n'}
    assert ".mystery.json" in _unclassified(src)


def test_indirect_forms_of_the_real_code_are_read():
    src = {
        "spikes/m0/livetips_m0/d.py": 'def derive(s, base):\n    def put(suffix, obj):\n        p = CL.sidecar(base, suffix)\n'
                                      '    put(".brief.md", 1)\n    put(".fresh.json", 2)\n',
        "spikes/m0/livetips_m0/r.py": 'for kind in ("tips", "llm"):\n    p = CL.sidecar(b, ".app." + kind + ".jsonl")\n',
        "app/Sources/LiveTips/P.swift": 'static let runFiles = ["brief.md", "newfile.json"]\n'
                                        'let have = runFiles.filter { fm.fileExists(atPath: CallLayout.sidecar(base, "." + $0)) }\n'
                                        'for f in have { CallLayout.sidecar(base, "." + f) }\n',
        "app/Sources/LiveTipsCore/C.swift": 'let has = [".brief.md", ".sheet.json"].contains { fm.fileExists(atPath: CallLayout.sidecar(stem, $0)) }\n',
    }
    found, problems = written_suffixes(src)
    assert problems == [], problems
    assert {".brief.md", ".fresh.json", ".app.tips.jsonl", ".app.llm.jsonl", ".newfile.json", ".sheet.json"} <= found
    assert _unclassified(src) == [".fresh.json", ".newfile.json"]


def test_constants_and_interpolated_suffixes_are_read():
    src = {"spikes/m0/livetips_m0/a.py": 'NEW_SUFFIX = ".newconst.json"\np = CL.sidecar(base, NEW_SUFFIX)\nq = sidecar(base, f".sheet.v{n}.json")\n',
           "app/Sources/B.swift": 'let p = CallLayout.sidecar(stem, ".sheet.v\\(max(a + 1, b + 1)).json")\n'}
    found, problems = written_suffixes(src)
    assert problems == [] and ".newconst.json" in found and ".sheet.v1.json" in found
    assert _unclassified(src) == [".newconst.json"]


def test_a_qualified_constant_counts_only_from_its_owner():
    owner = {"app/Sources/LiveTipsCore/CallUsageEvents.swift": 'enum CallUsageEvents {\n    static let prepSuffix = ".prep-usage.json"\n}\n'}
    ok = dict(owner, **{"app/Sources/LiveTips/E.swift": 'let p = CallLayout.sidecar(base, CallUsageEvents.prepSuffix)\n'})
    assert written_suffixes(ok)[1] == []
    for arg in ("p.prepSuffix", "self.prepSuffix", "Other.prepSuffix"):
        bad = dict(owner, **{"spikes/m0/livetips_m0/x.py": f"q = CL.sidecar(base, {arg})\n"})
        assert written_suffixes(bad)[1], arg

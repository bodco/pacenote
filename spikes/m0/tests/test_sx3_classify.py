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
        f"live/{FOLDER}/.work/web/mike.txt", f"live/{FOLDER}/{CALL}.tips.jsonl",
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
    assert k(f"live/{FOLDER}/.work/web/example.com/a-b.txt") == "web_pages"
    assert k("live/google/google-file-abc.md") == "google_copy"
    assert k("live/commitments.jsonl") == "register"
    assert k("live/lessons.md") == "lessons"
    assert k(f"video/{CALL}.recording.json") == "recording_meta"
    assert k(f"video/{CALL}.recording.m4a") == "recording"
    assert k(f"video/{CALL}.recording-2.mp4") == "recording"
    assert k("Budget/plan.xlsx") == "project_file"


def test_a_recording_is_pacenote_only_with_its_recording_json():
    mp4 = f"video/{CALL}.recording.mp4"
    assert C.classify(mp4, names={mp4}).origin == "own"
    assert C.classify(mp4, names={mp4, f"video/{CALL}.recording.json"}).origin == "pacenote"
    assert C.classify(f"video/{CALL}.recording-2.mp4", names={f"video/{CALL}.recording.json"}).origin == "pacenote"
    assert C.classify(mp4).origin == "pacenote"           # without a listing the name decides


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
LITERAL = re.compile(r'^f?"(\.[^"]*)"$')
INTERP = re.compile(r"\\\([^()]*(?:\([^()]*\)[^()]*)*\)|\{[^}]*\}")
# Arguments that carry no suffix text of their own: the helpers' own parameters and loop variables whose
# values come from the lists scanned below (a name here is a deliberate decision, not a default).
INDIRECT = {"suffix", "suffix: str", "_ suffix: String", "ext", "$0", '"." + $0', '"." + f',
            '"." + kind + ".json"', '".app." + kind + ".jsonl"'}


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


def _list_literals(text: str, opener: str, dotted: bool = True) -> list:
    """The string literals of every list or tuple whose opening bracket ends `opener`: ".x.json" (dotted), or bare
    names such as "brief.md" that the code joins to a dot (then returned with the dot)."""
    found = []
    for m in re.finditer(opener, text):
        depth, i, start = 0, m.end() - 1, m.end() - 1
        while i < len(text):
            if text[i] in "([":
                depth += 1
            elif text[i] in ")]":
                depth -= 1
                if depth == 0:
                    break
            i += 1
        body = text[start:i]
        found += re.findall(r'"(\.[A-Za-z0-9._-]+)"', body) if dotted else ["." + s for s in re.findall(r'"([A-Za-z0-9][A-Za-z0-9._-]*)"', body)]
    return found


def written_suffixes(sources: dict) -> tuple:
    """(suffixes, problems): every suffix the sources pass to a sidecar helper, or list for a loop that does.
    A problem is an argument this scan cannot read; the author must classify it or extend the scan."""
    consts = [pair for text in sources.values() for pair in CONSTANT.findall(text)]
    const_names = {n for n, _ in consts}
    found, problems = set(), []
    for name, text in sources.items():
        if Path(name).name in DEFINITIONS:
            continue
        for m in SIDECAR_CALL.finditer(text):
            args = _args(text, m.end())
            if len(args) < 2:
                continue
            arg = args[-1].strip()
            lit = LITERAL.match(arg)
            if lit:
                found.add(INTERP.sub("1", lit.group(1)))
            elif arg.split(".")[-1] in const_names:
                pass                                               # its value is added below
            elif arg not in INDIRECT:
                problems.append(f"{name}: unreadable sidecar suffix {arg!r}")
        # lists the loops above draw from
        for opener in (r"for ext in \[", r"for suffix, obj in \(", r"\bput\("):
            found.update(_list_literals(text, opener))
        found.update(_list_literals(text, r"runFiles\s*=\s*\[", dotted=False))      # joined as "." + name
        for kind in _list_literals(text, r"for kind, values in \(", dotted=False):    # "." + kind + ".json"
            found.add(kind + ".json")
        if '".app." + kind + ".jsonl"' in text:
            for kind in _list_literals(text, r"for kind in \(", dotted=False):        # ".app." + kind + ".jsonl"
                found.add(".app" + kind + ".jsonl")
    found.update(v for _, v in consts)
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
    synthetic = {"app/Sources/LiveTips/X.swift": 'static let runFiles = ["brief.md"]\nfor ext in [".brief.md", ".mystery.json"] {\n}\n'}
    assert ".mystery.json" in _unclassified(synthetic)


def test_constants_and_interpolated_suffixes_are_read():
    src = {"spikes/m0/livetips_m0/a.py": 'NEW_SUFFIX = ".newconst.json"\np = CL.sidecar(base, NEW_SUFFIX)\nq = sidecar(base, f".sheet.v{n}.json")\n',
           "app/Sources/B.swift": 'let p = CallLayout.sidecar(stem, ".sheet.v\\(max(a + 1, b + 1)).json")\n'}
    found, problems = written_suffixes(src)
    assert problems == [] and ".newconst.json" in found and ".sheet.v1.json" in found
    assert _unclassified(src) == [".newconst.json"]

"""PB-408: one vocabulary for the Mac app, the Windows app and the docs.

The list of terms is docs/en/vocabulary.md and docs/uk/vocabulary.md. This test finds the forbidden words in the
string files (the Mac tables, the Windows tables, the tips window page) and in the user docs. Only what people read
is checked: code identifiers, file names and string keys keep their old names on purpose.
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).absolute().parents[2]
MAC_I18N = ROOT / "app" / "Resources" / "i18n"
WIN_I18N = ROOT / "win" / "app" / "src" / "i18n"

# The prepared document is the Meeting Sheet, in English and in Ukrainian. "briefly" is an adverb and stays.
BRIEF_EN = re.compile(r"\bbriefs?\b", re.I)
BRIEF_UK = re.compile("бриф", re.I)
# What a Windows user must never read (criterion 3): the Mac by name, in either language.
MAC_WORDS = re.compile(r"\bMacs?\b|macOS|\bМак(?:а|у|ом|и|ів)?\b|\bМаці\b|\bМаку\b|\bМаком\b")
# A Windows-visible text may name the Mac only here, with the reason.
_PLAN_ON_MAC = "PB-454: says where plan accounts run for apps (rules/apps.yaml section 9: only on a Mac)"
MAC_ALLOWED: dict[str, str] = {
    "apps.en.json:apps.win.plan.text": _PLAN_ON_MAC,
    "apps.uk.json:apps.win.plan.text": _PLAN_ON_MAC,
}


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def win_tables(lang: str) -> dict[str, str]:
    """Every Windows table of one language (their own files, not shared.json)."""
    out: dict[str, str] = {}
    for p in sorted(WIN_I18N.glob("*.json")):
        if p.name == "shared.json":
            continue
        stem = p.name[: -len(".json")]
        if stem == lang or stem.endswith("." + lang):
            for k, v in load(p).items():
                out[f"{p.name}:{k}"] = v
    return out


def shared_from_mac(lang: str) -> dict[str, str]:
    """The Mac strings the Windows window reuses under the Mac's keys (shared.json)."""
    mac = load(MAC_I18N / f"{lang}.json")
    return {f"shared:{k}": mac[k] for k in load(WIN_I18N / "shared.json")}


def brief_hits(texts: dict[str, str], lang: str) -> list[str]:
    pat = BRIEF_EN if lang == "en" else BRIEF_UK
    return [k for k, v in texts.items() if isinstance(v, str) and pat.search(v)]


def test_checker_sees_the_old_words():
    assert BRIEF_EN.search("Prepare brief") and BRIEF_EN.search("the briefs")
    assert not BRIEF_EN.search("The last 10 notes, briefly")
    assert BRIEF_UK.search("Брифу ще немає") and not BRIEF_UK.search("Meeting Sheet ще немає")
    assert MAC_WORDS.search("Signed in with this Mac") and MAC_WORDS.search("Вхід з цього Мака")
    assert MAC_WORDS.search("Лише на цьому Маку") and not MAC_WORDS.search("This computer only")


def test_mac_tables_say_meeting_sheet_not_brief():
    assert brief_hits(load(MAC_I18N / "en.json"), "en") == []
    assert brief_hits(load(MAC_I18N / "uk.json"), "uk") == []


def test_windows_tables_say_meeting_sheet_not_brief():
    assert brief_hits(win_tables("en"), "en") == []
    assert brief_hits(win_tables("uk"), "uk") == []


def test_windows_never_says_mac():
    for lang in ("en", "uk"):
        seen = {**win_tables(lang), **shared_from_mac(lang)}
        bad = [k for k, v in seen.items() if isinstance(v, str) and MAC_WORDS.search(v) and k not in MAC_ALLOWED]
        assert bad == [], (lang, bad)


def test_allowed_mac_words_are_real_and_explained():
    seen = {**win_tables("en"), **win_tables("uk"), **shared_from_mac("en"), **shared_from_mac("uk")}
    for k, why in MAC_ALLOWED.items():
        assert k in seen and why, k


def tips_window_text() -> list[tuple[int, str]]:
    """Lines of the tips window page that hold words people read (comments and the identifiers around them skipped)."""
    out = []
    for n, line in enumerate((ROOT / "app" / "Resources" / "tips" / "tips.js").read_text(encoding="utf-8").splitlines(), 1):
        if line.lstrip().startswith("//"):
            continue
        out.append((n, line.split("   // ")[0]))
    return out


class _TipsEn:
    """A capital Brief is always a word people read (the identifiers are lower case); lower case only in a phrase."""

    CAP = re.compile(r"\bBrief\b")
    PHRASE = re.compile(r"[A-Za-z] brief\b|\bbrief ready|\bbriefs\b", re.I)  # a word, a space, brief: never an identifier

    def search(self, line: str):
        return self.CAP.search(line) or self.PHRASE.search(line)


TIPS_EN = _TipsEn()


def test_tips_window_page_uses_meeting_sheet():
    bad = [n for n, line in tips_window_text() if TIPS_EN.search(line) or BRIEF_UK.search(line)]
    assert bad == [], bad


def test_tips_window_page_never_says_mac_on_windows():
    # the page is the same on both systems: its own words say "computer"
    bad = [n for n, line in tips_window_text() if MAC_WORDS.search(line)]
    assert bad == [], bad


def user_text(path: Path) -> str:
    """Prose of a doc: fenced code, inline code and link targets removed (file names and settings keep their names)."""
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    text = re.sub(r"`[^`\n]*`", "", text)
    text = re.sub(r"\]\([^)]*\)", "]", text)
    return text


def doc_files() -> list[Path]:
    files = sorted((ROOT / "docs" / "en").rglob("*.md")) + sorted((ROOT / "docs" / "uk").rglob("*.md"))
    return files + [ROOT / "README.md", ROOT / "README.uk.md"]


def test_docs_say_meeting_sheet_not_brief():
    bad = []
    for p in doc_files():
        for n, line in enumerate(user_text(p).splitlines(), 1):
            if BRIEF_EN.search(line) or BRIEF_UK.search(line):
                bad.append(f"{p.relative_to(ROOT).as_posix()}:{n}")
    assert bad == [], bad


GLOSSARY = {"en": ROOT / "docs" / "en" / "vocabulary.md", "uk": ROOT / "docs" / "uk" / "vocabulary.md"}
MUST_HAVE = ("Prepare", "Refresh", "Meeting Sheet", "Start call", "Mine", "Theirs", "Listening", "Recording only",
             "your computer")


def rows(path: Path) -> list[list[str]]:
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if line.startswith("|") and len(cells) >= 3 and not set(cells[0]) <= set("-: "):
            out.append(cells)
    return out[1:]  # the header row


def test_glossary_exists_in_both_languages_with_the_same_terms():
    for lang, path in GLOSSARY.items():
        assert path.exists(), lang
        assert chr(0x2014) not in path.read_text(encoding="utf-8"), lang
    en, uk = rows(GLOSSARY["en"]), rows(GLOSSARY["uk"])
    assert len(en) == len(uk) >= 7
    assert [r[0] for r in en] == [r[0] for r in uk], "the English term column is the key and must match"
    text = " ".join(" ".join(r) for r in en)
    for term in MUST_HAVE:
        assert term in text, term
    # the glossary itself must obey the rule it states: the document is the Meeting Sheet
    assert not BRIEF_UK.search(" ".join(r[1] for r in uk)), "the Use column must not use the old word"

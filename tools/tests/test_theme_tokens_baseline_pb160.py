"""PB-160 task 1: package version 1.1.0 is open, and today's generated outputs are frozen as fixtures under
tools/tests/fixtures/pb160/. The fixtures are the baseline the later tasks of PB-160 diff against; the fixture tests
stay green on this task and tell the later tasks exactly what moved."""
import re
from pathlib import Path

ROOT = Path(__file__).absolute().parents[2]
FIX = ROOT / "tools" / "tests" / "fixtures" / "pb160"
PKG = ROOT / "Packages" / "PacenoteDesign"
BEGIN = "/* BEGIN GENERATED THEMES"

# fixture file -> repo file it freezes (byte for byte)
WHOLE_FILES = {
    "PNTheme+Tokens.swift.txt": PKG / "Sources" / "PacenoteDesign" / "PNTheme+Tokens.swift",
    "tips-tokens.css.txt": ROOT / "app" / "Resources" / "tips" / "tokens.css",
}
# the web outputs (theme.css, webtheme_tokens.py) moved in task 4 (web Classic from _classic.js);
# test_theme_web_classic_pb160.py compares them with web-theme.css.txt and web-webtheme_tokens.py.txt.


def read(p):
    return p.read_bytes().decode("utf-8")


def test_the_lock_and_the_changelog_follow_the_package_version():
    # 1.1.0 opened with PB-160; 1.2.0 added Daybook
    version = (PKG / "VERSION").read_text().strip()
    assert tuple(map(int, version.split("."))) >= (1, 1, 0)
    lock = (PKG / "themes.lock").read_text()
    assert lock.startswith("version " + version + "\nsource-sha256 ")
    assert re.search(r"^## " + re.escape(version) + "$", (PKG / "CHANGELOG.md").read_text(), re.M)


def test_lock_follows_the_source_with_the_shared_file_in_it():
    # task 2 of PB-160: _shared.js joined the source, so the hash of 1.0.0 is gone by design (spec 2.1, 13)
    lock = (PKG / "themes.lock").read_text()
    assert "6886d7e44c0112949cc5d785a77a6ee04d90a9f4c1b8c38c298fb4c97a42bbf5" not in lock
    assert (ROOT / "design" / "themes" / "_shared.js").exists()


SPACE_LINE = "  --space-1:4px; --space-2:8px; --space-3:12px; --space-4:16px; --space-5:20px; --space-6:24px;\n"


def without_generated_space(name, text):
    """the generated spacing (task 2) and Classic (task 3) cut out, so the rest can be compared with the task 1 fixture
    byte for byte: the Swift file up to the generated PN.Space, the tips file from the GENERATED THEMES block on (its
    hand-written :root part and the Classic block are compared in test_theme_classic_pb160.py)"""
    if name == "PNTheme+Tokens.swift.txt":
        return text[:text.index("\nextension PN {")]
    if name == "tips-tokens.css.txt":
        text = text[text.index(BEGIN):]
        i = text.index(":root{")
        return text[:i] + text[text.index("}\n", i) + 2:]
    return text


def without_daybook(name, text):
    """Daybook (1.2.0) cut out: what is left must still be the frozen outputs, so the new style moved no other one."""
    if name == "PNTheme+Tokens.swift.txt":
        text = text.replace("_themes.js, themes.volya.js and themes.daybook.js.", "_themes.js and design/themes/themes.volya.js.")
        text = re.sub(r"    public static let daybook(Light|Dark) = PNTheme\(.*?hairline: \S+\)\n\n", "", text, flags=re.S)
    elif name == "tips-tokens.css.txt":
        text = re.sub(r'\[data-style="daybook"\][^{]*\{.*?\n\}\n', "", text, flags=re.S)
    return text


def test_generated_outputs_equal_the_frozen_fixtures():
    # task 2 moves only the spacing: the app outputs differ by the spacing lines
    for name, src in WHOLE_FILES.items():
        assert (FIX / name).exists(), name
        got, want = read(src), read(FIX / name)
        if name == "tips-tokens.css.txt":
            want = want[want.index(BEGIN):]
        assert without_daybook(name, without_generated_space(name, got)) == want, f"{src.relative_to(ROOT)} differs from fixtures/pb160/{name}"


# The frozen Classic of PNTheme.swift and the hand-written part of the tips :root moved into generated blocks in task 3;
# test_theme_classic_pb160.py compares them with PNTheme.classic.swift.txt and tips-root.css.txt.


def test_fixtures_hold_no_long_dash():
    for f in FIX.iterdir():
        assert chr(0x2014) not in read(f), f.name

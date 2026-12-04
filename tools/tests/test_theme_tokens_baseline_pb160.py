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
    "web-theme.css.txt": ROOT / "design" / "themes" / "web" / "theme.css",
    "web-webtheme_tokens.py.txt": ROOT / "design" / "themes" / "web" / "webtheme_tokens.py",
}


def read(p):
    return p.read_bytes().decode("utf-8")


def classic_swift(text):
    """PNTheme.classic(dark:) in PNTheme.swift, from its MARK comment to just before classicLight"""
    i = text.index("    // MARK: Classic")
    j = text.index("    public static let classicLight", i)
    return text[i:j]


def tips_root(text):
    """the hand-written part of the tips tokens.css: the :root blocks before the GENERATED themes"""
    return text[:text.index(BEGIN)]


def test_package_version_is_1_1_0_and_the_lock_follows_it():
    assert (PKG / "VERSION").read_text().strip() == "1.1.0"
    lock = (PKG / "themes.lock").read_text()
    assert lock.startswith("version 1.1.0\nsource-sha256 ")
    assert re.search(r"^## 1\.1\.0$", (PKG / "CHANGELOG.md").read_text(), re.M)


def test_lock_follows_the_source_with_the_shared_file_in_it():
    # task 2 of PB-160: _shared.js joined the source, so the hash of 1.0.0 is gone by design (spec 2.1, 13)
    lock = (PKG / "themes.lock").read_text()
    assert "6886d7e44c0112949cc5d785a77a6ee04d90a9f4c1b8c38c298fb4c97a42bbf5" not in lock
    assert (ROOT / "design" / "themes" / "_shared.js").exists()


SPACE_LINE = "  --space-1:4px; --space-2:8px; --space-3:12px; --space-4:16px; --space-5:20px; --space-6:24px;\n"


def without_generated_space(name, text):
    """the generated spacing (task 2) cut out, so the rest can be compared with the task 1 fixture byte for byte"""
    if name == "PNTheme+Tokens.swift.txt":
        return text[:text.index("\nextension PN {")]
    if name == "tips-tokens.css.txt":
        i = text.index(":root{", text.index(BEGIN))
        return text[:i] + text[text.index("}\n", i) + 2:]
    return text


def test_generated_outputs_equal_the_frozen_fixtures():
    # task 2 moves only the spacing: the web outputs stay byte for byte, the app outputs differ by the spacing lines
    for name, src in WHOLE_FILES.items():
        assert (FIX / name).exists(), name
        got, want = read(src), read(FIX / name)
        if name == "tips-tokens.css.txt":
            want = want.replace(SPACE_LINE, "")
        assert without_generated_space(name, got) == want, f"{src.relative_to(ROOT)} differs from fixtures/pb160/{name}"


def test_classic_swift_equals_the_frozen_fixture():
    swift = read(PKG / "Sources" / "PacenoteDesign" / "PNTheme.swift")
    assert classic_swift(swift) == read(FIX / "PNTheme.classic.swift.txt")


def test_tips_root_block_equals_the_frozen_fixture():
    want = read(FIX / "tips-root.css.txt")
    assert SPACE_LINE in want                      # task 1 had the hand-written scale here; task 2 generates it
    assert tips_root(read(ROOT / "app" / "Resources" / "tips" / "tokens.css")) == want.replace(SPACE_LINE, "")


def test_fixtures_hold_no_long_dash():
    for f in FIX.iterdir():
        assert chr(0x2014) not in read(f), f.name

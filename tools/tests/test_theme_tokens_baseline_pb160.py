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


def test_the_source_hash_did_not_change_when_1_1_0_was_opened():
    # the source of 1.0.0 had this hash; opening 1.1.0 changes only the version line (PB-160, task 1)
    lock = (PKG / "themes.lock").read_text()
    assert "6886d7e44c0112949cc5d785a77a6ee04d90a9f4c1b8c38c298fb4c97a42bbf5" in lock


def test_generated_outputs_equal_the_frozen_fixtures():
    for name, src in WHOLE_FILES.items():
        assert (FIX / name).exists(), name
        assert read(src) == read(FIX / name), f"{src.relative_to(ROOT)} differs from fixtures/pb160/{name}"


def test_classic_swift_equals_the_frozen_fixture():
    swift = read(PKG / "Sources" / "PacenoteDesign" / "PNTheme.swift")
    assert classic_swift(swift) == read(FIX / "PNTheme.classic.swift.txt")


def test_tips_root_block_equals_the_frozen_fixture():
    assert tips_root(read(ROOT / "app" / "Resources" / "tips" / "tokens.css")) == read(FIX / "tips-root.css.txt")


def test_fixtures_hold_no_long_dash():
    for f in FIX.iterdir():
        assert chr(0x2014) not in read(f), f.name

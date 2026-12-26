"""PB-397: Broadsheet's big numbers and words must not run letters together (tracking read from the Swift sources)."""
import re
from pathlib import Path

SRC = Path(__file__).absolute().parents[2] / "app" / "Sources" / "LiveTips"
LAYOUT = (SRC / "HomeLayout.swift").read_text(encoding="utf-8")
STATS = (SRC / "StatsScreen.swift").read_text(encoding="utf-8")


def _line(text, needle):
    m = re.search(r"^.*" + re.escape(needle) + r".*$", text, re.M)
    assert m, needle
    return m.group(0)


def test_home_numtrack_broadsheet_is_the_gentle_value():
    line = _line(LAYOUT, "var numTrack: CGFloat")
    assert "style == .broadsheet ? -0.02 :" in line, line


def test_other_styles_keep_their_number_tracking():
    line = _line(LAYOUT, "var numTrack: CGFloat")
    assert "style == .classic || style == .daybook ? -0.02 : 0" in line, line


def test_stats_broadsheet_tracking_is_the_gentle_value():
    line = _line(STATS, "private var numTrack: CGFloat")
    assert "t.style == .broadsheet ? -0.02 : 0" in line, line


# The big words (titles of Home, the preparation, Call setup) take dTrack, generated from design/themes/_themes.js.
ROOT = Path(__file__).absolute().parents[2]
THEMES_JS = (ROOT / "design" / "themes" / "_themes.js").read_text(encoding="utf-8")
TOKENS = (ROOT / "Packages" / "PacenoteDesign" / "Sources" / "PacenoteDesign" / "PNTheme+Tokens.swift").read_text(encoding="utf-8")
TIPS_CSS = (ROOT / "app" / "Resources" / "tips" / "tokens.css").read_text(encoding="utf-8")


def _theme_dtrack(name):
    m = re.search(r"public static let " + name + r" = PNTheme\(.*?dTrack: (\S+?),", TOKENS, re.S)
    assert m, name
    return m.group(1)


def test_broadsheet_source_word_tracking_is_the_gentle_value():
    line = _line(THEMES_JS, "const BS = {")
    assert "dLS:'-0.02em'" in line, line


def test_broadsheet_generated_word_tracking_is_the_gentle_value():
    assert _theme_dtrack("broadsheetLight") == "-0.02"
    assert _theme_dtrack("broadsheetDark") == "-0.02"
    blocks = re.findall(r'\[data-style="broadsheet"\][^{]*\{[^}]*?--pn-d-track:([^;]+);', TIPS_CSS)
    assert blocks == ["-0.02em", "-0.02em"], blocks


def test_other_styles_keep_their_word_tracking():
    want = {"roadbookDark": "0", "roadbookLight": "0", "volyaLight": "0", "volyaDark": "0",
            "daybookLight": "-0.02", "daybookDark": "-0.02"}
    assert {n: _theme_dtrack(n) for n in want} == want

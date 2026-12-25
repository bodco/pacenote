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

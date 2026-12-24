"""Open the Meeting Sheet on the card of a running call opened Get ready again after the preparation (24.12)."""
import re
from pathlib import Path

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "app" / "Sources" / "LiveTips").is_dir())
APP = ROOT / "app" / "Sources" / "LiveTips"


def read(name):
    return (APP / name).read_text(encoding="utf-8")


def test_the_button_opens_the_ready_sheet_in_every_style():
    for name in ("HomeWindow.swift", "Volya/VolyaHome.swift", "Daybook/DayHome.swift"):
        line = next(x for x in read(name).splitlines() if 'L("home.hero.openSheet")' in x)
        assert "openReadySheet()" in line and re.search(r"[hH]asBrief \? (home\.)?openReadySheet\(\)", line), name


def test_the_ready_sheet_is_shown_before_a_new_preparation():
    body = read("LivePrep.swift").split("static func openReady()")[1].split("\n    }\n")[0]
    assert body.index("SheetViewWindow.show") < body.index("PrepDocWindow.show") < body.index("return openSheet()")

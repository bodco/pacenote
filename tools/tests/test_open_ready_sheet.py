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


def test_the_running_calls_own_files_come_first_and_are_not_read_on_the_main_thread():
    body = read("LivePrep.swift").split("static func openReady()")[1].split("\n    }\n")[0]
    own = body.index("liveSheetPath")
    assert own < body.index("liveBriefPath") < body.index("SheetFiles.path(for: m)")
    assert '".sheet.json")' in body and '".brief.md")' in body, "the path is checked to be of the file being recorded"
    assert "fileExists" not in body
    poll = read("BackgroundStores.swift")
    assert poll.index("liveSheet = sheet") < poll.index("DispatchQueue.main.async", poll.index("liveSheet = sheet"))

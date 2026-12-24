"""PB-379: Daybook draws its own menus. A button Menu from SwiftUI (the system look) must not come back in the Daybook
folder; DayMenu (Daybook/DayMenu.swift) has the same shape. A right-click contextMenu stays native."""
import re
from pathlib import Path

ROOT = Path(__file__).absolute().parents[2]
SRC = ROOT / "app" / "Sources" / "LiveTips"
DAYBOOK = SRC / "Daybook"
# `Menu {`, `Menu(`, `Menu(L("x")) {`: not contextMenu, DayMenu, DayBarMenu, DayChipMenu, NSMenu, MenuStyle
PLAIN = re.compile(r"(?<![A-Za-z0-9_.])Menu\s*[{(]")
# Two menus whose items come from builders outside Daybook with system submenus (speakerMenu, OrgItemMenu): NEEDS in PB-379
HELD = ("speakerMenu(", "screen.rowMenu(")
PICKER = re.compile(r"(?<![A-Za-z0-9_.])Picker\s*\(")


def code(text):
    return "\n".join(re.sub(r"//.*$", "", line) for line in text.splitlines())


def test_no_system_menu_in_daybook():
    bad = []
    for f in sorted(DAYBOOK.glob("*.swift")):
        for n, line in enumerate(code(f.read_text(encoding="utf-8")).splitlines(), 1):
            if PLAIN.search(line) and not any(k in line for k in HELD):
                bad.append(f"{f.name}:{n}: {line.strip()}")
    assert not bad, "a plain Menu in Daybook (use DayMenu):\n" + "\n".join(bad)


def test_pickers_in_daybook_menus_are_rows_with_a_tick():
    # a Picker inside a DayMenu would draw a system control; the rows are DayMenuPick
    bad = []
    for name in ("DayCalls", "DayHome", "DayStats", "DayTasks"):
        text = code((DAYBOOK / f"{name}.swift").read_text(encoding="utf-8"))
        for n, line in enumerate(text.splitlines(), 1):
            if PICKER.search(line) and ".pickerStyle(.inline)" not in line and "DatePicker" not in line:
                bad.append(f"{name}.swift:{n}: {line.strip()}")
    assert not bad, "\n".join(bad)


def test_daymenu_is_built_only_when_it_opens_and_looks_like_daybook():
    t = (DAYBOOK / "DayMenu.swift").read_text(encoding="utf-8")
    assert "let content: () -> Content" in t, "the items are a closure, built when the menu opens"
    for token in ("PN.C.text", "t.homeText", "t.radiusCard", "DayMenuPlan.move", "NSPanel", "setAccessibilityRole"):
        assert token in t, token
    assert "\u2014" not in t


def test_call_page_menu_has_no_connect_row_and_the_groups_come_from_core():
    page = (DAYBOOK / "DayCallPage.swift").read_text(encoding="utf-8")
    assert "dayMoreItems(" in page and "barMenu" not in page.split("private func dayMore(")[1].split("private func dayPlaces")[0]
    bar = (SRC / "CallPage.swift").read_text(encoding="utf-8")
    old, new = bar.split("// MARK: the three-dot menu of the Daybook page (PB-379)")
    assert "DayMorePlan.layout" in new
    assert "crm.update.connect" not in new, "no Connect HubSpot row in the Daybook menu"
    # the other styles keep the row: barMenu is unchanged
    assert "crm.update.connect" in old
    core = (ROOT / "app" / "Sources" / "LiveTipsCore" / "DayMenuPlan.swift").read_text(encoding="utf-8")
    assert "\u2014" not in core

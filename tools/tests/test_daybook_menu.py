"""PB-379: Daybook draws its own menus. A button Menu from SwiftUI (the system look) must not come back on a screen a person
meets in Daybook: DayMenu in the Daybook folder, AppMenu (AppMenu.swift) in a view every style draws. A right-click
contextMenu stays native. ALLOWED lists every system Menu that is left, with the reason."""
import re
from pathlib import Path

ROOT = Path(__file__).absolute().parents[2]
SRC = ROOT / "app" / "Sources" / "LiveTips"
DAYBOOK = SRC / "Daybook"
# `Menu {`, `Menu(`, `Menu(L("x")) {`: not contextMenu, DayMenu, AppMenu, DayBarMenu, DayChipMenu, NSMenu, MenuStyle
PLAIN = re.compile(r"(?<![A-Za-z0-9_.])Menu\s*[{(]")
# file: (how many, why)
ALLOWED = {
    "AppMenu.swift": (2, "the wrapper: the system menu of the other styles and of a contextMenu"),
    "CallPage.swift": (2, "the bar and the turn name of the page of the other styles; Daybook has DayCallPage"),
    "HomeWindow.swift": (4, "Home of the other styles; Daybook has DayHome and DayCalls"),
    "StatsScreen.swift": (1, "Statistics of the other styles; Daybook has DayStats"),
    "Tracker.swift": (2, "the tracker of the other styles; Daybook has DayTasks"),
    "TranscribeWindow.swift": (1, "a submenu of a right-click contextMenu"),
    "Volya/VolyaHome.swift": (4, "Volya only"),
    "Volya/VolyaStats.swift": (1, "Volya only"),
    "Volya/VolyaTracker.swift": (1, "Volya only"),
}
PICKER = re.compile(r"(?<![A-Za-z0-9_.])Picker\s*\(")


def code(text):
    return "\n".join(re.sub(r"//.*$", "", line) for line in text.splitlines())


def test_no_system_menu_a_person_meets_in_daybook():
    found = {}
    for f in sorted(SRC.rglob("*.swift")):
        text = code(f.read_text(encoding="utf-8"))
        hits = [f"{text.count(chr(10), 0, m.start()) + 1}" for m in PLAIN.finditer(text)]
        if hits:
            found[f.relative_to(SRC).as_posix()] = hits
    bad = [f"{name}: lines {', '.join(hits)}" for name, hits in found.items() if len(hits) > ALLOWED.get(name, (0, ""))[0]]
    assert not bad, "a system Menu (use DayMenu in Daybook, AppMenu or AppSubMenu elsewhere):\n" + "\n".join(bad)
    stale = [name for name, (n, _) in ALLOWED.items() if len(found.get(name, [])) != n]
    assert not stale, f"the allow list is out of date: {stale}"


def test_the_wrapper_gives_daybook_its_own_menu():
    t = code((SRC / "AppMenu.swift").read_text(encoding="utf-8"))
    assert t.index("if t.style == .daybook") < t.index("DayMenu(content: content") < t.index("Menu { content() }")
    assert "if parent != nil { DayMenu(title" in t, "a submenu follows the menu around it"


def test_a_menu_closes_with_the_keyboard_speaks_and_works_in_a_popover():
    t = code((DAYBOOK / "DayMenu.swift").read_text(encoding="utf-8"))
    for token in ("didResignKeyNotification", ".accessibilityAction { menu.run(id) }", ".accessibilityFocused(",
                  "NSPopover.didShowNotification", ".applicationDefined", "pop.behavior = popoverWas"):
        assert token in t, token
    assert 'label: ""' not in t, "the open list has a name for VoiceOver"
    panel = code((SRC / "MenuBarPanel.swift").read_text(encoding="utf-8"))
    assert "DayMenuController.holds(p)" in panel.split("func windowDidResignKey")[1].split("\n    }\n")[0]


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


def test_a_list_opened_from_a_button_below_the_screen_stays_inside_it():
    """PB-447: the plan clamps the list to the screen's bottom edge too (the sheet menu check is SheetMenuWindowCheck)."""
    plan = code((ROOT / "app" / "Sources" / "LiveTipsCore" / "DayMenuPlan.swift").read_text(encoding="utf-8"))
    assert plan.index("top = max(top, screen.minY + 4 + size.height)") < plan.index("top = min(top, screen.maxY - 4)")
    shot = (SRC / "ShotMode.swift").read_text(encoding="utf-8")
    assert 'LT_SHOTS_ONLY"] == "pb447"' in shot and "SheetMenuWindowCheck.run" in shot

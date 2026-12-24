"""PB-130 T29 (fix round 7): the Continue call button is in every layout of the menu bar panel and the call page.

Since PB-77 a view can have more than one layout (standardBody and the Volya style's volyaBody in Volya/*.swift).
Round 6 added the Continue row to the standard menu bar panel only, so a user on the Volya style never saw it.
This check reads the Swift sources: every not-live "Start call" row of a menu bar panel layout has the Continue row
right under it, and every call page header with the Ask button has the Continue button. A new layout that copies the
start row without Continue fails here."""
import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[3] / "app/Sources/LiveTips"
# the not-live start row of a menu bar panel layout: row(...) or volyaRow(...) with the play icon
START_ROW = re.compile(r'\b\w*[rR]ow\(L\("menubar\.startCall"\), "⌘N", icon: "play"\)')
ASK_BUTTON = re.compile(r'L\("page\.ask"\)')
WINDOW = 8      # lines under the start row (or around the Ask button) where the Continue row must be


def swift_files(src=None):
    return sorted((src or SRC).rglob("*.swift"))


def owns(text: str, type_name: str) -> bool:
    return re.search(rf'\b(struct|extension) {type_name}\b', text) is not None


def check_menu_bar(src):
    found = 0
    for f in swift_files(src):
        text = f.read_text(encoding="utf-8")
        if not owns(text, "MenuBarPanel"):
            continue
        lines = text.splitlines()
        for i, line in enumerate(lines):
            if START_ROW.search(line):
                found += 1
                below = "\n".join(lines[i + 1:i + 1 + WINDOW])
                assert "continueTitle(" in below and "continueCall()" in below, \
                    f"{f.relative_to(src)}:{i + 1}: a menu bar layout has Start call without Continue call under it"
    assert found >= 1


def test_every_menu_bar_layout_has_continue_under_start():
    check_menu_bar(SRC)


def test_every_call_page_header_has_continue():
    found = 0
    for f in swift_files():
        text = f.read_text(encoding="utf-8")
        if not owns(text, "CallPageView"):
            continue
        lines = text.splitlines()
        for i, line in enumerate(lines):
            if ASK_BUTTON.search(line) and "Button" in line:
                found += 1
                near = "\n".join(lines[max(0, i - WINDOW):i + WINDOW])
                # Daybook keeps Ask in the "..." menu, a function of its own: look around the place that shows it
                menu = next((m.group(1) for m in (re.search(r"private func (\w+More)\(", x) for x in lines[max(0, i - 8):i]) if m), None)
                if menu:
                    at = next(k for k, x in enumerate(lines) if re.search(r"^\s*" + menu + r"\(", x))
                    near = "\n".join(lines[max(0, at - WINDOW):at + WINDOW])
                # PB-379: the Ask row of the Daybook menu is built in CallPage.swift (dayMoreItems) and shown by the
                # page's dayMore menu: look around the place in DayCallPage.swift that shows that menu
                if line.strip().startswith("case .ask:"):
                    page = (SRC / "Daybook" / "DayCallPage.swift").read_text(encoding="utf-8").splitlines()
                    assert any("dayMoreItems(" in x for x in page)
                    at = next(k for k, x in enumerate(page) if re.search(r"^\s*dayMore\(", x))
                    near = "\n".join(page[max(0, at - WINDOW):at + WINDOW])
                assert "continueOffer(page:" in near, \
                    f"{f.relative_to(SRC)}:{i + 1}: a call page header has Ask without Continue call"
    assert found >= 1


def test_the_check_catches_a_layout_without_continue(tmp_path):
    """The check itself fails on a Volya-like layout that has the start row and no Continue (the round 6 state)."""
    (tmp_path / "Volya").mkdir()
    (tmp_path / "MenuBarPanel.swift").write_text((SRC / "MenuBarPanel.swift").read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "Volya" / "VolyaMenuBar.swift").write_text(
        'extension MenuBarPanel {\n    var volyaBody: some View {\n'
        '        volyaRow(L("menubar.startCall"), "⌘N", icon: "play") { $0.startCall() }.keyboardShortcut("n")\n'
        '        volyaRow(L("menubar.home"), "⌘0", icon: "house") { $0.openHome() }.keyboardShortcut("0")\n'
        '    }\n}\n', encoding="utf-8")
    try:
        check_menu_bar(tmp_path)
    except AssertionError as e:
        assert "VolyaMenuBar.swift:3" in str(e)
    else:
        raise AssertionError("the layout check missed a menu bar layout without Continue call")

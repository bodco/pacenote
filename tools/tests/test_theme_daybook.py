"""Daybook (owner, 23.12.2026): the fifth style, the look of the Day screen. It stands beside the others: nothing moves to
it by itself, no other style changes, its text is readable in both modes and every project colour can carry white text."""
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).absolute().parents[2]
APP = ROOT / "app"
SRC = APP / "Sources" / "LiveTips"
PKG = ROOT / "Packages" / "PacenoteDesign" / "Sources" / "PacenoteDesign"
TOKENS = (PKG / "PNTheme+Tokens.swift").read_text()
TIPS_CSS = (APP / "Resources" / "tips" / "tips.css").read_text(encoding="utf-8")
MARK = "/* ================= Daybook"


def colours(name):
    body = re.search(r"static let " + name + r" = PNTheme\((.*?)\n        border:", TOKENS, re.S).group(1)
    return dict(re.findall(r"\b(\w+): 0x([0-9A-F]{6})", body))


def palette(name):
    return re.findall(r"0x([0-9A-F]{6})", re.search(r"static let " + name + r": \[UInt32\] = \[(.*?)\]", TOKENS).group(1))


def lum(h):
    c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def ratio(a, b):
    x, y = sorted((lum(a), lum(b)), reverse=True)
    return (x + 0.05) / (y + 0.05)


def over(top, share, ground):
    return "".join("%02X" % round(int(top[i:i + 2], 16) * share + int(ground[i:i + 2], 16) * (1 - share)) for i in (0, 2, 4))


@pytest.mark.parametrize("name", ["daybookLight", "daybookDark"])
def test_text_is_readable_on_every_ground(name):
    c = colours(name)
    for ground in ("bg", "surface", "surface2", "focus"):
        for ink in ("ink", "ink2", "ink3", "link", "readyText", "notreadyText", "recText", "danger", "answer", "docs"):
            assert ratio(c[ink], c[ground]) >= 4.5, f"{name}: {ink} on {ground}"
    assert ratio(c["onAccent"], c["accent"]) >= 4.5 and ratio("FFFFFF", c["rec"]) >= 4.5


def test_project_colours_carry_white_text_and_quiet_blocks_stay_readable():
    core = (APP / "Sources" / "LiveTipsCore" / "DayPlan.swift").read_text()
    n = int(re.search(r"public static let count = (\d+)", core).group(1))
    fill, light, dark = palette("fill"), palette("light"), palette("dark")
    assert len(fill) == len(light) == len(dark) == n and len(set(fill)) == n
    assert all(ratio("FFFFFF", f) >= 4.5 for f in fill)
    # DayBlock: 16% of the colour in Light, 20% in Dark, the title in ink; a call that is over has 0.55 of it and ink2
    view = (SRC / "Daybook" / "DayColumn.swift").read_text()
    assert "static let tintLight = 0.16, tintDark = 0.20" in view
    for tints, share, name in ((light, 0.16, "daybookLight"), (dark, 0.20, "daybookDark")):
        c = colours(name)
        for x in tints:
            assert ratio(c["ink"], over(x, share, c["surface2"])) >= 4.5, f"{name} {x}"
            assert ratio(c["ink2"], over(x, share * 0.55, c["surface2"])) >= 4.5, f"{name} {x} over"
        assert ratio(c["ink3"], c["surface2"]) >= 4.5, name     # not recorded, not joined: no fill
    assert "(quiet ? 0.55 : 1)" in view


def test_project_colour_choice_offers_only_the_automatic_slots_with_texts_in_both_languages():
    """PB-373: blue and green first, then terracotta, plum, mustard, brown; the second blue (slot 4) and the second green
    (slot 6) are never given or offered; every offered colour has a name for VoiceOver in en and uk."""
    core = (APP / "Sources" / "LiveTipsCore" / "DayPlan.swift").read_text(encoding="utf-8")
    in_core = [int(x) for x in re.search(r"public static let automatic = \[([\d, ]+)\]", core).group(1).split(",")]
    in_tokens = [int(x) for x in re.search(r"static let automatic: \[Int\] = \[([\d, ]+)\]", TOKENS).group(1).split(",")]
    assert in_core == in_tokens == [0, 1, 2, 3, 5, 7]
    assert 4 not in in_tokens and 6 not in in_tokens
    fill = palette("fill")
    assert [fill[i] for i in in_tokens[:2]] == ["4465AD", "0A7A62"]
    names = re.findall(r'"(\w+)"', re.search(r"static let names: \[String\] = \[(.*?)\]", TOKENS).group(1))
    assert len(names) == 8 and len(set(names)) == 8
    for lang in ("en", "uk"):
        table = json.loads((APP / "Resources" / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))
        for i in in_tokens:
            assert table.get(f"proj.colour.{names[i]}"), (lang, names[i])
        for k in ("proj.colour", "proj.colour.help", "proj.colour.auto", "proj.colour.auto.help"):
            assert table.get(k) and chr(0x2014) not in table[k], (lang, k)


def test_offered_last_and_the_default_of_the_dev_build_only():
    theme = (PKG / "PNTheme.swift").read_text()
    assert re.search(r"pickable: \[PNStyle\] = \[.*, \.daybook\]", theme)
    settings = (APP / "Sources" / "LiveTipsCore" / "Settings.swift").read_text()
    assert 'buildStyles = ["roadbook", "broadsheet", "volya", "daybook"]' in settings   # owner 24.12: a build may open in it
    styles = {f.stem: json.loads(f.read_text()).get("defaultStyle") for f in (APP / "variants").glob("*.json")}
    assert styles == {"pacenote": "broadsheet", "volya": "daybook"}          # the Dev build only; Prod stays on Broadsheet
    # once per config the Dev build's old default moves to Daybook; a build with another default moves nothing
    assert 'if !daybookPassDone && buildDefault == "daybook"' in settings
    assert "appearanceStyleDaybookPass = true" in settings


def test_card_text_in_both_languages():
    for lang in ("en", "uk"):
        t = json.loads((APP / "Resources" / "i18n" / f"{lang}.json").read_text())
        assert t["set.appearance.daybook"] == "Daybook" and t["set.appearance.daybookDesc"]


def test_tips_window_block_touches_daybook_only():
    block = re.sub(r"/\*.*?\*/", "", TIPS_CSS[TIPS_CSS.index(MARK):], flags=re.S)
    sels = [m.group(1) for m in re.finditer(r"([^{}@]+)\{[^{}]*\}", block)]
    assert len(sels) > 20
    for sel in sels:
        assert all(p.strip().startswith('[data-style="daybook"]') for p in re.split(r",(?![^()]*\))", sel)), sel   # not the commas inside :is()


def test_home_takes_the_day_screen_in_daybook_only():
    home = (SRC / "HomeWindow.swift").read_text()
    assert "else if t.style == .daybook { dayHomeBody }" in home
    assert "if t.style == .daybook { dayRail }" in home


def test_calls_take_the_list_by_day_in_daybook_only():
    past = (SRC / "HomeWindow.swift").read_text().split("struct PastCallsView", 1)[1]
    assert "if t.style == .daybook { dayBody } else {" in past
    calls = (SRC / "Daybook" / "DayCalls.swift").read_text()
    # everything the old list offered is still reachable
    for part in ("PastCallRow.menuItems", "$filterProject", "CallFilter.projects(", "open(.stats)", "upnext.remove", 'L("past.find")'):
        assert part in calls, part


def test_console_and_platform_are_rows_of_the_side_menu():
    day = (SRC / "Daybook" / "DayHome.swift").read_text()
    menu = day.split("if acct.me?.showsConsole == true {", 1)[1][:400]
    # a low window folds the two rows into one More row
    assert "if low { DayConsoleMore(" in menu and "else { DayConsoleRows(" in menu
    rows = day.split("struct DayConsoleRows", 1)[1].split("extension HomeView", 1)[0]
    assert rows.index('L("console.tab")') < rows.index("if staff {") < rows.index('L("day.nav.platform")')
    tab = (SRC / "ConsoleTab.swift").read_text()
    # the switch between the two zones stays in every other style
    assert "if t.style == .daybook, acct.me?.staff == true {" in tab and "} else if acct.me?.staff == true {" in tab
    nav = (SRC / "HomeNav.swift").read_text()
    assert "!(t.style == .daybook && i == 0 && (route == .console || route == .team))" in nav


def test_preparation_stands_in_the_main_window_in_daybook_only():
    prep = (SRC / "MeetingSheetPrep.swift").read_text()
    show = prep.split("private static func open(", 1)[1].split("static func close", 1)[0]
    # before a call only, and before any window is made: the window next to the tips stays for a call that runs
    assert show.index("if DayPrep.inUse && !live { DayPrep.shared.show(d); return }") < show.index("NSWindow(")
    day = (SRC / "Daybook" / "DayPrep.swift").read_text()
    assert "PNThemeModel.shared.style == .daybook" in day
    people = (SRC / "SheetPeopleView.swift").read_text()
    assert "HStack(alignment: .top, spacing: 14) { dayZone(ours: true); dayZone(ours: false) }" in people


def test_expert_ends_with_prepare_and_keeps_every_part():
    day = (SRC / "Daybook" / "DayPrep.swift").read_text()
    assert "static let order = [1, 3, 2]" in day
    foot = day.split("private var foot: some View", 1)[1].split("// MARK: Meeting", 1)[0]
    assert foot.index('L("day.prep.next"') < foot.index('L("day.prep.run")')
    # what the separate window offered is still reachable
    for part in ("SheetDraftSourceRow(", "SheetLinkedInCard(", "SheetEvidencePreviewRow(", "SheetSizeStep(", "SheetBuildProgress(", "SheetVerbatimSettings(",
                 "SheetCustomBlockSettings(", "extras: true", "setQualificationMethod", "outputLanguage", "draft.remind", "withEvent", "SheetNoProjectOffer(",
                 "CallReadyBanner()", "NoCreditWarnings()", "chooseFiles()", "loadCandidates()", "UpNext.shared.save(model)"):
        assert part in day, part


def _pb457_parts(day):
    quick = day.split("struct DayQuick: View", 1)[1].split("private func isOpen(", 1)[0]
    run = day.split("struct DayRunButton: View", 1)[1].split("/// What stands in the way", 1)[0]
    head = day.split("private func buttons(_ job", 1)[1].split("/// The call stays", 1)[0]
    return quick, run, head


def test_pb457_prepare_also_at_the_bottom_of_quick():
    day = (SRC / "Daybook" / "DayPrep.swift").read_text()
    assert "struct DayRunButton: View" in day, "one shared Prepare button"
    quick, run, head = _pb457_parts(day)
    # one piece of code: text, action, disabled rule and hint each once
    for part in ('L("day.prep.run")', "draft.dayRun()", ".disabled(draft.dayBlocked)", "sheet.ui.quick.prepareBrief"):
        assert run.count(part) == 1, part
    assert "DayRunButton(draft: draft, style: .hero)" in head and 'L("day.prep.run")' not in head
    # after the form and the earlier-call blocks, only when no preparation runs
    assert "form; last; DayRunButton(draft: draft, style: .bottom)" in quick
    # only the head's one is the default button
    assert run.count(".defaultAction") == 1 and "if style == .hero" in run
    # a message is scrolled into view; the running progress keeps its spacing (no extra child)
    assert "ScrollViewReader" in quick and "proxy.scrollTo(" in quick and ".onChange(of: draft.note)" in quick
    assert ".dropFirst()" in quick
    # Expert still ends with its own Prepare
    assert 'Button(L("day.prep.run")) { draft.dayRun() }.buttonStyle(PNSolidButtonStyle(height: 44))' in day

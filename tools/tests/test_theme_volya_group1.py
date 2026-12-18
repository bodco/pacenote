"""PB-77 (Volya theme 4/4, group 1 of Task 4): the menu bar, Tracker, Insights (Statistics), Series, All past calls, the
Team tab, the notices and questions (NoticeAsk) and the AI status. One test per acceptance line, read from the Swift
sources the app ships (the layouts cannot be launched here: never launch apps)."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).absolute().parents[2]
APP = ROOT / "app"
SRC = APP / "Sources" / "LiveTips"
VOLYA = SRC / "Volya"
EN = json.loads((APP / "Resources" / "i18n" / "en.json").read_text(encoding="utf-8"))
UK = json.loads((APP / "Resources" / "i18n" / "uk.json").read_text(encoding="utf-8"))


def read(p):
    return (SRC / p).read_text(encoding="utf-8")


def strip_comments(s):
    return re.sub(r"//.*", "", s)


# board: (the file of the view, the view, its Volya file, the branch the view takes in Volya)
SCREENS = {
    "MenuBar": ("MenuBarPanel.swift", "MenuBarPanel", "VolyaMenuBar.swift", "if t.style == .volya { volyaBody } else { standardBody }"),
    "Tracker": ("Tracker.swift", "TrackerScreen", "VolyaTracker.swift", "if t.style == .volya { volyaBody } else {"),
    "Insights": ("StatsScreen.swift", "StatsScreen", "VolyaStats.swift", "if t.style == .volya { volyaBody } else { standardBody }"),
    "Series": ("Memory.swift", "SeriesView", "VolyaSeries.swift", "if t.style == .volya { volyaBody } else {"),
    "PastCalls": ("HomeWindow.swift", "PastCallsView", "VolyaPastCalls.swift", "if t.style == .volya { volyaBody } else {"),
    "TeamTab": ("TeamTab.swift", "TeamView", "VolyaTeam.swift", "if t.style == .volya { volyaBody } else { standardBody }"),
}
NOTICE_VIEWS = {   # NoticeAsk and AIStatus: the leaf views branch, so Home, Settings and the menu bar panel all follow
    "NoticeBanner": ("NoticeCenter.swift", "if t.style == .volya { volyaBody } else { standardBody }"),
    "NoticePanelSection": ("NoticeCenter.swift", "if t.style == .volya { volyaBody } else { standardBody }"),
    "AskBar": ("AskCenter.swift", "if t.style == .volya { volyaBody } else { standardBody }"),
    "AskPanelSection": ("AskCenter.swift", "if t.style == .volya { volyaBody }"),
    "AIStatusList": ("AIStatusView.swift", "if t.style == .volya { volyaBody } else { standardBody }"),
    "AIStatusIcon": ("AIStatusView.swift", "if t.style == .volya { volyaTrigger }"),
    "HomeAIStatus": ("HomeLayout.swift", "if t.style == .volya { volyaTrigger }"),
}
VOLYA_FILES = ["VolyaMenuBar.swift", "VolyaTracker.swift", "VolyaStats.swift", "VolyaSeries.swift", "VolyaPastCalls.swift",
               "VolyaTeam.swift", "VolyaNotices.swift", "VolyaPages.swift"]
COMPONENTS = ["VTitle", "VPanel", "VCard", "VChip", "VButton", "VSegmented", "VToggle", "VCheckbox", "VField", "VTile",
              "VRow", "VStepBar", "VProgress", "VBanner", "VSidebar", "VSectionHead"]


def struct_src(src, name):
    """From `struct <name>` to the next top-level struct, class, enum or extension."""
    i = src.index("struct " + name + ":")
    m = re.compile(r"^(struct|final class|class|enum|extension|private struct) ", re.M).search(src, i + 1)
    return src[i:m.start() if m else len(src)]


# --- acceptance: with Volya on, every screen of group 1 uses its Volya layout; Volya layouts in Sources/LiveTips/Volya ---

def test_every_group1_screen_branches_to_its_volya_layout():
    for board, (f, view, vf, branch) in SCREENS.items():
        assert branch in struct_src(read(f), view), board
        assert re.search(r"^extension " + view + r" \{", (VOLYA / vf).read_text(encoding="utf-8"), re.M), board
    for view, (f, branch) in NOTICE_VIEWS.items():
        assert branch in struct_src(read(f), view), view
    notices = (VOLYA / "VolyaNotices.swift").read_text(encoding="utf-8")
    for view in NOTICE_VIEWS:
        assert re.search(r"^extension " + view + r" \{", notices, re.M), view


def test_the_layouts_are_built_from_the_task2_components():
    for vf in VOLYA_FILES:
        code = strip_comments((VOLYA / vf).read_text(encoding="utf-8"))
        used = {c for c in COMPONENTS if re.search(r"\b" + c + r"\b", code)}
        assert {"VChip", "VButton"} <= used or vf == "VolyaPages.swift", (vf, used)
    every = "".join(strip_comments((VOLYA / vf).read_text(encoding="utf-8")) for vf in VOLYA_FILES)
    for c in ("VTitle", "VPanel", "VCard", "VChip", "VButton", "VSegmented", "VCheckbox", "VField", "VTile", "VRow", "VBanner"):
        assert re.search(r"\b" + c + r"\b", every), c


# --- acceptance: one view model per screen (layouts are extensions; no logic, network or file work in them) ---

def test_no_state_file_or_network_work_in_the_layout_files():
    for vf in VOLYA_FILES:
        code = strip_comments((VOLYA / vf).read_text(encoding="utf-8"))
        for banned in ("URLSession", "FileManager", "Process(", "try ", "JSONDecoder", "JSONSerialization", "@StateObject",
                       "AppConfig.load", "ProjectRegistry", "UserDefaults", "CallOutcome.read",
                       "SpendDays", "CallMetrics", "CallStats.calls", ".shared.reload", "contents(atPath"):
            assert banned not in code, (vf, banned)
        if vf != "VolyaPages.swift":       # the page bar observes the navigation like PageBackBar does
            assert "@State" not in code and "@ObservedObject" not in code, vf


def test_the_data_is_shared_not_copied():
    tracker, stats, series, past = read("Tracker.swift"), read("StatsScreen.swift"), read("Memory.swift"), read("HomeWindow.swift")
    vt, vs, vse, vp = (VOLYA / "VolyaTracker.swift").read_text(encoding="utf-8"), (VOLYA / "VolyaStats.swift").read_text(encoding="utf-8"), \
        (VOLYA / "VolyaSeries.swift").read_text(encoding="utf-8"), (VOLYA / "VolyaPastCalls.swift").read_text(encoding="utf-8")
    # Tracker: groups, row facts, the done toggle and the row menu are one function each, used by both layouts
    for name in ("var groups:", "func facts(_ r: TrackerItem)", "func doneBinding(_ r: TrackerItem)", "func rowMenu(_ r: TrackerItem)",
                 "var filterMenus: some View"):
        assert name in tracker, name
    assert "Toggle(\"\", isOn: doneBinding(r))" in tracker and "doneBinding(r)" in vt
    assert ".contextMenu { rowMenu(r) }" in tracker and ".contextMenu { rowMenu(r) }" in vt
    assert "let (third, fourth, note) = facts(r)" in tracker and "let f = facts(r)" in vt
    assert "ForEach(groups, id: \\.title)" in tracker and "groups.filter" in vt
    assert tracker.count("htasks.tick(t, done: on)") == 1      # the toggle logic exists once
    # Statistics: the model, the numbers, the quality and the short facts
    for name in ("func model() -> Model", "func kpiList(_ m: Model)", "func quality(_ m: Model)", "func shortFacts(_ m: Model)", "var aiFacts:"):
        assert name in stats, name
    for use in ("model()", "kpiList(m)", "quality(m)", "shortFacts(m)", "aiFacts", "bars(m)"):
        assert use in vs, use
    # Series: one data function
    assert "var data: SeriesData" in series and "let d = data" in series and "let d = data" in vse
    # All past calls: one row facts function and one menu
    assert "static func facts(_ r: CallHistory.Record) -> Facts" in past and "PastCallRow.facts(r)" in vp
    assert ".contextMenu { Self.menuItems(r, series: series, onHide: onHide) }" in past and "PastCallRow.menuItems(" in vp


def test_the_actions_run_the_shared_calls():
    """Each Volya button calls the action of its view (an emptied handler fails here)."""
    mb = strip_comments((VOLYA / "VolyaMenuBar.swift").read_text(encoding="utf-8"))
    for a in ('VButton(L("menubar.endCall"), kind: .link, height: VM.buttonInline) { model.app?.askEndCall(from: .panel) }',
              'VButton(L("menubar.showTips"), kind: .primary, arrow: true, height: VM.buttonInline) { model.run { $0.showTips() } }',
              '{ start(n) }', '{ prepare(n) }', 'Button { openPage(c) }', '{ RecordingMenu.pop(app: model.app) }',
              'volyaRow(L("menubar.startCall"), "⌘N", icon: "play") { $0.startCall() }', 'Button { model.run(action) }'):
        assert a in mb, a
    panel = read("MenuBarPanel.swift")
    for f in ("    func openPage(_ c: MenuBarModel.Call) {", "    func start(_ c: MenuBarModel.Call) {", "    func prepare(_ c: MenuBarModel.Call) {"):
        assert f in panel, f
    notices = strip_comments((VOLYA / "VolyaNotices.swift").read_text(encoding="utf-8"))
    assert "onAction: { center.perform(n.id) }, onClose: { center.dismiss(n.id) }" in notices
    assert "let run = { AskCenter.shared.answer(ask.id, c.id) }" in notices and ".keyboardShortcut(.cancelAction)" in notices
    tracker = strip_comments((VOLYA / "VolyaTracker.swift").read_text(encoding="utf-8"))
    assert "{ newItem() }" in tracker and "action: addTask" in tracker and "onSubmit: addTask" in tracker
    team = strip_comments((VOLYA / "VolyaTeam.swift").read_text(encoding="utf-8"))
    assert 'open(i, section: "summary", from: "team_calls")' in team and 'from: "team_search")' in team
    assert "set: { m in store.mode = m; reload() }" in team and "VCard { filters }" in team       # the filters keep their reloads
    for vf in VOLYA_FILES:
        empties = re.findall(r"[^\n]*\)\s*\{\s*\}[^\n]*", strip_comments((VOLYA / vf).read_text(encoding="utf-8")))
        assert not empties, (vf, empties)


# --- acceptance: layout rules of spec 4 ---

def test_at_most_two_panels_per_screen_and_no_big_numbers():
    for vf in VOLYA_FILES:
        code = strip_comments((VOLYA / vf).read_text(encoding="utf-8"))
        assert len(re.findall(r"\bVPanel\b", code)) <= (2 if vf != "VolyaNotices.swift" else 1), vf
        for big in ("bigNum", "homeDisplay", "numSize", "kpiCell", "countdownView"):
            assert big not in code, (vf, big)
    assert "VChip(text: k.n + k.unit" in (VOLYA / "VolyaStats.swift").read_text(encoding="utf-8")       # the four numbers are chips


def test_end_call_is_a_link_never_red_and_states_are_chips_with_words():
    for vf in VOLYA_FILES:
        code = strip_comments((VOLYA / vf).read_text(encoding="utf-8"))
        for red in ("recText", "t.rec)", ".red", "PN.C.danger", "PN.C.rec"):
            assert red not in code, (vf, red)
        assert not re.search(r"Color\((red|blue|white|black)|\.white\b|\.black\b|0x[0-9A-Fa-f]{6}", code), vf
    mb = (VOLYA / "VolyaMenuBar.swift").read_text(encoding="utf-8")
    m = re.search(r"var volyaChip: VChipState \{(.*?)\n    \}", mb, re.S)
    for state in ("needs", "ready", "rec", "info", "off"):
        assert re.search(r"return \." + state + r"\b", m.group(1)), state
    ask = (VOLYA / "VolyaNotices.swift").read_text(encoding="utf-8")
    assert "case .primary: VButton(c.title, kind: .panelPrimary" in ask                # End call? confirms without red
    assert "case .danger: VButton(c.title, kind: hasPrimary ? .panelSecondary : .panelPrimary" in ask   # Discard next to Save stays quiet


def test_selected_is_accent_tabs_and_periods_are_segmented():
    assert "VSegmented(options: [VOption(\"tasks\"" in (VOLYA / "VolyaTracker.swift").read_text(encoding="utf-8")
    stats = (VOLYA / "VolyaStats.swift").read_text(encoding="utf-8")
    assert "VSegmented(options: WeekStats.periods.map" in stats
    assert "HStack(spacing: VM.gap) { volyaPeriodMenu; scopeMenu" in stats     # the narrow fallback fits 680 pt by construction
    assert "VSegmented(options: [VOption(TeamStore.Mode.calls" in (VOLYA / "VolyaTeam.swift").read_text(encoding="utf-8")
    assert 'VChip(text: label + ": " + value + " ▾", kind: set ? .selected : .plain)' in (VOLYA / "VolyaTracker.swift").read_text(encoding="utf-8")
    assert "volyaFilterLabel(label, value, set: set)" in read("Tracker.swift")


def test_sizes_come_from_the_tables():
    for vf in VOLYA_FILES:
        code = strip_comments((VOLYA / vf).read_text(encoding="utf-8"))
        body = re.sub(r"^enum \w+ \{.*?^\}", "", code, flags=re.S | re.M)       # the tables themselves hold the numbers
        assert not re.search(r"\.padding\(\d|spacing: [1-9]|\.frame\([^)]*\b\d{2,}\b|size: \d|height: \d|width: \d", body), vf


def test_narrow_windows_reflow():
    mb = (VOLYA / "VolyaMenuBar.swift").read_text(encoding="utf-8")
    assert "VStack(alignment: .leading, spacing: VM.gap) { volyaNextButtons(n) }" in mb
    assert "VStack(alignment: .leading, spacing: VM.gap) { HStack(spacing: VM.gap) { volyaLiveButtons(recOn) }; volyaEndCall }" in mb
    pages = (VOLYA / "VolyaPages.swift").read_text(encoding="utf-8")
    assert pages.count("ViewThatFits(in: .horizontal)") >= 2         # the title block and the columns
    for vf in ("VolyaStats.swift", "VolyaSeries.swift"):
        assert "VolyaColumns" in (VOLYA / vf).read_text(encoding="utf-8"), vf


# --- acceptance: copy only existing keys, EN and UK ---

def keys(src):
    """Whole keys; a key built from a kind (L("series.tag." + r.kind)) is its prefix, ending in a dot."""
    return set(re.findall(r'\bL\("([a-zA-Z0-9_.]+)"', src)) | set(re.findall(r'VTitle\("([a-zA-Z0-9_.]+)"', src))


def test_every_key_exists_in_en_and_uk_and_was_used_before():
    old = set()
    for f in ("MenuBarPanel.swift", "Tracker.swift", "StatsScreen.swift", "Memory.swift", "HomeWindow.swift", "TeamTab.swift",
              "NoticeCenter.swift", "AskCenter.swift", "AIStatusView.swift", "HomeLayout.swift", "HomeNav.swift", "CallPageLayout.swift"):
        old |= keys(read(f))
    for vf in VOLYA_FILES:
        ks = keys((VOLYA / vf).read_text(encoding="utf-8"))
        prefixes = {k for k in ks if k.endswith(".")}
        assert all(any(e.startswith(k) for e in EN) and any(u.startswith(k) for u in UK) for k in prefixes), (vf, prefixes)
        ks -= prefixes
        assert not [k for k in ks if k not in EN], (vf, [k for k in ks if k not in EN])
        assert not [k for k in ks if k not in UK], (vf, [k for k in ks if k not in UK])
        # series.tag.* and stats.short.* are built from a kind as in the old code; the rest were used by the old layouts
        assert ks <= old, (vf, ks - old)


# --- acceptance: other styles unchanged (the old bodies stay behind the branch) ---

def test_the_old_bodies_stay():
    assert "PageBackBar(crumb: L(\"home.nav.tracker\"))" in read("Tracker.swift")
    assert "PageBackBar(crumb: L(\"past.crumb\"))" in read("HomeWindow.swift")
    assert "header(m)" in read("StatsScreen.swift") and "kpis(m)" in read("StatsScreen.swift")
    assert "PageTitleBlock(meta: L(\"series.meta\"" in read("Memory.swift")
    assert "header.padding(.horizontal, 20).padding(.top, 14)" in read("TeamTab.swift")
    assert "wide(L(\"menubar.endCall\"), danger: true)" in read("MenuBarPanel.swift")
    assert "AskRow(ask: a)" in read("AskCenter.swift") and "NoticeRow(notice: n," in read("NoticeCenter.swift")


# --- the gate takes pictures of the group in Light and Dark ---

def test_the_gate_shoots_the_group1_screens():
    shots = read("ShotMode.swift")
    fn = shots[shots.index("func volyaGroup1("):]
    fn = fn[:fn.index("\n    }\n")]
    for piece in ('self.home("volya-" + tt)', 'self.menuPanel("volya-" + tt, live: false)', 'self.menuPanel("volya-" + tt, live: true)',
                  '(HomeNav.Route.tracker, "tracker")', '(.pastCalls, "past")', '(.stats, "stats")', '(.team, "team")',
                  'self.r4Route(.series(r.file), "volya-series-\\(tt)")'):
        assert piece in fn, piece


# --- repo rules ---

def test_no_long_dash_and_no_stray_files():
    for vf in VOLYA_FILES:
        assert chr(0x2014) not in (VOLYA / vf).read_text(encoding="utf-8"), vf
    assert chr(0x2014) not in Path(__file__).read_text(encoding="utf-8")
    assert all(p.suffix == ".swift" for p in VOLYA.glob("*"))

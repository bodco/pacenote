"""PB-77 (Volya theme 4/4, group 1: Home window): one test per acceptance line, read from the Swift sources the app ships."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).absolute().parents[2]
APP = ROOT / "app"
SRC = APP / "Sources" / "LiveTips"
VOLYA_HOME = (SRC / "Volya" / "VolyaHome.swift").read_text(encoding="utf-8")
HOME = (SRC / "HomeWindow.swift").read_text(encoding="utf-8")
HOME_LAYOUT = (SRC / "HomeLayout.swift").read_text(encoding="utf-8")
EN = json.loads((APP / "Resources" / "i18n" / "en.json").read_text(encoding="utf-8"))
UK = json.loads((APP / "Resources" / "i18n" / "uk.json").read_text(encoding="utf-8"))

COMPONENTS = ["VTitle", "VPanel", "VCard", "VChip", "VButton", "VSegmented", "VToggle", "VCheckbox", "VField", "VTile",
              "VRow", "VStepBar", "VProgress", "VBanner", "VSidebar", "VSectionHead"]


def strip_comments(s):
    return re.sub(r"//.*", "", s)


# --- acceptance: Volya layout lives in Sources/LiveTips/Volya, built from the task 2 components ---

def test_the_volya_layout_is_in_the_volya_folder_and_uses_the_components():
    used = {c for c in COMPONENTS if re.search(r"\b" + c + r"\b", strip_comments(VOLYA_HOME))}
    assert {"VCard", "VChip", "VButton", "VRow", "VTitle", "VPanel"} <= used, used


def test_home_picks_its_body_by_style_and_the_old_body_stays():
    assert "if t.style == .volya { volyaHomeBody }" in HOME
    # the old layout is still there, token for token
    for piece in ("header", "Rectangle().fill(PN.C.rule).frame(height: 1)", "if bannersOn { banners }", "hero",
                  "if showAllCalls && calendarOn && !firstLaunch { comingUp }", "if !firstLaunch { lower }"):
        assert piece in HOME, piece
    assert ".frame(minWidth: t.style == .daybook ? 552 : 680, minHeight: 560)" in HOME      # the window minimum stays (spec 4.8)


# --- acceptance: one view model per screen (the layout is an extension of HomeView, no logic of its own) ---

def test_the_layout_is_an_extension_of_the_view_that_owns_the_state():
    assert re.search(r"^extension HomeView\b", VOLYA_HOME, re.MULTILINE)
    code = strip_comments(VOLYA_HOME)
    for banned in ("URLSession", "FileManager", "Process(", "try ", "ISO8601", "JSONDecoder", "@State", "@StateObject", "@ObservedObject",
                   "AppConfig.load", "SpendLedger", "CallStats", "CallEngine", "ProjectRegistry", "UserDefaults", "Task {"):
        assert banned not in code, banned


def test_the_live_call_and_recent_calls_data_is_shared_not_copied():
    assert "var liveInfo: LiveInfo" in HOME and "let li = liveInfo" in VOLYA_HOME and "let li = liveInfo" in HOME
    assert "var recentData: RecentData" in HOME and VOLYA_HOME.count("recentData") == 1 and HOME.count("recentData") == 2
    assert "static func facts(" in HOME_LAYOUT and "HomeRecentRow.facts(r)" in VOLYA_HOME
    assert "HomeRecentRow.menuItems(" in VOLYA_HOME
    # This week and the later list: one data function, used by both layouts
    assert "var weekData: WeekData" in HOME and "let w = weekData" in HOME and "let w = weekData" in VOLYA_HOME
    assert "var laterData: LaterData" in HOME and VOLYA_HOME.count("laterData") == 2 and HOME.count("let ld = laterData") == 1


# --- acceptance: layout rules of spec 4 ---

def test_at_most_one_panel_and_it_is_this_week():
    code = strip_comments(VOLYA_HOME)
    assert len(re.findall(r"\bVPanel\b", code)) == 1
    assert re.search(r"return VPanel \{\s*HStack \{\s*VTitle\(\"home\.week\"", code)


def test_no_big_numbers_time_and_counts_are_chips_or_text():
    code = strip_comments(VOLYA_HOME)
    assert "homeDisplay" not in code and "countdownView" not in code and "t.bigNum" not in code
    assert "VChip(text: volyaCountdownText(countdown(r)), kind: .state(.info))" in code
    assert "VChip(text: $0, kind: .plain, small: true)" in code       # This week: calls, hours, prepared


def test_end_call_is_a_link_never_red():
    code = strip_comments(VOLYA_HOME)
    m = re.search(r'VButton\(L\("home\.hero\.endCall"\), kind: \.link', code)
    assert m
    for red in ("recText", "t.rec", ".red", "danger"):
        assert red not in code, red


def test_states_are_chips_with_a_word_and_selected_is_accent():
    code = strip_comments(VOLYA_HOME)
    assert "VChip(text: L(\"home.nav.home\"), kind: .selected" in code
    assert "VChip(text: txt, kind: .state(k.chipState)" in code
    m = re.search(r"var chipState: VChipState \{(.*?)\n    \}", code, re.DOTALL)
    assert m
    for state in ("needs", "ready", "rec", "info", "off"):
        assert re.search(r"return \." + state + r"\b", m.group(1)), state


def func_body(src, signature):
    """The body of a one-level Swift func: from its signature to the closing brace at the same indent."""
    i = src.index(signature)
    indent = src[src.rindex("\n", 0, i) + 1:i]
    j = src.index("\n" + indent + "}", i)
    return src[i:j]


def test_the_actions_run_the_real_calls_and_both_layouts_share_them():
    """Review PB-77 r1: emptying New call or End call must fail a test. Each action is one HomeView method that does the
    work. Every Volya button calls that method; the other layout shares End call and Open sheet, and its New call and
    Plan a call buttons (unchanged from before PB-77) call StartCallWindow directly, so each of those sites is pinned."""
    code = strip_comments(VOLYA_HOME)
    wiring = {
        'VButton(L("home.callNow"), kind: .primary, arrow: true, symbol: "plus", height: VM.buttonInline) { newCallNow() }': "newCallNow",
        'VButton(L("home.hero.endCall"), kind: .link, height: VM.buttonInline) { endCall() }': "endCall",
        'VButton(li.hasBrief ? L("home.hero.openSheet") : L("bb.prepareNow"), kind: .secondary) { li.hasBrief ? openReadySheet() : openLiveSheet() }': "openLiveSheet",
        'VButton(L("home.planCall"), kind: .secondary, height: VM.buttonInline) { planCall() }': "planCall",
        'VButton(symbol: "calendar.badge.plus", accessibilityLabel: L("home.planCall")) { planCall() }': "planCall",
        'VButton(L("menubar.showTips"), kind: .primary, arrow: true) { app.showTips() }': None,
        'VButton(L("home.startCallNow"), kind: .primary, arrow: true) { newCallNow() }': "newCallNow",
    }
    for button in wiring:
        assert button in code, button
    bodies = {
        "func endCall()": ["app.askEndCall(from: .window)", 'AnalyticsTracker.shared.action("end_call", scr: "home"'],
        "func openLiveSheet()": ["LivePrep.openSheet()", "note = e", 'AnalyticsTracker.shared.action("prepare_again", scr: "home"'],
        "func openReadySheet()": ["LivePrep.openReady()", "note = e"],
        "func newCallNow()": ["StartCallWindow.startNow(delegate: app)"],
        "func planCall()": ["StartCallWindow.show(delegate: app, planOnly: true)"],
    }
    for sig, calls in bodies.items():
        line = HOME[HOME.index(sig):HOME.index("\n", HOME.index(sig))]
        body = line if line.rstrip().endswith("}") else func_body(HOME, sig)
        for c in calls:
            assert c in body, (sig, c)
    # the other layout calls the same two live-card actions, so a broken action breaks both
    assert "HomeLink(L(\"home.hero.endCall\"), size: 15, color: PN.C.recText) { endCall() }" in HOME
    assert "Button(hasBrief ? L(\"home.hero.openSheet\") : L(\"bb.prepareNow\")) { hasBrief ? openReadySheet() : openLiveSheet() }" in HOME
    assert HOME.count("app.askEndCall(from: .window)") == 1 and VOLYA_HOME.count("askEndCall") == 0
    # the other layout (kept from before PB-77) starts and plans calls directly; pin every site so an emptied one fails
    old = strip_comments(HOME)
    for site in (
        'HomeIconButton(symbol: "calendar.badge.plus", label: L("home.planCall")) { StartCallWindow.show(delegate: app, planOnly: true) }',
        'Button(L("home.planCall")) { StartCallWindow.show(delegate: app, planOnly: true) }\n',
        'Button { StartCallWindow.startNow(delegate: app) } label: {',
        'heroPrimary(L("home.startCallNow"), glyph: "⌘N") { StartCallWindow.startNow(delegate: app) }',
        'Button(L("home.planCall")) { StartCallWindow.show(delegate: app, planOnly: true) }.buttonStyle(',
        'Button(L("home.planByHand")) { StartCallWindow.show(delegate: app, planOnly: true) }',
    ):
        assert site in old, site
    assert old.count("{ StartCallWindow.startNow(delegate: app) }") == 4      # 3 buttons + newCallNow
    assert old.count("{ StartCallWindow.show(delegate: app, planOnly: true) }") == 5      # 4 buttons + planCall
    # no do-nothing action: the only empty closure is the disabled running button
    empties = re.findall(r"[^\n]*\)\s*\{\s*\}[^\n]*", code)
    assert all("isRunning: true" in e and ".disabled(true)" in e for e in empties), empties


def test_the_header_reflows_at_the_window_minimum():
    """Review PB-77 r1: at 680 pt the whole header reflows, not only Plan a call. Three tiers: labelled buttons, icons
    with the problems as a count, two rows; the org name is cut, so the last tier fits by construction."""
    code = strip_comments(VOLYA_HOME)
    head = code[code.index("private var volyaHeader: some View"):code.index("private var volyaNav: some View")]
    assert head.count("ViewThatFits(in: .horizontal)") == 1
    tiers = head.split("ViewThatFits(in: .horizontal) {", 1)[1]
    assert tiers.count("volyaHeaderButtons(icons: false)") == 1 and tiers.count("volyaHeaderButtons(icons: true)") == 2
    assert tiers.count("volyaStatus(compact: false)") == 1 and tiers.count("volyaStatus(compact: true)") == 2
    last = tiers[tiers.index("VStack(alignment: .leading, spacing: VM.gap) {"):]
    assert last.index("volyaNav") < last.index("volyaOrgFilter") < last.index("volyaHeaderButtons(icons: true)")
    # compact status: never the problem's own text
    status = code[code.index("private func volyaStatus(compact: Bool)"):code.index("private func volyaHeaderButtons")]
    assert "ps.count == 1, !compact" in status and 'L("home.pill.n"' in status
    org = code[code.index("private var volyaOrgFilter"):code.index("private func volyaStatus")]
    assert "name.count > VH.orgMax ? String(name.prefix(VH.orgMax))" in org
    assert re.search(r"static let orgMax = \d+", VOLYA_HOME)
    # every action stays reachable in the icon tiers: search, transcribe, settings, plan, New call
    buttons = code[code.index("private func volyaHeaderButtons"):code.index("var volyaHero: some View")]
    for a in ('"magnifyingglass"', '"waveform"', '"slider.horizontal.3"', '"calendar.badge.plus"', 'L("home.callNow")'):
        assert a in buttons, a
    assert 'VButton(L("home.callNow")' in buttons and "if icons" in buttons     # New call keeps its word in every tier


def test_the_gate_shoots_volya_home_at_its_minimum_in_en_and_uk():
    shots = (SRC / "ShotMode.swift").read_text(encoding="utf-8")
    assert 'if lang == "en" || theme == "light" { volyaGroup1(theme, uk: lang == "uk") }' in shots
    fn = shots[shots.index("func volyaGroup1("):]
    fn = fn[:fn.index("\n    }\n")]
    assert "PNThemeModel.shared.style = .volya" in fn and "PNThemeModel.shared.style = PNStyle.buildDefault" in fn
    assert "NSSize(width: 680, height: 900)" in fn and '"volya-home-680-\\(tt)"' in fn
    assert fn.index("if !uk {") < fn.index("width: 680")       # the 680 shot runs in both languages
    assert '.frame(minWidth: t.style == .daybook ? 552 : 680, minHeight: 560)' in HOME


def test_the_main_action_carries_the_arrow():
    code = strip_comments(VOLYA_HOME)
    assert 'VButton(L("home.callNow"), kind: .primary, arrow: true' in code
    assert "VButton(a.primary, kind: .primary, arrow: true" in code


def test_no_literal_colours_in_the_layout():
    code = strip_comments(VOLYA_HOME)
    assert not re.search(r"Color\((red|blue|white|black)|\.red\b|\.white\b|\.black\b|Color\(\s*red:|0x[0-9A-Fa-f]{6}", code)
    for m in re.finditer(r"Color\(pnHex: ([^)]*)\)", code):
        assert m.group(1).startswith("t.") or m.group(1).startswith("ink3 ?"), m.group(0)


def test_sizes_come_from_the_tables():
    code = strip_comments(VOLYA_HOME)
    body = code[code.index("extension HomeView"):]       # the VH table itself holds the numbers
    assert not re.search(r"\.padding\(\d|spacing: [1-9]|\.frame\([^)]*\b\d{2,}\b|size: \d|height: \d", body)


# --- acceptance: copy only existing keys, EN and UK ---

def keys(src):
    return set(re.findall(r'\bL\("([a-zA-Z0-9_.]+)"', src)) | set(re.findall(r'VTitle\("([a-zA-Z0-9_.]+)"', src))


def test_every_key_exists_in_en_and_uk():
    ks = keys(VOLYA_HOME)
    assert len(ks) > 50
    assert not [k for k in ks if k not in EN], [k for k in ks if k not in EN]
    assert not [k for k in ks if k not in UK], [k for k in ks if k not in UK]


def test_no_new_keys_were_added_for_home():
    # PB-77 adds no i18n key: the keys of the Volya layout are the keys the old layout used
    old = keys(HOME) | keys(HOME_LAYOUT)
    new = keys(VOLYA_HOME) - old
    assert new <= {"console.tab", "team.tab"} | old, new


def test_home_empty_shows_home_empty_body_only():
    m = re.search(r"private var volyaEmptyCard.*?\n    \}\n", VOLYA_HOME, re.DOTALL)
    assert m
    body = m.group(0)
    assert 'L("home.empty.body")' in body
    assert "home.empty.clear" not in body and "home.empty.until" not in body        # no invented title
    assert not re.search(r"Nothing on your calendar", body)


# --- acceptance: other styles unchanged ---

def test_old_view_pieces_only_lost_private():
    """The old members of HomeView are internal now (the Volya extension lives in another file); the access change is the
    one change of the old layout's declarations. The branch by style and the data extractions are tested above."""
    assert "private struct Ahead" not in HOME and "struct Ahead: Identifiable" in HOME
    for name in ("var live: Bool", "var calendarOn: Bool", "var bannersOn: Bool", "var ahead: [Ahead]", "func state(of r: Ahead)"):
        assert "private " + name not in HOME and name in HOME, name


# --- repo rules ---

def test_no_long_dash_in_the_new_files_and_no_stray_files():
    for p in (SRC / "Volya" / "VolyaHome.swift", Path(__file__)):
        assert chr(0x2014) not in p.read_text(encoding="utf-8"), p
    assert all(p.suffix == ".swift" for p in (SRC / "Volya").glob("*"))
    assert "VolyaHome.swift" in {p.name for p in (SRC / "Volya").glob("*")}


def test_docs_and_changelog_mention_the_home_layout_in_en_and_uk():
    ch = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "PB-77" in ch
    for lang in ("en", "uk"):
        d = (ROOT / "docs" / lang / "live-tips.md").read_text(encoding="utf-8")
        assert "PB-77" in d, lang

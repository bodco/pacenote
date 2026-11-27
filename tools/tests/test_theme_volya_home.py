"""PB-77 (Volya theme 4/4, group 1: Home window): one test per acceptance line, read from the Swift sources the app ships."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).absolute().parents[2]
APP = ROOT / "app"
SRC = APP / "Sources" / "LiveTips"
VOLYA_HOME = (SRC / "Volya" / "VolyaHome.swift").read_text()
HOME = (SRC / "HomeWindow.swift").read_text()
HOME_LAYOUT = (SRC / "HomeLayout.swift").read_text()
EN = json.loads((APP / "Resources" / "i18n" / "en.json").read_text())
UK = json.loads((APP / "Resources" / "i18n" / "uk.json").read_text())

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
    assert ".frame(minWidth: 680, minHeight: 560)" in HOME      # the window minimum stays (spec 4.8)


# --- acceptance: one view model per screen (the layout is an extension of HomeView, no logic of its own) ---

def test_the_layout_is_an_extension_of_the_view_that_owns_the_state():
    assert re.search(r"^extension HomeView\b", VOLYA_HOME, re.M)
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
    m = re.search(r"var chipState: VChipState \{(.*?)\n    \}", code, re.S)
    assert m
    for state in ("needs", "ready", "rec", "info", "off"):
        assert re.search(r"return \." + state + r"\b", m.group(1)), state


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
    m = re.search(r"private var volyaEmptyCard.*?\n    \}\n", VOLYA_HOME, re.S)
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
        assert chr(0x2014) not in p.read_text(), p
    assert all(p.suffix == ".swift" for p in (SRC / "Volya").glob("*"))
    assert "VolyaHome.swift" in {p.name for p in (SRC / "Volya").glob("*")}


def test_docs_and_changelog_mention_the_home_layout_in_en_and_uk():
    ch = (ROOT / "CHANGELOG.md").read_text()
    assert "PB-77" in ch
    for lang in ("en", "uk"):
        d = (ROOT / "docs" / lang / "live-tips.md").read_text()
        assert "PB-77" in d, lang

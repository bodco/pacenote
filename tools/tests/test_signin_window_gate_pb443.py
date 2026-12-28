"""PB-443: without a session (or with a required two-factor setup) no window with calls, tasks, search, projects,
people, preparations or settings opens. One shared gate (`SignInGate.pass` in app/Sources/LiveTips/SignInGate.swift)
stands in the windows themselves, so every menu item, button, link, shortcut, notification, Dock drop and Try it
goes through it.

This check reads the Mac sources. It fails when a function that brings a window to the front has neither the gate nor
a named reason on the allow list below, when a menu item's action skips the gate without a reason, when Try it or
Home's navigation skip it, and when the allow list names something that no longer exists."""
import re
from pathlib import Path

ROOT = Path(__file__).absolute().parents[2]
SRC = ROOT / "app" / "Sources" / "LiveTips"

GATE = "SignInGate.pass("
FRONT = re.compile(r"makeKeyAndOrderFront\(|orderFront\(|orderFrontRegardless\(")
# a function that builds a window counts too: a window can be made in one place and shown in another
WINDOW = re.compile(r"makeKeyAndOrderFront\(|orderFront\(|orderFrontRegardless\(|\bNSWindow\(|\bNSPanel\(")

# Functions that bring a window to the front without the gate, each with its reason. "Type.func" as the scan names it.
ALLOW = {
    "SignInWindow.show": "the sign-in window itself",
    "WhatsNewWindow.show": "What's New may stay open signed out (AC 5); its buttons go through the gated windows",
    "HowItWorksWindow.show": "How Pacenote works may stay open signed out (AC 5): help text only",
    "FeaturesWindow.show": "the feature list may stay open signed out (AC 5); Try it goes through the gate",
    "SetupWindow.show": "the components setup may stay open signed out (AC 5): no calls, no settings",
    "UpdatePromptWindow.show": "the update offer: version text only, the install waits for the call to end",
    "AppDelegate.openTips": "the tips window of a live call (AC 2)",
    "AppDelegate.endCall": "ends a live call and fronts its tips window (AC 2)",
    "PrompterController.show": "the tips window of a live call (AC 2), opened only by the call",
    "PrompterController.expandCard": "a tip card of the live call's tips window (AC 2)",
    "FloatingCallController.refresh": "the floating call strip, only while a call is live (AC 2)",
    "RecordingPicker.show": "the window picker of a call recording that is starting (AC 2)",
    "RecordingPicker.flash": "the highlight of a picked window while a call recording starts (AC 2)",
    "MeetingLauncher.show": "the note of a meeting link that opens as a call starts (AC 2), started from gated windows",
    "MenuBarPanelController.windowForShots": "screenshot mode only",
    "DayMenuController.show": "a pop-up menu inside Home (Daybook), which is gated and closed on sign-out",
    "GooglePicker.show": "Google's file picker opened from inside the gated Meeting Sheet; no Pacenote data in it",
    "GooglePicker.confirm": "Google's file picker opened from inside the gated Meeting Sheet; no Pacenote data in it",
    "CallDeleteWindowCheck.run": "screenshot mode (--shots) size check, demo data, no AppDelegate",
    "SheetShots.shoot": "screenshot mode (--render-sheet-shots), demo data, no AppDelegate",
    "ShotMode.daySettingsShots": "screenshot mode (--shots), demo data, no AppDelegate",
    "ShotMode.p085": "screenshot mode (--shots), demo data, no AppDelegate",
    "ShotMode.stripDragProbe": "screenshot mode (--shots), demo data, no AppDelegate",
    "StealthDelegate.applicationDidFinishLaunching": "developer test window (--stealth-window), no data",
    "NoticeWindowCheck.run": "screenshot mode (--shots) size check (PB-439), invisible windows, demo text",
    "SheetMenuWindowCheck.run": "screenshot mode (--shots) menu check (PB-447), demo sheet, no AppDelegate",
    "HomeWindow.makeWindow": "builds the window for HomeWindow.show (gated) and the --shots size check",
    "SettingsWindow.makeWindow": "builds the window for SettingsWindow.show (gated) and the --shots size check",
    "DeleteCallPanel.makeWindow": "builds the window for DeleteCallPanel.show (gated) and the --shots size check",
    "FloatingCallController.makePanel": "the floating call strip, only while a call is live (AC 2)",
    "PrompterController.makeCallWindow": "the tips window of a live call (AC 2)",
    "PacenoteBrowser.init": "built only by PacenoteBrowser.open, which is gated",
    "RecordingPlayerWindow.init": "built only by RecordingPlayerWindow.show, which is gated",
    "MovePrompt.run": "the offer to move the app into Applications at launch: no calls, no settings",
    "ProgressPanel.init": "the progress of moving the app into Applications: no calls, no settings",
}


def _strip(s):
    """Swift source without comments and with empty string literals, so braces and names inside them do not count."""
    out, i, n = [], 0, len(s)
    while i < n:
        if s.startswith("//", i):
            j = s.find("\n", i)
            i = n if j < 0 else j
            continue
        if s.startswith("/*", i):
            j = s.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        if s.startswith('"""', i):
            j = s.find('"""', i + 3)
            out.append('""')
            i = n if j < 0 else j + 3
            continue
        if s[i] == '"':
            j = i + 1
            while j < n and s[j] != '"' and s[j] != "\n":
                if s[j] == "\\":
                    j += 1
                j += 1
            out.append('""')
            i = j + 1
            continue
        out.append(s[i])
        i += 1
    return "".join(out)


DECL = re.compile(r"\b(?:class|enum|struct|extension|actor)\s+(\w+)[^{;=()]*\{|\b(?:func\s+(\w+)|(init))\s*[(<][^{]*?\{")


def functions():
    """Every top-level function (not nested in another function) of the Mac app: {"Type.func": [bodies]}."""
    found = {}
    for f in sorted(SRC.rglob("*.swift")):
        s = _strip(f.read_text(encoding="utf-8"))
        opens = {m.end() - 1: m for m in DECL.finditer(s)}
        stack = []
        for i, ch in enumerate(s):
            if ch == "{":
                m = opens.get(i)
                if m and m.group(1):
                    stack.append(("type", m.group(1), i))
                elif m:
                    stack.append(("func", m.group(2) or "init", i))
                else:
                    stack.append(("blk", None, i))
            elif ch == "}" and stack:
                kind, name, start = stack.pop()
                if kind != "func" or any(k == "func" for k, _, _ in stack):
                    continue
                types = [x[1] for x in stack if x[0] == "type"]
                found.setdefault((types[-1] if types else "?") + "." + name, []).append(s[start:i])
    return found


FUNCS = functions()


def body(name):
    assert name in FUNCS, name
    return "\n".join(FUNCS[name])


def test_every_window_front_has_the_gate_or_a_reason():
    # each body on its own: a gated overload does not cover an ungated one of the same name
    missing = sorted({n for n, bodies in FUNCS.items() for b in bodies
                      if WINDOW.search(b) and GATE not in b and n not in ALLOW})
    assert not missing, "windows without SignInGate.pass and without a reason on the allow list: " + ", ".join(missing)


def test_the_allow_list_has_no_stale_names():
    stale = sorted(n for n in ALLOW if n not in FUNCS or not any(WINDOW.search(b) for b in FUNCS[n]))
    assert not stale, stale


def test_home_and_settings_are_built_only_by_their_gated_show_and_the_size_check():
    # makeWindow has no gate of its own, so nobody else may call it
    callers = {n for n, bodies in FUNCS.items() for x in bodies
               if re.search(r"\b(?:HomeWindow|SettingsWindow)\.makeWindow\(", x)
               or (n.split(".")[0] in ("HomeWindow", "SettingsWindow") and re.search(r"(?<![.\w])makeWindow\(", x))}
    assert callers == {"HomeWindow.show", "SettingsWindow.show", "NoticeWindowCheck.run"}, callers


def test_the_entry_points_that_push_into_home_or_open_by_id_have_the_gate():
    # HomeNav.open puts a call page, series, transcript, Tracker or Team on Home's stack: never signed out, never kept
    # for later (the stack would show the call after the next sign-in)
    for name in ("HomeNav.open", "FeatureRegistry.tryIt", "HomeWindow.show", "SettingsWindow.show",
                 "StartCallWindow.startNow", "StartCallWindow.getReady", "StartCallWindow.show",
                 "TranscribeWindow.show", "MemoryWindow.show", "OnboardingWindow.show"):
        b = body(name)
        assert GATE in b, name
    nav = body("HomeNav.open")
    assert nav.index(GATE) < nav.index("path.append"), "the gate comes before the route is kept"


# Menu actions (the app menu, Help, the Dock menu and the menu bar panel) that may skip the gate, with the reason.
MENU_ALLOW = {
    "quitByPerson": "Quit",
    "checkForUpdates": "the check runs; its About tab is the gated Settings, the standard About panel signed out",
    "openAbout": "the standard About panel signed out (AC 5)",
    "openFeatures": "the feature list may stay open (AC 5)",
    "openWhatsNew": "What's New may stay open (AC 5)",
    "openHowItWorks": "How Pacenote works may stay open (AC 5)",
    "exportDiagnostics": "the redacted diagnostics file, no calls in it",
    "copyDiagnostics": "the redacted diagnostics text, no calls in it",
    "showDemo": "the demo call on demo data",
    "showDemoPresentation": "the demo presentation on demo data",
}


def test_every_menu_action_goes_through_the_gate():
    menu = _strip((SRC / "MenuBar.swift").read_text(encoding="utf-8"))
    actions = sorted(set(re.findall(r"#selector\((?:self\.)?(\w+)(?:\([^)]*\))?\)", menu)))
    assert "statusItemClicked" in actions and "openAbout" in actions, "the scan sees selectors with and without arguments"
    stale = sorted(a for a in MENU_ALLOW if a not in actions)
    assert not stale, "menu allow list names actions no menu has: " + ", ".join(stale)
    skipped = []
    for a in actions:
        name = "AppDelegate." + a
        if name not in FUNCS:
            continue      # an AppKit selector (undo:, copy:, performClose:)
        b = body(name)
        if GATE in b or "gatedToSignIn()" in b or a in MENU_ALLOW:
            continue
        # a one-line action that only calls gated windows
        calls = re.findall(r"\b([A-Z]\w+)\.(show|open|startNow|getReady)\(", b)
        if calls and all(GATE in body(t + "." + f) for t, f in calls if t + "." + f in FUNCS) \
                and all(t + "." + f in FUNCS for t, f in calls):
            continue
        skipped.append(a)
    assert not skipped, "menu actions that reach a window without the gate: " + ", ".join(skipped)


def test_about_signed_out_is_the_standard_panel_and_sign_out_closes_every_window():
    about = body("AppDelegate.openAbout")
    assert "orderFrontStandardAboutPanel" in about and "SignInGate.isOpen" in about
    route = body("AppDelegate.routeSignIn")
    assert "SignInGate.closeAll()" in route, "sign out and an ended session close every gated window, not three"
    gate = (SRC / "SignInGate.swift").read_text(encoding="utf-8")
    assert "WindowGate.decide(" in gate, "the app gate uses the one decision of LiveTipsCore"


def test_an_open_question_never_brings_the_menu_bar_panel_back_signed_out():
    # the panel lists Up next and shows the question's call or task: a question that moves to the panel when its
    # window closes (AskCenter.reevaluate) must not open it signed out, and sign-out drops the question first
    menu = _strip((SRC / "MenuBar.swift").read_text(encoding="utf-8"))
    start = menu.index("AskCenter.showPanel =")
    closure = menu[start:menu.index("AskCenter.changed =", start)]
    assert "SignInGate.isOpen" in closure and "AskCenter.shared.cancel()" in closure, \
        "showPanel checks the gate and answers the question as Cancel when the panel may not open"
    close_all = body("SignInGate.closeAll")
    assert "AskCenter.shared.cancel()" in close_all
    assert close_all.index("AskCenter.shared.cancel()") < close_all.index(".close()"), \
        "the question goes before the windows close, so nothing moves it to the panel"
    # Quit during a call asks in the panel: the gate must see the same fresh live state, or the question is cancelled
    q0 = menu.index("func applicationShouldTerminate")
    quit = menu[q0:menu.index("AskCenter.shared.ask(", q0)]
    assert "lastStatus = EngineStatus.load(" in quit, "Quit refreshes the polled status before it asks in the panel"


def test_a_menu_request_while_the_session_is_read_does_not_replace_a_kept_one():
    # a file dropped on the Dock (keep) waits through the Keychain read and the sign-in; a later menu click must not
    # take its one slot
    p = body("SignInGate.pass")
    wait = p[p.index("case .wait:"):p.index("case .signIn:")]
    assert "pending?.keep" in wait, "a request without keep does not overwrite a kept one"


def test_a_file_dropped_signed_out_waits_for_the_sign_in():
    drop = body("AppDelegate.application")
    assert "TranscribeWindow.show(file:" in drop
    assert GATE in body("TranscribeWindow.show"), "the file waits in the gate and opens once after sign-in"

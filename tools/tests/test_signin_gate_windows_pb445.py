"""PB-445: sign-in is required on Windows, as on the Mac (PB-443, test_signin_window_gate_pb443.py).

Signed out (or before the saved session is read) nothing with calls, tasks, search, projects, people, preparations or
settings opens, whatever asked for it. The gate stands in the shell (win/app/src-tauri/src/signin.rs): every command
goes through `timed_commands`, which refuses a command that is not on `OPEN_SIGNED_OUT`; every way into a window
(the tray, a pacenote:// link, a second start, a meeting offer's notification) asks the gate; every window the shell
builds is either a live call's or closes when the gate closes; the page shows only the sign-in screen.

This check reads the Windows sources. It fails on the code before PB-445 (no gate) and when a new window, tray item or
signed-out command appears without a reason here."""
import re
from pathlib import Path

ROOT = Path(__file__).absolute().parents[2]
SRC = ROOT / "win" / "app" / "src-tauri" / "src"
PAGE = ROOT / "win" / "app" / "src"


def read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def fn_body(src: str, name: str) -> str:
    """The body of `fn name` (braces counted; good enough for this code, which has no braces in strings here)."""
    m = re.search(r"\bfn " + re.escape(name) + r"\b[^{]*\{", src)
    assert m, f"fn {name} not found"
    i, depth = m.end(), 1
    while depth and i < len(src):
        depth += {"{": 1, "}": -1}.get(src[i], 0)
        i += 1
    return src[m.end():i]


# Every window the shell builds (the label of each WebviewWindowBuilder::new) and why it is fine signed out.
WINDOWS = {
    '"tips"': "the tips window: open through a live call (AC 2), and its after-call screen closes when the gate closes",
    "LABEL, WebviewUrl::App(\"strip.html\"": "the floating call strip: open through a live call, closed with the gate",
    '"console"': "the web console: needs a session, and signin_watch destroys it when the gate closes",
    "LABEL, WebviewUrl::External": "the Pacenote browser (browser.rs): signin_watch destroys it when the gate closes",
}

# Commands that list or open calls, tasks, search, projects, people, preparations or settings.
CLOSED = ["pn_calls_list", "pn_call_page", "pn_call_notes", "pn_calls_search", "pn_calls_ask", "pn_open_call",
          "pn_open_call_link", "pn_take_link", "pn_register", "pn_stats", "pn_tracker", "pn_tasks", "pn_settings_get",
          "pn_settings_set", "pn_prepare", "pn_series", "pn_call_start", "pn_meeting_offer", "pn_notices",
          "pn_server", "pn_memory", "pn_console_open", "pn_browser", "pn_upnext", "pn_google_status", "pn_m2_open"]


def gate_src() -> str:
    p = SRC / "signin.rs"
    assert p.exists(), "win/app/src-tauri/src/signin.rs: the shell's sign-in gate is missing"
    return read(p)


def test_the_shell_refuses_commands_signed_out():
    lib = read(SRC / "lib.rs")
    tc = fn_body(lib, "timed_commands")
    assert "signin::allowed(" in tc and "reject(signin::SIGNED_OUT)" in tc, "timed_commands must ask the sign-in gate first"
    assert tc.index("signin::allowed(") < tc.index("handler(invoke)"), "the gate comes before the command runs"
    handler = lib[lib.index("tauri::generate_handler![") + len("tauri::generate_handler!["):]
    handler = handler[:handler.index("]")]
    names = {n.strip().split("::")[-1] for n in handler.split(",") if n.strip()}
    allowed = re.findall(r'\("(pn_[a-z0-9_]+)", (?:None|Some\(&\[[^\]]*\]\)), "([^"]+)"\)', gate_src())
    assert allowed, "OPEN_SIGNED_OUT is empty or unreadable"
    for name, why in allowed:
        assert name in names, f"{name} is allowed signed out but is no command"
        assert why.strip(), f"{name} has no reason"
    for c in CLOSED:
        assert c in names, f"{c} is no longer a command: update this list"
        assert c not in {n for n, _ in allowed}, f"{c} lists or opens calls or settings and must stay closed signed out"


def test_the_decision_is_the_macs_window_gate():
    swift = read(ROOT / "app" / "Sources" / "LiveTipsCore" / "WindowGate.swift")
    assert "if callLive { return .open }" in swift and "guard sessionKnown else { return .wait }" in swift
    rs = fn_body(gate_src(), "decide")
    assert rs.index("call_live") < rs.index("session_known") < rs.index("two_factor_setup"), "same order as WindowGate.decide"
    assert "KEEP_FOR_S: u64 = 180" in gate_src() and "keepFor: TimeInterval = 180" in swift


def test_every_window_the_shell_builds_has_a_reason():
    found = []
    for p in SRC.glob("*.rs"):
        s = read(p)
        for m in re.finditer(r"WebviewWindowBuilder::new\(\s*&?\w+,\s*([^\n]+)", s):
            arg = m.group(1)
            hit = [k for k in WINDOWS if arg.startswith(k)]
            assert hit, f"{p.name}: a new window ({arg[:60]}) without a reason in WINDOWS"
            found.append(hit[0])
    assert sorted(set(found)) == sorted(WINDOWS), f"a window named here no longer exists: {set(WINDOWS) - set(found)}"
    # every window but the main one closes when the gate closes (a live call keeps it open, so a call is never cut)
    closes = re.search(r"pub const CLOSE_SIGNED_OUT: &\[&str\] = &\[([^\]]*)\]", gate_src())
    assert closes, "signin.rs names the windows that close when the gate closes (CLOSE_SIGNED_OUT)"
    named = set(re.findall(r'"(\w+)"', closes.group(1)))
    labels = {"tips", "console"} | {re.search(r'pub const LABEL: &str = "(\w+)"', read(SRC / f)).group(1) for f in ("strip.rs", "browser.rs")}
    assert labels <= named, f"a window stays open signed out: {labels - named}"
    watch = fn_body(read(SRC / "lib.rs"), "signin_watch")
    assert "signin::CLOSE_SIGNED_OUT" in watch and "destroy()" in watch, "signin_watch closes those windows"
    lib = read(SRC / "lib.rs")
    end = lib.index("expand_card(&app, false)")
    assert "signin::wake()" in lib[end:end + 300], "the end of a call wakes the watch, so the after-call screen closes signed out"
    assert 'emit("pn://signin-gate"' in watch, "the page hears that the gate closed"


def test_every_way_in_asks_the_gate():
    lib = read(SRC / "lib.rs")
    link = fn_body(lib, "open_link")
    assert "gate(app)" in link and link.index("gate(app)") < link.index("project_calls("), \
        "a pacenote:// link asks the gate before it looks for the call"
    tray = lib[lib.index("tray.on_menu_event"):]
    tray = tray[:tray.index(".build(app)")]
    assert '"open" | "start" => show_main(app)' in tray, "Open and Start call only show the window (the page is gated)"
    folder = tray[tray.index('"folder"'):tray.index('"quit"')]
    assert "gate(app)" in folder, "Open last call folder asks the gate"
    items = set(re.findall(r'MenuItem::with_id\(app, "(\w+)"', lib))
    assert items == {"open", "start", "end", "folder", "quit", "status", "spend"}, f"a new tray item needs a reason here: {items}"
    meeting = fn_body(lib, "meeting_watch")
    assert "gate(&app)" in meeting and meeting.index("gate(&app)") < meeting.index("toast("), \
        "a meeting offer (its notification names the event) asks the gate"
    second = lib[lib.index("tauri_plugin_single_instance::init"):]
    second = second[:second.index("}))")]
    assert "show_main(app)" in second and "open_link(app" in second and "pn_" not in second, \
        "a second start only shows the window and passes its link to open_link"
    session = read(SRC / "session.rs")
    assert "crate::signin::session_moved()" in fn_body(session, "moved"), \
        "a sign-in, sign-out or a session the server ended tells the gate"


def test_the_page_shows_only_the_sign_in_screen_signed_out():
    app = read(PAGE / "App.tsx")
    body = app[app.index("export function App()"):]
    body = body[:body.index("\n}\n")]
    assert "useSignInGate()" in body and 'gate !== "open"' in body and "<SignInScreen" in body, \
        "App shows the sign-in screen until the gate opens"
    screen = read(PAGE / "signinscreen.tsx")
    for banned in ["NoticeBar", "TasksAddedToast", "Home", "Settings", "pn_calls_list", "pn_settings_get"]:
        assert banned not in screen, f"the sign-in screen must not hold {banned}"
    assert "<AccountCard" in screen, "the sign-in screen carries the full account card (Google, two-step, reset)"


def test_a_first_run_can_install_the_engine_signed_out():
    """The account steps run on the engine's Python (sidecar::probe_here): with no engine yet the sign-in screen
    installs it, so pn_setup is open signed out (it touches no call)."""
    allowed = {n for n, _ in re.findall(r'\("(pn_[a-z0-9_]+)", (?:None|Some\(&\[[^\]]*\]\)), "([^"]+)"\)', gate_src())}
    assert "pn_setup" in allowed, "pn_setup must run signed out (the first run installs the engine before the sign-in)"
    assert "sidecar::probe_here" in fn_body(read(SRC / "lib.rs"), "pn_account"), "the reason above still holds"
    screen = read(PAGE / "signinscreen.tsx")
    assert '"pn_setup"' in screen and "pn://setup-done" in screen, "the sign-in screen installs the engine and hears it finish"

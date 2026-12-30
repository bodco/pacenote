"""PB-2: deterministic demo state for the native screenshots (--shots, --render-sheet-shots).
Read from the Swift sources: the shot paths use the frozen clock, the live timers and probes are fixed in the shot
demo, and the demo state is turned on only by the two shot branches of main.swift."""
import re
from pathlib import Path

ROOT = Path(__file__).absolute().parents[2]
SRC = ROOT / "app" / "Sources" / "LiveTips"
CORE = ROOT / "app" / "Sources" / "LiveTipsCore"
SHOT_FILES = ["ShotMode.swift", "SheetShots.swift", "SheetShotsR3.swift", "SheetShotsMemory.swift"]


def read(name):
    return (SRC / name).read_text()


def test_shot_files_use_the_frozen_clock():
    """Frozen clock: no Date() in the shot code except the log line's time stamp."""
    for f in SHOT_FILES:
        bad = [l.strip() for l in read(f).splitlines() if "Date()" in l and 'line = "\\(Date())' not in l]
        assert not bad, f"{f}: Date() outside the log line: {bad}"


def test_demo_turned_on_only_in_the_shot_branches():
    """No change outside the shot path: ShotDemo.start is called only in main.swift, before the demo data is written."""
    callers = [p.name for p in SRC.rglob("*.swift") if "ShotDemo.start(" in p.read_text()]
    assert callers == ["main.swift"], callers
    m = read("main.swift")
    sheet = m.index('args.firstIndex(of: "--render-sheet-shots")')
    shots = m.index('args.firstIndex(of: "--shots")')
    s1 = m.index("ShotDemo.start()", sheet)
    assert s1 < m.index("SheetShots.prepare(out: out)", sheet) < shots
    s2 = m.index("ShotDemo.start()", shots)
    assert s2 < m.index("ShotMode.prepareDemo()", shots)
    assert m.count("ShotDemo.start()") == 2


# The screens the default --shots and --render-sheet-shots runs draw. Every real-clock read left in them is listed here
# with the reason it does not reach a picture; a new Date() on these screens fails until it uses ShotDemo.now or is
# added here with its reason.
REAL_CLOCK_ALLOWED = {
    "HomeInsights.swift": (3, "cache ages (checkedAt), not drawn"),
    "HomeData.swift": (5, "Up next savedAt, recordEnd of a real call, SpendDays.add of a real cost"),
    "HomeStats.swift": (3, "cache ages (checkedAt), not drawn"),
    "MenuBar.swift": (13, "call, invite and start links (PB-161: arrival stamp, still-wanted check, meeting match;"
                          " set only when a URL opens the app, never in a shot run), the no-audio warning,"
                          " a call start stamp: live calls only; the stamp of the call language choice (PB-266),"
                          " compared with the tips window pick at the start, never drawn"),
    "MenuBarPanel.swift": (2, "the click that closed the panel (0.25 s)"),
    "Memory.swift": (2, "search duration for analytics"),
    "Rehearsal.swift": (6,"a rehearsal the user starts and saves; the shot shows the first step"),
    "AccountSettingsPane.swift": (1, "export file name in a save panel"),
    "Deck.swift": (2, "a deck read and a file name, user actions"),
    "CalendarService.swift": (4, "EventKit fetch windows, lastSync, reminders; the shots use useDemo"),
    "Freshness.swift": (3, "freshness cache ages and the prepared_at stamp of a user refresh"),
    "Prompter.swift": (4, "the wrap-up lines of a real call end and of its background tail (PB-262)"),
    "TeamTab.swift": (4, "request durations for analytics"),
    "CallPageEdit.swift": (5, "edit stamps and the date picker of a user edit"),
    "ConsoleTab.swift": (3, "handoff debounce"),
    "AutoStart.swift": (2, "the call-start offer, off in the shot modes (check returns early)"),
    "PrepDoc.swift": (1, "the saved time after a user save"),
    "Talk.swift": (1, "a cache stamp"),
}
# Home, the menu bar, Start call / Prepare / Plan, the call page, series, memory, rehearsal, Settings, the tips window,
# the Volya Tracker / past calls / Statistics / Team, and the sheet shots (onboarding, Components, sheet prep and export,
# recording, Meeting Sheet settings, Console, What's new).
SHOT_SCREENS = ["HomeWindow", "HomeLayout", "HomeInsights", "HomeData", "HomeStats", "OnYouView", "MenuBar", "MenuBarPanel",
                "CallSetup", "CallPage", "UpcomingCallPage", "Memory", "Rehearsal", "SettingsView", "AccountSettingsPane",
                "Deck", "Tracker", "CalendarService", "UpNext", "WeekSummary", "Onboarding", "SettingsComponents", "Prompter",
                "StatsScreen", "TeamTab", "CallStats", "CallPageEdit", "NotionTasksSettings", "HubSpotTasksSettings",
                "ConsoleTab", "MeetingSheetExport", "MeetingSheetPrep", "MeetingSheetSettings", "RecordingRow",
                "RecordingSettingsPane", "WhatsNewWindow", "AutoStart", "PrepDoc", "Talk", "Freshness", "EvidenceSettingsView"]


def test_shot_screens_read_the_frozen_clock():
    files = [SRC / (n + ".swift") for n in SHOT_SCREENS] + sorted((SRC / "Volya").glob("*.swift"))
    for f in files:
        n = sum(l.count("Date()") for l in f.read_text().splitlines())
        allowed = REAL_CLOCK_ALLOWED.get(f.name, (0, ""))[0]
        assert n == allowed, f"{f.name}: {n} real-clock reads, {allowed} allowed (use ShotDemo.now or list it with a reason)"


# `x.timeIntervalSinceNow` reads the real clock too ("in 37 min", starts_in_min, minutes left, the reminder window).
# Only a dispatch delay is left, it never reaches a picture.
SINCE_NOW_ALLOWED = {"EvidenceService.swift": (1, "the delay of the next evidence pass, not drawn"),
                     "CallEngine.swift": (1, "the delay of the night quality judge (PB-257), not drawn")}


def test_no_real_clock_offsets_in_the_app():
    for p in SRC.rglob("*.swift"):
        n = p.read_text().count("timeIntervalSinceNow")
        allowed = SINCE_NOW_ALLOWED.get(p.name, (0, ""))[0]
        assert n == allowed, f"{p.name}: {n} timeIntervalSinceNow, {allowed} allowed (use x.timeIntervalSince(ShotDemo.now))"


def test_freshness_and_reminder_on_the_frozen_clock():
    """The brief age and stale rule use the frozen clock; the sheet reminder sends no notification in a shot mode."""
    f = read("Freshness.swift")
    assert "ShotDemo.now.timeIntervalSince(preparedAt)" in f
    assert "callDate: callDate, rules: rules, now: ShotDemo.now)" in f
    tick = read("MeetingSheetService.swift").split("func tick() {", 1)[1]
    assert tick.lstrip().startswith("guard !ShotDemo.active else { return }")
    assert "updateFailed: service.failed.contains(uid), now: ShotDemo.now)" in read("EvidenceSettingsView.swift")


def test_shot_run_guards():
    """A capture after the wait limit leaves a log line; the prep document in out is stamped; only a folder a shot run
    wrote is deleted before a sheet-shots run."""
    st = read("ShotDemoState.swift")
    assert st.count('NSLog("PB-2 shot demo:') == 2
    assert "ShotDemoState.stamp(path)" in read("ShotMode.swift")
    sh = read("SheetShots.swift")
    prep = sh.split("nonisolated static func prepare(out: String) {", 1)[1]
    # fix round 2: a foreign <out>/work stops the run before anything is written into it (no marker, no config, no stamp)
    guard = prep.index("guard ShotDemo.claimWorkFolder(work) else {")
    assert "exit(2)" in prep[guard:prep.index("}", guard + 45) + 1]
    for first_write in ["createDirectory(", "setenv(", "active = true", "try? d.write(", "stampFiles()"]:
        assert guard < prep.index(first_write), first_write
    assert "removeItem(atPath: work)" not in sh and "kept as is" not in sh
    assert "isShotWorkFolder" not in read("ShotDemoState.swift")


def test_day_checks_use_the_frozen_clock():
    """Calendar.isDateInToday/Tomorrow/Yesterday compare with the real clock: none left in the app target."""
    for p in SRC.rglob("*.swift"):
        assert not re.search(r"isDateIn(Today|Tomorrow|Yesterday)\(", p.read_text()), p.name


def test_periodic_timelines_use_the_frozen_clock():
    for p in SRC.rglob("*.swift"):
        for l in p.read_text().splitlines():
            assert "timeIntervalSince(ctx.date)" not in l or "ShotDemo.active ? ShotDemo.now : ctx.date" in l, f"{p.name}: {l.strip()}"


def test_file_dates_on_the_frozen_clock():
    st = read("ShotDemoState.swift")
    assert "[.modificationDate: t, .creationDate: t]" in st and "stampFiles()" in st
    assert "ShotDemoState.root = demoRoot" in read("ShotMode.swift")
    assert "ShotDemoState.root = work" in read("SheetShots.swift")
    assert "func check() {\n        guard !ShotDemo.active else { return }" in read("AutoStart.swift")


def test_captures_wait_for_content():
    """Wait for content before capture: background loads drained, and the tips page loaded with its fonts."""
    s = read("ShotMode.swift")
    assert "DispatchQueue.main.asyncAfter(deadline: .now() + 2.0) { [self] in" not in s
    assert s.count("ShotDemoState.settle(after:") >= 30
    assert "ShotDemoState.webReady(web)" in s
    assert "ShotDemoState.settle(after: sc.still ? 0.3 : 0.7)" in read("SheetShots.swift")
    st = read("ShotDemoState.swift")
    assert "BackgroundIO.workQueue.async(flags: .barrier)" in st and "document.fonts.status === 'loaded'" in st


def test_clock_is_live_unless_frozen():
    core = (CORE / "ShotDemo.swift").read_text()
    assert "public static var now: Date { frozen ?? Date() }" in core


def test_live_timers_are_still_in_the_shot_demo():
    """Text(_, style: .timer) ignores any clock: every one on the shot screens has a frozen text in the shot demo."""
    for f in ["HomeWindow.swift", "CallSetup.swift", "Volya/VolyaHome.swift"]:
        for l in read(f).splitlines():
            if "style: .timer" in l:
                assert "ShotDemo.active ? Text(ShotDemo.elapsed(since:" in l, f"{f}: {l.strip()}"


def test_animations_are_still_in_the_shot_demo():
    b = read("BrandComponents.swift")
    assert "SheetShots.active || ShotDemo.active" in b           # the route mark
    assert "!reduce && !calm.still && !ShotDemo.active" in b                     # the listening ring
    assert "paused: reduce || calm.still || ShotDemo.active" in b               # the level bars
    assert "(reduce || calm.still || ShotDemo.active) && level == nil" in b


def test_live_probes_are_fixed_in_the_shot_demo():
    """Fixed component and permission status: the live checks return before they run, the demo state is applied."""
    guards = {
        "Setup.swift": ["func checkAll() async {\n        guard !ShotDemo.active else { return }",
                        "func check() {\n        guard !ShotDemo.active else { return }"],
        "OptionalComponents.swift": ["func refresh() {\n        guard !ShotDemo.active else { return }",
                                     "func measure(_ id: String) async { if ShotDemo.active { return }"],
        "LocalLLM.swift": ["func refresh() {\n        guard !ShotDemo.active else { return }"],
        "Onboarding.swift": ["func refreshPermissions() {\n        guard !ShotDemo.active else { return }",
                             "micState = ShotDemo.active ? AVAuthorizationStatus.authorized",
                             "sysAudio: Bool? = ShotDemo.active ? true", "screen = ShotDemo.active ? true"],
        "DownloadPreflight.swift": ["static var free: Int64 { ShotDemo.active ? 412_000_000_000 :"],
    }
    for f, needles in guards.items():
        text = read(f)
        for n in needles:
            assert n in text, f"{f}: {n!r}"
    for f in ["ShotMode.swift", "SheetShots.swift"]:
        assert "ShotDemoState.apply()" in read(f), f


def test_tips_page_clock_is_frozen_in_the_shot_demo():
    p = read("Prompter.swift")
    assert "if let t = ShotDemo.frozen {" in p and "ShotDemo.frozenDateJS(t), injectionTime: .atDocumentStart" in p


def test_every_run_starts_from_clean_demo_files():
    assert "for d in [sup, work, app] { try? fm.removeItem(atPath: d) }" in read("ShotMode.swift")
    assert "(try? fm.removeItem(atPath: work)) != nil" in (CORE / "ShotDemo.swift").read_text()


def test_no_long_dash_in_the_change():
    for p in [CORE / "ShotDemo.swift", SRC / "ShotDemoState.swift", Path(__file__)]:
        assert chr(0x2014) not in p.read_text(), p

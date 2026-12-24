import Foundation

/// PB-346: what PB-333 left on the main thread. Source-level guards (the app target cannot be imported here): each one
/// fails on the source before PB-346 and passes after it.
func mainThreadTailsPB346() {
    let dir = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("LiveTips")
    func src(_ name: String) -> String {
        guard let t = try? String(contentsOfFile: dir.appendingPathComponent(name).path, encoding: .utf8) else {
            expect(false, "PB-346 guard: missing source \(name)"); return ""
        }
        return t
    }
    func body(_ s: String, from marker: String) -> String {
        guard let r = s.range(of: marker) else { expect(false, "PB-346 guard: could not locate '\(marker)'"); return "" }
        var depth = 0, started = false
        var i = r.lowerBound
        while i < s.endIndex {
            if s[i] == "{" { depth += 1; started = true } else if s[i] == "}" { depth -= 1; if started && depth == 0 { return String(s[r.lowerBound...i]) } }
            i = s.index(after: i)
        }
        return String(s[r.lowerBound...])
    }

    // 1. A closed menu bar panel is not filled and not laid out; it is filled from the last status when it opens
    let menu = src("MenuBar.swift")
    let fill = body(menu, from: "@MainActor func fillPanel(")
    let guardAt = fill.range(of: "guard opening || panel?.isOpen == true")
    let placeAt = fill.range(of: "panel?.place()")
    let listAt = fill.range(of: "AheadCall.list(")
    expect(guardAt != nil, "PB-346: fillPanel returns early while the panel is closed")
    expect(guardAt != nil && placeAt != nil && guardAt!.lowerBound < placeAt!.lowerBound, "PB-346: the closed-panel guard comes before place()")
    expect(guardAt != nil && listAt != nil && guardAt!.lowerBound < listAt!.lowerBound, "PB-346: the closed-panel guard comes before the Up next list")
    expect(fill.contains("m.warning"), "PB-346: the floating controls still get `warning` while the panel is closed")
    expect(menu.contains("fillOnShow") && src("MenuBarPanel.swift").contains("fillOnShow?()"), "PB-346: the panel is filled from the last status when it opens")

    // 2. The meeting-end timer exists only while a call may be live
    let meet = src("MeetingEndWatch.swift")
    let start = body(meet, from: "func start()")
    expect(!start.contains("Timer.scheduledTimer"), "PB-346: MeetingEndWatch.start() does not start the timer by itself")
    let sync = body(meet, from: "func sync()")
    expect(sync.contains("Timer.scheduledTimer") && sync.contains("invalidate()") && sync.contains("polledStatusState"),
           "PB-346: MeetingEndWatch.sync() arms the timer for a live call and stops it otherwise")
    expect(menu.contains("MeetingEndWatch.shared.sync()"), "PB-346: the menu bar poll keeps the meeting-end timer in step with the call")

    // 3. EventKit is read on its own queue, and a late result does not overwrite a newer one
    let cal = src("CalendarService.swift")
    let refresh = body(cal, from: "func refresh()")
    expect(refresh.contains("eventQueue.async") && refresh.contains("refreshGeneration"), "PB-346: CalendarService.refresh reads EventKit off the main thread, newest wins")
    if let q = refresh.range(of: "eventQueue.async"), let c = refresh.range(of: "store.calendars(for: .event)") {
        expect(q.lowerBound < c.lowerBound, "PB-346: store.calendars runs inside the EventKit queue")
    } else { expect(false, "PB-346: refresh() reads the calendar list inside the EventKit queue") }
    expect(cal.contains("nonisolated private static func fetch(store:"), "PB-346: the EventKit fetch is not main-actor bound")

    // 4. The Meeting Sheet follows the file, it does not force a read every 5 s
    let sheet = src("MeetingSheetView.swift")
    expect(sheet.contains(".periodicTick(\"meeting_sheet\", every: 5) { doc.syncIfChanged() }"), "PB-346: the Meeting Sheet tick checks the file stamp (syncIfChanged)")
    expect(!sheet.contains(".periodicTick(\"meeting_sheet\", every: 5) { doc.reload() }"), "PB-346: the Meeting Sheet tick no longer forces reload()")

    // 5. The stall log's screen is a visible one or "none"
    let an = src("AnalyticsTracker.swift")
    expect(an.contains("var lastScreen: String { shownScreens.last { Self.visibilityProbes[$0.scr]?() ?? true }?.scr ?? \"none\" }"), "PB-346: lastScreen is a visible screen or none")
    expect(!an.contains("lastScreen = scr"), "PB-346: a direct screen() call no longer makes a screen the visible one")
    expect(menu.contains("visibilityProbes[\"tips_window\"]"), "PB-346: the tips window is asked whether it is visible when the log names the screen")
    expect(menu.contains("visibilityProbes[\"floating_controls\"]"), "PB-346: the floating controls (hidden with orderOut) are asked whether they are visible")
    let track = body(an, from: "struct ScreenTrack: ViewModifier")
    expect(track.contains("WindowSeen {") && track.contains("markShown(scr, id: token)") && track.contains("screenClosed(scr, id: token)"),
           "PB-346: every tracked screen follows its own window (hidden, minimized, closed or covered leaves the visible list)")
    expect(!track.contains(".onAppear { if on { AnalyticsTracker.shared.screen(scr, sub: sub, o: o); AnalyticsTracker.shared.markShown"),
           "PB-346: appearing in a hidden window does not make a screen the visible one")
    expect(track.contains(".onDisappear { AnalyticsTracker.shared.screenClosed(scr, id: token) }"), "PB-346: a screen that disappears leaves the visible list (only its own row)")
    expect(body(meet, from: "func apply(status").contains("guard timer != nil else { return }"),
           "PB-346: a check that was in flight when the meeting-end timer stopped does not ask again")
    expect(src("MenuBarPanel.swift").contains("screenClosed(\"menu_bar_panel\")"), "PB-346: closing the menu bar panel leaves the visible list")
    expect(an.contains("[\"from\": openedScreen]"), "PB-346: analytics keep the last opened screen for `from`")
}

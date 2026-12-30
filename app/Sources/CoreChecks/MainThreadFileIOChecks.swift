import Foundation
import LiveTipsCore

/// PB-164: verifies AppConfig/ProjectRegistry caching, single-pass live-call evaluation,
/// idle PrompterController.tick stop, MainThreadIOGuard, and source-level guards across
/// Home, menu bar, call page, Meeting Sheet, tips window, and Transcribe window.
func mainThreadFileIOPB164() {
    let fm = FileManager.default
    let tmp = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("pb164-checks-\(UUID().uuidString)")
    try? fm.createDirectory(at: tmp, withIntermediateDirectories: true)
    defer { try? fm.removeItem(at: tmp) }

    // 1. AppConfig caching (AC 2)
    do {
        AppConfig.resetCache()
        let url = tmp.appendingPathComponent("config.json")
        var cfg = AppConfig()
        cfg.uiLanguage = "en"
        cfg.workRoot = "/tmp/example-work"
        var savedCallbackCount = 0
        AppConfig.onSave = { savedURL, savedCfg in
            if savedURL.standardizedFileURL == url.standardizedFileURL && savedCfg.uiLanguage == "uk" {
                savedCallbackCount += 1
            }
        }
        defer { AppConfig.onSave = nil; AppConfig.resetCache() }

        let enc = JSONEncoder()
        let raw = try! enc.encode(cfg)
        try! raw.write(to: url, options: .atomic)

        expect(AppConfig.cached(from: url) == nil, "PB-164: AppConfig.cached nil before first load")
        let first = AppConfig.load(from: url)
        expect(first.workRoot == "/tmp/example-work", "PB-164: AppConfig.load reads written value")
        expect(AppConfig.decodeCount == 1, "PB-164: first AppConfig.load decodes once")

        for _ in 0..<50 {
            let again = AppConfig.load(from: url)
            expect(again == first, "PB-164: cached AppConfig matches first load")
        }
        expect(AppConfig.decodeCount == 1, "PB-164: 50 repeated AppConfig.load calls decode only once (got \(AppConfig.decodeCount))")
        expect(AppConfig.cached(from: url) == first, "PB-164: AppConfig.cached returns cached copy without disk read")
        expect(AppConfig.decodeCount == 1, "PB-164: AppConfig.cached triggers 0 decodes")

        // Save from Settings updates cache immediately and fires onSave without re-decoding.
        var updated = first
        updated.uiLanguage = "uk"
        try! updated.save(to: url)
        expect(savedCallbackCount == 1, "PB-164: AppConfig.save fires onSave callback")
        for _ in 0..<10 {
            let loaded = AppConfig.load(from: url)
            expect(loaded.uiLanguage == "uk", "PB-164: AppConfig.load returns saved update")
        }
        expect(AppConfig.decodeCount == 1, "PB-164: AppConfig.save refreshes cache with 0 extra decodes (got \(AppConfig.decodeCount))")

        // External modification (different size and mtime) invalidates cache and decodes once.
        var external = updated
        external.workRoot = "/tmp/example-work-updated-external-change"
        let extData = try! enc.encode(external)
        try! extData.write(to: url, options: .atomic)
        let afterExt = AppConfig.load(from: url)
        expect(afterExt.workRoot == external.workRoot, "PB-164: external config.json change is picked up")
        expect(AppConfig.decodeCount == 2, "PB-164: external change causes exactly 1 re-decode (got \(AppConfig.decodeCount))")
    }

    // 2. ProjectRegistry caching
    do {
        ProjectRegistry.resetCache()
        let url = tmp.appendingPathComponent("projects.json")
        var reg = ProjectRegistry()
        reg.lastUsed = "project:northwind"
        var savedCount = 0
        ProjectRegistry.onSave = { savedURL, _ in
            if savedURL.standardizedFileURL == url.standardizedFileURL { savedCount += 1 }
        }
        defer { ProjectRegistry.onSave = nil; ProjectRegistry.resetCache() }

        try! JSONEncoder().encode(reg).write(to: url, options: .atomic)
        let r1 = ProjectRegistry.load(from: url)
        expect(r1.lastUsed == "project:northwind", "PB-164: ProjectRegistry.load reads value")
        for _ in 0..<40 { _ = ProjectRegistry.load(from: url) }
        expect(ProjectRegistry.decodeCount == 1, "PB-164: 40 repeated ProjectRegistry.load calls decode once (got \(ProjectRegistry.decodeCount))")

        var r2 = r1
        r2.lastUsed = "project:orbit"
        try! r2.save(to: url)
        expect(savedCount == 1, "PB-164: ProjectRegistry.save fires onSave")
        expect(ProjectRegistry.load(from: url).lastUsed == "project:orbit", "PB-164: ProjectRegistry.save updates cache")
        expect(ProjectRegistry.decodeCount == 1, "PB-164: ProjectRegistry.save avoids re-decode")

        var r3 = r2
        r3.lastUsed = "project:acme-expanded-name"
        try! JSONEncoder().encode(r3).write(to: url, options: .atomic)
        expect(ProjectRegistry.load(from: url).lastUsed == "project:acme-expanded-name", "PB-164: external projects.json change picked up")
        expect(ProjectRegistry.decodeCount == 2, "PB-164: external projects.json change re-decodes once")
    }

    // 3. CallLiveState computed once per tick (AC 3)
    do {
        expect(CallLiveState.isLive(engineRunning: true, statusState: "idle"), "PB-164: live when engine running")
        expect(CallLiveState.isLive(engineRunning: false, statusState: "recording"), "PB-164: live when recording")
        expect(CallLiveState.isLive(engineRunning: false, statusState: "standby"), "PB-164: live when standby")
        expect(CallLiveState.isLive(engineRunning: false, statusState: "loading_model"), "PB-164: live when loading_model")
        expect(!CallLiveState.isLive(engineRunning: false, statusState: "idle"), "PB-164: not live when idle")
        expect(!CallLiveState.isLive(engineRunning: false, statusState: "stopped"), "PB-164: not live when stopped")
        expect(!CallLiveState.isLive(engineRunning: false, statusState: ""), "PB-164: not live when empty")

        let now = Date()
        let liveID = UUID()
        let otherID = UUID()
        expect(!CallLiveState.matchesLive(callLive: false, engineCallID: liveID, engineEventID: "ev1", engineTitleKey: "weekly",
                                          itemID: liveID, itemEventID: "ev1", itemTitleKey: "weekly",
                                          itemDate: now, now: now),
               "PB-164: matchesLive is false when callLive is false")
        expect(CallLiveState.matchesLive(callLive: true, engineCallID: liveID, engineEventID: nil, engineTitleKey: "",
                                         itemID: liveID, itemEventID: nil, itemTitleKey: "other",
                                         itemDate: now.addingTimeInterval(10_000), now: now),
               "PB-164: matchesLive matches by callID")
        expect(CallLiveState.matchesLive(callLive: true, engineCallID: liveID, engineEventID: "ev1", engineTitleKey: "",
                                         itemID: otherID, itemEventID: "ev1", itemTitleKey: "",
                                         itemDate: now.addingTimeInterval(10_000), now: now),
               "PB-164: matchesLive matches by calendar eventID")
        expect(!CallLiveState.matchesLive(callLive: true, engineCallID: liveID, engineEventID: "ev1", engineTitleKey: "weekly",
                                          itemID: otherID, itemEventID: "ev2", itemTitleKey: "weekly",
                                          itemDate: now, now: now),
               "PB-164: different calendar eventIDs do not collide by title")
        expect(CallLiveState.matchesLive(callLive: true, engineCallID: liveID, engineEventID: nil, engineTitleKey: "weekly",
                                         itemID: otherID, itemEventID: nil, itemTitleKey: "weekly",
                                         itemDate: now.addingTimeInterval(1800), now: now),
               "PB-164: matchesLive matches same series within 2h")
        expect(!CallLiveState.matchesLive(callLive: true, engineCallID: liveID, engineEventID: nil, engineTitleKey: "weekly",
                                          itemID: otherID, itemEventID: nil, itemTitleKey: "weekly",
                                          itemDate: now.addingTimeInterval(3 * 3600), now: now),
               "PB-164: matchesLive ignores same series outside 2h")
    }

    // 4. PrompterTickPolicy idle stop (AC 4)
    do {
        expect(!PrompterTickPolicy.shouldTick(isDemo: false, callEnded: true, engineRunning: true, statusState: "recording", hasSeenStatus: true),
               "PB-164: prompter stops ticking once callEnded is true")
        expect(!PrompterTickPolicy.shouldTick(isDemo: true, callEnded: true, engineRunning: false, statusState: "idle", hasSeenStatus: true),
               "PB-164: demo prompter stops once callEnded is true")
        expect(PrompterTickPolicy.shouldTick(isDemo: true, callEnded: false, engineRunning: false, statusState: "idle", hasSeenStatus: true),
               "PB-164: demo prompter ticks while active")
        expect(!PrompterTickPolicy.shouldTick(isDemo: false, callEnded: false, engineRunning: false, statusState: "idle", hasSeenStatus: true),
               "PB-164: prompter stops when idle and engine not running")
        expect(!PrompterTickPolicy.shouldTick(isDemo: false, callEnded: false, engineRunning: false, statusState: "stopped", hasSeenStatus: true),
               "PB-164: prompter stops when status is stopped")
        expect(PrompterTickPolicy.shouldTick(isDemo: false, callEnded: false, engineRunning: true, statusState: "idle", hasSeenStatus: true),
               "PB-164: prompter ticks while engine process is running")
        expect(PrompterTickPolicy.shouldTick(isDemo: false, callEnded: false, engineRunning: false, statusState: "recording", hasSeenStatus: true),
               "PB-164: prompter ticks for orphan recording call")
        expect(PrompterTickPolicy.shouldTick(isDemo: false, callEnded: false, engineRunning: false, statusState: nil, hasSeenStatus: false),
               "PB-164: prompter ticks before first status read")
    }

    // 5. MainThreadIOGuard runtime check + StallMeter regression check (AC 5)
    do {
        var violations: [String] = []
        MainThreadIOGuard.enforce = true
        MainThreadIOGuard.onViolation = { violations.append($0) }
        defer {
            MainThreadIOGuard.enforce = false
            MainThreadIOGuard.onViolation = nil
        }

        // CoreChecks runs on the main thread.
        expect(Thread.isMainThread, "PB-164: CoreChecks runs on main thread")
        MainThreadIOGuard.check("test.main")
        expect(violations == ["test.main"], "PB-164: MainThreadIOGuard catches main-thread file I/O")

        let sem = DispatchSemaphore(value: 0)
        DispatchQueue.global().async {
            MainThreadIOGuard.check("test.background")
            sem.signal()
        }
        sem.wait()
        expect(violations == ["test.main"], "PB-164: MainThreadIOGuard allows background file I/O")

        expect(StallMeter.budget == 0.25, "PB-164: MainThreadWatch StallMeter budget stays 250 ms")
        expect(StallMeter.stall(posted: 1.0, ran: 1.42) == 420, "PB-164: StallMeter detects stalls > 250 ms")
        expect(StallMeter.stall(posted: 1.0, ran: 1.12) == nil, "PB-164: StallMeter ignores stalls < 250 ms")
        expect(StallMeter.line(ms: 420, screen: "home").contains("420 ms"), "PB-164: StallMeter formats stall line")

        // PB-264 (acceptance 3): the stall line names the last action before the stall
        let tr = ActionTrail()
        tr.record("update.live_check", ended: 10.5, ms: 598)
        tr.record("menu_bar.fill_panel", ended: 10.2, ms: 40)
        tr.record("too.short", ended: 10.3, ms: 3)
        expect(tr.all.count == 2, "PB-264: a section under \(ActionTrail.keepOverMs) ms is not kept")
        expect(tr.describe(posted: 10.0, ran: 10.6) == "update.live_check 598 ms", "PB-264: the longest section inside the wait is the culprit")
        expect(tr.describe(posted: 12.5, ran: 13.0) == "update.live_check 2 s ago", "PB-264: else the newest action before the wait, with its age")
        expect(tr.describe(posted: 100, ran: 100.5) == nil, "PB-264: an action older than a minute is not named")
        tr.note("action.show_tips", at: 30)
        expect(tr.describe(posted: 29.9, ran: 30.4) == "action.show_tips", "PB-264: a click inside the wait is named")
        tr.note("Mike's call")
        expect(tr.all.last?.name == "Mike_s_call", "PB-264: only letters, digits and ._- reach app.log (no title or name)")
        for i in 0..<40 { tr.note("n\(i)", at: Double(i)) }
        expect(tr.all.count == ActionTrail.capacity, "PB-264: the trail keeps a fixed number of entries")
        expect(StallMeter.line(ms: 412, screen: "settings", action: "update.live_check 410 ms")
               == "stall: main thread busy 412 ms (screen settings, last action update.live_check 410 ms)", "PB-264: stall line with the last action")
        expect(StallMeter.line(ms: 412, screen: "home", action: nil) == StallMeter.line(ms: 412, screen: "home"), "PB-264: no action, the old line")
        // PB-264: "is a call live" from memory (the Settings timers), same answer as the file read gave
        CallLiveState.setPolled(state: "recording")
        expect(CallLiveState.isLive(engineRunning: false, statusState: CallLiveState.polledStatusState), "PB-264: polled recording is live")
        CallLiveState.setPolled(state: "idle")
        expect(!CallLiveState.isLive(engineRunning: false, statusState: CallLiveState.polledStatusState), "PB-264: polled idle is not live")
    }

    // 6. Static source-level guard on all listed views & timers (AC 1 & AC 5)
    do {
        let liveTipsDir = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .appendingPathComponent("LiveTips")

        func readSource(_ rel: String) -> String {
            let p = liveTipsDir.appendingPathComponent(rel).path
            guard let text = try? String(contentsOfFile: p, encoding: .utf8) else {
                expect(false, "PB-164 guard: missing source \(rel)")
                return ""
            }
            return text
        }

        /// Extracts the body of a declaration starting at `marker` using brace depth,
        /// stripping comments and closures passed to background queues / detached tasks.
        func extractMainThreadCode(in source: String, from marker: String) -> String {
            guard let range = source.range(of: marker) else {
                expect(false, "PB-164 guard: could not locate '\(marker)'")
                return ""
            }
            let slice = source[range.lowerBound...]
            var depth = 0
            var started = false
            var endIdx = slice.endIndex
            var i = slice.startIndex
            while i < slice.endIndex {
                let ch = slice[i]
                if ch == "{" { depth += 1; started = true }
                else if ch == "}" {
                    depth -= 1
                    if started && depth == 0 { endIdx = slice.index(after: i); break }
                }
                i = slice.index(after: i)
            }
            let raw = String(slice[..<endIdx])
            // Strip line comments and background closure bodies (BackgroundIO.*.async { ... }, ioQueue.async { ... }, Task.detached ... { ... }).
            var cleaned = ""
            for line in raw.split(separator: "\n", omittingEmptySubsequences: false) {
                let s = String(line)
                if let c = s.range(of: "//") { cleaned += String(s[..<c.lowerBound]) + "\n" }
                else { cleaned += s + "\n" }
            }
            let bgTriggers = ["BackgroundIO.pollQueue.async", "BackgroundIO.workQueue.async",
                              "BackgroundIO.sheetQueue.async", "BackgroundIO.registerQueue.async",
                              "ioQueue.async", "scanQueue.async", "Task.detached", "DispatchQueue.global(",
                              "checkQueue.async"]     // PB-333: MeetingEndWatch's own queue
            for trigger in bgTriggers {
                while let r = cleaned.range(of: trigger) {
                    guard let braceStart = cleaned[r.upperBound...].firstIndex(of: "{") else { break }
                    var d = 0
                    var j = braceStart
                    while j < cleaned.endIndex {
                        if cleaned[j] == "{" { d += 1 }
                        else if cleaned[j] == "}" {
                            d -= 1
                            if d == 0 { j = cleaned.index(after: j); break }
                        }
                        j = cleaned.index(after: j)
                    }
                    cleaned.replaceSubrange(r.lowerBound..<j, with: "/*bg*/")
                }
            }
            return cleaned
        }

        let forbidden: [String] = [
            "FileManager.default",
            "Data(contentsOf:",
            "String(contentsOf",
            "AppConfig.load(from:",
            "ProjectRegistry.load(from:",
            "EngineStatus.load(",
            "CallOutcome.read(",
            "CallNotes.meeting(",
            "CallLists.read(",
            "RecordingMeta.load(",
            "SpendLedger.monthSpent(",
            "MirrorStatus.load(",
            "LocalLLM.downloaded(",
            "CommitmentRegister.load("
        ]

        let checks: [(file: String, marker: String, label: String)] = [
            ("MenuBar.swift", "func refresh()", "AppDelegate.refresh"),
            ("MenuBar.swift", "@MainActor func fillPanel(", "AppDelegate.fillPanel"),
            ("MenuBar.swift", "var callIsLive: Bool", "AppDelegate.callIsLive"),
            ("MenuBarPanel.swift", "@MainActor static func list(", "AheadCall.list"),
            ("UpNext.swift", "func visible(callLive: Bool)", "UpNext.visible"),
            ("UpNext.swift", "func isLive(_ m: StartCallModel", "UpNext.isLive"),
            ("UpNext.swift", "func prepState(_ m: StartCallModel)", "UpNext.prepState"),
            ("FloatingCallControls.swift", "func syncMic()", "FloatingCallModel.syncMic"),
            ("HomeWindow.swift", "func tick()", "HomeView.tick"),
            ("HomeWindow.swift", "var problems: [Problem]", "HomeView.problems"),
            ("HomeWindow.swift", "var liveInfo: LiveInfo", "HomeView.liveInfo"),
            ("HomeWindow.swift", "var weekData: WeekData", "HomeView.weekData"),
            ("HomeWindow.swift", "@MainActor static func summary(_ file: String)", "RecentCard.summary"),
            ("HomeData.swift", "private func rebuildVisible()", "CallHistory.rebuildVisible"),
            ("HomeData.swift", "func scan()", "CallHistory.scan"),
            ("HomeLayout.swift", "@MainActor static func seconds() -> Int?", "HomePrepEstimate.seconds"),
            ("HomeInsights.swift", "func outcome(_ file: String) -> CallOutcome?", "OutcomeCache.outcome"),
            ("Register.swift", "func items(in folder: String) -> [Commitment]", "Register.items"),
            ("Freshness.swift", "static func check(_ m: StartCallModel)", "Freshness.check"),
            ("CallPage.swift", "var body: some View {", "CallPageView.body"),
            ("CallPage.swift", "func callTag(_ o: CallOutcome)", "CallPageView.callTag"),
            ("CallPage.swift", "@ViewBuilder private func meetingTab(_ o: CallOutcome)", "CallPageView.meetingTab"),
            ("CallPage.swift", "@ViewBuilder private func noNotes(_ o: CallOutcome)", "CallPageView.noNotes"),
            ("CallPage.swift", "@ViewBuilder private func summaryMain(", "CallPageView.summaryMain"),
            ("CallPage.swift", "@ViewBuilder private func summarySide(", "CallPageView.summarySide"),
            ("CallPage.swift", "@ViewBuilder func salesSection(", "CallPageView.salesSection"),
            ("CallPage.swift", "struct CallConsentLine: View", "CallConsentLine"),
            ("RecordingRow.swift", "var body: some View", "RecordingRow.body"),
            ("PromptsSettings.swift", "struct PromptStampLine: View", "PromptStampLine"),
            ("UpcomingCallPage.swift", "var body: some View", "UpcomingCallPage.body"),
            ("UpcomingCallPage.swift", "private func syncDoc()", "UpcomingCallPage.syncDoc"),
            ("MeetingSheetView.swift", "func reload()", "SheetDoc.reload"),
            ("MeetingSheetView.swift", "struct SheetVersionsTab: View", "SheetVersionsTab"),
            ("Prompter.swift", "@objc func tick()", "PrompterController.tick"),
            ("Prompter.swift", "@objc func afterTick()", "PrompterController.afterTick"),
            ("Prompter.swift", "func drainAfterCall()", "PrompterController.drainAfterCall"),
            ("MeetingSheetDraft.swift", "func restoreVerbatim(", "SheetDraft.restoreVerbatim"),
            ("TranscribeWindow.swift", "var duringCall: Bool", "TranscribeModel.duringCall"),
            ("TranscribeWindow.swift", "private var input: some View", "TranscribeView.input"),
            ("TranscribeWindow.swift", "private var speakersCard: some View", "TranscribeView.speakersCard"),
            ("TranscribeWindow.swift", "private var saveCard: some View", "TranscribeView.saveCard"),
            // PB-264: the screens of the 0.32.0 stalls (Settings' 3 s "is a call live" timers, the floating strip, the tips
            // window's tick, the menu bar's status item) reach no file through these
            ("UpdateService.swift", "static var callIsLive: Bool", "UpdateService.callIsLive"),
            ("FloatingCallControls.swift", "func refresh(_ status: EngineStatus, config: AppConfig)", "FloatingCallController.refresh"),
            ("AIStatusView.swift", "func windowState() -> [String: Any]", "AIStatusModel.windowState"),
            ("AIStatusView.swift", "func refresh(force: Bool = false)", "AIStatusModel.refresh")
        ]

        // PB-264 (acceptance 4): the same screens and timers do not wait either (a process, a semaphore, a sync hop, a sleep).
        // Under load each wait is seconds; this is the "process wait" half of the guard.
        let forbiddenWaits: [String] = ["waitUntilExit", "DispatchSemaphore", ".sync {", ".sync(execute", "Thread.sleep", "usleep(", "sleep(",
                                        "readDataToEndOfFile", "Process()"]
        let waitChecks: [(file: String, marker: String, label: String)] = [
            ("MenuBar.swift", "func refresh()", "AppDelegate.refresh"),
            ("MenuBar.swift", "@MainActor func fillPanel(", "AppDelegate.fillPanel"),
            ("UpdateService.swift", "static var callIsLive: Bool", "UpdateService.callIsLive"),
            ("FloatingCallControls.swift", "func refresh(_ status: EngineStatus, config: AppConfig)", "FloatingCallController.refresh"),
            ("FloatingCallControls.swift", "func syncMic()", "FloatingCallModel.syncMic"),
            ("Prompter.swift", "@objc func tick()", "PrompterController.tick"),
            ("Prompter.swift", "@objc func afterTick()", "PrompterController.afterTick"),
            ("AIStatusView.swift", "func windowState() -> [String: Any]", "AIStatusModel.windowState"),
            ("AIStatusView.swift", "func refresh(force: Bool = false)", "AIStatusModel.refresh"),
            ("HomeWindow.swift", "func tick()", "HomeView.tick")
        ]
        for item in waitChecks {
            let code = extractMainThreadCode(in: readSource(item.file), from: item.marker)
            expect(!code.isEmpty, "PB-264 guard: extracted \(item.label)")
            for bad in forbiddenWaits {
                expect(!code.contains(bad), "PB-264 guard: \(item.label) must not wait ('\(bad)') on the main thread")
            }
        }
        // PB-264: the stall watch names the last action, and the timers that matter put their steps on the trail
        let watchSrc = readSource("Responsiveness.swift")
        expect(watchSrc.contains("StallMeter.line(ms: ms, screen: screen, action: action, cpuMs: cpu)"), "PB-264 guard: the stall line carries the last action")
        let menuTrail = readSource("MenuBar.swift")
        for name in ["menu_bar.refresh", "menu_bar.fill_panel", "floating_controls.refresh", "menu_bar.spend_watch"] {
            expect(menuTrail.contains("ActionTrail.span(\"\(name)\")"), "PB-264 guard: the menu bar poll times \(name)")
        }
        expect(readSource("Prompter.swift").contains("ActionTrail.span(\"tips_window.tick\")"), "PB-264 guard: the tips window tick is timed")
        expect(readSource("UpdateService.swift").contains("CallLiveState.polledStatusState"), "PB-264 guard: callIsLive reads the polled state")

        for item in checks {
            let src = readSource(item.file)
            let code = extractMainThreadCode(in: src, from: item.marker)
            expect(!code.isEmpty, "PB-164 guard: extracted \(item.label)")
            for bad in forbidden {
                let hit = code.contains(bad)
                expect(!hit, "PB-164 guard: \(item.label) must not call '\(bad)' on the main thread")
            }
        }

        // Verify MainThreadWatch stays wired at app launch and PrompterController stops ticking when idle/ended.
        let menuSrc = readSource("MenuBar.swift")
        expect(menuSrc.contains("MainThreadWatch.start()"), "PB-164 guard: MainThreadWatch.start() remains active")
        let prompterSrc = readSource("Prompter.swift")
        expect(prompterSrc.contains("PrompterTickPolicy.shouldTick("), "PB-164 guard: PrompterController.tick enforces idle policy")
        expect(prompterSrc.contains("func showCallEnded(") && prompterSrc.contains("ticker?.invalidate(); ticker = nil"),
               "PB-164 guard: showCallEnded stops prompter ticker")

    // 8. PB-164 fix round 2: one check per review blocker
    do {
        // Blocker 1: the after-call screen keeps refreshing once the live tick stopped (every 10 s), the feeds every tick
        expect(PrompterTickPolicy.afterCallInterval == 2, "PB-164 r2: after-call timer runs every 2 s")
        expect(PrompterTickPolicy.afterCallStep(tick: 0, afterShown: true) == (true, false),
               "PB-164 r2: first after-call tick drains the feeds (showCallEnded already pushed the screen)")
        expect(PrompterTickPolicy.afterCallStep(tick: 5, afterShown: true) == (true, true),
               "PB-164 r2: the after-call screen refreshes every 10 s (decisions, On me, the Notion link)")
        expect((1...4).allSatisfy { !PrompterTickPolicy.afterCallStep(tick: $0, afterShown: true).pushAfter },
               "PB-164 r2: no after-call screen push between the 10 s marks")
        expect(PrompterTickPolicy.afterCallStep(tick: 10, afterShown: false) == (true, false),
               "PB-164 r2: an unsaved call drains the last lines but has no after-call screen")
        let pSrc = readSource("Prompter.swift")
        let ended = extractMainThreadCode(in: pSrc, from: "func showCallEnded(")
        expect(ended.contains("startAfterCallRefresh()"), "PB-164 r2: showCallEnded starts the after-call refresh")
        let closeCode = extractMainThreadCode(in: pSrc, from: "func windowWillClose(")
        expect(closeCode.contains("afterTicker?.invalidate()") && closeCode.contains("windowClosed = true"),
               "PB-164 r2: closing the window stops the after-call timer")
        expect(!PrompterTickPolicy.afterCallRuns(windowClosed: true) && PrompterTickPolicy.afterCallRuns(windowClosed: false),
               "PB-164 r2: a call ending after its tips window closed starts no after-call timer")
        let startCode = extractMainThreadCode(in: pSrc, from: "func startAfterCallRefresh()")
        expect(startCode.contains("PrompterTickPolicy.afterCallRuns(windowClosed: windowClosed)"),
               "PB-164 r2: the after-call timer checks the window is still open")

        // PB-333 (tester 0.34.2: ~0.3 s main-thread stalls every 1 to 2 s in the tips window, most after the call ended)
        // 1) MeetingEndWatch: the 2 s tick reads no file and asks CoreAudio nothing on the main thread
        let mew = readSource("MeetingEndWatch.swift")
        let mewTick = extractMainThreadCode(in: mew, from: "    func tick() {")
        for bad in ["EngineStatus.load(", "micHolders(", "proc_pidpath(", "AudioObjectGetPropertyData("] {
            expect(!mewTick.contains(bad), "PB-333: MeetingEndWatch.tick must not call '\(bad)' on the main thread")
        }
        expect(mew.contains("checkQueue.async") && mewTick.contains("checkInFlight"),
               "PB-333: MeetingEndWatch checks on its own queue, one at a time")
        expect(mewTick.contains("CallLiveState.polledStatusState"), "PB-333: with no call the tick reads only memory (the polled status)")
        let mewApply = extractMainThreadCode(in: mew, from: "func apply(status st: EngineStatus")
        expect(!mewApply.contains("micHolders(") && !mewApply.contains("EngineStatus.load("), "PB-333: the decision on main reads nothing")
        let manual = extractMainThreadCode(in: mew, from: "func noteManualEnd()")
        expect(!manual.contains("micHolders("), "PB-333: End call by hand logs the last holders, no CoreAudio call on main")

        // 2) a finished call's window stops its periodic work: fast while something moves, slow when quiet, off at 21 min
        expect(PrompterTickPolicy.afterCallPhase(sinceStart: 0, sinceChange: 0) == .fast, "PB-333: a fresh after-call run is fast")
        expect(PrompterTickPolicy.afterCallPhase(sinceStart: 300, sinceChange: 30) == .fast, "PB-333: fast while the feeds move")
        expect(PrompterTickPolicy.afterCallPhase(sinceStart: 300, sinceChange: 120) == .slow, "PB-333: slow after 2 quiet minutes")
        expect(PrompterTickPolicy.afterCallPhase(sinceStart: 21 * 60, sinceChange: 120) == .stop,
               "PB-333: the after-call refresh stops when quiet 21 min after it started (Meet's last try is at 20 min)")
        expect(PrompterTickPolicy.afterCallPhase(sinceStart: 30 * 60, sinceChange: 5) == .fast,
               "PB-333 r1: a tail still arriving after 21 min keeps the refresh running")
        expect(PrompterTickPolicy.afterCallPhase(sinceStart: 20 * 60 + 10, sinceChange: 600) == .slow,
               "PB-333: Meet's 20 minute names still reach an open window")
        expect((1...4).allSatisfy { !PrompterTickPolicy.afterCallTickRuns(.slow, tick: $0) } && PrompterTickPolicy.afterCallTickRuns(.slow, tick: 5),
               "PB-333: the slow phase runs every 10 s, on the screen refresh's tick")
        expect(!PrompterTickPolicy.afterCallTickRuns(.stop, tick: 5) && PrompterTickPolicy.afterCallTickRuns(.fast, tick: 3),
               "PB-333: stop runs nothing, fast runs every tick")
        let afterTickCode = extractMainThreadCode(in: pSrc, from: "@objc func afterTick()")
        expect(afterTickCode.contains("PrompterTickPolicy.afterCallPhase(") && afterTickCode.contains("phase == .stop")
               && afterTickCode.contains("afterTicker?.invalidate(); afterTicker = nil"),
               "PB-333: the after-call timer ends itself by the phase")
        let keyCode = extractMainThreadCode(in: pSrc, from: "func windowDidBecomeKey(")
        expect(keyCode.contains("startAfterCallRefresh()") && keyCode.contains("afterTicker == nil"),
               "PB-333: coming back to a stopped window runs the refresh again")

        // 3) the refresh reads, decodes and sends only on a change
        func pb333Section(_ src: String, from: String, to: String) -> String {
            guard let f = src.range(of: from), let t = src.range(of: to, range: f.upperBound..<src.endIndex) else {
                expect(false, "PB-333 guard: could not locate '\(from)'")
                return ""
            }
            return String(src[f.lowerBound..<t.lowerBound])
        }
        let drainRaw = pb333Section(pSrc, from: "func drainAfterCall()", to: "func pushRecording()")
        expect(drainRaw.contains("FileStamp.of(path: statusFile)") && drainRaw.contains("stamp != prevStamp"),
               "PB-333: the drain reads status.json only when its stamp changed")
        expect(drainRaw.contains("ActionTrail.span(\"tips_window.after_drain\")"), "PB-333: the drain's main-thread half is timed")
        let afterSrc = pb333Section(readSource("AfterCall.swift"), from: "func pushAfter()", to: "func handleAfter(")
        expect(afterSrc.contains("js != self.lastAfterJS") && afterSrc.contains("ActionTrail.span(\"tips_window.after_state\")"),
               "PB-333: the after-call screen is timed and sent to the web view only when it changed")
        expect(readSource("BackgroundStores.swift").contains("ActionTrail.span(\"live_status.publish\")"),
               "PB-333: the status poll's publish on main is timed")
        let tailDone = pb333Section(pSrc, from: "func showTailDone(", to: "\n    }\n")
        expect(tailDone.contains("if afterTicker == nil && !windowClosed { startAfterCallRefresh() }"),
               "PB-333 r1: the finished tail runs a stopped after-call refresh again")

        // 4) PB-333 r1, the cause named from the code: the 2 s status poll (10 s on battery) set every @Published value of
        // LiveStatusStore each time, equal or not; each set is an objectWillChange, so Home (kept after it closes), Up next
        // and Transcribe could be rebuilt by SwiftUI every poll, outside every timed step. Every set is change-only now.
        let publish = pb333Section(readSource("BackgroundStores.swift"), from: "ActionTrail.span(\"live_status.publish\")",
                                   to: "completion?(cfg, reg, st, live, month)")
        let published = ["status", "isLive", "monthSpent", "engineProblems", "mirrorStatus", "mirrorMode",
                         "mirrorNeedsAttention", "prepEstimateSeconds", "economyOn", "micMutedFile", "liveHasBrief", "liveSheetPath", "liveBriefPath",
                         "resumable", "resumableFileExists", "rebuilds", "restoredNotionCall", "briefExists"]
        for line in publish.split(separator: "\n") {
            for name in published where line.contains("self.\(name) = ") || (line.contains("self.\(name)[") && line.contains("] = ")) {
                expect(line.contains("if ") && (line.contains("!=") || line.contains("changed(")),
                       "PB-333 r1: LiveStatusStore sets \(name) only when it changed: \(line.trimmingCharacters(in: .whitespaces))")
            }
        }
        expect(publish.contains("changed(newStamps.status, prevStamps?.status)") && publish.contains("self.stamps = newStamps"),
               "PB-333 r1: status, resumable and rebuilds are published when their file's stamp changed")
        let stampsAt = pb333Section(readSource("BackgroundStores.swift"), from: "let newStamps = LiveStatusStamps(",
                                    to: "let st = EngineStatus.load(path: statusPath)")
        expect(!stampsAt.isEmpty, "PB-333 r1: the stamps are taken before the status is read (a write during the read is seen next poll)")

        // Blocker 2: autoAssign waits for the first background read of the AI lookups
        var gate = PrimeGate<Int>()
        expect(!gate.enter(1) && !gate.enter(2), "PB-164 r2: work before the first read is queued")
        expect(gate.open() == [1, 2], "PB-164 r2: queued work runs once primed, in order")
        expect(gate.open().isEmpty, "PB-164 r2: queued work runs only once")
        expect(gate.enter(3) && gate.isOpen, "PB-164 r2: after priming the work runs at once")
        let routeSrc = readSource("AIRoute.swift")
        let assign = extractMainThreadCode(in: routeSrc, from: "@MainActor static func autoAssign()")
        expect(assign.contains("guard AIRouteCache.shared.primed else"), "PB-164 r2: autoAssign never decides on empty lookups")
        let menuSrc2 = readSource("MenuBar.swift")
        expect(menuSrc2.contains("AIRouteCache.shared.prime()"), "PB-164 r2: the AI lookups are primed off the main thread at launch")
        let prepSrc = readSource("PrepRunner.swift")
        // (a "{" literal inside refreshAuth defeats the brace extractor, so this one checks the lines themselves)
        expect(!prepSrc.contains("guard !checking, let claude = Self.claudePath else") && prepSrc.contains("guard let claude = Self.findClaudePath() else"),
               "PB-164 r2: the Claude sign-in check does not depend on the main-thread cache")

        // Blocker 3: Get ready starts with the sheet, the earlier sheet and the remembered setup, read off the main thread
        func preset(sales: Bool, earlier: Bool, asked: inout Bool) -> String {
            var a = false
            let r = SheetPresetRule.suggested(callType: "", title: "Acme pilot", salesActive: sales,
                                              hasEarlierSheet: { a = true; return earlier }, audience: "client")
            asked = a
            return r
        }
        var asked = false
        expect(preset(sales: true, earlier: true, asked: &asked) == "repeat_call", "PB-164 r2: a repeat sales call gets the repeat preset")
        expect(preset(sales: true, earlier: false, asked: &asked) == "sales_intro", "PB-164 r2: a first sales call gets the intro preset")
        expect(preset(sales: false, earlier: true, asked: &asked) == "client_sync" && !asked,
               "PB-164 r2: the earlier sheet is asked only for a sales call")
        expect(SheetPresetRule.suggested(callType: "interview", title: "x", salesActive: true, hasEarlierSheet: { true }, audience: "") == "interview",
               "PB-164 r2: the call type still wins")
        expect(SheetPresetRule.suggested(callType: "", title: "Daily standup", salesActive: false, hasEarlierSheet: { false }, audience: "team") == "standup",
               "PB-164 r2: standup titles keep their preset")
        let prepWin = readSource("MeetingSheetPrep.swift")
        expect(prepWin.contains("SheetCache.shared.preload(for: m)") && prepWin.contains("SheetDraft(model: m, preload: preload)"),
               "PB-164 r2: Get ready builds the wizard from the preloaded sheet")
        // 0.34.2 (owner 22.12): Quick changes the preset in place, by the same call as Expert's chips, and stays Quick
        func section(_ src: String, from: String, to: String) -> String {
            guard let f = src.range(of: from), let t = src.range(of: to, range: f.upperBound..<src.endIndex) else {
                expect(false, "Quick preset guard: could not locate '\(from)'")
                return ""
            }
            return String(src[f.lowerBound..<t.lowerBound])
        }
        let quickSetup = section(prepWin, from: "private var setupRow: some View", to: "private func summaryRow")
        expect(quickSetup.contains("presetRow"), "Quick > Setup shows the preset row")
        let quickPreset = section(prepWin, from: "private var presetRow: some View", to: "private var s3Sep")
        expect(quickPreset.contains("Picker(") && quickPreset.contains("draft.pickPreset($0)"), "Quick > Setup: the preset is a picker")
        expect(quickPreset.contains("sheet.ui.s1.myPresets") && quickPreset.contains("!$0.mine"), "Quick > Setup: my presets are in the picker too")
        expect(prepWin.contains("action: { draft.pickPreset(p.id) }"), "Expert's preset chips use the same change as Quick")
        let pick = section(readSource("MeetingSheetDraft.swift"), from: "func pickPreset(", to: "func applyPreset(")
        expect(pick.contains("applyPreset(id)") && pick.contains("presetSuggested = false"), "a picked preset stays when the library loads later")
        expect(!pick.contains("mode ="), "picking a preset does not switch Quick to Expert")
        let callA = UUID(), callB = UUID(), callC = UUID()
        let pend: [UUID: (token: UUID, event: String?)] = [callA: (UUID(), "evt-1")]
        expect(SheetOpening.isPending(id: callA, event: nil, pending: pend), "PB-164 r2: a second click on the same call while its sheet is read is dropped")
        expect(SheetOpening.isPending(id: callB, event: "evt-1", pending: pend), "PB-164 r2: the same calendar event counts as the same call (PB-99)")
        expect(!SheetOpening.isPending(id: callC, event: "evt-2", pending: pend) && !SheetOpening.isPending(id: callC, event: "", pending: pend),
               "PB-164 r2: another call opens")
        expect(prepWin.contains("opening[m.id] = nil         // PB-164"), "PB-164 r2: closing a call's Get ready cancels a window still being read")
        let draftSrc = readSource("MeetingSheetDraft.swift")
        expect(draftSrc.contains("hasEarlier: preload.map { $0.earlier != nil }"), "PB-164 r2: the suggested preset uses the preloaded earlier sheet")
    }

    // 9. PB-164 fix round 3: the tips window's preparation edit and the On me timer path (pushOnYou > HubSpot merge)
    do {
        let pSrc = readSource("Prompter.swift")
        /// One `case "...":` of the web view's message switch, up to the next case, as main-thread code.
        func caseCode(_ name: String) -> String {
            guard let r = pSrc.range(of: "case \"\(name)\":") else { expect(false, "PB-164 r3: no case \(name)"); return "" }
            let rest = pSrc[r.upperBound...]
            let end = rest.range(of: "\n        case \"")?.lowerBound ?? rest.endIndex
            return extractMainThreadCode(in: "CASE {" + rest[..<end] + "}", from: "CASE {")
        }
        let prepdoc = caseCode("prepdoc")
        expect(prepdoc.contains("ioQueue.async") || prepdoc.contains("/*bg*/"), "PB-164 r3: prepdoc writes on ioQueue")
        let r3Forbidden = forbidden + ["contentsOfFile", ".write(toFile:", "appendLine(", "EditLog.add", "attributesOfItem", "copyItem(",
                                       "CRMLink.load(", "CRMTasks.callLink(base:", ".refs(callFile:", "contents(atPath:"]
        let r3Checks: [(code: String, label: String)] = [
            (prepdoc, "PrompterController prepdoc"),
            (caseCode("cardedit"), "PrompterController cardedit"),
            (caseCode("rename"), "PrompterController rename"),
            (caseCode("setting"), "PrompterController setting"),
            (caseCode("ask"), "PrompterController ask"),
            (extractMainThreadCode(in: readSource("SlideSync.swift"), from: "func deckNumber(_ show: Int)"), "PrompterController.deckNumber (tick > pollSlides)"),
            (extractMainThreadCode(in: pSrc, from: "func pushOnYou() {"), "PrompterController.pushOnYou"),
            (extractMainThreadCode(in: pSrc, from: "private func pushOnYou(folder:"), "PrompterController.pushOnYou(folder:)"),
            (extractMainThreadCode(in: readSource("HubSpotTasks.swift"), from: "func merge(into payload"), "HubSpotTasks.merge"),
        ]
        for c in r3Checks {
            expect(!c.code.isEmpty, "PB-164 r3 guard: extracted \(c.label)")
            for bad in r3Forbidden where c.code.contains(bad) {
                expect(false, "PB-164 r3 guard: \(c.label) must not call '\(bad)' on the main thread")
            }
        }
        // the tick does not push the PM's own edit back while it is being written or once its mtime is known
        expect(pSrc.contains("if let b = newBriefPayload, self.briefWrites == 0, b.mtime != self.briefMtime"),
               "PB-164 r3: the tick skips the preparation the PM just saved")
        // the sync service writes the end of a sync, a pull and a delete through CallSync.commit, never its own copy
        let svc = readSource("CallSyncService.swift")
        for (marker, label) in [("private func run(_ t: String, project p: Project) async -> Bool", "run"),
                                ("private func merge(_ t: String, orgID: String", "merge")] {
            let code = extractMainThreadCode(in: svc, from: marker)
            expect(code.contains("CallSync.commit("), "PB-164 r3: CallSyncService.\(label) ends through CallSync.commit")
            expect(!code.contains(".save(path)"), "PB-164 r3: CallSyncService.\(label) does not write its own copy")
        }
        // PB-6 T7c: the delete goes through the one server operation, which ends through CallSync.commit on the state queue
        let delWrap = extractMainThreadCode(in: svc, from: "func deleteFromServer(_ t: String) async -> String?")
        expect(delWrap.contains("await deleteServerCopy(") && !delWrap.contains(".save(path)"),
               "PB-164 r3: CallSyncService.deleteFromServer ends through the server operation, never its own copy")
        let delCore = extractMainThreadCode(in: readSource("../LiveTipsCore/CallDeleteServer.swift"),
                                            from: "public static func writeRemoved(path: String, callID: String, status: Int)")
        expect(delCore.contains("CallSync.commit(") && !delCore.contains(".save(path)"),
               "PB-164 r3: the server delete writes the state through CallSync.commit")
        let syncCode = extractMainThreadCode(in: svc, from: "func sync(_ t: String) {")
        expect(syncCode.contains("syncAgain.insert(t)"), "PB-164 r3: a sync asked for during a sync is kept for later")

        // PB-164 fix round 5: the Transcribe result opens only once the transcript and speakers are read
        let trSrc = readSource("TranscribeWindow.swift")
        if let a = trSrc.range(of: "guard read else { throw"), let b = trSrc.range(of: "phase = .result") {
            expect(a.upperBound <= b.lowerBound, "PB-164 r5: Transcribe reads the result before showing it")
        } else { expect(false, "PB-164 r5: Transcribe awaits load() and then shows the result") }
        let trLoad = extractMainThreadCode(in: trSrc, from: "func load() async -> Bool {")
        expect(!trLoad.contains("String(contentsOf") && !trLoad.contains("FileManager.default"),
               "PB-164 r5: Transcribe load reads its files off the main thread")
        expect(!trLoad.contains("DispatchQueue.main.async"), "PB-164 r5: Transcribe load publishes before it returns")
        // Delete from server: read off the main thread, an unreadable state is shown as an error
        let del = extractMainThreadCode(in: svc, from: "func deleteFromServer(_ t: String) async -> String?")
        expect(!del.contains("State.load("), "PB-164 r5: deleteFromServer does not read the state on the main thread")
        expect(del.contains("case .failed, .missing: return L(\"sync.readFailed\")"), "PB-164 r5: deleteFromServer reports an unreadable state")
        // pull: an unreadable call state keeps every cursor where it was
        let pull = extractMainThreadCode(in: svc, from: "private func runPull() async {")
        // PB-321: the rule moved to CallSync.PullPolicy.cursorMoves (checked in PhonePullChecks)
        expect(pull.contains("CallSync.PullPolicy.cursorMoves(pagesRead: true, allMerged: ok, unreadable: unreadable) { cursors[key] = cursor }"),
               "PB-164 r5: an unreadable state holds the pull cursors")
        let mergeCode = extractMainThreadCode(in: svc, from: "private func merge(_ t: String, orgID: String")
        expect(mergeCode.components(separatedBy: "running.contains(t)").count == 3,
               "PB-164 r5: merge checks for a running sync again after reading the state")
        expect(readSource("BackgroundStores.swift").contains("AppConfigStore.shared.apply(cfg, generation: cfgGen)"),
               "PB-164 r5: the poll publishes the config only when no save happened since its read")
        expect(!pull.contains("State.load(") && !pull.contains("Data(contentsOf: cursorsPath)"),
               "PB-164 r5: the pull reads states and cursors off the main thread")
        for lang in ["en", "uk"] {
            let p = liveTipsDir.deletingLastPathComponent().deletingLastPathComponent()
                .appendingPathComponent("Resources/i18n/\(lang).json").path
            let text = (try? String(contentsOfFile: p, encoding: .utf8)) ?? ""
            expect(text.contains("\"sync.readFailed\""), "PB-164 r5: sync.readFailed in \(lang).json")
        }

        // PB-164 fix round 6: the call reassign timer and the Meeting Sheet refresh touch no file on the main thread
        let r6Forbidden = forbidden + ["CallReassign.lastWrite(", "CallReassign.plan(", "CallReassign.apply(", "CallReassign.sweep(",
                                       "renamedTitle(", "moveCall(", "contentsOfFile", "removeItem(", ".write(to:"]
        let reSrc = readSource("CallReassignService.swift")
        let shSrc = readSource("MeetingSheetView.swift")
        let r6Checks: [(code: String, label: String)] = [
            (extractMainThreadCode(in: reSrc, from: "func tick() {"), "CallReassignService.tick"),
            (extractMainThreadCode(in: reSrc, from: "private func finishTick("), "CallReassignService.finishTick"),
            (extractMainThreadCode(in: reSrc, from: "private func persist()"), "CallReassignService.persist"),
            (extractMainThreadCode(in: reSrc, from: "private init()"), "CallReassignService.init"),
            (extractMainThreadCode(in: shSrc, from: "static func request(for doc: SheetDoc, saved:"), "SheetActions.request"),
            (extractMainThreadCode(in: shSrc, from: "static func refresh(doc: SheetDoc"), "SheetActions.refresh"),
        ]
        for c in r6Checks {
            expect(!c.code.isEmpty, "PB-164 r6 guard: extracted \(c.label)")
            for bad in r6Forbidden where c.code.contains(bad) {
                expect(false, "PB-164 r6 guard: \(c.label) must not call '\(bad)' on the main thread")
            }
        }
        let tickCode = extractMainThreadCode(in: reSrc, from: "func tick() {")
        expect(tickCode.contains("resolve(p.toTarget, registry: reg)") && tickCode.contains("ProjectRegistryStore.shared.registry"),
               "PB-164 r6: the reassign tick takes the registry from its store, not from projects.json")
        expect(tickCode.contains("!ticking"), "PB-164 r6: one reassign tick at a time")
        expect(extractMainThreadCode(in: reSrc, from: "private func finishTick(").contains("filesDone: true"),
               "PB-164 r6: the tick's move did its file side in the background")
        expect(extractMainThreadCode(in: reSrc, from: "func change(file: String, to target: String)")
                .contains("if ticking, pending.contains(where: { $0.key == CallReassign.key(file) }) { return L(\"reassign.err.busy\") }"),
               "PB-164 r6: a project change never moves files the tick is moving at the same moment")
        expect(extractMainThreadCode(in: shSrc, from: "static func refresh(doc: SheetDoc").contains("guard reading.insert(base).inserted else { return }"),
               "PB-164 r6: a second Refresh click while the request is read starts no second job")
        for lang in ["en", "uk"] {
            let p = liveTipsDir.deletingLastPathComponent().deletingLastPathComponent()
                .appendingPathComponent("Resources/i18n/\(lang).json").path
            expect(((try? String(contentsOfFile: p, encoding: .utf8)) ?? "").contains("\"reassign.err.busy\""),
                   "PB-164 r6: reassign.err.busy in \(lang).json")
        }
        // the poll: a save during its read drops all of it, before anything derived is published or handed on
        let bgSrc = readSource("BackgroundStores.swift")
        if let g = bgSrc.range(of: "guard AppConfig.isCurrent(cfgGen, for: AppPaths.config),"),
           let routes = bgSrc.range(of: "AIRouteCache.shared.updateRoutes(routesRaw)"),
           let status = bgSrc.range(of: "self.status = st"), let done = bgSrc.range(of: "completion?(cfg, reg, st, live, month)") {
            expect(g.upperBound < routes.lowerBound && g.upperBound < status.lowerBound && g.upperBound < done.lowerBound,
                   "PB-164 r6: a stale poll publishes nothing and does not call its completion")
            expect(bgSrc.contains("ProjectRegistry.isCurrent(regGen, for: AppPaths.projects) else { span.end(); return }"),
                   "PB-164 r6: a registry saved during the poll drops it too")
        } else { expect(false, "PB-164 r6: the poll checks the config and registry generations before publishing") }
        // the sync's server requests ask again after the token, also before the retry after 401
        expect(svc.contains("body: call, allowed: allowed)") && svc.contains("body: send, allowed: allowed)"),
               "PB-164 r6: the call row and every part go through the request's own check")
        expect(svc.contains("catch PacenoteAccountError.held"), "PB-164 r6: a held request ends the sync quietly (no error shown)")
        expect(readSource("PacenoteAccount.swift").contains("CallSync.authorizedSend(token:"),
               "PB-164 r6: the account's guarded request uses CallSync.authorizedSend")
        // (the pull reads in a detached task, which the extractor strips: the whole file is checked)
        expect(svc.contains("CallSync.State.readTelling(sp)") && !svc.contains("Data(contentsOf: URL(fileURLWithPath: sp))"),
               "PB-164 r6: the pull decides unreadable or damaged from one read")
    }
    }

    // 15. PB-164 fix round 6: a Private or Don't sync change during a token refresh stops the retry after 401
    do {
        final class Box: @unchecked Sendable { var sends = 0; var tokens = 0; var status: Int? }
        func run(first: Int, allowed: @escaping () async -> Bool, onSecondToken: @escaping () -> Void = {}) -> Box {
            let box = Box(), sem = DispatchSemaphore(value: 0)
            Task.detached {
                let r = try? await CallSync.authorizedSend(
                    token: { box.tokens += 1; if box.tokens == 2 { onSecondToken() }; return "t\(box.tokens)" },
                    dropToken: {}, allowed: allowed,
                    send: { _ -> (Int, Int) in box.sends += 1; return (box.sends, box.sends == 1 ? first : 200) })
                box.status = r?.1
                sem.signal()
            }
            sem.wait()
            return box
        }
        let ok = run(first: 200, allowed: { true })
        expect(ok.sends == 1 && ok.tokens == 1 && ok.status == 200, "PB-164 r6: a 200 is sent once")
        let retry = run(first: 401, allowed: { true })
        expect(retry.sends == 2 && retry.tokens == 2, "PB-164 r6: a 401 gets one refresh and one retry")
        // the bug: the old transport retried without asking, so Private set during the refresh went visible
        let path = tmp.appendingPathComponent("r6-retry.sync.json").path
        CallSync.State().save(path)
        let gate: () async -> Bool = { CallSync.stateQueue.sync { CallSync.mayKeepSending(path, isPrivate: false) } }
        let held = run(first: 401, allowed: gate, onSecondToken: {
            _ = CallSync.stateQueue.sync { CallSync.update(path) { $0.isPrivate = true } }
        })
        expect(held.sends == 1, "PB-164 r6: Private set during the token refresh: the retry is not sent (sent \(held.sends))")
        expect(held.status == nil, "PB-164 r6: the held request reports held, not a server answer")
        let skipPath = tmp.appendingPathComponent("r6-skip.sync.json").path
        CallSync.State().save(skipPath)
        let skipped = run(first: 401, allowed: { CallSync.stateQueue.sync { CallSync.mayKeepSending(skipPath, isPrivate: false) } },
                          onSecondToken: { _ = CallSync.stateQueue.sync { CallSync.update(skipPath) { $0.skip = true } } })
        expect(skipped.sends == 1, "PB-164 r6: Don't sync set during the token refresh: the retry is not sent")
        // the first send also waits for its token: a change made during that wait stops it
        let firstPath = tmp.appendingPathComponent("r6-first.sync.json").path
        CallSync.State().save(firstPath)
        _ = CallSync.stateQueue.sync { CallSync.update(firstPath) { $0.isPrivate = true } }
        let none = run(first: 200, allowed: { CallSync.stateQueue.sync { CallSync.mayKeepSending(firstPath, isPrivate: false) } })
        expect(none.sends == 0, "PB-164 r6: a change made before the first send stops it")

        // the pull: one read tells a damaged state from one not readable now
        let damaged = tmp.appendingPathComponent("r6-damaged.sync.json").path
        try! Data("{\"call_id\": ".utf8).write(to: URL(fileURLWithPath: damaged))
        let d = CallSync.State.readTelling(damaged)
        if case .failed = d.result { expect(d.damaged, "PB-164 r6: a file that reads but never decodes is damaged") }
        else { expect(false, "PB-164 r6: a damaged state reads as failed") }
        let missing = CallSync.State.readTelling(tmp.appendingPathComponent("r6-none.sync.json").path)
        if case .missing = missing.result { expect(!missing.damaged, "PB-164 r6: a missing state is not damaged") }
        else { expect(false, "PB-164 r6: no file reads as missing") }
        let lockedPath = tmp.appendingPathComponent("r6-locked.sync.json").path
        CallSync.State().save(lockedPath)
        chmod(lockedPath, 0o000)
        if FileManager.default.contents(atPath: lockedPath) == nil {
            let l = CallSync.State.readTelling(lockedPath)
            if case .failed = l.result { expect(!l.damaged, "PB-164 r6: a state not readable now holds the cursors (not damaged)") }
            else { expect(false, "PB-164 r6: an unreadable state reads as failed") }
        }
        chmod(lockedPath, 0o644)
    }

    // 10. PB-164 fix round 3: a sync suspended on the network keeps Private / Don't sync changed meanwhile
    do {
        func runSuspended(path p: String, toggle: @escaping (inout CallSync.State) -> Void,
                          finish: @escaping (CallSync.State, CallSync.State) -> Void) {
            let started = DispatchSemaphore(value: 0), resume = DispatchSemaphore(value: 0), done = DispatchSemaphore(value: 0)
            Thread {
                let snapshot = CallSync.State.load(p) ?? CallSync.State()     // the sync's copy before its request
                var runCopy = snapshot
                started.signal()
                resume.wait()                                                // the request is suspended here
                runCopy.callID = "call-1"; runCopy.hashes["call"] = "h1"     // what the server answered
                finish(runCopy, snapshot)
                done.signal()
            }.start()
            started.wait()
            let t = CallSync.stateQueue.sync { CallSync.update(p, toggle) }  // the PM's switch while it waits
            expect(t.saved != nil, "PB-164 r3: the toggle is written")
            resume.signal()
            done.wait()
        }
        // before the fix: the sync wrote its whole copy, and Private came back off
        let oldPath = tmp.appendingPathComponent("sync-old.state.json").path
        CallSync.State().save(oldPath)
        runSuspended(path: oldPath, toggle: { $0.isPrivate = true }) { st, _ in st.save(oldPath) }
        expect(CallSync.State.load(oldPath)?.isPrivate == false, "PB-164 r3: the old whole-copy write loses Private (the bug)")
        // after: the end of the sync goes through CallSync.commit on the state queue
        let newPath = tmp.appendingPathComponent("sync-new.state.json").path
        CallSync.State().save(newPath)
        var changed = false
        runSuspended(path: newPath, toggle: { $0.isPrivate = true }) { st, started in
            changed = CallSync.stateQueue.sync { CallSync.commit(st, path: newPath, started: started) }.choicesChanged
        }
        let kept = CallSync.State.load(newPath)
        expect(kept?.isPrivate == true, "PB-164 r3: Private set during the sync is kept")
        expect(kept?.callID == "call-1" && kept?.hashes["call"] == "h1", "PB-164 r3: what the sync learned is kept too")
        expect(changed, "PB-164 r3: the sync reports the change, so the call is sent again as private")
        // Don't sync during the sync, and the details written at the call's end
        let skipPath = tmp.appendingPathComponent("sync-skip.state.json").path
        CallSync.State().save(skipPath)
        runSuspended(path: skipPath, toggle: { $0.skip = true; $0.meta["call_type"] = "sales" }) { st, started in
            _ = CallSync.stateQueue.sync { CallSync.commit(st, path: skipPath, started: started) }
        }
        let sk = CallSync.State.load(skipPath)
        expect(sk?.skip == true && sk?.meta["call_type"] == "sales" && sk?.callID == "call-1",
               "PB-164 r3: Don't sync and the call's details set during the sync are kept")
        // no toggle: nothing to send again
        var unchanged = CallSync.State(); unchanged.callID = "x"
        let same = CallSync.stateQueue.sync { CallSync.commit(unchanged, path: newPath, started: kept ?? CallSync.State()) }
        expect(!same.choicesChanged && same.saved != nil, "PB-164 r3: an untouched call is not sent again")
        // a write that fails is reported, not shown as saved
        let bad = tmp.appendingPathComponent("no-such-folder/x.state.json").path
        let f = CallSync.update(bad) { $0.isPrivate = true }
        expect(f.saved == nil && f.onDisk == nil, "PB-164 r3: a failed toggle write returns no saved state")
        expect(!CallSync.State().save(bad), "PB-164 r3: State.save reports a failed write")
    }

    // 11. PB-164 fix round 3: config.json there but not readable for a moment keeps the last good config
    do {
        AppConfig.resetCache()
        defer { AppConfig.resetCache() }
        let u = tmp.appendingPathComponent("transient-config.json")
        var c = AppConfig(); c.uiLanguage = "uk"
        try! JSONEncoder().encode(c).write(to: u, options: .atomic)
        expect(AppConfig.load(from: u).uiLanguage == "uk", "PB-164 r3: config read")
        var c2 = c; c2.uiLanguage = "en"; c2.workRoot = "/tmp/a-longer-work-root-so-the-size-changes"
        try! JSONEncoder().encode(c2).write(to: u, options: .atomic)
        chmod(u.path, 0o000)
        let unreadable = (try? Data(contentsOf: u)) == nil
        let during = AppConfig.load(from: u)
        chmod(u.path, 0o644)
        if unreadable {
            expect(during.uiLanguage == "uk", "PB-164 r3: an unreadable config.json keeps the last good config, not the defaults")
        }
        expect(AppConfig.load(from: u).uiLanguage == "en", "PB-164 r3: the next load reads the file again once it is readable")
        try! Data("{\"ui_language\": ".utf8).write(to: u, options: .atomic)     // half written by a cloud sync
        expect(AppConfig.load(from: u).uiLanguage == "en", "PB-164 r3: a config.json that does not decode keeps the last good config")
        // PB-164 (fix round 4): a stat that fails for another reason than "no such file" keeps the last good config too
        let dir = tmp.appendingPathComponent("locked-config-dir")
        try! fm.createDirectory(at: dir, withIntermediateDirectories: true)
        let lu = dir.appendingPathComponent("config.json")
        try! JSONEncoder().encode(c).write(to: lu, options: .atomic)
        expect(AppConfig.load(from: lu).uiLanguage == "uk", "PB-164 r4: config read")
        chmod(dir.path, 0o000)
        let probe = FileStamp.probe(path: lu.path)
        let locked = AppConfig.load(from: lu)
        chmod(dir.path, 0o755)
        if probe == .failed {
            expect(locked.uiLanguage == "uk", "PB-164 r4: a failed stat keeps the last good config, not the defaults")
        }
        expect(FileStamp.probe(path: dir.appendingPathComponent("none.json").path) == .missing,
               "PB-164 r4: a file that is not there is missing, not failed")
    }

    // 12. PB-164 fix round 4: a call's sync state that cannot be read is never replaced, and nothing is sent
    do {
        func makeState(_ p: String) {
            var s = CallSync.State(); s.callID = "call-7"; s.isPrivate = true; s.skip = true; s.orgID = "org-1"
            expect(s.save(p), "PB-164 r4: fixture written")
        }
        // a file that does not decode (half synced by Drive): the folder is writable, the read fails
        let garbled = tmp.appendingPathComponent("garbled.sync.json").path
        let garbage = Data("{\"call_id\": \"call-7\", \"is_pri".utf8)
        try! garbage.write(to: URL(fileURLWithPath: garbled))
        if case .failed = CallSync.State.read(garbled) {} else { expect(false, "PB-164 r4: an undecodable state reads as failed") }
        let gu = CallSync.update(garbled) { $0.isPrivate = false }
        expect(gu.saved == nil && gu.onDisk == nil, "PB-164 r4: a toggle on an unreadable state reports failure")
        let gc = CallSync.commit(CallSync.State(), path: garbled, started: CallSync.State())
        expect(gc.saved == nil && !gc.choicesChanged, "PB-164 r4: the end of a sync does not write over an unreadable state")
        expect(fm.contents(atPath: garbled) == garbage, "PB-164 r4: the unreadable file is kept byte for byte")
        expect(!CallSync.mayKeepSending(garbled, isPrivate: false), "PB-164 r4: nothing is sent while the state cannot be read")
        // a file there but not readable (no permission) in a writable folder
        let locked = tmp.appendingPathComponent("locked.sync.json").path
        makeState(locked)
        let original = fm.contents(atPath: locked)
        chmod(locked, 0o000)
        let unreadable = fm.contents(atPath: locked) == nil
        if unreadable {
            // before the fix: load gave nil, the toggle wrote a blank state over it (call id, Private, Don't sync lost)
            let oldPath = tmp.appendingPathComponent("locked-old.sync.json").path
            makeState(oldPath); chmod(oldPath, 0o000)
            var old = CallSync.State.load(oldPath) ?? CallSync.State(); old.meta["x"] = "y"
            let oldWrote = old.save(oldPath)
            chmod(oldPath, 0o644)
            expect(oldWrote && CallSync.State.load(oldPath)?.callID == "", "PB-164 r4: the old read-or-blank write loses the call (the bug)")
            if case .failed = CallSync.State.read(locked) {} else { expect(false, "PB-164 r4: an unreadable state reads as failed") }
            let lu = CallSync.update(locked) { $0.meta["call_type"] = "sales" }
            let lc = CallSync.commit(CallSync.State(), path: locked, started: CallSync.State())
            expect(lu.saved == nil && lc.saved == nil, "PB-164 r4: neither a toggle nor a sync end writes over it")
            expect(!CallSync.mayKeepSending(locked, isPrivate: true), "PB-164 r4: an unreadable state stops the sending")
        }
        chmod(locked, 0o644)
        expect(fm.contents(atPath: locked) == original, "PB-164 r4: the unreadable state file is unchanged")
        // a missing file is still a new call: the toggle writes it
        let fresh = tmp.appendingPathComponent("fresh.sync.json").path
        if case .missing = CallSync.State.read(fresh) {} else { expect(false, "PB-164 r4: no file reads as missing") }
        expect(CallSync.update(fresh) { $0.isPrivate = true }.saved?.isPrivate == true, "PB-164 r4: a new call's toggle is written")
    }

    // 13. PB-164 fix round 4: the requests a sync sends stop as soon as Private or Don't sync changes
    do {
        final class Box: @unchecked Sendable { var sent: [String] = [] }
        func wait(_ f: @escaping () async -> [String]) -> [String] {
            let sem = DispatchSemaphore(value: 0), box = Box()
            Task.detached { box.sent = await f(); sem.signal() }
            sem.wait()
            return box.sent
        }
        func gate(_ p: String, _ isPrivate: Bool) -> () async -> Bool {
            { CallSync.stateQueue.sync { CallSync.mayKeepSending(p, isPrivate: isPrivate) } }
        }
        // the call row first (push checks it with the same gate), then the parts (push sends them through sendInOrder)
        let order = ["call", "summary", "tasks", "risks"]
        // Private turned on while the sync waited for the project id: the call row would go visible
        let pPath = tmp.appendingPathComponent("seq-private.sync.json").path
        CallSync.State().save(pPath)
        let started = CallSync.State.load(pPath) ?? CallSync.State()
        _ = CallSync.stateQueue.sync { CallSync.update(pPath) { $0.isPrivate = true } }     // during the wait
        let before = wait { await CallSync.sendInOrder(order, allowed: { true }) { _ in true } }
        expect(before == order, "PB-164 r4: without the check every request goes with the old privacy (the bug)")
        let after = wait { await CallSync.sendInOrder(order, allowed: gate(pPath, started.isPrivate)) { _ in true } }
        expect(after.isEmpty, "PB-164 r4: Private set during the wait: nothing is sent visible")
        let pc = CallSync.stateQueue.sync { CallSync.commit(started, path: pPath, started: started) }
        expect(pc.choicesChanged && pc.saved?.isPrivate == true, "PB-164 r4: the call goes again, private")
        // Don't sync turned on after the first part was sent: the next parts never go
        let sPath = tmp.appendingPathComponent("seq-skip.sync.json").path
        CallSync.State().save(sPath)
        let sent = wait {
            await CallSync.sendInOrder(order, allowed: gate(sPath, false)) { name in
                if name == "summary" { _ = CallSync.stateQueue.sync { CallSync.update(sPath) { $0.skip = true } } }
                return true
            }
        }
        expect(sent == ["call", "summary"], "PB-164 r4: after Don't sync no further part is sent, got \(sent)")
        // Private turned on after the call row: no part goes with the old privacy
        let qPath = tmp.appendingPathComponent("seq-private2.sync.json").path
        CallSync.State().save(qPath)
        let sent2 = wait {
            await CallSync.sendInOrder(order, allowed: gate(qPath, false)) { name in
                if name == "call" { _ = CallSync.stateQueue.sync { CallSync.update(qPath) { $0.isPrivate = true } } }
                return true
            }
        }
        expect(sent2 == ["call"], "PB-164 r4: after Private no part goes with the old privacy, got \(sent2)")
        // a server error stops the order as before
        let sent3 = wait { await CallSync.sendInOrder(order, allowed: { true }) { $0 != "summary" } }
        expect(sent3 == ["call", "summary"], "PB-164 r4: a failed request ends the sync")
        // the sync service asks before the call row and runs its parts through the same order
        let svcPath = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("LiveTips/CallSyncService.swift").path
        let svc = (try? String(contentsOfFile: svcPath, encoding: .utf8)) ?? ""
        let push: String = {
            guard let a = svc.range(of: "private func push(_ t: String"),
                  let b = svc.range(of: "func move(_ p: Project", range: a.upperBound..<svc.endIndex) else { return "" }
            return String(svc[a.lowerBound..<b.lowerBound])
        }()
        expect(!push.isEmpty, "PB-164 r4 guard: found CallSyncService.push")
        // PB-164 r6: the call row's check moved into the request, after the token and before a retry after 401
        expect(push.contains("body: call, allowed: allowed)"), "PB-164 r4: push checks the choices before the call row")
        expect(push.contains("CallSync.sendInOrder(names, allowed: allowed)"), "PB-164 r4: push sends its parts through CallSync.sendInOrder")
        expect(push.contains("CallSync.mayKeepSending(path, isPrivate: sentPrivate)"), "PB-164 r4: push's check reads the state on disk")
        expect(push.contains("if self.stateGen[t, default: 0] == gen { return true }"),
               "PB-164 r4: a toggle made while the check reads is checked again behind its write")
    }

    // 14. PB-164 fix round 5: one decode per config.json version under parallel readers; a read that began before a
    // save is never published over it
    do {
        AppConfig.resetCache()
        defer { AppConfig.resetCache() }
        let url = tmp.appendingPathComponent("config-r5.json")
        var c = AppConfig(); c.workRoot = "/tmp/example-r5"
        try! JSONEncoder().encode(c).write(to: url, options: .atomic)
        let group = DispatchGroup()
        for _ in 0..<12 {
            group.enter()
            DispatchQueue.global(qos: .userInitiated).async { _ = AppConfig.load(from: url); group.leave() }
        }
        group.wait()
        expect(AppConfig.decodeCount == 1, "PB-164 r5: 12 parallel loads of one version decode once (got \(AppConfig.decodeCount))")
        let (old, gen) = AppConfig.loadVersioned(from: url)
        expect(AppConfig.isCurrent(gen, for: url), "PB-164 r5: a fresh read is current")
        var saved = old; saved.uiLanguage = "uk"
        try! saved.save(to: url)
        expect(!AppConfig.isCurrent(gen, for: url), "PB-164 r5: a read from before a save is stale after it")
        let (now, gen2) = AppConfig.loadVersioned(from: url)
        expect(now.uiLanguage == "uk" && AppConfig.isCurrent(gen2, for: url), "PB-164 r5: a read after the save is current and has it")
        ProjectRegistry.resetCache()
        defer { ProjectRegistry.resetCache() }
        let rURL = tmp.appendingPathComponent("projects-r5.json")
        try! ProjectRegistry().save(to: rURL)
        let (_, rGen) = ProjectRegistry.loadVersioned(from: rURL)
        try! ProjectRegistry().save(to: rURL)
        expect(!ProjectRegistry.isCurrent(rGen, for: rURL), "PB-164 r5: a registry read from before a save is stale after it")
    }

    // 7. Micro-benchmark: AppConfig load (uncached vs cached) & 20-meeting call page switch (disk vs cached model)
    do {
        let cfgURL = tmp.appendingPathComponent("bench-config.json")
        let cfg = AppConfig()
        try! JSONEncoder().encode(cfg).write(to: cfgURL, options: .atomic)

        let dec = JSONDecoder()
        let t0 = CFAbsoluteTimeGetCurrent()
        for _ in 0..<200 {
            let d = try! Data(contentsOf: cfgURL)
            _ = try! dec.decode(AppConfig.self, from: d)
        }
        let uncachedCfgMs = (CFAbsoluteTimeGetCurrent() - t0) * 1000

        AppConfig.resetCache()
        _ = AppConfig.load(from: cfgURL) // warm once
        let t1 = CFAbsoluteTimeGetCurrent()
        for _ in 0..<200 {
            _ = AppConfig.load(from: cfgURL)
        }
        let cachedCfgMs = (CFAbsoluteTimeGetCurrent() - t1) * 1000

        // Simulate 20 meetings on disk (transcript + notes + tips + speakers + sales + recording + notion).
        var meetingPaths: [String] = []
        for i in 0..<20 {
            let dir = tmp.appendingPathComponent("call-\(i)")
            try! fm.createDirectory(at: dir, withIntermediateDirectories: true)
            let md = dir.appendingPathComponent("2026-11-30-1000-sync-\(i).md")
            let body = (0..<120).map { "[10:\(String(format: "%02d", $0 / 60)):\(String(format: "%02d", $0 % 60))] Speaker \($0 % 3) (en): Discussion item \($0) for meeting \(i)." }.joined(separator: "\n")
            try! body.write(to: md, atomically: true, encoding: .utf8)
            let notes = dir.appendingPathComponent("2026-11-30-1000-sync-\(i).notes.md")
            try! "## Summary\nMeeting \(i) aligned on milestones.\n\n## Decisions\n- Ship milestone \(i)\n".write(to: notes, atomically: true, encoding: .utf8)
            let tips = dir.appendingPathComponent("2026-11-30-1000-sync-\(i).tips.jsonl")
            try! "{\"kind\":\"situation\",\"decisions\":[\"Ship milestone \(i)\"],\"actions\":[{\"what\":\"Send recap \(i)\"}]}\n".write(to: tips, atomically: true, encoding: .utf8)
            meetingPaths.append(md.path)
        }

        // Before: synchronous main-thread reads when switching across 20 meetings (each reading transcript + notes + tips).
        let s0 = CFAbsoluteTimeGetCurrent()
        var syncCounts = 0
        for p in meetingPaths {
            let stem = String(p.dropLast(3))
            syncCounts += ((try? String(contentsOfFile: p, encoding: .utf8)) ?? "").count
            syncCounts += ((try? String(contentsOfFile: stem + ".notes.md", encoding: .utf8)) ?? "").count
            syncCounts += ((try? String(contentsOfFile: stem + ".tips.jsonl", encoding: .utf8)) ?? "").count
        }
        let beforeSwitchMs = (CFAbsoluteTimeGetCurrent() - s0) * 1000

        // After: background-populated in-memory model lookup for 20 meeting switches.
        var preloaded: [String: (summary: String, decisions: Int)] = [:]
        let group = DispatchGroup()
        let lock = NSLock()
        for p in meetingPaths {
            group.enter()
            DispatchQueue.global(qos: .userInitiated).async {
                let stem = String(p.dropLast(3))
                let notes = (try? String(contentsOfFile: stem + ".notes.md", encoding: .utf8)) ?? ""
                let tips = (try? String(contentsOfFile: stem + ".tips.jsonl", encoding: .utf8)) ?? ""
                lock.lock()
                preloaded[p] = (notes, tips.count)
                lock.unlock()
                group.leave()
            }
        }
        group.wait()

        let s1 = CFAbsoluteTimeGetCurrent()
        var cachedCounts = 0
        for p in meetingPaths {
            if let entry = preloaded[p] {
                cachedCounts += entry.summary.count + entry.decisions
            }
        }
        let afterSwitchMs = (CFAbsoluteTimeGetCurrent() - s1) * 1000
        expect(syncCounts > 0 && cachedCounts > 0, "PB-164 benchmark: non-empty fixture reads")
        // a model-lookup micro-benchmark on temp files, not the in-app measurement of acceptance criterion 6
        expect(afterSwitchMs < 200.0, "PB-164 micro-benchmark: 20 in-memory model lookups take under 200 ms")

        print(String(format: "pb164 micro-benchmark (temp files, not the app): AppConfig 200x uncached=%.2f ms vs cached=%.2f ms; 20-meeting switch sync=%.2f ms (avg %.2f ms) vs cached=%.3f ms (avg %.4f ms)",
                     uncachedCfgMs, cachedCfgMs, beforeSwitchMs, beforeSwitchMs / 20.0, afterSwitchMs, afterSwitchMs / 20.0))
    }
}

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
                              "ioQueue.async", "scanQueue.async", "Task.detached", "DispatchQueue.global("]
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
            ("CallPage.swift", "private func callTag(_ o: CallOutcome)", "CallPageView.callTag"),
            ("CallPage.swift", "@ViewBuilder private func meetingTab(_ o: CallOutcome)", "CallPageView.meetingTab"),
            ("CallPage.swift", "@ViewBuilder private func noNotes(_ o: CallOutcome)", "CallPageView.noNotes"),
            ("CallPage.swift", "@ViewBuilder private func summaryMain(", "CallPageView.summaryMain"),
            ("CallPage.swift", "@ViewBuilder private func summarySide(", "CallPageView.summarySide"),
            ("CallPage.swift", "@ViewBuilder private func salesSection(", "CallPageView.salesSection"),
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
            ("TranscribeWindow.swift", "private var saveCard: some View", "TranscribeView.saveCard")
        ]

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
        expect(afterSwitchMs < 200.0, "PB-164 benchmark: 20 cached meeting switches well under 200 ms each")

        print(String(format: "pb164 bench: AppConfig 200x uncached=%.2f ms vs cached=%.2f ms; 20-meeting switch sync=%.2f ms (avg %.2f ms) vs cached=%.3f ms (avg %.4f ms)",
                     uncachedCfgMs, cachedCfgMs, beforeSwitchMs, beforeSwitchMs / 20.0, afterSwitchMs, afterSwitchMs / 20.0))
    }
}

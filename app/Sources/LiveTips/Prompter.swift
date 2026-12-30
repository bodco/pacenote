// The tips window of Pacenote, hosted in a WKWebView. Pacenote 0.8 (F2): the page is Resources/tips/
// (Concept A "Focus"); the skill's live-transcriber keeps its own prompter.html. The item stream, the status,
// the transcript and the speakers go to the page as before (feed.js turns them into the window's state);
// the page answers on one handler, "liveTips", with {"action": ...} (handleAction below).

import AppKit
import SwiftUI
import WebKit
import LiveTipsCore

struct PrompterArgs {
    var tips = ""
    var inbox = ""
    var status = ""
    var html = ""
    var control = ""
    var title = "Pacenote"
    var demo = false
    var demoPresentation = false
}

// TailReader (reads the lines appended to a file since the previous call) is in LiveTipsCore (PB-30: CoreChecks test it).

func isJSONObject(_ s: String) -> Bool {
    guard let d = s.data(using: .utf8),
          let o = try? JSONSerialization.jsonObject(with: d) else { return false }
    return o is [String: Any]
}

func nowHMS() -> String {
    let f = DateFormatter()
    f.dateFormat = "HH:mm:ss"
    return f.string(from: ShotDemo.now)
}

func appendLine(_ line: String, to path: String) {
    let data = (line + "\n").data(using: .utf8)!
    if !FileManager.default.fileExists(atPath: path) {
        FileManager.default.createFile(atPath: path, contents: nil)
    }
    guard let fh = FileHandle(forWritingAtPath: path) else { return }
    defer { try? fh.close() }
    _ = try? fh.seekToEnd()
    fh.write(data)
}

func jsonLine(_ obj: [String: Any]) -> String {
    guard let d = try? JSONSerialization.data(withJSONObject: obj),
          let s = String(data: d, encoding: .utf8) else { return "{}" }
    return s
}

@MainActor
final class PrompterController: NSObject, NSWindowDelegate, WKScriptMessageHandler, WKNavigationDelegate {
    let args: PrompterArgs
    var window: NSWindow!
    var web: WKWebView!
    var tips: TailReader?
    var threads: TailReader?          // ask threads (07.12): the engine's <call>.app.threads.jsonl, pushed to the Questions tab
    var pageReady = false
    var pending: [String] = []
    var lastStatus = ""
    var lastCalm: String?      // PB-467: the last setCalm line pushed
    var ticks = 0
    var isSplit = false              // presentation split view: slide cards on one side, tips on the other
    var baseWidth: CGFloat = 0       // window width before the split, restored when it ends
    var grewRight = false            // the side the window grew to (the slides side)
    var deckWide = false             // the page wants the slide cards next to the tips
    var trWide = false               // 2026-10-26: the transcript pane is open next to the tips
    var deckGrowRight = false
    var transcript: TailReader?      // the call's transcript (.md), pushed to the transcript pane
    var translations: TailReader?    // PB-30: the call's timing sidecar; its "translated" events change a shown row in place
    var transcriptPath = ""
    var speakersMtime: Date?
    var briefMtime: Date?
    /// PB-164 (fix round 3): preparation edits being written on ioQueue; the tick does not push the file back meanwhile.
    var briefWrites = 0
    /// <transcript stem> (without .md): the call's files share it.
    var stem: String { transcriptPath.hasSuffix(".md") ? String(transcriptPath.dropLast(3)) : transcriptPath }
    var lastPrep = ""
    var lastAI = ""          // 0.10.0 (AI chain): the tips window's AI status, pushed on change
    var ticker: Timer?               // stopped when the window closes or when no call runs
    let ioQueue = DispatchQueue(label: "pacenote.prompter.io", qos: .userInitiated)
    private var tickInFlight = false
    private var hasSeenStatus = false
    private var lastStatusState: String?
    private var speakerPromptPushed = false
    /// PB-164 (fix round 2): after End call the live tick stops; this slower timer keeps the after-call screen,
    /// the last transcript lines and the speaker names coming (all file reads on ioQueue).
    var afterTicker: Timer?
    private var afterTicks = 0
    private var afterDrainInFlight = false
    /// PB-333: when this run of the after-call refresh began and when a drain last found something new (systemUptime);
    /// the status file's stamp at the last drain (unchanged: not read or decoded again); the last after-call screen sent.
    private var afterStarted: TimeInterval = 0
    private var afterChanged: TimeInterval = 0
    private var afterStatusStamp: FileStamp?
    var lastAfterJS = ""
    /// The tips window was closed: a call ending later must not start the after-call timer for it.
    private var windowClosed = false
    // 0.8.5 (P5): presentation mode, sync A and the slide thumbnails
    var presentingNow = false
    var slideSync = SlideSync()
    var thumbsFor = ""
    var afterShown = false           // 0.8.5 (P7): the after-call screen is up; refreshed while the wrap-up finishes
    /// Theme pass stage 4 (owner, 19.11): Settings > General > Calls > "Live tips during a call" = Compact card. The same
    /// page in a borderless panel under the camera (body.card); Expand moves this web view into the normal tips window
    /// for the rest of the call. The setting itself is not changed by Expand.
    var cardMode = false

    init(args: PrompterArgs) { self.args = args }

    func show() {
        if !args.demo { AnalyticsTracker.shared.screen("tips_window", sub: "feed", o: AnalyticsTracker.shared.callOrg) }   // 0.19.0 (S4)

        let uc = WKUserContentController()
        uc.add(self, name: "liveTips")
        // The remembered window settings, before the page's own script runs.
        var prefs = UserDefaults.standard.dictionary(forKey: "prompterPrefs") ?? [:]
        // 2026-10-27 (owner): one interface language for the whole app: the window follows Settings > General.
        let appCfg = MainActor.assumeIsolated { AppConfigStore.shared.config }
        prefs["ui_lang"] = appCfg.uiLanguage == "uk" ? "uk" : "en"
        prefs["ui_style"] = PNThemeModel.shared.style.rawValue     // redesign block 1: the window starts in the app's style
        prefs["keys"] = ["help": HotKeys.shared.combo(.help).display, "pause": HotKeys.shared.combo(.pause).display,
                         "mute": HotKeys.shared.combo(.mute).display,
                         "proactive": HotKeys.shared.combo(.proactive).display, "present": HotKeys.shared.combo(.presentation).display,
                         "prev": HotKeys.shared.combo(.prevSlide).display, "next": HotKeys.shared.combo(.nextSlide).display,
                         "add30": HotKeys.shared.combo(.add30).display]
        if args.demo { prefs["demo"] = "1" }      // 0.8.7 (L3): the first-call banner waits for a real call
        cardMode = !args.demo && appCfg.tipsWindowMode == "card"
        if cardMode { prefs["view"] = "card" }   // the page starts as the card (tips.js: body.card)
        if let d = try? JSONSerialization.data(withJSONObject: prefs), let js = String(data: d, encoding: .utf8) {
            uc.addUserScript(WKUserScript(source: "window.LT_PREFS = " + js + ";", injectionTime: .atDocumentStart, forMainFrameOnly: true))
        }
        // PB-2: in the shot modes the page's clock is the app's frozen clock (the header time and the timers draw the same every run).
        if let t = ShotDemo.frozen {
            uc.addUserScript(WKUserScript(source: ShotDemo.frozenDateJS(t), injectionTime: .atDocumentStart, forMainFrameOnly: true))
        }
        // PB-444: the demo page counts its script and load errors from the start, so a failure names its file and line by number
        if args.demo { uc.addUserScript(WKUserScript(source: Self.demoErrorsJS, injectionTime: .atDocumentStart, forMainFrameOnly: true)) }
        let cfg = WKWebViewConfiguration()
        cfg.userContentController = uc

        if cardMode { makeCardPanel() } else { makeCallWindow() }
        installOnTopKey()

        // 2026-11-12 (owner): the title bar stayed white after a switch to the dark theme: the layer colours are
        // CGColors fixed at creation, so they are resolved again whenever the window's appearance changes.
        observeAppearance()
        // PB-262: Call ended (saved) as soon as the call is saved; the tail's end only adds a line
        NotificationCenter.default.addObserver(forName: CallEngine.callSaved, object: nil, queue: .main) { [weak self] n in
            MainActor.assumeIsolated { self?.showCallEnded(n.userInfo ?? [:]) }
        }
        NotificationCenter.default.addObserver(forName: CallEngine.callEnded, object: nil, queue: .main) { [weak self] n in
            MainActor.assumeIsolated { self?.showTailDone(n.userInfo ?? [:]) }
        }
        NotificationCenter.default.addObserver(forName: NotesRewrite.finished, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated {
                guard let self, self.afterShown else { return }
                self.pushAfter()
            }
        }
        // 0.9.5: the call recording's state in the top bar (record, pause, stop)
        NotificationCenter.default.addObserver(forName: CallRecorder.changed, object: nil, queue: .main) { [weak self] _ in
            self?.pushRecording()
        }
        // Redesign block 1: Settings > General > Appearance changed the style: the page sets data-style at once
        NotificationCenter.default.addObserver(forName: .pnStyleChanged, object: nil, queue: .main) { [weak self] _ in
            self?.web?.evaluateJavaScript("window.LiveTips && LiveTips.setStyle('\(PNThemeModel.shared.style.rawValue)')", completionHandler: nil)
            MainActor.assumeIsolated { self?.reapplyAppearance() }     // 0.23.0: the title bar buttons follow the style too
        }

        // PB-467: on battery or with the window covered or minimized the page's endless animations stand still (the page adds
        // Light mode and a hidden page itself; the Windows shell sends the same setCalm)
        NotificationCenter.default.addObserver(forName: PowerState.changed, object: nil, queue: .main) { [weak self] _ in
            self?.pushCalm()
        }
        // the web view moves between the card's panel and the window (Expand), so any window's change is looked at
        NotificationCenter.default.addObserver(forName: NSWindow.didChangeOcclusionStateNotification, object: nil, queue: .main) { [weak self] n in
            if let w = n.object as? NSWindow, w === self?.web?.window { self?.pushCalm() }
        }

        web = WKWebView(frame: NSRect(origin: .zero, size: window.contentView?.bounds.size ?? window.frame.size), configuration: cfg)
        web.navigationDelegate = self
        if let z = prefs["zoom"] as? Double, z > 0 { web.pageZoom = CGFloat(z) }      // Cmd + and Cmd -, remembered
        web.setValue(false, forKey: "drawsBackground")   // the page's own background can be see-through
        web.autoresizingMask = [.width, .height]
        if cardMode { mountCard() } else { window.contentView = web }
        let url = URL(fileURLWithPath: args.html)
        pageURL = url
        web.loadFileURL(url, allowingReadAccessTo: url.deletingLastPathComponent().deletingLastPathComponent())   // Resources: tips/ and Fonts/ (@font-face)

        if args.demo && (ShotDemo.frozen == nil || Self.probeInShots) {      // PB-444: a page that never answers (not in the shot modes, PB-446: DemoWindowCheck allows it)
            DispatchQueue.main.asyncAfter(deadline: .now() + PrompterController.demoLoadLimit) { [weak self] in
                if let s = self, !s.pageReady, !s.windowClosed { s.pageFailed(NSError(domain: "PacenoteTipsWindow", code: 1)) }
            }
        }

        if cardMode {
            window.orderFrontRegardless()       // the card does not take the focus from the meeting app
        } else {
            window.makeKeyAndOrderFront(nil)
            NSApp.activate(ignoringOtherApps: true)
            DispatchQueue.main.async { [weak self] in self?.layoutTitleButtons() }   // the window buttons have their frames now
        }

        if !args.tips.isEmpty { tips = TailReader(path: args.tips) }
        let thf = ThreadInbox.threadsFile(forTips: args.tips)
        if !thf.isEmpty { threads = TailReader(path: thf) }
        ticker = Timer.scheduledTimer(timeInterval: 0.5, target: self, selector: #selector(tick),
                             userInfo: nil, repeats: true)
        // 0.25 (review 5): the feed keeps moving in the common modes (menus, scroll tracking, a file panel)
        if let t = ticker { RunLoop.main.add(t, forMode: .common) }
    }

    @objc func tick() {
        let span = ActionTrail.span(UITimerPolicy.tickName("tips_feed")); defer { span.end() }     // PB-274
        let engineRunning = CallEngine.shared.isRunning
        guard PrompterTickPolicy.shouldTick(isDemo: args.demo, callEnded: callEnded, engineRunning: engineRunning,
                                            statusState: lastStatusState, hasSeenStatus: hasSeenStatus) else {
            ticker?.invalidate()
            ticker = nil
            return
        }
        guard !tickInFlight else { return }
        tickInFlight = true

        ticks += 1
        let tickNum = ticks
        if presentingNow && tickNum % 4 == 0 { pollSlides() }
        if tickNum % 20 == 2 { pushOnYou() }

        let statusFile = args.status
        let isDemo = args.demo
        let currentTranscript = transcriptPath
        let prevBriefMtime = briefMtime
        let prevSpeakersMtime = speakersMtime
        let minutesLeft = Self.minutesLeft()

        ioQueue.async { [weak self] in
            guard let self else { return }

            var newTipLines: [String] = []
            if let t = self.tips {
                newTipLines = t.newLines().filter(isJSONObject)
            }
            let newThreadLines = self.threads?.newLines().filter(isJSONObject) ?? []

            var statusRawJSON: String?
            var statusDict: [String: Any]?
            var statusState: String?
            var statusFileFromDisk: String?
            var statusStartedAt: String?

            if !statusFile.isEmpty,
               let raw = try? String(contentsOfFile: statusFile, encoding: .utf8), isJSONObject(raw),
               var d = (try? JSONSerialization.jsonObject(with: Data(raw.utf8))) as? [String: Any] {
                statusState = d["state"] as? String
                statusFileFromDisk = d["file"] as? String
                statusStartedAt = d["started_at"] as? String
                if let left = minutesLeft { d["minutes_left"] = left }
                statusDict = d
                statusRawJSON = (try? JSONSerialization.data(withJSONObject: d, options: [.sortedKeys]))
                    .flatMap { String(data: $0, encoding: .utf8) } ?? raw
            }

            let activeTranscript: String
            var switchedTranscript = false
            if let f = statusFileFromDisk, !f.isEmpty, f != currentTranscript {
                activeTranscript = f
                switchedTranscript = true
                self.transcript = TailReader(path: f)
                self.translations = TailReader(path: CallLayout.sidecar(of: f, ".timing.jsonl"))
            } else {
                activeTranscript = currentTranscript
            }

            var transcriptLines: [String] = []
            var transcriptReplaced = false
            var translationEvents: [String] = []
            if let tr = self.transcript {
                transcriptLines = tr.newLines()
                transcriptReplaced = tr.replaced
                translationEvents = (self.translations?.newLines() ?? []).filter { isJSONObject($0) }
            }

            var briefExists = false
            var briefMadeDate: Date?
            if tickNum % 4 == 2, !activeTranscript.isEmpty {
                let bp = CallLayout.sidecar(of: activeTranscript, ".brief.md")
                briefExists = FileManager.default.fileExists(atPath: bp)
                if briefExists {
                    briefMadeDate = (try? FileManager.default.attributesOfItem(atPath: bp))?[.modificationDate] as? Date
                }
            }

            var newBriefPayload: (mtime: Date, text: String)?
            if tickNum % 4 == 1, !activeTranscript.isEmpty {
                let st = activeTranscript.hasSuffix(".md") ? String(activeTranscript.dropLast(3)) : activeTranscript
                let bp = CallLayout.sidecar(st, ".brief.md")
                if let m = (try? FileManager.default.attributesOfItem(atPath: bp))?[.modificationDate] as? Date,
                   m != prevBriefMtime,
                   let text = try? String(contentsOfFile: bp, encoding: .utf8) {
                    newBriefPayload = (m, text)
                }
            }

            var newSpeakersPayload: (mtime: Date, json: String)?
            if tickNum % 4 == 2, !activeTranscript.isEmpty {
                let sp = CallLayout.sidecar(of: activeTranscript, ".speakers.json")
                let compareMtime = switchedTranscript ? nil : prevSpeakersMtime
                if let m = (try? FileManager.default.attributesOfItem(atPath: sp))?[.modificationDate] as? Date,
                   m != compareMtime,
                   let s = try? String(contentsOfFile: sp, encoding: .utf8), isJSONObject(s) {
                    newSpeakersPayload = (m, s)
                }
            }

            DispatchQueue.main.async { [weak self] in
                guard let self else { return }
                self.tickInFlight = false
                let span = ActionTrail.span("tips_window.tick")      // PB-264: the main-thread half of the 0.5 s tick
                defer { span.end() }

                self.pushTipLines(newTipLines, isDemo: isDemo)
                self.pushThreadLines(newThreadLines)

                if let st = statusState {
                    self.hasSeenStatus = true
                    self.lastStatusState = st
                }

                if let s = statusRawJSON, s != self.lastStatus {
                    self.lastStatus = s
                    self.push("window.setStatus(" + s + ")")
                }

                if switchedTranscript {
                    let f = activeTranscript
                    let appCfg = MainActor.assumeIsolated { AppConfigStore.shared.config }
                    let meeting: String = MainActor.assumeIsolated { CallEngine.tipsLang(CallEngine.shared.callRequest, ui: appCfg.uiLanguage) }
                    let langs: [String] = MainActor.assumeIsolated { CallEngine.tipsLangs(CallEngine.shared.callRequest) }
                    let langsJS = "[" + langs.map { "'\($0)'" }.joined(separator: ",") + "]"
                    let isCode: (String) -> Bool = { $0.count >= 2 && $0.count <= 3 && $0.allSatisfy { $0.isLowercase && $0.isASCII } }
                    let callLangs: [String] = MainActor.assumeIsolated { ((CallEngine.shared.callRequest["langs"] as? [String]) ?? []).filter(isCode) }
                    let cands: [String] = appCfg.callLanguage.split(separator: "+").map(String.init).filter(isCode)
                    let jsList: ([String]) -> String = { "[" + $0.map { "'\($0)'" }.joined(separator: ",") + "]" }
                    self.push("window.LiveTips && LiveTips.setTipsLang({meeting: '\(meeting)', langs: \(langsJS), call: \(jsList(callLangs)), cands: \(jsList(cands))})")
                    self.transcriptPath = f
                    self.speakersMtime = nil
                }

                if tickNum % 4 == 2 {
                    let js: String = MainActor.assumeIsolated {
                        let r = PrepRunner.shared
                        var d: [String: Any] = ["state": "none"]
                        let mine = r.joinsCurrentCall
                        if r.running && mine {
                            d = ["state": "running", "stage": r.stage, "detail": r.detail, "progress": r.progress]
                        } else if mine, let lf = r.liveFailure {
                            d = ["state": "failed", "stage": lf, "note": lf, "kept": true]
                        } else if briefExists {
                            let started = (statusStartedAt ?? LiveStatusStore.shared.status.startedAt).flatMap { ISO8601DateFormatter().date(from: $0) }
                            let hf = DateFormatter(); hf.dateFormat = "HH:mm"
                            d = ["state": "ready", "made": briefMadeDate.map { hf.string(from: $0) } ?? "",
                                 "before": (briefMadeDate != nil && started != nil && briefMadeDate! < started!)]
                        } else if mine, let f = r.failure {
                            d = ["state": "failed", "stage": f, "note": f]
                        }
                        let data = (try? JSONSerialization.data(withJSONObject: d)) ?? Data("{}".utf8)
                        return String(data: data, encoding: .utf8) ?? "{}"
                    }
                    if js != self.lastPrep { self.lastPrep = js; self.push("window.setPrep && window.setPrep(" + js + ")") }
                    let un: String = MainActor.assumeIsolated { UpNext.shared.json() }
                    if un != self.lastUpNext { self.lastUpNext = un; self.push("window.setUpNext && window.setUpNext(" + un + ")") }
                    let ai: String = MainActor.assumeIsolated {
                        let d = (try? JSONSerialization.data(withJSONObject: AIStatusModel.shared.windowState())) ?? Data("{}".utf8)
                        return String(data: d, encoding: .utf8) ?? "{}"
                    }
                    if ai != self.lastAI { self.lastAI = ai; self.push("window.LiveTips && LiveTips.setState({ai: " + ai + "})") }
                }

                self.pushTranscript(transcriptLines, replaced: transcriptReplaced, translations: translationEvents)

                // PB-164 (fix round 3): the PM's own edit (still being written, or already known) is not pushed back
                if let b = newBriefPayload, self.briefWrites == 0, b.mtime != self.briefMtime {
                    self.briefMtime = b.mtime
                    let f = DateFormatter(); f.dateFormat = "HH:mm"
                    if let d = try? JSONSerialization.data(withJSONObject: ["text": b.text, "at": f.string(from: b.mtime)]),
                       let js = String(data: d, encoding: .utf8) {
                        self.push("window.setPrepDoc && window.setPrepDoc(" + js + ")")
                    }
                }
                if let sp = newSpeakersPayload {
                    self.speakersMtime = sp.mtime
                    self.push("window.setSpeakers && window.setSpeakers(" + sp.json + ")")
                }
                _ = statusDict
            }
        }
    }

    // MARK: PB-164 (fix round 2): shared pushes and the after-call refresh

    func pushTipLines(_ lines: [String], isDemo: Bool) {
        guard !lines.isEmpty else { return }
        push("window.addItems([" + lines.joined(separator: ",") + "])")
        guard !isDemo else { return }      // 0.19.0 (S4): tip_shown and first_tip in v2
        for l in lines {
            if let d = (try? JSONSerialization.jsonObject(with: Data(l.utf8))) as? [String: Any] { AnalyticsTracker.shared.tipLine(d) }
        }
    }

    /// Ask threads (07.12): the engine's thread events, in order, to the window's Questions tab.
    func pushThreadLines(_ lines: [String]) {
        guard !lines.isEmpty else { return }
        push("window.addThreadEvents && window.addThreadEvents([" + lines.joined(separator: ",") + "])")
    }

    /// PB-30: a replaced file (the end-of-call rewrite with the translations) is shown anew, never appended; the
    /// translation events after the rows, so each finds its row by seq.
    func pushTranscript(_ lines: [String], replaced: Bool, translations: [String]) {
        if !lines.isEmpty || replaced, let d = try? JSONSerialization.data(withJSONObject: lines), let js = String(data: d, encoding: .utf8) {
            push(replaced ? "window.setTranscript && window.setTranscript(" + js + ")"
                          : "window.addTranscript && window.addTranscript(" + js + ")")
        }
        if !translations.isEmpty { push("window.updateTranscript && window.updateTranscript([" + translations.joined(separator: ",") + "])") }
    }

    /// Called once the recorder stopped: one drain at once, then every 2 s while the window is open. The wrap-up
    /// (decisions, On me, the Notion link) refreshes every 10 s as before End call stopped the live tick.
    func startAfterCallRefresh() {
        afterTicker?.invalidate(); afterTicker = nil
        guard PrompterTickPolicy.afterCallRuns(windowClosed: windowClosed) else { return }
        afterTicks = 0
        afterStarted = ActionTrail.now(); afterChanged = afterStarted     // PB-333: a bounded run
        afterTick()
        let t = Timer(timeInterval: PrompterTickPolicy.afterCallInterval, target: self, selector: #selector(afterTick), userInfo: nil, repeats: true)
        RunLoop.main.add(t, forMode: .common)
        afterTicker = t
    }

    @objc func afterTick() {
        let span = ActionTrail.span(UITimerPolicy.tickName("tips_after_call")); defer { span.end() }     // PB-274
        guard PrompterTickPolicy.afterCallRuns(windowClosed: windowClosed) else { afterTicker?.invalidate(); afterTicker = nil; return }
        // PB-333: a finished call's window stops its periodic work (2 s while something moves, 10 s when quiet, off after 21 min)
        let now = ActionTrail.now()
        let phase = PrompterTickPolicy.afterCallPhase(sinceStart: now - afterStarted, sinceChange: now - afterChanged)
        if phase == .stop { afterTicker?.invalidate(); afterTicker = nil; return }
        guard PrompterTickPolicy.afterCallTickRuns(phase, tick: afterTicks) else { afterTicks += 1; return }
        let step = PrompterTickPolicy.afterCallStep(tick: afterTicks, afterShown: afterShown)
        afterTicks += 1
        if step.pushAfter { pushAfter() }
        if step.drain { drainAfterCall() }
    }

    /// The feeds that still move after the call: the last tips and transcript lines, the PB-30 rewrite with the
    /// translations, and speakers.json (MeetAfterCall names the speakers a few minutes later). Read on ioQueue.
    func drainAfterCall() {
        guard !afterDrainInFlight else { return }
        afterDrainInFlight = true
        let isDemo = args.demo
        let path = transcriptPath
        let prevSpeakers = speakersMtime
        let statusFile = args.status
        let minutesLeft = Self.minutesLeft()
        let prevStamp = afterStatusStamp
        ioQueue.async { [weak self] in
            guard let self else { return }
            // the recorder's last status (stopped) when End call came before the live tick read it
            // PB-333: read and decoded only when its stamp changed since the last drain
            var status: String?
            let stamp = statusFile.isEmpty ? nil : FileStamp.of(path: statusFile)
            if let stamp, stamp != prevStamp,
               let raw = try? String(contentsOfFile: statusFile, encoding: .utf8), isJSONObject(raw),
               var d = (try? JSONSerialization.jsonObject(with: Data(raw.utf8))) as? [String: Any] {
                if let left = minutesLeft { d["minutes_left"] = left }
                status = (try? JSONSerialization.data(withJSONObject: d, options: [.sortedKeys])).flatMap { String(data: $0, encoding: .utf8) } ?? raw
            }
            let tipLines = self.tips?.newLines().filter(isJSONObject) ?? []
            let threadLines = self.threads?.newLines().filter(isJSONObject) ?? []
            var lines: [String] = [], replaced = false, events: [String] = []
            if let tr = self.transcript {
                lines = tr.newLines()
                replaced = tr.replaced
                events = (self.translations?.newLines() ?? []).filter { isJSONObject($0) }
            }
            var speakers: (mtime: Date, json: String)?
            if !path.isEmpty {
                let sp = CallLayout.sidecar(of: path, ".speakers.json")
                if let m = (try? FileManager.default.attributesOfItem(atPath: sp))?[.modificationDate] as? Date, m != prevSpeakers,
                   let s = try? String(contentsOfFile: sp, encoding: .utf8), isJSONObject(s) {
                    speakers = (m, s)
                }
            }
            DispatchQueue.main.async { [weak self] in
                guard let self else { return }
                let span = ActionTrail.span("tips_window.after_drain")      // PB-333: the main-thread half of the drain is timed
                defer { span.end() }
                self.afterDrainInFlight = false
                if status != nil, let stamp { self.afterStatusStamp = stamp }     // a failed read is tried again next drain
                var moved = !tipLines.isEmpty || !threadLines.isEmpty || !lines.isEmpty || replaced || !events.isEmpty || speakers != nil
                if let s = status, s != self.lastStatus { self.lastStatus = s; self.push("window.setStatus(" + s + ")"); moved = true }
                if moved { self.afterChanged = ActionTrail.now() }       // PB-333: the refresh stays fast while something moves
                self.pushTipLines(tipLines, isDemo: isDemo)
                self.pushThreadLines(threadLines)
                self.pushTranscript(lines, replaced: replaced, translations: events)
                if let sp = speakers {
                    self.speakersMtime = sp.mtime
                    self.push("window.setSpeakers && window.setSpeakers(" + sp.json + ")")
                }
            }
        }
    }

    /// 0.9.5: LiveTips.setState({rec: {state, kind, elapsed, source, note}})
    func pushRecording() {
        guard !args.demo else { return }
        if !CallRecorder.shared.isActive { CallRecorder.shared.findArmSource() }     // 2026-11-05: what the ready card shows
        push("window.LiveTips && LiveTips.setState({rec: " + jsonLine(CallRecorder.shared.windowState) + "})")
    }

    func push(_ js: String) {
        if pageReady {
            let span = ActionTrail.span("tips_window.push")      // PB-264: the script's size shows when one push is the stall
            defer { span.end() }
            web.evaluateJavaScript(js, completionHandler: nil)
        } else {
            pending.append(js)
        }
    }

    /// Security (audit 2026-10-27): the window shows only its own page. https links open in the browser,
    /// everything else (other files, javascript:, data:, custom schemes) is refused.
    var pageURL: URL?
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping @MainActor @Sendable (WKNavigationActionPolicy) -> Void) {
        guard let u = action.request.url else { decisionHandler(.cancel); return }
        if u.isFileURL, let page = pageURL, u.standardizedFileURL.path == page.standardizedFileURL.path { decisionHandler(.allow); return }
        if u.absoluteString == "about:blank" { decisionHandler(.allow); return }
        if u.scheme?.lowercased() == "https", action.navigationType == .linkActivated { NSWorkspace.shared.open(u) }
        decisionHandler(.cancel)
    }

    // PB-444: the demo window was an empty window when its page did not load: no line in app.log, nothing on screen.
    // By the code, the demo reads nothing from the components (the page is in the app bundle, its sample data in the temp
    // folder; not proved by a run yet), so the window does not ask to install them; it says the demo could not open, and
    // app.log gets the reason once.
    // Codes of domain PacenoteTipsWindow in app.log: 1 the page gave no answer in time, 2 its script did not start, 3 no
    // visible text on two looks, 4 (PB-446) the page loaded but gave the probe no answer within demoReplyLimit.
    // The page's probe, numbers only, in this order: script started, sample text in the feed, visible text length, shell
    // height in px, style sheets, style (1 classic, 2 roadbook, 3 broadsheet, 4 volya, 5 daybook, 0 none), theme (1 light,
    // 2 dark, 0 none), sheet open, window errors since the page began, the first error's file (1 feed.js, 2 speakers.js,
    // 3 tips.js, 4 tips.css, 5 tokens.css, 6 index.html, 0 other) and line, then the failed render parts (guard in tips.js)
    // and the first one's index in demoParts. Every demo open outside the shot modes writes one "demo page probe" line
    // a few seconds in, a working one too: the cause of the white window QA saw is not proved yet, and this line names it.
    static let demoLoadLimit: TimeInterval = 8
    /// PB-446: DemoWindowCheck (shot mode only) turns the load limit and the late probe on, which the shot modes keep off,
    /// and reads the probe's numbers through `probeSink`.
    nonisolated(unsafe) static var probeInShots = false
    nonisolated(unsafe) static var probeSink: ((String) -> Void)?
    static let demoDrawLimit: TimeInterval = 4
    static let demoReplyLimit: TimeInterval = 8
    static let demoParts = ["window", "ai", "card", "cards", "critmap", "day", "dayTabs", "deckTick", "earlier", "empty", "hero",
                            "langQueued", "pane", "pickHero", "presentation", "rec", "reportPresenting", "sheet"]
    private var demoShowedFailure = false
    private var pageFailureLogged = false
    private var demoPartErrors = 0
    private var demoFirstPart = 0
    private var webReloads = 0
    static let demoErrorsJS = """
      window.__pnErr = {n: 0, f: 0, l: 0};
      window.addEventListener('error', function (e) {
        var x = window.__pnErr; x.n++; if (x.n > 1) return;
        var s = String((e && e.filename) || (e && e.target && (e.target.src || e.target.href)) || '');
        ['feed.js', 'speakers.js', 'tips.js', 'tips.css', 'tokens.css', 'index.html'].forEach(function (m, i) { if (!x.f && s.slice(-m.length) === m) x.f = i + 1; });
        x.l = (e && e.lineno) | 0;
      }, true);
      """
    static let demoProbeJS = """
      (function () { var x = window.__pnErr || {n: -1, f: 0, l: 0};
        var ok = typeof window.addItems === 'function' && typeof window.setStatus === 'function';
        var drawn = ['stream', 'present', 'after'].some(function (id) { var e = document.getElementById(id); return !!e && e.textContent.trim().length > 0; });
        var sh = document.getElementById('shell'), sheet = document.getElementById('sheet'), de = document.documentElement;
        var vis = document.body ? document.body.innerText.trim().length : -1;
        var style = ['classic', 'roadbook', 'broadsheet', 'volya', 'daybook'].indexOf(de.dataset.style || '') + 1;
        var theme = ['light', 'dark'].indexOf(de.dataset.theme || '') + 1;
        return [ok ? 1 : 0, drawn ? 1 : 0, vis, sh ? Math.round(sh.getBoundingClientRect().height) : -1, document.styleSheets.length,
          style, theme, sheet && !sheet.hidden ? 1 : 0, x.n, x.f, x.l].join(' '); })()
      """

    /// The demo page's probe (demoProbeJS) with the failed render parts added: nil when it is fine at this stage, else the
    /// failure's code (2 or 3), and the numbers. Fix round 4: after the first ticks (`late`) only a page with no visible
    /// text at all is code 3; no sample line in the feed or a shell of no height is written to the probe line only, so a
    /// working demo is never replaced by the explaining view.
    /// PB-446: the probe has a reply limit (code 4): a page that loaded and then never answers again (a script that runs
    /// forever, a web process that hangs) left the window white with no line, because the load limit ends at didFinish.
    func demoProbe(late: Bool, done: @escaping (Int?, String) -> Void) {
        var answered = false
        if ShotDemo.frozen == nil || Self.probeInShots {
            let tail = " \(demoPartErrors) \(demoFirstPart)"
            DispatchQueue.main.asyncAfter(deadline: .now() + PrompterController.demoReplyLimit) { [weak self] in
                guard self != nil, !answered else { return }
                answered = true
                done(4, "-1" + tail)
            }
        }
        web.evaluateJavaScript(Self.demoProbeJS) { [weak self] r, _ in
            guard let self, !answered else { return }
            answered = true
            let s = ((r as? String) ?? "-1") + " \(self.demoPartErrors) \(self.demoFirstPart)"
            let n = s.split(separator: " ").map { Int($0) ?? -1 }
            if n.count < 13 || n[0] != 1 { done(2, s); return }
            if late && n[2] <= 0 { done(3, s); return }
            done(nil, s)
        }
    }

    /// Fix round 4: the late probe. An empty page gets one more look one demoDrawLimit later (a slow first tick on a busy
    /// Mac), and only an empty page on both looks fails the window. One probe line per window either way.
    func demoLateProbe(retry: Bool) {
        guard !demoShowedFailure, !windowClosed else { return }
        demoProbe(late: true) { [weak self] code, s in
            guard let self, !self.windowClosed else { return }
            if code != nil && code != 4 && retry {       // PB-446: a page that gave no answer is not asked again
                DispatchQueue.main.asyncAfter(deadline: .now() + PrompterController.demoDrawLimit) { [weak self] in self?.demoLateProbe(retry: false) }
                return
            }
            AppLog.app("tips window: demo page probe \(Self.probeNumbers(s))")     // every demo open, a working one too
            Self.probeSink?(Self.probeNumbers(s))      // PB-446: the shot check reads the numbers here, not from app.log
            if let code { self.pageFailed(NSError(domain: "PacenoteTipsWindow", code: code), probe: s) }
        }
    }

    /// Numbers only, never page text: a probe that is anything else is not written.
    static func probeNumbers(_ s: String) -> String { s.allSatisfy { $0.isNumber || $0 == " " || $0 == "-" } ? s : "" }

    /// Fix round 3: only the first load of the page can fail the window. A link the policy refused (an https link opens in
    /// the browser: WebKitErrorDomain 102), a load that was cancelled (NSURLErrorDomain -999) or any navigation after the
    /// page loaded leaves a working window as it is.
    static func navigationFailureCounts(_ error: Error, pageReady: Bool) -> Bool {
        let ns = error as NSError
        if pageReady { return false }
        if ns.domain == NSURLErrorDomain && ns.code == NSURLErrorCancelled { return false }
        if ns.domain == "WebKitErrorDomain" && ns.code == 102 { return false }
        return true
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        if Self.navigationFailureCounts(error, pageReady: pageReady) { pageFailed(error) }
    }
    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        if Self.navigationFailureCounts(error, pageReady: pageReady) { pageFailed(error) }
    }
    /// Fix round 3: WebKit may no longer reload a page whose web process ended once the delegate has this method, so a
    /// call's tips window loads it again here, at most twice per window (a page that ends its process on every load does
    /// not loop), and only the demo shows its explaining view. Fix round 4: the page is loaded with its file access again
    /// (loadFileURL), not reload(), and the log says when there is no further reload.
    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        if args.demo { pageFailed(NSError(domain: "WKErrorDomain", code: 2)); return }
        webReloads += 1
        guard webReloads <= 2, let url = pageURL else {
            AppLog.app("tips window: web process ended (WKErrorDomain 2), no reload")
            return
        }
        AppLog.app("tips window: web process ended (WKErrorDomain 2), reload \(webReloads)")
        webView.loadFileURL(url, allowingReadAccessTo: url.deletingLastPathComponent().deletingLastPathComponent())
    }

    /// The page did not load or did not start: app.log gets the error's domain and number only (no path, no title), and
    /// for the demo the probe's numbers.
    func pageFailed(_ error: Error, probe: String = "") {
        guard !windowClosed, !pageFailureLogged else { return }      // one line per window, none after it closed
        pageFailureLogged = true
        let ns = error as NSError
        let numbers = Self.probeNumbers(probe)
        AppLog.app("tips window: page did not load (\(ns.domain) \(ns.code))" + (numbers.isEmpty ? "" : " probe \(numbers)"))
        if args.demo { showDemoUnavailable() }
    }

    /// The demo window says it could not open instead of staying empty.
    func showDemoUnavailable() {
        guard args.demo, !demoShowedFailure, !windowClosed, window != nil else { return }
        demoShowedFailure = true
        ticker?.invalidate(); ticker = nil
        MainActor.assumeIsolated { window.contentView = NSHostingView(rootView: Localized { DemoUnavailableView() }) }
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        pageReady = true
        lastAfterJS = ""       // PB-333: a (re)loaded page gets the after-call screen again
        pushRecording()        // 0.9.5
        if let o = (UserDefaults.standard.dictionary(forKey: "prompterPrefs") ?? [:])["opacity"] as? Double {
            web.evaluateJavaScript("window.LiveTips && LiveTips.setOpacity(\(o))", completionHandler: nil)
        }
        if args.demo {   // the demo window: a call in progress (or a presentation) without a recorder
            // PB-444: the page's script must have started (feed.js, tips.js); otherwise the window explains instead of staying empty
            demoProbe(late: false) { [weak self] code, s in
                if let code { self?.pageFailed(NSError(domain: "PacenoteTipsWindow", code: code), probe: s) }
            }
            // the page started but nothing can be seen (the symptom seen by QA: a plain white window): after the first ticks
            // the page has visible text; whether the feed holds the sample lines and the shell has a height goes to the probe line
            if ShotDemo.frozen == nil || Self.probeInShots { DispatchQueue.main.asyncAfter(deadline: .now() + PrompterController.demoDrawLimit) { [weak self] in
                self?.demoLateProbe(retry: true)
            } }
            let f = ISO8601DateFormatter()
            let st: [String: Any] = ["state": "recording", "title": args.title, "started_at": f.string(from: ShotDemo.now.addingTimeInterval(-32 * 60 - 14)),
                                     "call_type": args.demoPresentation ? "presentation" : "auto", "system_audio": "ok", "mic": "on", "minutes_left": 13]
            web.evaluateJavaScript("window.setStatus && window.setStatus(" + jsonLine(st) + ")", completionHandler: nil)
            // 0.8.7.1: the demo shows the Speakers block and a transcript as a call does (the pane was empty)
            if !args.demoPresentation {
                web.evaluateJavaScript("""
                  try { window.setSpeakers && window.setSpeakers({clusters:{S1:{name:'Emily C.',seconds:40,side:'client'},S2:{name:'David K.',seconds:22,side:'client'}},
                    roster:[{name:'Emily C.',side:'client'},{name:'David K.',side:'client'}]});
                  window.addTranscript && window.addTranscript(['- Channels: Me = microphone, Other = system audio',
                    '[10:31:02] Emily C. [S1] (en): When is the export live for our users?',
                    '[10:31:09] Me (en): It is on dev now, production on Tuesday after the review.',
                    '[10:31:20] David K. [S2] (en): And who tests the pilot?',
                    '[10:31:26] Me (en): Our QA covers the first week, then your team.']); } catch (e) {}
                  """, completionHandler: nil)
            }
        }
        let queued = pending
        pending.removeAll()
        for js in queued { web.evaluateJavaScript(js, completionHandler: nil) }
        pushNotice()           // 0.26.0: a notice that came before the page loaded
        pushAsk()              // 0.26.0 (block 2): an open question (the card became the window, or the page reloaded)
        lastCalm = nil; pushCalm()      // PB-467: a reloaded page knows nothing of the battery or the cover
    }

    /// PB-467: LiveTips.setCalm({battery, covered}), only when one of them changed (the same line the Windows shell builds).
    func pushCalm() {
        guard !args.demo, !ShotDemo.active else { return }
        let host: NSWindow? = web?.window ?? window      // the card's panel or the window, wherever the page is now
        let covered = host.map { !$0.isVisible || $0.isMiniaturized || !$0.occlusionState.contains(.visible) } ?? false
        let js = "window.LiveTips && LiveTips.setCalm({battery:\(PowerState.onBattery),covered:\(covered)})"
        guard js != lastCalm else { return }
        lastCalm = js
        push(js)
    }

    /// 0.26.0 (block 2): the open question asked in the tips as a row in the card or a strip in the window; null hides it.
    func pushAsk() {
        let a: Ask? = MainActor.assumeIsolated { AskCenter.shared.current }
        guard let a = a, a.origin == .tips else { push("window.LiveTips && LiveTips.setAsk && LiveTips.setAsk(null)"); return }
        push("window.LiveTips && LiveTips.setAsk && LiveTips.setAsk(" + jsonLine(a.js) + ")")
    }

    /// 0.26.0 (block 1): the newest open notice of the app as a line in the card or a strip in the window; null hides it.
    func pushNotice() {
        let n: Notice? = MainActor.assumeIsolated { NoticeCenter.shared.active.first }
        guard let n = n else { push("window.LiveTips && LiveTips.setNotice && LiveTips.setNotice(null)"); return }
        if window?.isVisible == true { MainActor.assumeIsolated { NoticeCenter.shared.markShown(n.id) } }
        push("window.LiveTips && LiveTips.setNotice && LiveTips.setNotice(" + jsonLine(n.js) + ")")
    }

    func userContentController(_ userContentController: WKUserContentController,
                               didReceive message: WKScriptMessage) {
        if message.name == "liveTips", let d = message.body as? [String: Any] { handleAction(d) }
    }

    /// The window's requests by their pre-0.8 names (the inbox, the corrections log, the files), shared by handleAction.
    func handle(_ name: String, _ body: Any) {
        let message = (name: name, body: body)
        switch message.name {
        case "ask":
            guard let text = message.body as? String,
                  !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
                  !args.inbox.isEmpty else { return }
            // PB-164 (fix round 3): every inbox line of the window goes through ioQueue, so they stay in order
            let inbox = args.inbox, tipsFile = args.demo ? args.tips : ""
            let demo = jsonLine(["t": nowHMS(), "kind": "answer", "level": "info", "q": text, "gist": L("tw.demoQ"), "phrase": L("tw.demoA")])
            ioQueue.async {
                appendLine(jsonLine(["t": nowHMS(), "text": text]), to: inbox)
                if !tipsFile.isEmpty { appendLine(demo, to: tipsFile) }
            }
        case "usage":       // 0.8.7 (M): checked against rules/usage.yaml; anything else is dropped
            if let d = message.body as? [String: Any], let e = d["e"] as? String { UsageLog.log(e, (d["p"] as? [String: Any]) ?? [:]) }
        case "pin":
            setOnTop((message.body as? Bool) ?? true)
        case "stealth":
            // v37: the PM can switch stealth off to share or screenshot the window (default on).
            let on = (message.body as? Bool) ?? true
            window.sharingType = on ? .none : .readOnly
        case "opacity":
            if let v = message.body as? Double { window.alphaValue = CGFloat(max(0.35, min(1.0, v))) }
        case "mute":
            // The recorder checks this file twice a second and stops transcribing the mic.
            let on = (message.body as? Bool) ?? false
            CallRecorder.shared.micMuted = on         // 0.9.5: the recording leaves your microphone out too
            guard !args.control.isEmpty else { return }
            let path = (args.control as NSString).appendingPathComponent("mic_muted")
            if on {
                FileManager.default.createFile(atPath: path, contents: Data())
            } else {
                try? FileManager.default.removeItem(atPath: path)
            }
        case "split":
            // Presentation mode with slide cards: the page asks for a window twice as wide. It grows
            // towards the cards, so the tips stream stays where the PM put it.
            // Body: Bool (grow left), or {"on": Bool, "grow": "left" | "right"} after the PM swapped the sides.
            if let d = message.body as? [String: Any] {
                deckWide = (d["on"] as? Bool) ?? false
                deckGrowRight = (d["grow"] as? String) == "right"
            } else {
                deckWide = (message.body as? Bool) ?? false
                deckGrowRight = false
            }
            setSplit(deckWide || trWide, growRight: deckGrowRight, animate: true)
        case "transcript":
            // The transcript pane opens next to the tips: the window grows the same way as for slide cards.
            trWide = (message.body as? Bool) ?? false
            setSplit(deckWide || trWide, growRight: deckGrowRight, animate: true)
        case "upnext":
            // 2026-10-27 (owner, Up next): {"a": "plan" | "edit" | "switch" | "remove" | "prep", "id": ...}
            guard let d = message.body as? [String: Any], let act = d["a"] as? String else { return }
            MainActor.assumeIsolated {
                guard let app = NSApp.delegate as? AppDelegate else { return }
                let m = (d["id"] as? String).flatMap { UpNext.shared.item($0) }
                switch act {
                case "plan": StartCallWindow.show(delegate: app)
                case "edit": if let m = m { StartCallWindow.show(delegate: app, prepared: m) }
                case "switch": if let m = m { app.confirmSwitch(to: m, on: window) }
                case "prep": if let m = m, let e = UpNext.shared.prepare(m) { push("window.toastMsg && window.toastMsg(" + jsString(e) + ")") }
                case "remove":
                    guard let m = m else { return }
                    // 0.26.0 (block 2): asked inline in the card or the window
                    AskCenter.shared.ask(kind: "remove-upnext", origin: .tips, title: L("tw.removeUpNext", ["title": m.effectiveTitle]),
                                         info: L("tw.removeInfo"),
                                         choices: [Ask.Choice(id: "remove", title: L("tw.remove"), role: .danger), .cancel()]) { _ in
                        UpNext.shared.remove(m)
                    }
                default: break
                }
            }
        case "cardedit":
            // 2026-10-28 (owner): a card or an On me line corrected in the window. Kept next to the transcript
            // (<stem>.edits.jsonl, read by the Notion wrap-up as true), a prepared card is changed in <stem>.cards.json,
            // and the tips engine and the skill see it in the inbox.
            // PB-164 (fix round 3): written on ioQueue, in order with the preparation edits
            guard let d = message.body as? [String: Any], !transcriptPath.isEmpty else { return }
            var rec = d; rec["at"] = nowHMS()
            let st = stem, inbox = args.inbox
            let (ct, cp) = Self.callNames()
            ioQueue.async {
                appendLine(jsonLine(rec), to: CallLayout.sidecar(st, ".edits.jsonl"))
                EditLog.add(kind: "card_" + ((d["action"] as? String) ?? "edit"), title: ct, project: cp, file: st, fields: d)
                if let card = d["card"] as? String, !card.isEmpty { Self.updatePreparedCard(card, d, stem: st) }
                if !inbox.isEmpty {
                    let after = (d["after"] as? [String: Any]).flatMap { try? JSONSerialization.data(withJSONObject: $0) }.flatMap { String(data: $0, encoding: .utf8) } ?? ""
                    appendLine(jsonLine(["t": nowHMS(), "kind": "setting", "key": "card_edit",
                                         "value": "\(d["action"] ?? "edit") \(d["kind"] ?? "") \(after)"]), to: inbox)
                }
            }
        case "prepdoc":
            // The PM corrected the preparation in the Preparation pane: saved over <stem>.brief.md (the first version is kept).
            // PB-164 (fix round 3): the copy, the read, the write and the logs run on ioQueue (a project on Drive can
            // make each of them wait); the window learns the new mtime only after the write succeeded.
            guard let text = message.body as? String, !transcriptPath.isEmpty else { return }
            let st = stem, inbox = args.inbox
            let bp = CallLayout.sidecar(st, ".brief.md"), orig = CallLayout.sidecar(st, ".brief.orig.md")
            let (ct, cp) = Self.callNames()
            briefWrites += 1
            ioQueue.async { [weak self] in
                let fm = FileManager.default
                if fm.fileExists(atPath: bp), !fm.fileExists(atPath: orig) { try? fm.copyItem(atPath: bp, toPath: orig) }
                let old = (try? String(contentsOfFile: bp, encoding: .utf8)) ?? ""
                var mtime: Date?
                do {
                    try text.write(toFile: bp, atomically: true, encoding: .utf8)
                    mtime = (try? fm.attributesOfItem(atPath: bp))?[.modificationDate] as? Date
                    EditLog.addBriefEdit(title: ct, project: cp, file: st, before: old, after: text, when: "during the call")
                    if !inbox.isEmpty {
                        appendLine(jsonLine(["t": nowHMS(), "kind": "setting", "key": "brief_edited", "value": "on"]), to: inbox)
                        appendLine(jsonLine(["t": nowHMS(), "text": "refresh context"]), to: inbox)   // the tips engine reloads it now
                    }
                } catch {
                    AppLog.app("tips window: preparation edit not saved")
                }
                let saved = mtime
                DispatchQueue.main.async {
                    guard let self else { return }
                    self.briefWrites -= 1
                    if let m = saved, self.stem == st { self.briefMtime = m }
                }
            }
        case "rename":
            // 2026-10-27 (owner): rename the call while it runs (a title typed in a hurry).
            guard let v = (message.body as? String)?.trimmingCharacters(in: .whitespacesAndNewlines), !v.isEmpty else { return }
            let (oldTitle, cp) = Self.callNames()
            let st = stem, inbox = args.inbox
            ioQueue.async {      // PB-164 (fix round 3): the logs are written off the main thread, in order
                if oldTitle != v { EditLog.add(kind: "rename", title: v, project: cp, file: st, fields: ["before": oldTitle, "after": v]) }
                if !inbox.isEmpty { appendLine(jsonLine(["t": nowHMS(), "kind": "setting", "key": "title", "value": v]), to: inbox) }
            }
            let tp = transcriptPath
            MainActor.assumeIsolated {
                CallEngine.shared.callRequest["title"] = v; CallEngine.shared.renamed = v
                if !tp.isEmpty { CallHistory.shared.rename(file: tp, title: v) }     // Home and insights at once
            }
            window.title = v                 // Pacenote 0.8: the call's name, no product prefix
            push("window.LiveTips && LiveTips.rename(" + jsString(v) + ")")
        case "pref":
            // Window settings remembered across calls (opacity, text size, proactive, language...).
            guard let d = message.body as? [String: Any], let k = d["k"] as? String else { return }
            var prefs = UserDefaults.standard.dictionary(forKey: "prompterPrefs") ?? [:]
            prefs[k] = d["v"] as? String ?? ""
            UserDefaults.standard.set(prefs, forKey: "prompterPrefs")
            if k == "ui_lang", let v = d["v"] as? String, ["en", "uk"].contains(v) {
                // The window's Interface switch is the app's interface language too (Settings > General).
                MainActor.assumeIsolated {
                    SettingsWindow.model.config.uiLanguage = v
                    SettingsWindow.model.saveConfig()
                }
            }
        case "setting":
            // {"key": ..., "value": ...} -> the skill reads it from the inbox as @@SET key=value
            guard let d = message.body as? [String: Any], let key = d["key"] as? String else { return }
            if key == "proactive", let v = d["value"] as? String {   // remembered for the next call too
                var prefs = UserDefaults.standard.dictionary(forKey: "prompterPrefs") ?? [:]
                prefs["proactive"] = v == "on" ? "1" : "0"
                UserDefaults.standard.set(prefs, forKey: "prompterPrefs")
            }
            guard !args.inbox.isEmpty else { return }
            if key == "call_lang", !args.demo, let v = d["value"] as? String {
                // PB-266: the languages picked during the call are this project's default for its next call
                CallLanguageDefaults.remember(v, slug: (CallEngine.shared.callRequest["slug"] as? String) ?? "", in: .standard)
            }
            if key == "call_kind", !args.demo, let v = d["value"] as? String {
                // PB-250: the call type picked in the window is kept for the meeting series; "auto" (the reset) forgets it
                let req = CallEngine.shared.callRequest
                CallModeDefaults.remember(v, slug: (req["slug"] as? String) ?? "", title: (req["title"] as? String) ?? "", in: .standard)
            }
            let inbox = args.inbox, st = stem, (ct, cp) = Self.callNames()
            ioQueue.async {      // PB-164 (fix round 3): written off the main thread, in order with the other edits
                appendLine(jsonLine(["t": nowHMS(), "kind": "setting", "key": key, "value": d["value"] ?? NSNull()]), to: inbox)
                if key.hasPrefix("speaker_"), let v = d["value"] as? String {   // who is who: corrections too (EditLog)
                    EditLog.add(kind: key, title: ct, project: cp, file: st, fields: ["value": v])
                }
            }
        default:
            break
        }
    }

    /// A prepared card corrected or removed in the window: the same change in <stem>.cards.json, so it fires corrected
    /// (or not at all) for the rest of the call.
    static func updatePreparedCard(_ id: String, _ d: [String: Any], stem: String) {
        let path = CallLayout.sidecar(stem, ".cards.json")
        guard let data = FileManager.default.contents(atPath: path),
              var cards = (try? JSONSerialization.jsonObject(with: data)) as? [[String: Any]],
              let i = cards.firstIndex(where: { ($0["id"] as? String) == id }) else { return }
        if (d["action"] as? String) == "remove" {
            cards.remove(at: i)
        } else if let a = d["after"] as? [String: Any] {
            if let g = a["gist"] as? String, !g.isEmpty { cards[i]["gist"] = g }
            if let p = a["phrase"] as? String { cards[i]["phrase"] = p }
            if let items = a["items"] as? [String] { cards[i]["items"] = items }
        }
        if let out = try? JSONSerialization.data(withJSONObject: cards, options: [.prettyPrinted]) {
            try? out.write(to: URL(fileURLWithPath: path), options: .atomic)
        }
    }

    func setSplit(_ on: Bool, growRight: Bool = false, animate: Bool) {
        guard on != isSplit, let window = window else { return }
        isSplit = on
        let vis = window.screen?.visibleFrame ?? NSScreen.main?.visibleFrame ?? window.frame
        var f = window.frame
        if on {
            baseWidth = f.width
            grewRight = growRight
            let w = min(f.width * 2, vis.width)
            if !growRight { f.origin.x -= (w - f.width) }
            f.size.width = w
        } else {
            let w = baseWidth > 0 ? baseWidth : f.width / 2
            if !grewRight { f.origin.x += (f.width - w) }
            f.size.width = w
        }
        if f.minX < vis.minX { f.origin.x = vis.minX }
        if f.maxX > vis.maxX { f.origin.x = max(vis.minX, vis.maxX - f.width) }
        window.setFrame(f, display: true, animate: animate)
    }

    /// Back to the normal width before the frame is saved, so the next call does not open twice as wide.
    func windowWillClose(_ notification: Notification) {
        // Theme pass stage 4: the card closing after Expand is not the current window any more; the call goes on.
        guard (notification.object as? NSWindow) === window else { return }
        deckWide = false; trWide = false; setSplit(false, animate: false)
        ticker?.invalidate(); ticker = nil
        windowClosed = true
        afterTicker?.invalidate(); afterTicker = nil
        MainActor.assumeIsolated { AskCenter.shared.cancel(origin: .tips) }    // 0.26.0: a question asked here goes with it
    }

    /// PB-333: a finished call's window whose after-call refresh has stopped runs it again when the PM comes back to it
    /// (one bounded run: what changed meanwhile shows at once). A continued call opens its own window (openTips fresh).
    func windowDidBecomeKey(_ notification: Notification) {
        guard (notification.object as? NSWindow) === window, callEnded, afterTicker == nil, !windowClosed else { return }
        startAfterCallRefresh()
    }

    /// "End call" in the window's title bar: stops the recording; the transcript and tips stay in the project folder.
    var endButton: NSButton?
    var callEnded = false
    var startButton: NSButton?
    var lastUpNext = ""

    @objc func startClicked() {
        guard !args.control.isEmpty else { return }
        FileManager.default.createFile(atPath: (args.control as NSString).appendingPathComponent("go"), contents: Data())
        startButton?.isHidden = true
        layoutTitleButtons()
        push("window.setStarting && window.setStarting()")     // blue dot until the recorder says it records
    }
    /// 2026-10-27 (owner): the call buttons in the same style as the rest of the app: a soft pill,
    /// blue to start, red to end, both say "call".
    func pillButton(_ title: String, role: PillRole, action: Selector) -> NSButton {
        let b = NSButton(title: title, target: self, action: action)
        b.isBordered = false
        b.wantsLayer = true
        applyPill(b, title, role)
        return b
    }

    /// 0.23.0 (review 18.11): what a title bar button is for, so its look follows the style and is redrawn on a change.
    enum PillRole { case end, start, ended(saved: Bool), next }
    var pillRoles: [ObjectIdentifier: (NSButton, String, PillRole)] = [:]

    /// Classic: the soft pill as before (red End, blue Start, green or orange Ended). Roadbook and Broadsheet
    /// (LA-TipsLive r10, _tw.title.html): square; End call on the rec fill with a stop square, Start on the accent,
    /// Ended as a mono label, New call / Start next framed in ruleStrong; labels in the display face.
    func applyPill(_ b: NSButton, _ title: String, _ role: PillRole) {
        pillRoles[ObjectIdentifier(b)] = (b, title, role)
        let style = PNThemeModel.shared.style
        let ap = window?.effectiveAppearance ?? NSApp.effectiveAppearance
        let t = PNTheme.resolve(style, dark: ap.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua)
        func c(_ v: UInt32) -> NSColor { NSColor(pnHex: v) }
        var fg: NSColor, bg: NSColor, border: NSColor? = nil
        var font: NSFont, text = title, track: CGFloat = 0, stop = false
        if style == .classic {
            font = NSFont.systemFont(ofSize: 12, weight: .semibold)
            switch role {
            case .end: fg = .systemRed; bg = NSColor.systemRed.withAlphaComponent(0.18)
            case .start, .next: fg = .white; bg = .controlAccentColor
            case .ended(let saved): let k: NSColor = saved ? .systemGreen : .systemOrange; fg = k; bg = k.withAlphaComponent(0.18)
            }
            b.layer?.cornerRadius = Self.pillH / 2
        } else {
            _ = PNFonts.once
            func face(_ f: PNFace, _ size: CGFloat, _ w: Font.Weight) -> NSFont {
                f == .system ? NSFont.systemFont(ofSize: size, weight: w == .heavy ? .heavy : .semibold)
                    : (NSFont(name: PNFonts.postScriptName(f, w), size: size) ?? NSFont.systemFont(ofSize: size, weight: .semibold))
            }
            font = face(t.display, 14, .heavy); text = t.cased(title); track = 14 * t.bTrack
            switch role {
            case .end: bg = c(t.rec); fg = t.rec == 0xE5131D ? .white : c(0x0D0D0B); stop = true
            case .start: bg = c(t.accent); fg = c(t.onAccent)
            case .next: bg = .clear; fg = c(t.ink); border = c(t.ruleStrong)
            case .ended(let saved):
                bg = .clear; fg = c(saved ? t.readyText : t.notreadyText)
                font = face(t.mono, 11, .semibold); track = 11 * t.lblTrack
            }
            b.layer?.cornerRadius = 0
        }
        let s = NSMutableAttributedString(string: stop ? "\u{25A0}  " + text : text,
                                          attributes: [.foregroundColor: fg, .font: font, .kern: track])
        if stop {
            s.addAttributes([.font: NSFont.systemFont(ofSize: 9), .baselineOffset: 1.5], range: NSRange(location: 0, length: 1))
        }
        b.attributedTitle = s
        setLayerColor(b, bg)
        b.layer?.borderWidth = border == nil ? 0 : 1.5
        if let k = border { ap.performAsCurrentDrawingAppearance { b.layer?.borderColor = k.cgColor } }
        b.frame.size = NSSize(width: ceil(s.size().width) + Self.pillPad * 2, height: Self.pillH)
        layoutTitleButtons()
    }

    /// 2026-10-28 (owner): pin, Start and End always 8 pt apart, whatever their labels ("Start next", "Ended ✓").
    /// 0.8.6 (A5): all of them 24 pt high (radius 12, 12 pt side padding), centred on the traffic lights' line; the
    /// right inset equals the traffic lights' left inset. The title shortens first in a narrow window; buttons never shrink.
    static let pillH: CGFloat = 24
    static let pillPad: CGFloat = 12
    var titleHolder: NSView?
    func layoutTitleButtons() {
        guard let h = titleHolder else { return }
        let views: [NSView] = [pinButton, startButton, endButton].compactMap { $0 }.filter { !$0.isHidden }
        let gap: CGFloat = 8
        var right: CGFloat = 20, centerY = h.frame.height / 2
        if let close = window?.standardWindowButton(.closeButton), let sv = close.superview, close.frame.height > 0 {
            right = close.frame.minX
            centerY = h.convert(NSPoint(x: 0, y: close.frame.midY), from: sv).y
        }
        let need = views.reduce(CGFloat(0)) { $0 + $1.frame.width } + gap * CGFloat(max(0, views.count - 1)) + 6 + right
        if abs(h.frame.width - need) > 0.5 { h.setFrameSize(NSSize(width: need, height: h.frame.height)) }
        var x = h.frame.width - right
        for v in views.reversed() {
            if abs(v.frame.height - Self.pillH) > 0.5 { v.frame.size.height = Self.pillH }
            v.layer?.cornerRadius = PNThemeModel.shared.style == .classic ? Self.pillH / 2 : 0     // 0.23.0: square in Roadbook and Broadsheet
            x -= v.frame.width
            v.frame.origin = NSPoint(x: x, y: (centerY - v.frame.height / 2).rounded())
            x -= gap
        }
    }

    /// 2026-10-28 (owner): "Always on top" back in sight: a pin in the title bar, remembered across calls.
    static var onTop: Bool {
        get { UserDefaults.standard.object(forKey: "tipsOnTop") as? Bool ?? true }
        set { UserDefaults.standard.set(newValue, forKey: "tipsOnTop") }
    }
    var pinButton: NSButton?

    func setOnTop(_ on: Bool) {
        Self.onTop = on
        window.level = on ? .floating : .normal
        styleOnTop()
        push("window.setPinned && window.setPinned(\(on))")
    }

    func styleOnTop() {
        guard let p = pinButton else { return }
        let on = Self.onTop
        p.image = NSImage(systemSymbolName: on ? "pin.fill" : "pin.slash", accessibilityDescription: L("tw.onTop"))
        if PNThemeModel.shared.style == .classic {
            p.layer?.cornerRadius = Self.pillH / 2
            p.contentTintColor = on ? Self.pacenoteBlue : .secondaryLabelColor
            setLayerColor(p, on ? Self.pacenoteBlue.withAlphaComponent(0.18) : NSColor.controlBackgroundColor)
            p.layer?.borderWidth = on ? 0 : 1
            window.effectiveAppearance.performAsCurrentDrawingAppearance { p.layer?.borderColor = NSColor.separatorColor.cgColor }
        } else {
            // 0.23.0 (LA-TipsLive r10): a bare pin, the link colour when on, ink3 when off; no plate, no frame
            let t = PNTheme.resolve(PNThemeModel.shared.style, dark: window.effectiveAppearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua)
            p.layer?.cornerRadius = 0
            p.contentTintColor = NSColor(pnHex: on ? t.link : t.ink3)
            setLayerColor(p, .clear)
            p.layer?.borderWidth = 0
        }
        p.toolTip = on ? L("tw.onTopOn") : L("tw.onTopOff")
        p.setAccessibilityLabel(L("tw.onTop"))
    }

    @objc func pinClicked() { setOnTop(!Self.onTop) }

    /// 2026-11-12 (owner, dark theme): a layer colour remembered as an NSColor and resolved for the window's current
    /// appearance, again on every appearance change (reapplyAppearance).
    var layerColors: [ObjectIdentifier: (NSView, NSColor)] = [:]
    var appearanceObs: NSKeyValueObservation?
    func setLayerColor(_ v: NSView, _ c: NSColor) {
        layerColors[ObjectIdentifier(v)] = (v, c)
        (window?.effectiveAppearance ?? NSApp.effectiveAppearance).performAsCurrentDrawingAppearance {
            v.layer?.backgroundColor = c.cgColor
        }
    }
    func reapplyAppearance() {
        for (_, vc) in layerColors { setLayerColor(vc.0, vc.1) }
        for (_, r) in pillRoles { applyPill(r.0, r.1, r.2) }
        styleOnTop()
    }

    /// 0.8.6 (D4): the call's project as a target ("<slug>" or "workspace:<name>"), nil for a call without a project.
    static func callTarget() -> String? {
        MainActor.assumeIsolated {
            let r = CallEngine.shared.callRequest
            let slug = (r["slug"] as? String) ?? "", ws = (r["workspace"] as? String) ?? ""
            let reg = ProjectRegistryStore.shared.registry
            if reg.projects.contains(where: { $0.slug == slug }) { return slug }
            if !ws.isEmpty && slug == ws.lowercased() { return "workspace:" + ws }
            return nil
        }
    }
    var onYouSent = ""
    var projectSent = ""
    /// 0.10.1 (A3, roadmap п.9): "Project: My calls · Change" under the header, for a call started without a project
    /// (an unbound calendar event, Start now) and after the PM changed it. Every 10 s with On me, and after a change.
    func pushProject() {
        guard !transcriptPath.isEmpty else { return }
        let file = transcriptPath
        let d: [String: Any] = MainActor.assumeIsolated {
            let svc = CallReassignService.shared
            let pending = svc.pendingName(for: file)
            let unbound = svc.target(for: file) == "workspace:" + ProjectRegistry.defaultWorkspaceName
            return ["name": pending ?? CallEngine.shared.projectName, "show": CallEngine.shared.isRunning && (unbound || pending != nil),
                    "label": L("reassign.tips.label"), "change": L("reassign.tips.change")]
        }
        guard let data = try? JSONSerialization.data(withJSONObject: d, options: [.sortedKeys]), let js = String(data: data, encoding: .utf8),
              js != projectSent else { return }
        projectSent = js
        push("window.LiveTips && LiveTips.setProject && LiveTips.setProject(" + js + ")")
    }
    /// The On me tab's outside groups (open register items of earlier calls and the PM's Notion tasks), every 10 s.
    func pushOnYou() {
        guard !transcriptPath.isEmpty else { return }
        pushProject()
        let folder = CallLayout.liveFolder(of: transcriptPath), file = transcriptPath
        let target = Self.callTarget()
        // PB-164 (fix round 3): the call's CRM link (<stem>.crm.json) is read on ioQueue, not on the timer's main thread
        let crmPath = CallLayout.sidecar(stem, ".crm.json")
        ioQueue.async { [weak self] in
            let crm = FileManager.default.contents(atPath: crmPath)
            DispatchQueue.main.async { self?.pushOnYou(folder: folder, file: file, target: target, crm: crm) }
        }
    }

    private func pushOnYou(folder: String, file: String, target: String?, crm: Data?) {
        guard file == transcriptPath else { return }       // the window moved on to another call meanwhile
        let payload: [String: Any] = MainActor.assumeIsolated {
            NotionTasks.shared.keepFresh()
            var p = NotionTasks.shared.callPayload(folder: folder, target: target, callFile: file)
            HubSpotTasks.shared.merge(into: &p, callFile: file, crm: crm)       // PB-17: the HubSpot group
            return p
        }
        guard let d = try? JSONSerialization.data(withJSONObject: payload, options: [.sortedKeys]), let js = String(data: d, encoding: .utf8),
              js != onYouSent else { return }
        onYouSent = js
        push("window.LiveTips && LiveTips.setOnYou(" + js + ")")
        if !speakerPromptPushed {
            speakerPromptPushed = true
            let root: String = MainActor.assumeIsolated { CallEngine.shared.appRoot }
            ioQueue.async { [weak self] in
                let cfg = (try? JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: (root as NSString).appendingPathComponent("config.json"))))) as? [String: Any]
                if let sec = cfg?["speaker_prompt_s"] as? Double {
                    DispatchQueue.main.async { self?.push("window.LiveTips && LiveTips.setSpeakerPrompt(\(sec))") }
                }
            }
        }
    }

    static let pacenoteBlue = NSColor(srgbRed: 0x0A / 255, green: 0x6C / 255, blue: 0xFF / 255, alpha: 1)
    var onTopMonitor: Any?
    /// 0.8.6 (A3): Option-Command-T toggles Always on top while the call window is the key window (not a global key).
    func installOnTopKey() {
        onTopMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] e in
            guard let self = self, self.window.isKeyWindow,
                  e.modifierFlags.intersection(.deviceIndependentFlagsMask) == [.option, .command],
                  e.charactersIgnoringModifiers?.lowercased() == "t" || e.keyCode == 17 else { return e }
            self.setOnTop(!Self.onTop)
            return nil
        }
    }

    func addEndCallButton() {
        let b = pillButton(L("menubar.endCall"), role: .end, action: #selector(endCallClicked))
        b.toolTip = L("tips.endCall.tooltip")
        // 0.26.0 (owner 19.11): while the call runs End call is only in the header, which now spans the whole window;
        // this pill shows again for Ending… and for Ended (a click then closes the window).
        b.isHidden = true
        // Start call while the window waits for the call (standby); it also starts by itself when the other side speaks.
        let g = pillButton(L("home.startCall"), role: .start, action: #selector(startClicked))
        g.toolTip = L("tw.startNowTip")
        g.isHidden = true
        // 0.8.6 (A1): the pin is back in the title bar in every state, next to Start and End (right to left: End, Start, pin).
        let pin = NSButton(title: "", target: self, action: #selector(pinClicked))
        pin.isBordered = false
        pin.wantsLayer = true
        pin.imagePosition = .imageOnly
        pin.frame = NSRect(x: 0, y: 0, width: Self.pillH, height: Self.pillH)
        pinButton = pin
        styleOnTop()
        let w = pin.frame.width + g.frame.width + b.frame.width + 50
        let holder = NSView(frame: NSRect(x: 0, y: 0, width: w, height: 36))
        holder.autoresizingMask = [.height]
        holder.addSubview(pin)
        holder.addSubview(g)
        holder.addSubview(b)
        startButton = g
        let acc = NSTitlebarAccessoryViewController()
        acc.view = holder
        acc.layoutAttribute = .trailing
        window.addTitlebarAccessoryViewController(acc)
        endButton = b
        titleHolder = holder
        layoutTitleButtons()
        let mark = NSHostingView(rootView: PacenoteSymbol(height: 14).padding(.horizontal, 6))
        mark.frame = NSRect(x: 0, y: 0, width: 26, height: 36)
        let lead = NSTitlebarAccessoryViewController()
        lead.view = mark
        lead.layoutAttribute = .leading
        window.addTitlebarAccessoryViewController(lead)
    }

    /// The live call's title and project folder name (the corrections log keys).
    static func callNames() -> (String, String) {
        MainActor.assumeIsolated {
            let ce = CallEngine.shared
            let t = ce.renamed ?? (ce.callRequest["title"] as? String) ?? "Call"
            let p = ((ce.callRequest["project_dir"] as? String) ?? ce.projectRoot) as NSString
            return (t, p.lastPathComponent)
        }
    }

    @objc func newCallClicked() {
        MainActor.assumeIsolated {
            guard let app = NSApp.delegate as? AppDelegate else { return }
            if CallEngine.shared.isRunning { window.close(); return }    // the next call is already starting (Up next switch)
            if let n = UpNext.shared.first {
                n.startFrom = ""            // PB-89: the tips window has no start_from value
                app.launchAsync(n, busyAnswer: true) { e in if let e { app.notifySwitchFailed(e, n) } }   // PB-164
            } else {
                window.close()
                app.startCall()
            }
        }
    }

    /// Up next switch: the call is being ended by the app, not by this window's button.
    func markEnding() {
        if let b = endButton { applyPill(b, L("tw.ending"), .end); b.isEnabled = false; b.isHidden = false; layoutTitleButtons() }
        push("window.setEnding && window.setEnding()")
    }

    func jsString(_ s: String) -> String {
        let d = (try? JSONSerialization.data(withJSONObject: [s])) ?? Data("[\"\"]".utf8)
        let a = String(data: d, encoding: .utf8) ?? "[\"\"]"
        return String(a.dropFirst().dropLast())
    }

    @objc func endCallClicked() {
        if !args.demo { AnalyticsTracker.shared.action("end_call", scr: "tips_window", o: AnalyticsTracker.shared.callOrg) }   // 0.19.0 (S4)
        // 2026-10-26: the recorder's own status decides whether the call is live (the app can lose track of it).
        // 0.26.0 (block 2): the question is a row in the card or a strip in this window, not an alert.
        MainActor.assumeIsolated { (NSApp.delegate as? AppDelegate)?.askEndCall(from: .tips) }
    }

    /// The recorder has stopped: the button says so and the window gets a closing card with the file
    /// (2026-10-23: "I was afraid to close the app before it finished the call").
    func showCallEnded(_ info: [AnyHashable: Any]) {
        callEnded = true
        ticker?.invalidate(); ticker = nil
        // theme pass stage 4: the after-call screen needs the full window; 0.25 (review): without taking the focus
        if cardMode { expandCard(activate: false) }
        MainActor.assumeIsolated { AskCenter.shared.cancel(kinds: AskRules.callKinds) }   // 0.26.0: End the call? is moot now
        let saved = info["saved"] as? Bool ?? false
        afterShown = saved
        if saved { pushAfter() }
        startAfterCallRefresh()
        if saved, !transcriptPath.isEmpty {     // 0.9.4: the Meet record names the speakers a few minutes after the call
            let st = stem
            MainActor.assumeIsolated {
                MeetAfterCall.schedule(stem: st, event: CallEngine.shared.liveEventID.flatMap { CalendarService.shared.event($0) })
            }
        }
        if let b = endButton {                  // 2026-10-27: same pill style, green when saved (sizeToFit broke the shape)
            applyPill(b, saved ? L("tw.endedSaved") : L("tw.ended"), .ended(saved: saved))
            b.isEnabled = true                  // a click now closes the window
            b.toolTip = L("tw.close")
            b.isHidden = false
        }
        // 2026-10-27 (owner): start the next call from here: closes this window and opens Start call.
        // With a call in Up next the pill starts it at once ("Start next"; the old call has ended already).
        if let g = startButton {
            callEnded = true
            let next: StartCallModel? = MainActor.assumeIsolated { UpNext.shared.first }
            let label = next == nil ? L("tw.newCall") : L("tw.startNext")
            applyPill(g, label, .next)
            g.action = #selector(newCallClicked)
            g.target = self
            g.toolTip = next.map { n in L("tw.startNextTip", ["title": MainActor.assumeIsolated { n.effectiveTitle }]) } ?? L("tw.closeOpen")
            g.isHidden = false
            layoutTitleButtons()        // 0.8 (owner): "New call" and "Ended" side by side, never on top of each other
        }
        let file = ((info["file"] as? String ?? "") as NSString).lastPathComponent
        let lines = info["lines"] as? Int ?? 0
        let f = DateFormatter(); f.dateFormat = "HH:mm:ss"
        // PB-262: the rest of the transcript is written in the background; the window can be closed, nothing is lost
        tailShown = saved && (info["finishing"] as? Bool ?? false)
        let rows = saved ? [L("tw.linesFile", ["n": "\(lines)", "file": file])] + (tailShown ? [L("tw.tailFinishing")] : [])
            + [L("tw.canClose")] : [L("tw.checkLive")]
        let item: [String: Any] = ["kind": "wrapup", "level": "info", "t": f.string(from: Date()), "at": f.string(from: Date()),
                                   "gist": saved ? L("tw.endedOK") : L("tw.endedNoFile"), "items": rows]
        if let d = try? JSONSerialization.data(withJSONObject: [item]), let js = String(data: d, encoding: .utf8) {
            push("window.addItems && window.addItems(\(js))")
        }
    }

    /// PB-262: the call's tail is transcribed (callEnded after callSaved): one line with the final count.
    var tailShown = false
    func showTailDone(_ info: [AnyHashable: Any]) {
        guard tailShown, callEnded else { return }
        tailShown = false
        let f = DateFormatter(); f.dateFormat = "HH:mm:ss"
        let item: [String: Any] = ["kind": "wrapup", "level": "info", "t": f.string(from: Date()), "at": f.string(from: Date()),
                                   "gist": L("tw.tailDone", ["n": "\((info["lines"] as? Int) ?? 0)"]), "items": [String]()]
        if let d = try? JSONSerialization.data(withJSONObject: [item]), let js = String(data: d, encoding: .utf8) {
            push("window.addItems && window.addItems(\(js))")
        }
        pushAfter()
        // PB-333 fix round 1: a stopped after-call refresh runs again, so the finished tail's lines reach the window
        if afterTicker == nil && !windowClosed { startAfterCallRefresh() }
    }
}

// MARK: - Pacenote 0.8 (F2): the new window's actions, zoom, Call settings

extension PrompterController {
    /// One handler for the page: {"action": ..., ...} (REDESIGN-SPEC 3.10). Old behaviour is reused through handle(_:_:).
    /// The demo window (--prompter-demo): a typed thread gets a found answer, so the Questions tab can be tried.
    static func demoThread(_ d: [String: Any]) -> [String] {
        let id = d["id"] as? String ?? "", tid = (d["parent"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? id
        let t = nowHMS(), q = d["text"] as? String ?? ""
        return [jsonLine(["kind": "thread", "thread": tid, "step": id, "event": "status", "status": "searching", "q": q, "at": t]),
                jsonLine(["kind": "thread", "thread": tid, "step": id, "event": "final", "answered": true, "at": t,
                          "short": L("tw.demoQ"), "say": L("tw.demoA"), "route": "tips", "model": "demo"]),
                jsonLine(["kind": "thread", "thread": tid, "step": id, "event": "status", "status": "found", "at": t])]
    }

    func handleAction(_ d: [String: Any]) {
        let act = d["action"] as? String ?? ""
        switch act {
        case "jserror":
            // PB-444: the demo's probe counts the parts that failed (window.log may not exist on a fresh profile)
            if args.demo {
                demoPartErrors += 1
                if demoFirstPart == 0 { demoFirstPart = (Self.demoParts.firstIndex(of: d["where"] as? String ?? "") ?? -1) + 1 }
            }
            // 2026-11-02: a part of the tips window failed; the rest keeps working. One line in <app>/logs/window.log.
            let line = "\(nowHMS()) \(d["where"] as? String ?? "?"): \(d["msg"] as? String ?? "") | \((d["stack"] as? String ?? "").replacingOccurrences(of: "\n", with: " <- "))\n"
            let root = MainActor.assumeIsolated { SettingsWindow.model.config.effectiveAppRoot(appSupport: AppPaths.support.path) }
            let url = URL(fileURLWithPath: root).appendingPathComponent("logs/window.log")
            if let h = try? FileHandle(forWritingTo: url) { h.seekToEndOfFile(); h.write(Data(line.utf8)); try? h.close() }
            else { try? Data(line.utf8).write(to: url) }
        case "ask":
            if let t = d["text"] as? String { handle("ask", t); if !args.demo { AnalyticsTracker.shared.tipsWindow("ask") } }
        case "thread":
            // ask threads (07.12): a question typed in the window (or a follow-up in a thread) becomes a thread line
            let line = ThreadInbox.line(id: d["id"] as? String ?? "", text: d["text"] as? String ?? "", parent: d["parent"] as? String, t: nowHMS())
            guard !line.isEmpty, !args.inbox.isEmpty else { return }
            let inbox = args.inbox, thf = args.demo ? ThreadInbox.threadsFile(forTips: args.tips) : ""
            let demo = args.demo ? Self.demoThread(d) : []
            ioQueue.async {
                appendLine(line, to: inbox)
                if !thf.isEmpty { for l in demo { appendLine(l, to: thf) } }
            }
            if !args.demo { AnalyticsTracker.shared.tipsWindow("ask") }
        case "open-source":
            // ask threads: a file inside the call's project folders, or a web page; nothing else opens
            let ref = d["ref"] as? String ?? ""
            let roots = MainActor.assumeIsolated { CallEngine.shared.threadRoots }
            switch ThreadSource.resolve(ref, roots: roots, exists: { FileManager.default.fileExists(atPath: $0) }) {
            case .file(let p): NSWorkspace.shared.open(URL(fileURLWithPath: p))
            case .web(let u): if let url = URL(string: u) { NSWorkspace.shared.open(url) }
            case nil: push("window.toastMsg && window.toastMsg(" + jsString(L("tw.sourceMissing")) + ")")
            }
        case "help":
            handle("ask", "sos")                                   // HELP NOW, as before
            if !args.demo { AnalyticsTracker.shared.tipsWindow("help") }
        case "correct-context":
            guard let text = d["text"] as? String, !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return }
            MainActor.assumeIsolated {
                // the correction always reaches the engine at once; the new prep is a second step that may not start
                // PB-164 (fix round 3): on ioQueue, in order with the window's other inbox lines
                let inbox = args.inbox
                ioQueue.async { appendLine(jsonLine(["kind": "context_correction", "text": text, "t": nowHMS()]), to: inbox) }
                Task { @MainActor in
                    if let error = await LivePrep.start(correction: text) {
                        ioQueue.async { appendLine(jsonLine(["kind": "context_restore_agenda", "t": nowHMS()]), to: inbox) }
                        push("window.toastMsg && window.toastMsg(" + jsString(L("liveprep.correctedNoPrep", ["error": error])) + ")")
                    } else {
                        push("window.setPrep && window.setPrep({state:'running',progress:0})")
                    }
                }
            }
        case "liveprep":
            // 0.9.0 (rules/live_prep.yaml): Prepare now / Prepare again / Cancel from the brief strip
            MainActor.assumeIsolated {
                if (d["a"] as? String) != "cancel" {      // 0.19.0 (S4): the button, when pressed
                    AnalyticsTracker.shared.action("prepare_again", scr: "tips_window", o: AnalyticsTracker.shared.callOrg)
                }
                if (d["a"] as? String) == "cancel" { LivePrep.cancel() }
                else if (d["a"] as? String) == "open" {      // 0.10.1 (A4): the Meeting Sheet in live mode, no modal
                    if let e = LivePrep.openSheet() { push("window.toastMsg && window.toastMsg(" + jsString(e) + ")") }
                }
                else {
                    Task { @MainActor in
                        if let e = await LivePrep.start() { push("window.toastMsg && window.toastMsg(" + jsString(e) + ")") }
                    }
                }
            }
        case "shorter":
            // No engine change: a typed ask the tips engine answers as usual (the card says "Shorter").
            guard let say = d["say"] as? String, !say.isEmpty else { return }
            handle("ask", "shorter: one sentence I can say now, same facts: " + say)
        case "said":
            sendSetting("tip_feedback", "used|" + (d["key"] as? String ?? ""))
        case "rate":
            // 0.9.4 (owner, rules/learning.yaml > tip_rating): check = used, wave = partly, cross = not_useful, with reasons and a comment.
            // The engine and the skill get it as tip_feedback (the last line for a tip wins); EditLog keeps it for learning.
            let v = d["verdict"] as? String ?? ""
            guard ["used", "partly", "not_useful"].contains(v), let key = d["key"] as? String, !key.isEmpty else { return }
            if !args.demo { AnalyticsTracker.shared.tipsWindow("rated") }
            let reasons = (d["reasons"] as? [String] ?? []).filter { ["wrong_fact", "late", "too_long", "off_topic", "not_for_client"].contains($0) }
            let comment = (d["comment"] as? String ?? "").replacingOccurrences(of: "|", with: "/").trimmingCharacters(in: .whitespacesAndNewlines)
            var val = v + "|" + key
            if !reasons.isEmpty { val += "|r=" + reasons.joined(separator: ",") }
            if !comment.isEmpty { val += "|c=" + String(comment.prefix(300)) }
            sendSetting("tip_feedback", val)
            let (ct, cp) = Self.callNames()
            EditLog.add(kind: "tip_rating", title: ct, project: cp, file: stem,
                        fields: ["surface": "live", "verdict": v, "reasons": reasons, "comment": String(comment.prefix(300)),
                                 "tip_kind": d["kind"] as? String ?? "", "card": d["card"] as? String ?? "",
                                 "before": ["text": String((d["say"] as? String ?? d["gist"] as? String ?? "").prefix(300))], "key": key])
        case "edit":
            var c = d
            c["action"] = "edit"
            c["key"] = d["id"] ?? ""
            handle("cardedit", c)
        case "onme-toggle":
            let done = d["done"] as? Bool ?? false
            handle("cardedit", ["action": done ? "onme_done" : "onme_open", "kind": "onme", "key": d["id"] ?? "",
                                "after": ["text": d["text"] as? String ?? ""]] as [String: Any])
            // Pacenote 0.8: the engine adds a ticked action to the register already closed (rules/commitments.yaml).
            if let id = d["id"] as? String, id.hasPrefix("m:"), let t = d["text"] as? String, !t.isEmpty { sendSetting("onme_state", t + "|" + (done ? "done" : "open")) }
        case "onme-fix":
            // 0.8.5 (owner): an On me line reworded or "not mine": kept next to the transcript (the wrap-up takes it as true),
            // logged for learning (EditLog card_onme_edit / card_onme_remove) and sent to the tips engine (onme_fix).
            let text = d["text"] as? String ?? "", new = (d["newText"] as? String ?? "").trimmingCharacters(in: .whitespaces)
            guard !text.isEmpty else { return }
            handle("cardedit", ["action": new.isEmpty ? "onme_remove" : "onme_edit", "kind": "onme", "key": d["id"] ?? "",
                                "before": ["text": text], "after": ["text": new]] as [String: Any])
            sendSetting("onme_fix", text + "|" + new)
        case "agenda-undo":
            sendSetting("agenda_undo", "1")
        case "agenda":
            handle("cardedit", ["action": "agenda", "kind": "agenda", "key": d["id"] ?? "",
                                "after": ["text": d["title"] as? String ?? "", "state": d["state"] as? String ?? ""]] as [String: Any])
            // Pacenote 0.8 (rules/agenda.yaml > emit): the PM's state of an item wins over the model's.
            if let id = d["id"] as? String, let st = d["state"] as? String { sendSetting("agenda_state", id + "|" + st) }
        case "after":
            // Pacenote 0.8: after the call, the call page or the follow-up email draft (nothing is sent).
            // 0.8.5 (P7): the after-call screen in this window (Write draft, instruction edits, Copy, Open in Mail).
            let file = stem + ".md"
            let item = d["item"] as? String ?? ""
            if ["write", "revise", "edited", "copy", "mail", "notion", "series", "callpage", "done"].contains(item) { handleAfter(d); return }
            MainActor.assumeIsolated {
                if item == "followup" { FollowUpWindow.show(file: file) } else { CallPageWindow.show(file: file) }
            }
        case "commitment-done":
            // Pacenote 0.8: Mark done on a "Done?" card closes the open commitment in the register (source detected).
            guard let id = d["id"] as? String, id.hasPrefix("c-") else { return }
            let file = stem + ".md"
            MainActor.assumeIsolated { Register.shared.markDone(id: id, callFile: file) }
            sendSetting("commitment_closed", id)
        case "onme-mine":
            // 0.8.6 (rules/commitments.yaml > mine): a transcript line, a tip or an "on them" item made the PM's
            let text = (d["text"] as? String ?? "").replacingOccurrences(of: "|", with: " ")
            guard !text.trimmingCharacters(in: .whitespaces).isEmpty else { return }
            let fromId = d["fromId"] as? String ?? "", fromText = (d["fromText"] as? String ?? "").replacingOccurrences(of: "|", with: " ")
            sendSetting("onme_mine", text + "|" + fromId + "|" + ((d["typed"] as? Bool) == true ? "@typed" : fromText))
        case "ext-tick", "onme-remove":
            // 0.8.6 (D4): a register item of an earlier call or a Notion task, ticked or removed in the On me tab
            guard let id = d["id"] as? String, !id.isEmpty else { return }
            let folder = CallLayout.liveFolder(of: transcriptPath)
            let done = d["done"] as? Bool ?? true
            let op = act == "onme-remove" ? "remove" : "tick"
            MainActor.assumeIsolated {
                if !HubSpotTasks.shared.callAction(id: id, folder: folder, op: op, done: done) {   // PB-17
                    NotionTasks.shared.callAction(id: id, folder: folder, op: op, done: done)
                }
            }
            onYouSent = ""
        case "name-speaker":
            let sid = d["speakerId"] as? String ?? "", name = d["name"] as? String ?? "", side = d["side"] as? String ?? ""
            guard sid.range(of: "^S[0-9]+$", options: .regularExpression) != nil, !name.isEmpty else { return }
            sendSetting("speaker_name", sid + "|" + name)
            if !side.isEmpty { sendSetting("speaker_side", sid + "|" + side) }
        case "setting":
            if let k = d["key"] as? String { handle("setting", ["key": k, "value": d["value"] ?? NSNull()] as [String: Any]) }
        case "mute":
            handle("mute", d["on"] as? Bool ?? false)
        case "zoom":
            zoom(d["step"] as? Int ?? 0)
        case "start":
            startClicked()
        case "rec":
            // 0.9.5: the recording controls of the top bar
            let r = CallRecorder.shared
            switch d["a"] as? String ?? "" {
            case "start":
                let kind = (d["kind"] as? String) ?? MainActor.assumeIsolated { SettingsWindow.model.config.recording.kind }
                let file = transcriptPath.isEmpty ? (CallEngine.shared.lastFile ?? "") : transcriptPath
                guard !file.isEmpty, !callEnded else { r.publish(); return }
                r.begin(transcript: file, kind: kind, title: (CallEngine.shared.callRequest["title"] as? String) ?? args.title, project: CallEngine.shared.projectName)
            case "pause": r.pause()
            case "resume": r.resume()
            case "stop": r.stop()
            case "source": r.changeSource()
            case "arm": r.arm((d["kind"] as? String) ?? "off")      // 2026-11-05: the ready card
            case "arm-pick": r.pickArmSource()
            case "settings": MainActor.assumeIsolated { SettingsWindow.show(tab: "recording") }
            default: break
            }
        case "prepdoc":
            if let t = d["text"] as? String { handle("prepdoc", t) }
        case "prepare-next":
            handle("upnext", ["a": "prep", "id": d["id"] as? String ?? ""])
        case "open-next":
            MainActor.assumeIsolated {
                if let id = d["id"] as? String, let m = UpNext.shared.item(id), let p = PrepDocWindow.path(for: m) {
                    PrepDocWindow.show(path: p, title: m.effectiveTitle)
                }
            }
        case "split":
            // 0.9.7 (owner, 11.11): "Expand" in presentation mode: slide cards and tips side by side, the window twice
            // as wide (as in 0.7.5); "Collapse" goes back. {"on": Bool, "grow": "left" | "right"}.
            handle("split", ["on": d["on"] as? Bool ?? false, "grow": d["grow"] as? String ?? "left"] as [String: Any])
        case "transcript":
            // 0.26.2 (owner, 20.11): the side panel (Transcript, On me, Brief) opened in a narrow window: the window grows
            // for it the way it does for the slide cards, and goes back to its width when the panel is closed.
            handle("transcript", d["on"] as? Bool ?? false)
        case "presenting":
            presentingNow = d["on"] as? Bool ?? false
            HotKeys.shared.setPresenting(presentingNow)
            if !args.demo { AnalyticsTracker.shared.screen("tips_window", sub: presentingNow ? "presentation" : "feed", o: AnalyticsTracker.shared.callOrg) }
            if presentingNow { pushThumbs() }
        case "stop-follow":
            slideSync.stopped = true
            if let n = slideSync.last { sendSetting("slide", "\(n)|speech"); UsageLog.log("slide_sync", ["variant": "a"]) }
            push("window.LiveTips && LiveTips.setFollow(null)")
        case "attach-deck":
            attachDeckLive()
        case "ask-answer":    // 0.26.0 (block 2; PB-194: own name, "ask" is the typed question): a button of the open question (End call, End and start, Remove, Cancel)
            if let id = (d["id"] as? String).flatMap(UUID.init(uuidString:)), let b = d["b"] as? String {
                MainActor.assumeIsolated { AskCenter.shared.answer(id, b) }
            }
        case "notice":        // 0.26.0: the notice's action or Close
            if let id = (d["id"] as? String).flatMap(UUID.init(uuidString:)) {
                MainActor.assumeIsolated {
                    if (d["item"] as? String) == "act" { NoticeCenter.shared.perform(id) } else { NoticeCenter.shared.dismiss(id) }
                }
            }
        case "meetend":       // 2026-11-10 (owner): the meeting seems to have ended (MeetingEndWatch)
            MainActor.assumeIsolated {
                if (d["item"] as? String) == "stop" { MeetingEndWatch.shared.stopNow() } else { MeetingEndWatch.shared.keepRecording() }
            }
        case "sys":
            // 0.8.5 (P8; rules/recording.yaml): one action per state.
            if (d["item"] as? String) == "check" {
                if let u = URL(string: "x-apple.systempreferences:com.apple.Sound-Settings.extension") { NSWorkspace.shared.open(u) }
            } else { restartCall() }
        case "size":        // theme pass stage 4: the card's content height (CSS px), the panel follows it
            if let h = d["h"] as? Double { resizeCard(h) } else if let h = d["h"] as? Int { resizeCard(Double(h)) }
        case "expand":      // the card's ⤢: the full tips window for the rest of this call
            expandCard()
        case "menu":
            switch d["item"] as? String ?? "" {
            case "clear-speakers": sendSetting("speakers_clear", true)
            case "end-call": endCallClicked()   // theme pass stage 3: End call in the window's header
            case "open-sheet":
                // 0.10.0 (owner, 11.12): the Meeting Sheet of the running call in its own window, the call goes on
                MainActor.assumeIsolated {
                    guard let m = LivePrep.liveModel() else { return }
                    guard let p = SheetFiles.path(for: m) else {
                        push("window.toastMsg && window.toastMsg(" + jsString(L("sheet.ui.live.noSheet")) + ")")
                        return
                    }
                    SheetViewWindow.show(path: p, model: m)
                }
            case "home":    // 2026-11-03 (owner): Home from the call window; 2026-11-10 (owner): it replaces the tips window
                MainActor.assumeIsolated { (NSApp.delegate as? AppDelegate)?.openHome() }
                window.close()           // the call goes on; Tips in the floating controls or the menu bar opens it again
            case "settings": MainActor.assumeIsolated { CallSettingsWindow.show(for: self) }
            case "ai-settings": MainActor.assumeIsolated { SettingsWindow.show(tab: "ai") }     // PB-430: no AI is signed in
            case "project":      // 0.10.1 (A3): "Project: My calls · Change"
                let f = transcriptPath
                if !f.isEmpty { MainActor.assumeIsolated { ReassignPanel.show(file: f) } }
            case "switch-call":
                MainActor.assumeIsolated {
                    guard let app = NSApp.delegate as? AppDelegate else { return }
                    // PB-89: the tips window has no start_from value
                    if let n = UpNext.shared.first { n.startFrom = ""; app.confirmSwitch(to: n, on: window) } else { StartCallWindow.show(delegate: app, planOnly: true) }
                }
            default: break
            }
        case "hide", "pin":
            // PB-91 (CQ2): the window keeps them itself; one line per press in <stem>.actions.jsonl (card id and time,
            // never the text: every card id is stored as a short hash, TipActionID) so the call's quality
            // numbers count hidden and pinned cards. Stays on this Mac.
            guard !args.demo, !stem.isEmpty, let id = d["id"] as? String, !id.isEmpty else { return }
            var row: [String: Any] = ["t": nowHMS(), "action": act, "id": TipActionID.stored(id)]
            if act == "pin" { row["on"] = (d["pinned"] as? Bool) ?? true }
            appendLine(jsonLine(row), to: CallLayout.sidecar(stem, ".actions.jsonl"))
        case "pref", "usage":
            // PB-194: window settings and the local usage log; the old handler reads {k, v} and {e, p}. Only these two
            // names go there ("pin" has another payload in handle()). The demo window writes no usage lines.
            if act == "usage" && args.demo { return }
            handle(act, d)
        default:
            break                                                  // present, ready: the window keeps them itself
        }
    }

    func sendSetting(_ key: String, _ value: Any) { handle("setting", ["key": key, "value": value] as [String: Any]) }

    /// Minutes until the end of the call's calendar event (nil without an event).
    static func minutesLeft() -> Int? {
        MainActor.assumeIsolated {
            guard let id = CallEngine.shared.liveEventID, let e = CalendarService.shared.event(id) else { return nil }
            return Int((e.end.timeIntervalSince(ShotDemo.now) / 60).rounded(.up))
        }
    }

    /// 2026-11-12 (owner): compact mode removed. The sizes the old compact strip saved, so such a frame is not reused.
    static func wasCompact(_ s: NSSize) -> Bool {
        (abs(s.width - 560) < 1 && abs(s.height - 150) < 1) || (abs(s.width - 380) < 1 && abs(s.height - 330) < 1) || s.height < 140
    }

    /// Cmd + / Cmd - / Cmd 0 in the window: the page zoom, remembered for the next calls.
    func zoom(_ step: Int) {
        let z = step == 0 ? 1.0 : min(1.6, max(0.8, Double(web.pageZoom) + Double(step) * 0.1))
        web.pageZoom = CGFloat(z)
        var prefs = UserDefaults.standard.dictionary(forKey: "prompterPrefs") ?? [:]
        prefs["zoom"] = z
        UserDefaults.standard.set(prefs, forKey: "prompterPrefs")
    }

    /// Display settings from Call settings: the background opacity (text stays solid) and screen-share hiding.
    func setOpacity(_ v: Double) {
        var prefs = UserDefaults.standard.dictionary(forKey: "prompterPrefs") ?? [:]
        prefs["opacity"] = v
        UserDefaults.standard.set(prefs, forKey: "prompterPrefs")
        push("window.LiveTips && LiveTips.setOpacity(\(v))")
    }
    var hiddenFromSharing: Bool {
        get { window.sharingType == NSWindow.SharingType.none }
        set { window.sharingType = newValue ? .none : .readOnly }
    }
    func setLanguage(_ l: String) {
        push("window.LiveTips && LiveTips.setLang('" + (l == "uk" ? "uk" : "en") + "')")
    }
}


extension PrompterController {
    /// End and restart (P8): the same call starts again with the same settings (a new recording; what was said is kept).
    func restartCall() {
        guard let app = NSApp.delegate as? AppDelegate else { return }
        let id = CallEngine.shared.currentCallID
        if let m = UpNext.shared.items.first(where: { $0.id == id }) ?? StartCallWindow.model.flatMap({ $0.id == id ? $0 : nil }) {
            app.performSwitch(to: m)
            return
        }
        let r = CallEngine.shared.callRequest
        let m = StartCallModel()
        m.title = r["title"] as? String ?? ""
        if let slug = r["slug"] as? String, !slug.isEmpty { m.target = m.registry.projects.contains { $0.slug == slug } ? "project:" + slug : "workspace:" + (r["workspace"] as? String ?? "") }
        m.callType = r["call_type"] as? String ?? "auto"
        m.audience = r["audience"] as? String ?? "auto"
        app.performSwitch(to: m)
    }
}

// MARK: - Theme pass stage 4: the compact tip card under the camera

extension PrompterController {
    /// The normal tips window (title bar with the brand mark, pin, Start and End call), position remembered.
    /// cardScreen (0.26.0, B): the window replaces the card (Expand, the end of a call) and opens on its display.
    func makeCallWindow(cardScreen: NSScreen? = nil) {
        let screen = (cardScreen ?? NSScreen.main)?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1440, height: 900)
        let w: CGFloat = 520, h: CGFloat = 420     // v36: taller default, the redesign has a dock and an action row
        let rect = NSRect(x: screen.midX - w / 2, y: screen.maxY - h - 6, width: w, height: h)
        window = NSWindow(contentRect: rect,
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.title = args.title                   // the call's name; the brand symbol sits next to it
        window.tabbingMode = .disallowed
        window.titlebarAppearsTransparent = true   // the title bar blends with the page background
        window.level = Self.onTop ? .floating : .normal      // 2026-10-28: "Always on top" is remembered
        window.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        // 0.8 (owner): Settings > General > "Hide the tips window from screen sharing" decides for a new call; the
        // window's Call settings change it for this call only. Off = the window can be shared and screenshotted.
        window.sharingType = MainActor.assumeIsolated { AppConfigStore.shared.config.stealthDefault } ? .none : .readOnly
        window.isMovableByWindowBackground = true
        window.alphaValue = 1.0                 // opacity fades the page backgrounds only (text stays readable)
        window.isOpaque = false
        window.backgroundColor = .clear
        window.minSize = NSSize(width: 300, height: 140)
        window.delegate = self
        window.isReleasedWhenClosed = false
        let hadSaved = UserDefaults.standard.string(forKey: "NSWindow Frame LiveTipsAppPrompter") != nil
        _ = window.setFrameAutosaveName("LiveTipsAppPrompter")   // remembers position and size
        // 2026-11-12 (owner): compact mode is gone; a window last saved as the compact strip (560 x 150 or the
        // 380 x 330 presentation column) opens at the normal size in the same place.
        if Self.wasCompact(window.frame.size) {
            var f = window.frame
            f.origin.y = f.maxY - h; f.size = NSSize(width: w, height: h)
            window.setFrame(f, display: false)
        }
        // 0.26.0 (B): after the card, the saved size always, the saved place only on the card's display.
        if let cs = cardScreen {
            let f = ExpandedWindowPlacement.frame(saved: hadSaved ? window.frame : nil,
                                                  defaultSize: CGSize(width: w, height: h), on: Self.cardScreen(cs))
            window.setFrame(f, display: false)
        }
        // 0.8.6 (A5): a taller title bar (about 36 pt) from an empty compact toolbar; the traffic lights stay centred.
        window.toolbar = NSToolbar(identifier: "PacenoteCallWindow")
        window.toolbarStyle = .unifiedCompact
        addEndCallButton()

        // 2026-10-23: the title bar (close, minimise, End call) stays solid at any opacity setting.
        if let tb = window.standardWindowButton(.closeButton)?.superview {
            tb.wantsLayer = true
            setLayerColor(tb, .windowBackgroundColor)
        }
        NotificationCenter.default.addObserver(forName: NSWindow.didResizeNotification, object: window, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.layoutTitleButtons() }
        }
    }

    /// The compact card: a borderless panel that floats over the meeting without taking the focus, under the camera on
    /// every call (TipCardPlacement), not remembered. Hidden from screen sharing by the same setting as the window.
    func makeCardPanel() {
        let screens = NSScreen.screens.map(Self.cardScreen)
        let s = TipCardPlacement.pick(screens)
            ?? TipCardScreen(frame: CGRect(x: 0, y: 0, width: 1440, height: 900), visible: CGRect(x: 0, y: 0, width: 1440, height: 875))
        let rect = TipCardPlacement.frame(on: s, height: 168)       // until the page reports its height ("size")
        let p = TipCardPanel(contentRect: rect, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        p.title = args.title
        p.isFloatingPanel = true
        p.level = .floating
        p.hidesOnDeactivate = false             // a panel hides when the app is not active by default; the card stays
        p.becomesKeyOnlyIfNeeded = true
        p.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        p.sharingType = MainActor.assumeIsolated { AppConfigStore.shared.config.stealthDefault } ? .none : .readOnly
        p.isOpaque = false
        p.backgroundColor = .clear
        p.hasShadow = true
        p.alphaValue = 1.0
        p.delegate = self
        p.isReleasedWhenClosed = false
        let box = NSView(frame: NSRect(origin: .zero, size: rect.size))
        box.autoresizesSubviews = true
        p.contentView = box
        window = p
    }

    /// The web view fills the card; a thin native grip on the top edge drags the panel (the web view takes the mouse
    /// everywhere else). The page leaves CardGrip.height px free at the top for it (tips.css, body.card).
    func mountCard() {
        guard let box = window.contentView else { return }
        web.frame = box.bounds
        web.autoresizingMask = [.width, .height]
        box.addSubview(web)
        let grip = CardGrip(frame: NSRect(x: 0, y: box.bounds.height - CardGrip.height, width: box.bounds.width, height: CardGrip.height))
        grip.autoresizingMask = [.width, .minYMargin]
        box.addSubview(grip, positioned: .above, relativeTo: web)
    }

    func observeAppearance() {
        appearanceObs = window.observe(\.effectiveAppearance, options: [.new]) { [weak self] _, _ in
            DispatchQueue.main.async { MainActor.assumeIsolated { self?.reapplyAppearance() } }
        }
    }

    /// Expand: the same web view (feed, transcript, settings, everything said so far) moves into the normal tips window.
    /// Expand (the person's click) brings the window forward and activates Pacenote; the end of a call (activate: false)
    /// only shows it, so Zoom or Meet keeps the focus.
    func expandCard(activate: Bool = true) {
        guard cardMode, let panel = window else { return }
        cardMode = false
        let sharing = panel.sharingType, alpha = panel.alphaValue
        let cardScreen = panel.screen ?? NSScreen.screens.first { $0.frame.intersects(panel.frame) }
        web.removeFromSuperview()
        makeCallWindow(cardScreen: cardScreen ?? NSScreen.main)
        window.sharingType = sharing             // a change made in Call settings during the card stays
        window.alphaValue = alpha
        web.frame = window.contentView?.bounds ?? NSRect(origin: .zero, size: window.frame.size)
        web.autoresizingMask = [.width, .height]
        window.contentView = web
        observeAppearance()
        panel.orderOut(nil)
        panel.close()                            // windowWillClose: not the current window, the ticker goes on
        push("window.LiveTips && LiveTips.setView && LiveTips.setView('window')")
        if activate {
            window.makeKeyAndOrderFront(nil)
            NSApp.activate(ignoringOtherApps: true)
        } else {
            window.orderFrontRegardless()
        }
        DispatchQueue.main.async { [weak self] in self?.layoutTitleButtons() }
    }

    /// The page's content height in CSS px (ResizeObserver on the card): the panel keeps its top edge.
    func resizeCard(_ cssHeight: Double) {
        guard cardMode, let w = window, cssHeight > 0, let ns = w.screen ?? NSScreen.main else { return }
        let f = TipCardPlacement.resized(w.frame, height: CGFloat(cssHeight) * web.pageZoom, on: Self.cardScreen(ns))
        guard abs(f.height - w.frame.height) > 0.5 || abs(f.minY - w.frame.minY) > 0.5 else { return }
        w.setFrame(f, display: true)
        w.invalidateShadow()
    }

    static func cardScreen(_ s: NSScreen) -> TipCardScreen {
        let n = (s.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber)?.uint32Value ?? 0
        return TipCardScreen(frame: s.frame, visible: s.visibleFrame, safeTop: s.safeAreaInsets.top,
                             builtin: n != 0 && CGDisplayIsBuiltin(n) != 0, main: s == NSScreen.main)
    }
}

/// The card's panel: it can take the keyboard (Help now, the hot keys) without making Pacenote the active app.
final class TipCardPanel: NSPanel {
    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { false }
}

/// The card's drag handle: a transparent strip on the top edge.
final class CardGrip: NSView {
    static let height: CGFloat = 12
    override var mouseDownCanMoveWindow: Bool { true }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func mouseDown(with event: NSEvent) { window?.performDrag(with: event) }
    override func resetCursorRects() { addCursorRect(bounds, cursor: .openHand) }
}

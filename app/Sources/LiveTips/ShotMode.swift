import AppKit
import AVFoundation
import SwiftUI
import WebKit
import LiveTipsCore

/// `LiveTips --shots <folder>`: renders the app's windows on demo data into PNG files for the website
/// (2026-10-27, owner: the site shows the real app, and the pictures are refreshed as the app changes).
/// Demo projects, people and voices only (Orbit SaaS Launch, Northwind Studio, Mike, Emily, ...): the
/// PM's own projects are never loaded, because the support folder is replaced before anything reads it.
/// Each window is drawn into a bitmap by AppKit itself (no screen recording permission is needed);
/// the tips window's web content comes from WKWebView.takeSnapshot and is laid over the frame.
@MainActor
final class ShotMode: NSObject, NSApplicationDelegate {
    let out: URL
    var steps: [() -> Void] = []
    var keep: [AnyObject] = []
    init(out: URL) { self.out = out }

    nonisolated static let demoRoot = "/Users/Shared/LiveTipsDemo"

    /// Writes the demo support folder and points the app at it. Called before the app starts.
    nonisolated static func prepareDemo() {
        let fm = FileManager.default
        let sup = demoRoot + "/support", work = demoRoot + "/work", app = demoRoot + "/app"
        let orbit = work + "/Northwind Studio/Orbit SaaS Launch", play = work + "/Northwind Studio/Internal Delivery Playbook"
        // PB-2: every run starts from the same demo files (a file left by an earlier run on another day showed as a recent call).
        for d in [sup, work, app] { try? fm.removeItem(atPath: d) }
        for d in [sup, orbit + "/live", play + "/live", app + "/voices", work + "/Northwind Studio"] {
            try? fm.createDirectory(atPath: d, withIntermediateDirectories: true)
        }
        setenv("LT_SUPPORT_DIR", sup, 1)
        try? fm.removeItem(atPath: sup + "/upnext.json")          // Up next starts empty on every run
        try? fm.removeItem(atPath: app + "/state/status.json")
        try? fm.removeItem(atPath: sup + "/history.json")
        // Recent calls for Home: demo transcripts of the last days.
        let df = DateFormatter(); df.dateFormat = "yyyy-MM-dd"
        for (days, hm, slug, title, dir, len) in [(0, "1000", "orbit-weekly-with-the-client", "Orbit weekly with the client", orbit, 42),
                                                  (1, "1530", "release-checklist-review", "Release checklist review", play, 25),
                                                  (2, "1100", "orbit-pilot-planning", "Orbit pilot planning", orbit, 55),
                                                  (2, "1600", "team-sync", "Team sync", play, 18),
                                                  (3, "0930", "orbit-kickoff", "Orbit kickoff", orbit, 64)] {
            let d = df.string(from: ShotDemo.now.addingTimeInterval(-Double(days) * 86400 - 3600))
            let f = "\(dir)/live/\(d)-\(hm)-\(slug).app.md"
            let h = Int(hm.prefix(2)) ?? 10, m = Int(hm.suffix(2)) ?? 0
            let endM = h * 60 + m + len
            let body = "# Live Transcript: \(title)\n\n- Project: demo\n\n" + String(format: "[%02d:%02d:05] Me (en): Hello.\n[%02d:%02d:10] Other (en): Thanks, bye.\n", h, m, endM / 60, endM % 60)
            try? body.write(toFile: f, atomically: true, encoding: .utf8)
            if days != 2 { try? "# Live Brief: demo\n".write(toFile: CallLayout.sidecar(of: f, ".brief.md"), atomically: true, encoding: .utf8) }
            // Pacenote 0.8 (F3): the call picture at the end of the call, for Home's Recent and On you.
            let sit: [String: Any] = ["kind": "situation", "t": "10:40:00",
                                      "decisions": days == 0 ? ["Export goes to production on Tuesday", "Pilot starts Monday with 5 users"] : ["Release checklist approved"],
                                      "actions": days == 0 ? [["what": "Send the test account list", "due": "today", "from": "Emily"]] : days == 1 ? [["what": "Share the release notes draft", "due": "Friday", "from": "PM"]] : [],
                                      "asks": days == 0 ? [["who": "David", "what": "Who tests the pilot after week one?", "type": "question"]] : [],
                                      // Pacenote 0.8: promises of the other side and risks, for the call page and the series.
                                      "theirs": days == 0 ? [["who": "Emily Clark", "what": "Names of the 5 pilot users", "due": "Friday"]] : [],
                                      "risks": days == 0 ? [["what": "If the API release slips, the pilot moves a week", "who": "David", "t": "10:31:10"]] : []]
            // Pacenote 0.8: the last agenda strip of the call (one item not raised: carried into the next call of the series).
            let agenda: [String: Any] = ["kind": "agenda", "final": true, "items": [["text": "Export release date", "done": true, "state": "done"],
                                                                                 ["text": "Who tests the pilot", "done": true, "state": "done"],
                                                                                 ["text": "Test accounts", "done": false, "state": "todo"]]]
            if let d = try? JSONSerialization.data(withJSONObject: sit), let s = String(data: d, encoding: .utf8),
               let d2 = try? JSONSerialization.data(withJSONObject: agenda), let s2 = String(data: d2, encoding: .utf8) {
                try? (s + "\n" + (days == 0 ? s2 + "\n" : "")).write(toFile: f + ".tips.jsonl", atomically: true, encoding: .utf8)
            }
        }
        // Pacenote 0.8 (F6): a presentation preparation with an outline, for the rehearsal window.
        let pbase = orbit + "/live/prep-" + df.string(from: ShotDemo.now) + "-1400-orbit-pilot-demo"
        try? "# Live Brief: Orbit pilot demo\n\n**Goal:** agree the pilot plan.\n".write(toFile: pbase + ".brief.md", atomically: true, encoding: .utf8)
        write(["sections": [["title": "Where we are", "sec": 90, "points": ["Export is on staging", "QA signed off the release checklist"]],
                            ["title": "Pilot plan", "sec": 120, "points": ["5 users, 2 weeks, starts Monday", "Our QA covers week one"]],
                            ["title": "What we need from you", "sec": 60, "points": ["Names of the pilot users by Friday", "One contact for feedback"]]]],
              pbase + ".outline.json")
        // Pacenote 0.8 (F5): the commitments register for Home's On you and the readiness checks (demo items only).
        let iso = ISO8601DateFormatter()
        let yesterday = df.string(from: ShotDemo.now.addingTimeInterval(-86400)), today = df.string(from: ShotDemo.now.addingTimeInterval(-3600))
        let regItems: [(String, String, String, String, String, Double)] = [
            ("Send the test account list", "me", yesterday, "orbit-saas-launch", "Orbit weekly with the client", 2),
            ("Share the release notes draft", "me", "Friday", "internal-delivery-playbook", "Release checklist review", 1),
            ("Book the pilot kick-off room", "me", "", "orbit-saas-launch", "Orbit pilot planning", 3),
            ("Names of the 5 pilot users", "Emily Clark", "Friday", "orbit-saas-launch", "Orbit weekly with the client", 2)]
        try? fm.removeItem(atPath: orbit + "/live/commitments.jsonl")
        try? fm.removeItem(atPath: play + "/live/commitments.jsonl")
        for (text, owner, due, proj, title, days) in regItems {
            let folder = (proj == "orbit-saas-launch" ? orbit : play) + "/live"
            let call = "\(today)-1000-" + title.lowercased().replacingOccurrences(of: " ", with: "-") + ".app.md"
            CommitmentRegister.append(folder: folder, [["op": "add", "id": CommitmentRegister.makeID(call: call, owner: owner, text: text),
                "text": text, "owner": owner, "project": proj, "series": CommitmentRegister.seriesKey(project: proj, title: title),
                "call": call, "t": "10:20:00", "created": iso.string(from: ShotDemo.now.addingTimeInterval(-days * 86400)), "due": due, "by": "app"]])
        }
        let k = DateFormatter(); k.dateFormat = "yyyy-MM-dd"
        write([k.string(from: ShotDemo.now): 0.62, k.string(from: ShotDemo.now.addingTimeInterval(-86400)): 0.41, k.string(from: ShotDemo.now.addingTimeInterval(-2 * 86400)): 0.95], sup + "/spend-days.json")
        let cfg: [String: Any] = ["workRoot": work, "appRoot": app, "uiLanguage": "en", "speakersEnabled": true]
        write(cfg, sup + "/config.json")
        var reg = ProjectRegistry()
        var o = Project(name: "Orbit SaaS Launch", slug: "orbit-saas-launch", root: orbit)
        o.workspace = "Northwind Studio"
        o.people = [.init(name: "Mike Johnson", role: "PM", side: "team"), .init(name: "Sarah Lee", role: "Tech lead", side: "team"),
                    .init(name: "Emily Clark", role: "Product owner", side: "client"), .init(name: "David Kim", role: "CTO", side: "client")]
        var pb = Project(name: "Internal Delivery Playbook", slug: "internal-delivery-playbook", root: play)
        pb.workspace = "Northwind Studio"
        pb.people = [.init(name: "Mike Johnson", role: "PM", side: "team")]
        reg.projects = [o, pb]
        reg.workspaces = [Workspace(name: "Northwind Studio", root: work + "/Northwind Studio", projects: [o.slug, pb.slug])]
        reg.lastUsed = "project:orbit-saas-launch"
        if let d = try? JSONEncoder().encode(reg) { try? d.write(to: URL(fileURLWithPath: sup + "/projects.json")) }
        let emb = Array(repeating: 0.1, count: 16)
        func voice(_ side: String, _ wh: [String], _ calls: Int) -> [String: Any] {
            ["embeddings": [emb], "calls": calls, "side": side, "where": wh, "updated": "2026-10-27T10:00:00+02:00"]
        }
        write(["people": ["Mike J.": voice("team", ["all"], 12), "Sarah L.": voice("team", ["all"], 9),
                          "Emily C.": voice("client", ["project:orbit-saas-launch"], 6),
                          "David K.": voice("client", ["project:orbit-saas-launch", "project:internal-delivery-playbook"], 3)]],
              app + "/voices/voices.json")
        ShotDemoState.root = demoRoot        // PB-2: file dates on the frozen clock
        ShotDemoState.stampFiles()
    }

    nonisolated static func write(_ o: Any, _ path: String) {
        if let d = try? JSONSerialization.data(withJSONObject: o, options: [.prettyPrinted]) { try? d.write(to: URL(fileURLWithPath: path)) }
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        try? FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
        ShotDemoState.apply()       // PB-2: fixed component and permission state
        log("launched")
        // Pacenote 0.8: every screen in English and Ukrainian (files of the Ukrainian pass end in -uk).
        // LT_SHOTS_ONLY=tips: only the tips window, =ai: only Settings > AI, when nothing else changed.
        let env = ProcessInfo.processInfo.environment
        // PB-137: LT_SHOTS_ONLY=pb137 runs only the floating strip probe (no screenshots), exit 0 = pass, 2 = fail.
        if env["LT_SHOTS_ONLY"] == "pb137" {
            steps = [{ [unowned self] in self.stripDragProbe() }, { exit(0) }]
            next(); return
        }
        if env["LT_SHOTS_ONLY"] == "pb446" { steps = [{ [unowned self] in self.demoWindowProbe() }, { exit(0) }]; next(); return }   // PB-446: DemoWindowCheck.swift, alone
        if env["LT_SHOTS_ONLY"] == "pb447" { steps = [{ [unowned self] in self.sheetMenuProbe() }, { exit(0) }]; next(); return }   // PB-447: SheetMenuWindowCheck.swift, alone
        // PB-428: the Delete call window's size check runs first (exit 2 = fail); LT_SHOTS_ONLY=pb428 runs only it.
        steps.append { [unowned self] in self.deleteWindowProbe() }
        if env["LT_SHOTS_ONLY"] == "pb428" { steps.append { exit(0) }; next(); return }
        steps.append { [unowned self] in self.noticeWindowProbe() }      // PB-439: the longest notice in the real Home and Settings
        if env["LT_SHOTS_ONLY"] == "pb439" { steps.append { exit(0) }; next(); return }
        let all = env["LT_SHOTS_ALL"] == "1", tipsOnly = env["LT_SHOTS_ONLY"] == "tips"
        for lang in ["en", "uk"] {
        steps.append { [unowned self] in SettingsWindow.model.config.uiLanguage = lang; self.next(after: 0.3) }
        for theme in ["dark", "light"] {
            steps.append { [unowned self] in NSApp.appearance = NSAppearance(named: theme == "dark" ? .darkAqua : .aqua); self.next(after: 0.5) }
            if env["LT_SHOTS_ONLY"] == "ai" { steps.append { [unowned self] in self.settings("ai", theme) }; continue }   // Settings > AI only
            if env["LT_SHOTS_ONLY"] == "spend" { spendShots(theme); continue }   // 0.9.6: limits, call agent, economy (scrolled)
            if env["LT_SHOTS_ONLY"] == "p085" { p085(theme); continue }    // 0.8.5: the boards P1-P8 next to the mockups
            if env["LT_SHOTS_ONLY"] == "p087" { p087(theme); continue }    // 0.8.7: the new screens
            if env["LT_SHOTS_ONLY"] == "p090" { p090(theme); continue }    // 0.9.0: Home in its integration states
            if env["LT_SHOTS_ONLY"] == "p092" { p092(theme); continue }    // 0.9.2: the site hero (Home + a live call)
            if env["LT_SHOTS_ONLY"] == "callpage" { callPageShots(theme); continue }   // 2026-11-05: the call page redesign, every tab
            if env["LT_SHOTS_ONLY"] == "codriver" { codriverShots(theme); continue }
            if env["LT_SHOTS_ONLY"] == "site023" { siteShots(theme); continue }   // 0.23.0: the site pictures in Roadbook
            if env["LT_SHOTS_ONLY"] == "home024" { if lang == "en" { home024(theme) }; continue }   // 0.24 (R1): Home by the boards HM, HS, HB
            if env["LT_SHOTS_ONLY"] == "day" { if lang == "en" || theme == "light" { dayShots(theme + (lang == "uk" ? "-uk" : "")) }; continue }   // the Day screen (style Daybook)
            if env["LT_SHOTS_ONLY"] == "day-tabs" { if theme == "light", lang == "en" { dayShots(theme) }; continue }   // Decisions and Risks alone
            if env["LT_SHOTS_ONLY"] == "day-lists" { if theme == "light" { dayShots(theme + (lang == "uk" ? "-uk" : "")) }; continue }   // the same, light only
            if env["LT_SHOTS_ONLY"] == "dayset" { if theme == "light" || (lang == "en" && env["LT_SHOTS_LIGHT"] != "1") { daySettingsShots(theme + (lang == "uk" ? "-uk" : "")) }; continue }   // Daybook: Settings, a project, the wizard, first run
            if env["LT_SHOTS_ONLY"] == "r5" { if lang == "en" || theme == "light" { r5(theme, uk: lang == "uk") }; continue }   // 0.25 (R5): Settings with Advanced closed and open
            if env["LT_SHOTS_ONLY"] == "st" { if lang == "en" || theme == "light" { st(theme, uk: lang == "uk") }; continue }   // 0.25 (R4): Statistics by the board ST
            if env["LT_SHOTS_ONLY"] == "r4" { if lang == "en" { r4(theme) }; continue }   // 0.25 (R4): Tracker and All past calls by the boards TR, TX, PC
            if env["LT_SHOTS_ONLY"] == "r2" { if lang == "en" || (env["LT_R2_UK"] == "1" && theme == "light") { r2(theme, uk: lang == "uk") }; continue }   // 0.25 (R2): the call pages by the boards CP, CT, UP, UT, SL
            if env["LT_SHOTS_ONLY"] == "pb278" { if lang == "en" { pb278(theme) }; continue }   // PB-278: Home of Prod (no label) and Dev (label), both in one run
            if env["LT_SHOTS_ONLY"] == "pb163" { pb163(theme, uk: lang == "uk"); continue }   // PB-163: Missed calls and the prep failure reason
            if env["LT_SHOTS_ONLY"] == "pb329" { pb329(theme, uk: lang == "uk"); continue }   // PB-329: the lead's page of a team call
            if env["LT_SHOTS_ONLY"] == "pb330" { pb330(theme, uk: lang == "uk"); continue }   // PB-330: a lead's tasks and comments, both pages
            if env["LT_SHOTS_ONLY"] == "redesign" { if lang == "en" || theme == "light" { redesignShots(theme, uk: lang == "uk") }; continue }   // redesign 0.23.0: every style   // 0.10.0: co-driver cards for the site
            if !tipsOnly {
            steps.append { [unowned self] in self.splash(theme) }
            steps.append { [unowned self] in self.startCall(theme) }
            steps.append { [unowned self] in self.planCall(theme) }
            steps.append { [unowned self] in self.home(theme) }
            steps.append { [unowned self] in self.menuPanel(theme, live: false) }
            steps.append { [unowned self] in self.menuPanel(theme, live: true) }
            for tab in ["general", "calendars", "notion", "ai", "about", "projects"] { steps.append { [unowned self] in self.settings(tab, theme) } }
            steps.append { [unowned self] in self.howItWorks(theme) }     // F4: its own window from the Help menu
            // F6: the call page, the series, the call memory and the rehearsal (no model call in shot mode).
            steps.append { [unowned self] in self.window("call-page-\(theme)") { if let r = self.demoCall { CallPageWindow.show(file: r.file) } } }
            steps.append { [unowned self] in self.window("series-\(theme)") { if let r = self.demoCall { SeriesWindow.show(record: r) } } }
            steps.append { [unowned self] in self.window("memory-\(theme)") { MemoryWindow.show(project: ShotMode.demoRoot + "/work/Northwind Studio/Orbit SaaS Launch") } }
            steps.append { [unowned self] in self.window("rehearsal-\(theme)") {
                let b = ShotMode.demoRoot + "/work/Northwind Studio/Orbit SaaS Launch/live/prep-" + ShotMode.day() + "-1400-orbit-pilot-demo"
                RehearsalWindow.show(base: b, title: "Orbit pilot demo") } }
            // PB-77: the Volya layouts of group 1 (Home and the menu bar) for the gate; Ukrainian: Home at its minimum only.
            if lang == "en" || theme == "light" { volyaGroup1(theme, uk: lang == "uk") }
            }
            steps.append { [unowned self] in self.tips(theme, presentation: false) }
            steps.append { [unowned self] in self.tips(theme, presentation: true) }
            steps.append { [unowned self] in self.tipsExtra(theme, js: "", name: "tips-380", size: NSSize(width: 380, height: 620)) }
            steps.append { [unowned self] in self.tipsExtra(theme, js: "", name: "tips-560", size: NSSize(width: 560, height: 620)) }
            steps.append { [unowned self] in self.tipsExtra(theme, js: "window.setStatus({state:'standby',title:'Orbit weekly with the client'});", name: "tips-ready", size: NSSize(width: 560, height: 620)) }
            if all || tipsOnly {
                steps.append { [unowned self] in self.tipsExtra(theme, js: "", name: "tips-440", size: NSSize(width: 440, height: 760)) }
                steps.append { [unowned self] in self.tipsExtra(theme, js: "LiveTips.openTab('brief');", name: "tips-brief") }
                steps.append { [unowned self] in self.tipsExtra(theme, js: "document.getElementById('moreBtn').click();", name: "tips-menu", size: NSSize(width: 560, height: 620)) }
                steps.append { [unowned self] in self.tipsExtra(theme, js: "window.setStatus({state:'recording',title:'Orbit weekly with the client',started_at:new Date(Date.now()-55*60000).toISOString(),minutes_left:4});", name: "tips-finish", size: NSSize(width: 560, height: 620)) }
            }
            if all {
                steps.append { [unowned self] in self.prepDoc(theme) }
                for st in OnboardingModel.Step.allCases where st != .welcome { steps.append { [unowned self] in self.onboarding(st, theme) } }
            }
        }
        }
        steps.append { [unowned self] in self.stripDragProbe() }
        steps.append { exit(0) }
        next()
    }

    /// PB-428: the Delete call window's size check (CallDeleteWindowCheck). Every line goes to shots.log, a failure also
    /// to stderr, and a failure ends --shots with exit code 2, so the gate's appshots step turns red.
    func deleteWindowProbe() {
        var fails: [String] = []
        CallDeleteWindowCheck.run(report: { [unowned self] line in
            self.log("pb428 " + line)
            if line.hasPrefix("FAIL") { fails.append(String(line.dropFirst(5))) }
        }, finished: { [unowned self] ok in
            if ok { self.log("pb428 delete window check: OK"); self.next(); return }
            // the gate keeps only the end of stderr: the failed checks alone, the sizes are in shots.log
            let m = "FAILED pb428 delete window check (sizes in shots.log): " + fails.joined(separator: "; ")
            self.log(m); FileHandle.standardError.write((m + "\n").data(using: .utf8)!)
            exit(2)
        })
    }

    /// PB-447: SheetMenuWindowCheck, reported like the PB-439 check (shots.log, stderr on a failure, exit code 2).
    func sheetMenuProbe() {
        var fails: [String] = []
        func err(_ m: String) { FileHandle.standardError.write((m + "\n").data(using: .utf8)!) }
        SheetMenuWindowCheck.run(report: { [unowned self] line in
            self.log("pb447 " + line)
            err("pb447 " + line)
            if line.hasPrefix("FAIL") { fails.append(String(line.dropFirst(5))) }
        }, finished: { [unowned self] ok in
            if ok { let m = "pb447 sheet menu check: OK, 0 failed"; self.log(m); err(m); self.next(); return }
            let m = "FAILED pb447 sheet menu check, \(fails.count) failed: " + fails.prefix(6).joined(separator: "; ")
            self.log(m); err(m)
            exit(2)
        })
    }

    /// PB-439: NoticeWindowCheck, reported like the PB-428 check (shots.log, stderr on a failure, exit code 2).
    /// The size lines (one per case, about 23) and one closing line also go to stderr, so the build log shows them
    /// even when shots.log does not come back; the closing line says "N failed", which the build log always keeps.
    func noticeWindowProbe() {
        var fails: [String] = [], sizes = 0
        func err(_ m: String) { FileHandle.standardError.write((m + "\n").data(using: .utf8)!) }
        NoticeWindowCheck.run(report: { [unowned self] line in
            self.log("pb439 " + line)
            if line.hasPrefix("FAIL") { fails.append(String(line.dropFirst(5))) }
            if line.hasPrefix("sizes ") || line.hasPrefix("control ") { sizes += 1; err("pb439 " + line) }
        }, finished: { [unowned self] ok in
            if ok {
                let m = "pb439 notice window check: OK, \(sizes) size lines, 0 failed"
                self.log(m); err(m); self.next(); return
            }
            let m = "FAILED pb439 notice window check, \(fails.count) failed (sizes in shots.log): " + fails.prefix(6).joined(separator: "; ")
            self.log(m); err(m)
            exit(2)
        })
    }

    /// PB-137: a pass/fail check of the floating strip's drag, run at the end of --shots with the real controller
    /// (FloatingCallController and its refresh), a probe-only autosave name (the user's saved place is never touched), no
    /// app delegate (so no button reaches the call) and an invisible window (alpha 0) on the main display.
    /// 0) the reproduction: main's strip (same content, no grip, same panel) has no point where a background drag starts;
    /// 1) the strip has a grip, every grip point hits the grip and no other point does, so a drag never starts on a button;
    /// 2) a real click on the mic flips its state (the control: without it the "no button pressed" checks prove nothing);
    /// 3) a mouse-down, five drags and a mouse-up on the grip move the strip by the drag, and no button is pressed;
    /// 4) a press on the mic dragged off it presses nothing and does not move the strip (window-background moving is off
    ///    during the synthetic events, so this checks the button and the grip, not AppKit's background drag);
    /// 5) status updates (refresh) keep the moved place, it is saved, and the next call's strip opens there after its refresh.
    /// Any failure is written to shots.log and stderr and ends --shots with exit code 2.
    func stripDragProbe() {
        let name = "PB137ProbeStrip", key = "NSWindow Frame PB137ProbeStrip"
        let legacyName = "PB137ProbeMainStrip", legacyKey = "NSWindow Frame PB137ProbeMainStrip"
        UserDefaults.standard.removeObject(forKey: key); UserDefaults.standard.removeObject(forKey: legacyKey)
        var status = EngineStatus(); status.state = "recording"
        let config = AppConfig()
        let c = FloatingCallController(app: nil, autosave: name)
        let w = c.window
        w.alphaValue = 0
        var fails: [String] = []
        func later(_ s: Double, _ f: @escaping @MainActor () -> Void) { DispatchQueue.main.asyncAfter(deadline: .now() + s) { f() } }
        var done = false
        func finish() {
            if done { return }
            done = true
            UserDefaults.standard.removeObject(forKey: key); UserDefaults.standard.removeObject(forKey: legacyKey)
            if fails.isEmpty { log("pb137 strip probe: OK"); next(); return }
            let m = "FAILED pb137 strip probe: " + fails.joined(separator: "; ")
            log(m); FileHandle.standardError.write((m + "\n").data(using: .utf8)!)
            exit(2)
        }
        guard let vis = NSScreen.main?.visibleFrame,
              let host = w.contentView as? NSHostingView<FloatingCallControls> else {
            fails.append("no main display or no strip view"); w.close(); finish(); return
        }
        c.refresh(status, config: config)
        let start = NSPoint(x: (vis.minX + 300).rounded(), y: (vis.maxY - w.frame.height - 60).rounded())
        w.setFrameOrigin(start)
        // The reproduction: main's strip (the same content without the grip, in a panel with main's flags from the shared
        // makePanel, window-background moving on), on its own probe-only autosave name.
        let legacyModel = FloatingCallModel(); legacyModel.status = status
        let legacyHost = NSHostingView(rootView: FloatingCallControls(model: legacyModel, grip: false))
        let lw = FloatingCallController.makePanel(legacyHost, autosave: legacyName)
        lw.alphaValue = 0
        lw.setFrameOrigin(NSPoint(x: start.x + 120, y: start.y))
        lw.orderFrontRegardless()
        later(10) { if !done { fails.append("the probe did not finish in 10 s"); w.close(); finish() } }   // a stuck event ends with exit 2, not a timeout
        func send(_ type: NSEvent.EventType, _ p: NSPoint) {      // p in screen points
            let loc = NSPoint(x: p.x - w.frame.minX, y: p.y - w.frame.minY)
            if let e = NSEvent.mouseEvent(with: type, location: loc, modifierFlags: [], timestamp: ProcessInfo.processInfo.systemUptime,
                                          windowNumber: w.windowNumber, context: nil, eventNumber: 0, clickCount: 1,
                                          pressure: type == .leftMouseUp ? 0 : 1) {
                w.sendEvent(e)
            }
        }
        func drag(_ p: NSPoint, by d: CGVector) {
            send(.leftMouseDown, p)
            for i in 1...5 { send(.leftMouseDragged, NSPoint(x: p.x + d.dx * CGFloat(i) / 5, y: p.y + d.dy * CGFloat(i) / 5)) }
            send(.leftMouseUp, NSPoint(x: p.x + d.dx, y: p.y + d.dy))
        }
        func screen(_ hostPoint: NSPoint) -> NSPoint { w.convertPoint(toScreen: host.convert(hostPoint, to: nil)) }
        later(0.5) { [self] in
            host.layoutSubtreeIfNeeded(); legacyHost.layoutSubtreeIfNeeded()
            @MainActor func views(_ v: NSView) -> [NSView] { [v] + v.subviews.flatMap { views($0) } }
            // One grid over a strip: every 4 x 2 pt, the view AppKit hits there. AppKit starts a window-background drag
            // on a mouse-down only when that view's mouseDownCanMoveWindow is true.
            @MainActor func grid(_ h: NSView, _ f: (NSPoint, NSView?) -> Void) -> (text: String, count: Int) {
                var kinds: [String: Int] = [:]
                for y in stride(from: CGFloat(1), to: h.bounds.height, by: 2) {
                    for x in stride(from: CGFloat(4), to: h.bounds.width - 3, by: 4) {
                        let p = NSPoint(x: x, y: y)
                        let v = h.hitTest(h.convert(p, to: h.superview))
                        kinds[(v.map { String(describing: type(of: $0)) } ?? "nil") + " moves=\(v?.mouseDownCanMoveWindow == true)", default: 0] += 1
                        f(p, v)
                    }
                }
                return (kinds.sorted { $0.value > $1.value }.map { "\($0.key): \($0.value)" }.joined(separator: "; "), kinds.count)
            }
            // 0) the reproduction on main's strip: no point may start a background drag (the reported bug). If one can,
            // the mouse-down cause does not hold and the probe fails, so the fix's rationale is looked at again.
            var legacyMovers = 0, legacyPoints = 0
            let legacyKinds = grid(legacyHost) { _, v in legacyPoints += 1; if v?.mouseDownCanMoveWindow == true { legacyMovers += 1 } }
            log("pb137 strip probe: main's strip (no grip, background moving \(lw.isMovableByWindowBackground)): \(legacyMovers) of "
                + "\(legacyPoints) points can start a window-background drag; hit views: \(legacyKinds.text)")
            if legacyKinds.count < 2 {
                log("pb137 strip probe: every point of main's strip hits the same view, so the count says nothing about the buttons")
            }
            if legacyMovers > 0 {
                fails.append("main's strip can start a background drag at \(legacyMovers) points: the mouse-down root cause does not hold")
            } else {
                log("pb137 strip probe: reproduced, main's strip has no point to drag it from")
            }
            lw.orderOut(nil); lw.close()
            guard let grip = views(host).first(where: { $0 is StripGripView }) else {
                fails.append("no grip view in the strip, no place on it can move it"); w.close(); finish(); return
            }
            let g = grip.convert(grip.bounds, to: host)
            let gripTop = host.isFlipped ? g.minY : host.bounds.height - g.maxY
            if g.height < CardGrip.height - 0.5 || g.width < FloatingCallControls.width - 1 || gripTop > 9 {
                fails.append("grip frame \(g) in a strip of \(host.bounds.size), expected full width at the top")
            }
            // 1) the same grid over the fixed strip: the grip hits exactly the grip's frame.
            var inGrip = 0, gripMiss = 0, outside = 0, outsideOnGrip = 0, movers = 0
            let kinds = grid(host) { p, v in
                let onGrip = v.map { $0 === grip || $0.isDescendant(of: grip) } ?? false
                if onGrip || v?.mouseDownCanMoveWindow == true { movers += 1 }
                if g.insetBy(dx: 0.5, dy: 0.5).contains(p) { inGrip += 1; if !onGrip { gripMiss += 1 } }
                else if !g.insetBy(dx: -0.5, dy: -0.5).contains(p) { outside += 1; if onGrip { outsideOnGrip += 1 } }
            }
            log("pb137 strip probe: grip \(g), \(movers) points can move the strip, \(inGrip - gripMiss) of \(inGrip) grip points hit the grip, "
                + "\(outsideOnGrip) of \(outside) other points hit it; hit views: \(kinds.text)")
            if movers == 0 { fails.append("no point of the strip can move it") }
            if inGrip == 0 || gripMiss > 0 { fails.append("\(gripMiss) of \(inGrip) grip points miss the grip") }
            if outsideOnGrip > 0 { fails.append("\(outsideOnGrip) points outside the grip hit it (a button could start a drag)") }
            // The mic button: its accessibility frame (screen points), else its place in the strip's layout.
            func ax(_ o: NSAccessibilityProtocol, depth: Int = 0) -> [NSAccessibilityProtocol] {
                guard depth < 12 else { return [] }
                let kids = (o.accessibilityChildren() ?? []).compactMap { $0 as? NSAccessibilityProtocol }
                return [o] + kids.flatMap { ax($0, depth: depth + 1) }
            }
            let micLabels = [L("floating.mute"), L("floating.unmute")]
            let micEl = ax(host).first { el in micLabels.contains(el.accessibilityLabel() ?? "") }
            let micAX: NSRect? = micEl.map { $0.accessibilityFrame() }.flatMap { w.frame.contains(NSPoint(x: $0.midX, y: $0.midY)) ? $0 : nil }
            // padding 8, grip, mark 34, separator 7, Home 36, Tips 42, pause 36, then the mic's middle; spacing 4 between rows
            let micTop: CGFloat = 8 + g.height + 4 + 34 + 4 + 7 + 4 + 36 + 4 + 42 + 4 + 36 + 4 + 18
            let mic = micAX.map { NSPoint(x: $0.midX, y: $0.midY) }
                ?? screen(NSPoint(x: host.bounds.midX, y: host.isFlipped ? micTop : host.bounds.height - micTop))
            log("pb137 strip probe: mic at \(mic) (" + (micAX == nil ? "from the layout" : "from accessibility") + ")")
            // The background drag is AppKit's own loop, which synthetic events cannot end: off while they are sent.
            w.isMovableByWindowBackground = false
            // 2) the control: a real click on the mic.
            let mic0 = c.model.micOff
            send(.leftMouseDown, mic); send(.leftMouseUp, mic)
            later(0.3) { [self] in
                if c.model.micOff == mic0 { fails.append("a click on the mic did not press it, so the no-press checks would prove nothing") }
                c.model.micOff = mic0
                // 3) drag by the grip.
                let before = w.frame.origin, d = CGVector(dx: -120, dy: -80)
                drag(screen(NSPoint(x: g.midX, y: g.midY)), by: d)
                later(0.3) { [self] in
                    let moved = w.frame.origin
                    log("pb137 strip probe: grip drag by \(d) moved the strip from \(before) to \(moved)")
                    if abs(moved.x - before.x - d.dx) > 0.5 || abs(moved.y - before.y - d.dy) > 0.5 {
                        fails.append("a grip drag by \(d) moved the strip from \(before) to \(moved)")
                    }
                    if c.model.micOff != mic0 { fails.append("a grip drag pressed the mic") }
                    // 4) a press on the mic dragged off it.
                    let micNow = NSPoint(x: mic.x + moved.x - before.x, y: mic.y + moved.y - before.y)
                    drag(micNow, by: CGVector(dx: -70, dy: 0))
                    later(0.3) { [self] in
                        w.isMovableByWindowBackground = true
                        if c.model.micOff != mic0 { fails.append("a press on the mic dragged off it pressed the mic") }
                        if w.frame.origin != moved { fails.append("a press on the mic dragged off it moved the strip to \(w.frame.origin)") }
                        // 5) status updates, save, next call.
                        for _ in 0..<3 { c.refresh(status, config: config) }
                        if w.frame.origin != moved { fails.append("status updates moved the strip from \(moved) to \(w.frame.origin)") }
                        later(0.3) { [self] in
                            if UserDefaults.standard.string(forKey: key) == nil { fails.append("the moved strip was not saved") }
                            w.orderOut(nil); w.close()
                            let c2 = FloatingCallController(app: nil, autosave: name)
                            c2.window.alphaValue = 0
                            c2.refresh(status, config: config)
                            log("pb137 strip probe: next call's strip opens at \(c2.window.frame.origin), expected \(moved)")
                            let o2 = c2.window.frame.origin
                            if abs(o2.x - moved.x) > 1 || abs(o2.y - moved.y) > 1 { fails.append("the next call's strip opened at \(c2.window.frame.origin), expected \(moved)") }
                            c2.window.orderOut(nil); c2.window.close()
                            finish()
                        }
                    }
                }
            }
        }
    }

    func log(_ m: String) {
        let f = out.appendingPathComponent("shots.log")
        let line = "\(Date()) \(m)\n"
        if let h = try? FileHandle(forWritingTo: f) { h.seekToEndOfFile(); h.write(line.data(using: .utf8)!); try? h.close() }
        else { try? line.write(to: f, atomically: true, encoding: .utf8) }
    }

    func next(after: Double = 0.3) {
        DispatchQueue.main.asyncAfter(deadline: .now() + after) { [weak self] in
            guard let self = self, !self.steps.isEmpty else { return }
            self.log("step, \(self.steps.count) left")
            self.steps.removeFirst()()
        }
    }

    func startCall(_ theme: String) {
        let m = StartCallModel()
        m.target = "project:orbit-saas-launch"
        m.language = "en"
        m.title = "Orbit weekly with the client"
        m.context = "Goal: agree the pilot plan and the export release date.\nParticipants: Emily Clark, David Kim.\nOpen questions: who tests the pilot, the test accounts.\nWhere to look: kickoff notes, export spec."
        StartCallWindow.show(delegate: AppDelegate(), prepared: m)
        ShotDemoState.settle(after: 2.0) { [self] in
            if let w = StartCallWindow.window { capture(w, "start-call-\(theme)"); w.close() }
            next()
        }
    }

    /// Up next (2026-10-27): Start call during a live call plans an upcoming call. The live call is faked by a
    /// status file in the demo folder; the planned call then stays in Up next, so the tips window shows it.
    lazy var planned: StartCallModel = {
        let m = StartCallModel()
        m.target = "project:internal-delivery-playbook"
        m.language = "en"
        m.title = "Team retro"
        m.callDate = StartCallModel.nextFullHour()
        m.context = "Goal: agree two process changes for the next sprint.\nParticipants: Mike Johnson, Sarah Lee.\nOpen questions: release checklist owner."
        return m
    }()

    func planCall(_ theme: String) {
        let st = (CallEngine.shared.statusPath as NSString).deletingLastPathComponent
        try? FileManager.default.createDirectory(atPath: st, withIntermediateDirectories: true)
        let started = ISO8601DateFormatter().string(from: ShotDemo.now.addingTimeInterval(-14 * 60))
        Self.write(["state": "recording", "title": "Orbit weekly with the client", "started_at": started, "pid": Int(getpid())], CallEngine.shared.statusPath)
        CallEngine.shared.callRequest["title"] = "Orbit weekly with the client"
        StartCallWindow.show(delegate: AppDelegate(), prepared: planned)
        ShotDemoState.settle(after: 2.0) { [self] in
            if let w = StartCallWindow.window { capture(w, "plan-call-\(theme)"); w.close() }
            UpNext.shared.save(planned)
            try? FileManager.default.removeItem(atPath: CallEngine.shared.statusPath)
            next()
        }
    }

    /// Home on demo calendars: two calls at the same time (one skipped, one joined), Up next, recent calls.
    func home(_ theme: String) {
        let now = ShotDemo.now
        let hour = StartCallModel.nextFullHour()
        func ev(_ id: String, _ t: String, _ s: Date, _ mins: Double, _ acc: String, _ cal: String, _ c: NSColor, _ rec: Bool, _ who: [String]) -> CalendarService.CalEvent {
            .init(id: id, seriesKey: rec ? "cal:" + id : "title:" + StartCallModel.slugify(t), title: t, start: s, end: s.addingTimeInterval(mins * 60),
                  calendar: cal, account: acc, color: c, attendees: who, link: nil, recurring: rec)
        }
        let evs = [ev("e1", "Northwind all-hands", now.addingTimeInterval(-10 * 60), 40, "mike@northwind.example", "Northwind", .systemPurple, true, []),
                   ev("e2", "Orbit weekly with the client", now.addingTimeInterval(5 * 60), 30, "mike.johnson@gmail.example", "Work", .systemBlue, true, ["Emily Clark", "David Kim"]),
                   ev("e3", "Team retro", hour, 45, "mike@northwind.example", "Northwind", .systemPurple, false, ["Sarah Lee"]),
                   ev("e4", "Orbit pilot review", Calendar.current.date(byAdding: .day, value: 1, to: hour) ?? hour, 30, "mike.johnson@gmail.example", "Work", .systemBlue, true, ["Emily Clark"])]
        CalendarService.shared.useDemo(evs)
        planned.calEventID = "e3"
        UpNext.shared.save(planned)
        CallHistory.shared.scanSync()
        if let r = CallHistory.shared.visible.first { CallHistory.shared.setNotion(file: r.file, url: "https://www.notion.so/demo") }
        HomeNav.shared.path = []      // 0.8.7.1: the pictures of Home showed the series left open by an earlier step
        HomeWindow.show(delegate: AppDelegate())
        ShotDemoState.settle(after: 2.0) { [self] in
            if let w = HomeWindow.window { w.setContentSize(NSSize(width: 820, height: 1080)) }
            ShotDemoState.settle(after: 0.6) { [self] in
                if let w = HomeWindow.window { capture(w, "home-\(theme)"); w.setContentSize(NSSize(width: 1200, height: 800)) }
                // The wide Home (the week next to the calls): the first picture on the site.
                ShotDemoState.settle(after: 0.8) { [self] in
                    if let w = HomeWindow.window { capture(w, "home-wide-\(theme)"); w.close(); HomeWindow.window = nil }
                    prepare(theme, evs[1])
                }
            }
        }
    }

    /// Prepare from Home: the form that asks for the project and what matters on the call.
    func prepare(_ theme: String, _ e: CalendarService.CalEvent) {
        let m = StartCallModel()
        m.applyEvent(e)
        m.target = "project:orbit-saas-launch"
        let f = DateFormatter(); f.dateFormat = "d MMM"
        m.appliedFrom = "Set up like the last \u{201C}\(e.title)\u{201D} call (\(f.string(from: ShotDemo.now.addingTimeInterval(-7 * 86400)))): correct what changed."
        m.context = "Goal: agree the pilot plan and the export release date.\nParticipants: Emily Clark, David Kim\nOpen questions: who tests the pilot, the test accounts.\nWhere to look: kickoff notes, export spec."
        StartCallWindow.show(delegate: AppDelegate(), prepared: m, mode: .prepare)     // Pacenote 0.8: the same form
        ShotDemoState.settle(after: 1.6) { [self] in
            if let w = StartCallWindow.window { capture(w, "prepare-\(theme)"); w.close() }
            next()
        }
    }

    var demoCall: CallHistory.Record? { CallHistory.shared.visible.first { $0.title.hasPrefix("Orbit weekly") } }
    nonisolated static func day() -> String { let f = DateFormatter(); f.dateFormat = "yyyy-MM-dd"; return f.string(from: ShotDemo.now) }

    /// Opens a window and captures the key window after it settles.
    func window(_ name: String, open: () -> Void) {
        let before = Set(NSApp.windows.filter { $0.isVisible }.map { ObjectIdentifier($0) })
        open()
        ShotDemoState.settle(after: 1.6) { [self] in
            // The window that has just appeared (the key window is not reliable while shots run).
            let w = NSApp.windows.last { $0.isVisible && !before.contains(ObjectIdentifier($0)) } ?? NSApp.keyWindow
            if let w = w { capture(w, name); w.close() } else { log("no window for " + name) }
            next()
        }
    }

    func howItWorks(_ theme: String) {
        HowItWorksWindow.show()
        ShotDemoState.settle(after: 1.2) { [self] in
            if let w = HowItWorksWindow.window { capture(w, "how-it-works-\(theme)"); w.close() }
            next()
        }
    }

    func settings(_ tab: String, _ theme: String) {
        SettingsWindow.show(tab: tab)
        ShotDemoState.settle(after: 1.6) { [self] in
            if let w = SettingsWindow.window { capture(w, "settings-\(tab)-\(theme)") }
            if tab == "projects" { SettingsWindow.window?.close() }
            next()
        }
    }

    /// 0.24 (R1): Home in the states of the boards HM, HS and HB, once per style and mode (English only).
    /// Files: home024-<state>-<style>-<mode>.png; the main state also narrow (home024-narrow-...).
    func home024(_ theme: String) {
        _ = PNFonts.once
        for st in PNStyle.allCases {
            let t = st.rawValue + "-" + theme
            steps.append { [unowned self] in PNThemeModel.shared.style = st; self.next(after: 0.6) }
            for s in ["", "empty", "nocal", "first", "banners", "pill", "coming"] {
                steps.append { [unowned self] in HomeView.shotState = s; self.homeR1(t, state: s.isEmpty ? "main" : s, narrow: s.isEmpty) }
            }
        }
        steps.append { [unowned self] in HomeView.shotState = ""; PNThemeModel.shared.style = PNStyle.buildDefault; self.next() }
    }

    /// The Day screen (style Daybook) on a full demo week: the next call, two calls at the same time, a recorded call,
    /// a free day and the narrow window. Files: day-<state>-<theme>.png.
    func dayShots(_ theme: String) {
        let orbit = "Orbit SaaS Launch", play = "Internal Delivery Playbook", cal = Calendar.current
        let monday = cal.date(byAdding: .day, value: -2, to: cal.startOfDay(for: ShotDemo.now)) ?? ShotDemo.now     // the frozen day is a Wednesday
        func ev(_ id: String, _ t: String, _ day: Int, _ h: Double, _ mins: Double, _ project: String, _ who: [String]) -> CalendarService.CalEvent {
            let s = monday.addingTimeInterval(Double(day) * 86400 + h * 3600)
            return .init(id: id, seriesKey: "title:" + StartCallModel.slugify(t), title: t, start: s, end: s.addingTimeInterval(mins * 60),
                         calendar: project.isEmpty ? "Work" : project, account: "mike@northwind.example", color: .systemBlue, attendees: who, link: nil, recurring: false)
        }
        let evs = [ev("m1", "Team sync", 0, 9, 30, play, ["Emily Ross"]), ev("m2", "Orbit pilot planning", 0, 11, 60, orbit, ["Emily Clark"]),
                   ev("m3", "Hiring call", 0, 15, 45, "", ["David Kim"]),
                   ev("t1", "Team sync", 1, 9, 30, play, ["Emily Ross"]), ev("t2", "Design review", 1, 13, 60, orbit, ["David Kim"]),
                   ev("t3", "Release checklist review", 1, 15.5, 25, play, ["Sarah Lee"]),
                   ev("w1", "Team sync", 2, 9, 25, play, ["Emily Ross"]),
                   ev("w2", "Orbit weekly with the client", 2, 10, 20, orbit, ["Emily Clark", "David Kim"]),
                   ev("w3", "Orbit weekly with the client", 2, 11, 60, orbit, ["Emily Clark", "David Kim", "Sarah Lee"]),
                   ev("w4", "Hiring call", 2, 12.5, 30, "", ["Chris Hall"]),
                   ev("w5", "Roadmap session", 2, 14, 60, play, ["Sarah Lee", "Emily Ross"]),
                   ev("w6", "Orbit support call", 2, 14.5, 30, orbit, ["Emily Clark"]),
                   ev("w7", "1:1 with Emily", 2, 16.5, 30, play, ["Emily Ross"]),
                   ev("h1", "Team sync", 3, 9, 30, play, ["Emily Ross"]), ev("h2", "Pilot scoping", 3, 15, 60, orbit, ["Emily Clark"])]
        let only = ProcessInfo.processInfo.environment["LT_SHOTS_DAY"]      // =team: only the team's pictures, light
        if only != nil, theme.hasPrefix("dark") { return }
        func shot(_ name: String, _ w: CGFloat, _ h: CGFloat, _ set: @escaping () -> Void) {
            if let only, !name.hasPrefix(only) { return }
            steps.append { [unowned self] in
                set()
                HomeWindow.window?.setContentSize(NSSize(width: w, height: h))
                ShotDemoState.settle(after: 1.2) { [self] in
                    if let win = HomeWindow.window { capture(win.attachedSheet ?? win, "day-\(name)-\(theme)") }
                    next()
                }
            }
        }
        steps.append { [unowned self] in
            _ = PNFonts.once
            PNThemeModel.shared.style = .daybook
            HomeView.shotState = ""
            CalendarService.shared.useDemo(evs)
            CallHistory.shared.scanSync()
            HomeNav.shared.path = []
            DayModel.shared.today()
            HomeWindow.window?.close(); HomeWindow.window = nil
            HomeWindow.show(delegate: AppDelegate())
            self.next(after: 1.6)
        }
        // LT_SHOTS_ONLY=day-lists: Tasks, Statistics and a series alone, one picture of each
        let part = ProcessInfo.processInfo.environment["LT_SHOTS_ONLY"] ?? ""
        if part == "day-lists" || part == "day-tabs" {
            dayListShots(shot, only: part == "day-tabs" ? ["tasks-decisions", "tasks-risks"] : ["tasks", "stats", "series"])
            steps.append { [unowned self] in
                HomeNav.shared.path = []; HomeWindow.window?.close(); HomeWindow.window = nil
                PNThemeModel.shared.style = PNStyle.buildDefault
                self.next()
            }
            return
        }
        shot("next", 1280, 860) {}
        shot("overlap", 1280, 860) { DayModel.shared.selected = "w5" }
        shot("recorded", 1280, 860) { DayModel.shared.selected = "w2" }
        shot("missed", 1280, 860) { DayModel.shared.selected = "w1" }
        shot("narrow", 820, 860) { DayModel.shared.selected = nil }
        shot("friday", 1280, 860) { DayModel.shared.open(monday.addingTimeInterval(4 * 86400)) }
        shot("calls", 1280, 860) { DayModel.shared.today(); HomeNav.shared.path = [.pastCalls] }
        DayTeamShots.add(shot)
        // the preparation in the main window: Quick next to the day, Expert part by part
        func draft(_ mode: SheetMode, _ step: Int, much: Bool = false) {
            SheetShots.active = true                    // the pictures never start the sidecar
            let m = StartCallModel()
            m.applyEvent(evs.first { $0.id == "w3" } ?? evs[0])
            let d = SheetDraft(model: m)
            d.mode = mode; d.step = step
            if let p = m.registry.projects.first(where: { $0.name == orbit }) { d.daySetProject("project:" + p.slug) }
            d.pickPreset("sales_intro")
            func src(_ type: String, _ title: String, _ access: String = "ok", fix: String? = nil, tokens: Int = 900) -> DraftSource {
                DraftSource(type: type, title: title, access: access, reason: access == "ok" ? nil : "No access with the connected Google account", fix: fix, tokens: tokens)
            }
            d.sources = [src("folder", "Orbit folder", tokens: much ? 190_000 : 12_000), src("gdoc", "Export plan", "denied", fix: "connect_google"),
                         src("web", "northwind.example"), src("text", "Email from Monday", tokens: 300)]
            d.candidates = [src("folder_file", "Pilot scope draft.md"), src("folder_file", "Security questionnaire.md")]
            d.candidates[0].why = ["changed yesterday"]; d.candidates[1].why = ["same client"]
            DayPrep.shared.show(d)
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) { d.checking = false }     // the check does not run here
        }
        shot("prep-quick", 1280, 860) { draft(.quick, 1) }
        shot("prep-meeting", 1280, 1000) { draft(.expert, 1) }
        shot("prep-sources", 1280, 860) { draft(.expert, 3, much: true) }
        shot("prep-sections", 1280, 1100) { draft(.expert, 2) }
        shot("prep-narrow", 820, 860) { draft(.expert, 1) }
        steps.append { [unowned self] in
            if let m = DayPrep.shared.draft?.model { DayPrep.shared.close(m) }
            SheetShots.active = false
            self.next()
        }
        // a past call: the notes, the conversation and the recording
        var kept: (file: String, talk: Data?, notes: Data?)?
        steps.append { [unowned self] in
            guard let f = self.demoCall?.file else { self.next(); return }
            let fm = FileManager.default
            kept = (f, fm.contents(atPath: f), fm.contents(atPath: CallNotes.path(f)))
            Self.writeDemoNotes(f); Self.r2Demo(f); Self.writeDemoRecording(f)
            HomeNav.shared.path = []
            self.next(after: 0.4)
        }
        func page(_ tab: String) {
            CallPageView.shotTab = tab
            HomeNav.shared.path = []
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.2) { if let f = kept?.file { HomeNav.shared.path = [.call(f)] } }
        }
        // the page is on screen: its places are switched as a click does, without a new page
        func place(_ tab: String) { NotificationCenter.default.post(name: .pnShotTab, object: tab) }
        shot("page", 1280, 860) { page("summary") }
        // PB-379: the three-dot menu open (drawn inside the window: a panel is not part of the window's picture)
        shot("page-menu", 1280, 860) { place("summary"); DispatchQueue.main.asyncAfter(deadline: .now() + 0.7) { NotificationCenter.default.post(name: .pnShotMenu, object: "call-more") } }
        shot("page-followup", 1280, 860) { place("followup") }
        shot("page-details", 1280, 860) { place("details") }
        shot("page-discussed", 1280, 860) { place("discussed") }
        shot("page-risks", 1280, 860) { place("risks") }
        shot("page-narrow", 820, 860) { place("summary") }
        shot("page-narrow-talk", 820, 860) { place("transcript") }
        DayTeamShots.addOwn(shot) { page("summary") }
        shot("page-again", 1280, 860) { page("discussed") }        // opened again: the conversation and the player are there at once
        steps.append { [unowned self] in
            if let k = kept {
                try? FileManager.default.removeItem(atPath: RecordingFiles.metaPath(transcript: k.file))
                try? k.talk?.write(to: URL(fileURLWithPath: k.file))
                if let n = k.notes { try? n.write(to: URL(fileURLWithPath: CallNotes.path(k.file))) } else { try? FileManager.default.removeItem(atPath: CallNotes.path(k.file)) }
            }
            CallPageView.shotTab = nil
            HomeNav.shared.path = []
            self.next()
        }
        dayListShots(shot)
        steps.append { [unowned self] in
            HomeNav.shared.path = []
            HomeWindow.window?.close(); HomeWindow.window = nil
            PNThemeModel.shared.style = PNStyle.buildDefault
            self.next()
        }
    }

    /// Daybook: Tasks on the demo mirror, Statistics and a series. The PM's own filters come back at the end.
    private func dayListShots(_ take: (String, CGFloat, CGFloat, @escaping () -> Void) -> Void, only: Set<String> = []) {
        func shot(_ name: String, _ w: CGFloat, _ h: CGFloat, _ set: @escaping () -> Void) {
            if only.isEmpty || only.contains(name) { take(name, w, h, set) }
        }
        let ud = UserDefaults.standard
        let texts = ["trackerTab", "trackerWS", "trackerProject", "trackerCall", "trackerOwner", "trackerStatus", "statsPeriod", "statsScope2", "statsSales"]
        let keep = texts.map { ($0, ud.object(forKey: $0)) }
        func tasks(_ tab: String, _ owner: String = "anyone") {
            for k in ["trackerWS", "trackerProject", "trackerCall"] { ud.set("", forKey: k) }
            ud.set(tab, forKey: "trackerTab"); ud.set(owner, forKey: "trackerOwner"); ud.set("open", forKey: "trackerStatus")
            HomeNav.shared.path = [.tracker]
        }
        func stats(_ day: Date?) {
            ud.set("week", forKey: "statsPeriod"); ud.set("", forKey: "statsScope2"); ud.set(false, forKey: "statsSales")
            StatsScreen.shotDay = day
            HomeNav.shared.path = [.pastCalls, .stats]
            NotificationCenter.default.post(name: StatsScreen.shotNote, object: nil)
        }
        steps.append { [unowned self] in
            Self.writeDemoMirror(); TrackerModel.shotNotion = true; TrackerModel.shared.reload()
            AIStatusModel.shot = (.ok, [.init(id: "claude", name: "Claude", jobs: "", status: "OK", usage: "62% used", state: "ok")], [])
            AIStatusModel.shared.refresh(force: true)
            self.next(after: 1)
        }
        shot("tasks", 1280, 860) { tasks("tasks") }
        shot("tasks-decisions", 1280, 860) { tasks("decisions") }
        shot("tasks-risks", 1280, 860) { tasks("risks") }
        shot("tasks-narrow", 820, 860) { tasks("tasks") }
        shot("stats", 1280, 860) { stats(nil) }
        shot("stats-day", 1280, 860) { stats(Self.busyDay()) }
        shot("stats-narrow", 820, 860) { stats(nil) }
        shot("series", 1280, 1000) { [unowned self] in if let r = demoCall { HomeNav.shared.path = [.series(r.file)] } }
        shot("series-narrow", 820, 1000) {}
        steps.append { [unowned self] in
            Self.removeDemoMirror(); TrackerModel.shotNotion = false; StatsScreen.shotDay = nil
            for (k, v) in keep { if let v { ud.set(v, forKey: k) } else { ud.removeObject(forKey: k) } }
            self.next()
        }
    }

    /// Daybook: Settings pane by pane (as it opens, then with Advanced open), the narrow window, a project's page, the
    /// steps of New project and first run. Files: dayset-<screen>-<theme>.png. The Advanced flags are put back after.
    func daySettingsShots(_ theme: String) {
        let panes = ["general", "ai", "projects", "recording", "transcription", "sheet", "integrations", "account", "components"]
        let keys = panes.map { SettingsSearch.advancedKey($0) }
        let saved = keys.map { UserDefaults.standard.string(forKey: $0) }
        let model = SettingsWindow.model, registry = model.registry, look = model.config.appearanceStyle
        let only = ProcessInfo.processInfo.environment["LT_SHOTS_DAY"]?.split(separator: ",").map(String.init)      // =first,recording: only those
        func shot(_ name: String, _ window: @escaping () -> NSWindow?, _ size: NSSize?, _ set: @escaping () -> Void) {
            if let only, !only.contains(where: { name.hasPrefix($0) }) { return }
            steps.append { [unowned self] in
                set()
                if let size { window()?.setContentSize(size) }
                ShotDemoState.settle(after: 1.3) { [self] in
                    if let w = window() { capture(w, "dayset-\(name)-\(theme)") }
                    next()
                }
            }
        }
        let settings: () -> NSWindow? = { SettingsWindow.window }
        steps.append { [unowned self] in
            _ = PNFonts.once
            PNThemeModel.shared.style = .daybook
            model.config.appearanceStyle = PNStyle.daybook.rawValue
            for k in keys { UserDefaults.standard.set("0", forKey: k) }
            SettingsWindow.show(tab: "general")
            self.next(after: 1)
        }
        for p in panes { shot(p, settings, NSSize(width: 1000, height: 760)) { SettingsWindow.show(tab: p) } }
        for p in ["general", "ai", "recording"] {
            shot(p + "-more", settings, NSSize(width: 1000, height: 1500)) {
                UserDefaults.standard.set("1", forKey: SettingsSearch.advancedKey(p)); SettingsWindow.show(tab: p)
            }
        }
        shot("narrow", settings, NSSize(width: 900, height: 600)) {
            UserDefaults.standard.set("0", forKey: SettingsSearch.advancedKey("general")); SettingsWindow.show(tab: "general")
        }
        shot("search", settings, NSSize(width: 1000, height: 760)) { model.search = "notion" }
        shot("project", settings, NSSize(width: 1000, height: 1100)) {
            model.search = ""; SettingsWindow.show(tab: "projects")
            model.projectDetail = model.registry.projects.first { $0.name.hasPrefix("Orbit") }?.slug
        }
        var wizard: NSWindow?
        for st in [ProjectWizardCore.Step.name, .folder, .card, .sources] {
            shot("wizard-\(st)", { wizard }, nil) {
                SettingsWindow.window?.orderOut(nil); wizard?.close()
                let m = ProjectWizardModel(settings: model)
                m.name = "Orbit SaaS Launch"; m.step = st
                m.about = "A pilot of the export for five users"; m.client = "Northwind Studio"
                m.language = "en+uk+es"; m.clientLanguage = "de"
                let w = NSWindow(contentViewController: NSHostingController(rootView: Localized { ProjectWizardView(model: m, done: { _ in }) }))
                w.isReleasedWhenClosed = false; w.title = L("wiz.title")
                wizard = w; w.center(); w.makeKeyAndOrderFront(nil)
            }
        }
        steps.append { [unowned self] in wizard?.close(); wizard = nil; self.next() }
        for st in OnboardingModel.Step.allCases {
            shot("first-\(st)", { OnboardingWindow.window }, nil) { OnboardingWindow.show(); OnboardingWindow.model.step = st }
        }
        let first = OnboardingWindow.model, given = (first.micState, first.sysAudio, first.screen)
        for end in [false, true] {      // with the buttons: the top of the step and its end
            shot("first-permissions-off" + (end ? "-end" : ""), { OnboardingWindow.window }, nil) {
                OnboardingWindow.show(); first.step = .permissions; first.micState = .denied; first.sysAudio = false; first.screen = false
                guard end else { return }
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.7) {
                    func list(_ v: NSView) -> NSScrollView? { (v as? NSScrollView) ?? v.subviews.lazy.compactMap(list).first }
                    guard let s = OnboardingWindow.window?.contentView.flatMap(list), let d = s.documentView else { return }
                    s.contentView.scroll(to: NSPoint(x: 0, y: d.isFlipped ? max(0, d.frame.height - s.contentView.bounds.height) : 0))
                    s.reflectScrolledClipView(s.contentView)
                }
            }
        }
        steps.append { [unowned self] in (first.micState, first.sysAudio, first.screen) = given; self.next() }
        steps.append { [unowned self] in
            OnboardingWindow.window?.close(); SettingsWindow.window?.close()
            for (k, v) in zip(keys, saved) { if let v { UserDefaults.standard.set(v, forKey: k) } else { UserDefaults.standard.removeObject(forKey: k) } }
            model.registry = registry; model.config.appearanceStyle = look
            PNThemeModel.shared.style = PNStyle.buildDefault; self.next()
        }
    }

    /// 0.25 (R2): the past and the upcoming call page by the boards CP, CT, UP, UT, SL, once per style and mode (English).
    /// Files: r2-past-<tab>-<style>-<mode>.png and r2-up-<tab>-<style>-<mode>.png, 1280 pt wide like the boards.
    func r2(_ theme: String, uk: Bool = false) {
        _ = PNFonts.once
        steps.append { [unowned self] in
            if let r = self.demoCall { Self.writeDemoNotes(r.file); Self.r2Demo(r.file) }
            self.next(after: 0.2)
        }
        for st in PNStyle.allCases {
            let tt = st.rawValue + "-" + theme
            steps.append { [unowned self] in PNThemeModel.shared.style = st; self.next(after: 0.6) }
            for tab in ["summary", "discussed", "decisions", "tasks", "risks", "followup", "transcript", "sales", "analysis", "none"] {
                steps.append { [unowned self] in self.r2Past(tab, tt) }
            }
            for tab in ["setup", "sheet", "tasks", "earlier"] {
                steps.append { [unowned self] in self.r2Up(tab, tt) }
            }
            // 0.25 (R2 tail): the narrow window (820 pt, one column) and, with LT_R2_UK=1, the Ukrainian run
            for tab in ["summary", "discussed", "tasks"] { steps.append { [unowned self] in self.r2Past(tab, tt, width: 820, prefix: "r2n") } }
            for tab in ["setup", "sheet"] { steps.append { [unowned self] in self.r2Up(tab, tt, width: 820, prefix: "r2n") } }
        }
        steps.append { [unowned self] in PNThemeModel.shared.style = PNStyle.buildDefault; self.next() }
    }

    /// 0.25 (R5): every Settings pane with Advanced closed (960 x 660, as it opens) and open (a tall window, the whole pane),
    /// once per style and mode in English; Ukrainian: Roadbook light only (the Cyrillic fallback). Files: r5-<pane>-<adv|top>-<style>-<mode>.png.
    /// The Advanced flags are the app's own UserDefaults: saved before and put back after.
    func r5(_ theme: String, uk: Bool = false) {
        _ = PNFonts.once
        let all = ["account", "general", "ai", "projects", "integrations", "recording", "transcription", "sheet"]
        let only = (ProcessInfo.processInfo.environment["LT_R5_PANES"] ?? "").split(separator: ",").map(String.init)
        let panes = only.isEmpty ? all : all.filter { only.contains($0) }      // LT_R5_PANES=ai,general: a re-check
        let keys = panes.map { SettingsSearch.advancedKey($0) }
        let saved = keys.map { UserDefaults.standard.string(forKey: $0) }
        func flags(_ v: String) { for k in keys { UserDefaults.standard.set(v, forKey: k) } }
        for st in PNStyle.allCases where !uk || st == .roadbook {
            let tt = st.rawValue + "-" + theme
            steps.append { [unowned self] in PNThemeModel.shared.style = st; self.next(after: 0.6) }
            for pane in panes {
                for open in [false, true] {
                    steps.append { [unowned self] in
                        flags(open ? "1" : "0")
                        SettingsWindow.show(tab: pane)
                        ShotDemoState.settle(after: 1.4) { [self] in
                            guard let w = SettingsWindow.window else { next(); return }
                            w.setContentSize(NSSize(width: 960, height: open ? 1500 : 660))
                            ShotDemoState.settle(after: 0.9) { [self] in
                                capture(w, "r5-\(pane)-\(open ? "adv" : "top")-\(tt)")
                                w.setContentSize(NSSize(width: 960, height: 660))
                                next()
                            }
                        }
                    }
                }
            }
        }
        steps.append { [unowned self] in
            SettingsWindow.window?.close()
            for (k, v) in zip(keys, saved) { if let v = v { UserDefaults.standard.set(v, forKey: k) } else { UserDefaults.standard.removeObject(forKey: k) } }
            PNThemeModel.shared.style = PNStyle.buildDefault; self.next()
        }
    }

    /// 0.25 (R4): Tracker on its three tabs and All past calls, once per style and mode (English), 1280 pt wide.
    func r4(_ theme: String) {
        _ = PNFonts.once
        // The shots clear the Tracker filters (a real project name must not show); the user's own filters come back at the end.
        let keep = ["trackerTab", "trackerWS", "trackerProject", "trackerCall", "trackerOwner", "trackerStatus"].map { ($0, UserDefaults.standard.object(forKey: $0)) }
        steps.append { [unowned self] in if let r = self.demoCall { Self.writeDemoNotes(r.file) }; self.next(after: 0.2) }
        for st in PNStyle.allCases {
            let tt = st.rawValue + "-" + theme
            steps.append { [unowned self] in PNThemeModel.shared.style = st; self.next(after: 0.6) }
            // Local first (only what the register keeps on this Mac), then with Notion connected on the demo mirror.
            for (tab, notion) in [("tasks", false), ("decisions", false), ("tasks", true), ("decisions", true), ("risks", true)] {
                steps.append { [unowned self] in
                    if notion { Self.writeDemoMirror() } else { Self.removeDemoMirror() }
                    TrackerModel.shotNotion = notion
                    TrackerModel.shared.reload()      // the open Tracker keeps its view: read the mirror again
                    UserDefaults.standard.set(tab, forKey: "trackerTab")
                    UserDefaults.standard.set("anyone", forKey: "trackerOwner"); UserDefaults.standard.set("all", forKey: "trackerStatus")
                    for k in ["trackerWS", "trackerProject", "trackerCall"] { UserDefaults.standard.set("", forKey: k) }
                    self.r4Route(.tracker, "r4-tracker-\(notion ? "" : "local-")\(tab)-\(tt)")
                }
            }
            steps.append { [unowned self] in Self.removeDemoMirror(); TrackerModel.shotNotion = false; self.next() }
            steps.append { [unowned self] in self.r4Route(.pastCalls, "r4-past-\(tt)") }
            steps.append { [unowned self] in
                if let r = self.demoCall { self.r4Route(.series(r.file), "r4-series-\(tt)") } else { self.next() }
            }
        }
        steps.append { [unowned self] in
            PNThemeModel.shared.style = PNStyle.buildDefault
            for (k, v) in keep { if let v { UserDefaults.standard.set(v, forKey: k) } else { UserDefaults.standard.removeObject(forKey: k) } }
            self.next()
        }
    }

    /// 0.25 (R4, board ST): Statistics on this week, on a selected day and on this month, once per style and mode
    /// (English; Ukrainian in light only), 1280 pt wide, and one narrow picture. The AI status is a demo one.
    func st(_ theme: String, uk: Bool) {
        _ = PNFonts.once
        let keep = ["statsPeriod", "statsScope2", "statsSales"].map { ($0, UserDefaults.standard.object(forKey: $0)) }
        steps.append { [unowned self] in
            AIStatusModel.shot = (.ok, [.init(id: "claude", name: "Claude", jobs: "", status: "OK", usage: "62% used", state: "ok"),
                                        .init(id: "codex", name: "ChatGPT", jobs: "", status: "OK", usage: "18% used", state: "ok")], [])
            AIStatusModel.shared.refresh(force: true)
            self.next(after: 0.2)
        }
        for st in PNStyle.allCases {
            let tt = st.rawValue + "-" + theme       // the capture adds "-uk" itself
            steps.append { [unowned self] in PNThemeModel.shared.style = st; self.next(after: 0.6) }
            for (period, sel) in [("week", false), ("week", true), ("month", false)] {
                if uk && (period != "week" || sel) { continue }
                steps.append { [unowned self] in
                    UserDefaults.standard.set(period, forKey: "statsPeriod"); UserDefaults.standard.set("", forKey: "statsScope2"); UserDefaults.standard.set(false, forKey: "statsSales")
                    StatsScreen.shotDay = sel ? Self.busyDay() : nil
                    NotificationCenter.default.post(name: StatsScreen.shotNote, object: nil)   // the open page keeps its state
                    self.r4Route(.stats, "st-\(period)\(sel ? "-day" : "")-\(tt)")
                }
            }
        }
        if !uk && theme == "dark" {
            steps.append { [unowned self] in
                PNThemeModel.shared.style = .roadbook; StatsScreen.shotDay = nil
                NotificationCenter.default.post(name: StatsScreen.shotNote, object: nil)
                UserDefaults.standard.set("week", forKey: "statsPeriod")
                self.r4Route(.stats, "st-narrow-roadbook-dark", width: 820)
            }
        }
        steps.append { [unowned self] in
            PNThemeModel.shared.style = PNStyle.buildDefault; StatsScreen.shotDay = nil; AIStatusModel.shot = nil
            for (k, v) in keep { if let v { UserDefaults.standard.set(v, forKey: k) } else { UserDefaults.standard.removeObject(forKey: k) } }
            self.next()
        }
    }

    /// The demo day with the most minutes this week (read when the shot is taken, the history is loaded by then).
    static func busyDay() -> Date? {
        let c = CallStats.calendar, ws = CallStats.weekStart()
        let recs = CallHistory.shared.visible.filter { $0.start >= ws }
        return Dictionary(grouping: recs, by: { c.startOfDay(for: $0.start) })
            .max { a, b in a.value.reduce(0) { $0 + ($1.minutes ?? 0) } < b.value.reduce(0) { $0 + ($1.minutes ?? 0) } }?.key
    }

    /// 0.25 (R4): a demo Notion mirror for the Tracker shots, in the layout notion-mirror writes
    /// (`<project>/_notion/{tasks,decisions,risks}/<page>.md` with a YAML header, `<work>/_notion/MIRROR_STATUS.md`).
    /// Demo projects and names only. Written before the Notion shots and removed after them, so no other shot sees it.
    static let demoMirror: [(proj: String, kind: String, id: String, title: String, props: [(String, String)])] = {
        let d = { (n: Int) -> String in let f = DateFormatter(); f.dateFormat = "yyyy-MM-dd"; f.locale = Locale(identifier: "en_US_POSIX"); return f.string(from: ShotDemo.now.addingTimeInterval(Double(n) * 86400)) }
        let o = "Orbit SaaS Launch", pb = "Internal Delivery Playbook", ow = "Orbit weekly with the client", op = "Orbit pilot planning", rc = "Release checklist review"
        return [
            (o, "tasks", "demo-t1", "Prepare the security pack for David", [("Owner", "Mike Johnson"), ("Due date", d(1)), ("Status", "In progress"), ("Meeting", ow)]),
            (o, "tasks", "demo-t2", "Write the pilot feedback form", [("Owner", "Sarah Lee"), ("Due date", d(9)), ("Status", "Not started"), ("Meeting", op)]),
            (pb, "tasks", "demo-t3", "Update the release checklist template", [("Owner", "Mike Johnson"), ("Due date", d(-3)), ("Status", "In progress"), ("Meeting", rc)]),
            (o, "tasks", "demo-t4", "Book QA for the pilot week", [("Owner", "Sarah Lee"), ("Due date", d(-1)), ("Status", "Done"), ("Meeting", op)]),
            (o, "decisions", "demo-d1", "The export screen goes to production on Tuesday", [("Date", d(0)), ("Status", "Accepted"), ("Meeting", ow), ("Stated by", "Emily Clark")]),
            (o, "decisions", "demo-d2", "CSV download and scheduled emails go through a change request", [("Date", d(0)), ("Status", "Accepted"), ("Meeting", ow)]),
            (o, "decisions", "demo-d3", "Move the pilot review to Thursdays", [("Date", d(0)), ("Status", "Proposed"), ("Meeting", ow)]),
            (o, "decisions", "demo-d4", "Pilot starts Monday with 5 users", [("Date", d(-2)), ("Status", "Accepted"), ("Meeting", op)]),
            (o, "decisions", "demo-d5", "Keep the old export for one more release", [("Date", d(-6)), ("Status", "Superseded"), ("Meeting", ow)]),
            (pb, "decisions", "demo-d6", "A release checklist is required for every release", [("Date", d(-1)), ("Status", "Accepted"), ("Meeting", rc)]),
            (pb, "decisions", "demo-d7", "QA signs off before the release notes go out", [("Date", d(-1)), ("Status", "Proposed"), ("Meeting", rc)]),
            (o, "risks", "demo-r1", "If the API release slips, the pilot moves a week", [("Severity", "High"), ("Status", "Open"), ("Meeting", ow), ("Owner", "David Kim")]),
            (o, "risks", "demo-r2", "Test accounts from the client come late", [("Severity", "Medium"), ("Status", "Open"), ("Meeting", ow)]),
            (pb, "risks", "demo-r3", "Only one QA engineer covers the pilot week", [("Severity", "Medium"), ("Status", "Open"), ("Meeting", "Team sync")]),
            (pb, "risks", "demo-r4", "Release notes miss the export changes", [("Severity", "Low"), ("Status", "Open"), ("Meeting", rc)]),
            (o, "risks", "demo-r5", "The security review blocks the January start", [("Severity", "High"), ("Status", "Mitigated"), ("Meeting", op)])]
    }()

    static var demoMirrorRoots: [String] {
        let w = demoRoot + "/work/Northwind Studio"
        return [w + "/Orbit SaaS Launch/_notion", w + "/Internal Delivery Playbook/_notion", demoRoot + "/work/_notion"]
    }

    static func writeDemoMirror() {
        let fm = FileManager.default, w = demoRoot + "/work/Northwind Studio"
        for it in demoMirror {
            let dir = w + "/" + it.proj + "/_notion/" + it.kind
            try? fm.createDirectory(atPath: dir, withIntermediateDirectories: true)
            var y = "---\nnotion_id: \(it.id)\ntitle: \"\(it.title)\"\nurl: https://www.notion.so/demo\nproperties:\n"
            y += "  Project: [\"\(it.proj)\"]\n  Workspace: Northwind Studio\n"
            for (k, v) in it.props { y += "  \(k): \"\(v)\"\n" }
            y += "---\n\n# \(it.title)\n"
            try? y.write(toFile: dir + "/" + it.id + ".md", atomically: true, encoding: .utf8)
        }
        try? fm.createDirectory(atPath: demoRoot + "/work/_notion", withIntermediateDirectories: true)
        let iso = ISO8601DateFormatter()
        try? "# Mirror status\n\n- result: OK\n- last_run_utc: \(iso.string(from: ShotDemo.now.addingTimeInterval(-240)))\n- pages_in_mirror: \(demoMirror.count)\n- mode: demo\n"
            .write(toFile: demoRoot + "/work/_notion/MIRROR_STATUS.md", atomically: true, encoding: .utf8)
    }

    static func removeDemoMirror() {
        for r in demoMirrorRoots { try? FileManager.default.removeItem(atPath: r) }
    }

    func r4Route(_ route: HomeNav.Route, _ name: String, width: CGFloat = 1280) {
        HomeNav.shared.path = []; HomeNav.shared.followUp = nil
        if HomeWindow.window == nil { HomeWindow.show(delegate: AppDelegate()) }
        HomeWindow.window?.setContentSize(NSSize(width: width, height: 1000))
        HomeNav.shared.open(route)
        ShotDemoState.settle(after: 2.4) { [self] in
            if let win = HomeWindow.window { capture(win, name) }
            next()
        }
    }

    /// PB-329: the lead's read-only page of a colleague's call, from a fixed server answer (no request): the Summary
    /// blocks, What was discussed, Decisions, Tasks and Analysis of a call with Meeting notes, and the Summary of older
    /// notes without them (formatted text). Files: pb329-<tab>-<theme>[-uk].png and pb329-old-summary-<theme>[-uk].png.
    func pb329(_ theme: String, uk: Bool) {
        let tt = theme + (uk ? "-uk" : "")
        let notes = """
        # Call notes: Orbit weekly with the client
        **Date and time:** 2026-12-22, 10:00:05 - 10:09:04 (length 9 min)
        **Participants:** ours: Mike Johnson, Sarah Lee; theirs: Emily Clark, David Kim

        ## Meeting notes

        ### TL;DR
        The pilot starts on January 12 with five users from the reporting team; the security checklist is the open item.

        ### Decisions
        - [10:03:10] **Emily Clark**: Start the pilot with the reporting team

        ### Action items
        - [10:05:00] **I**: Send the test account list (due: 2026-12-26)
        - [10:06:20] **Emily Clark**: Share the security checklist (due: 2026-12-29)

        ### Open questions
        - [10:07:00] Who signs off the security review on the client side

        ### Risks
        - [10:08:00] Only one QA engineer covers the pilot week

        ### Questions during the call
        - [10:04:00] What did we promise last week? Answer: the export screen by Tuesday.

        ### Topics
        #### Pilot scope [10:02:00]
        **Outcome:** Five users from the reporting team, staging first.
        - [10:02:30] Emily asked for a CSV download.

        ## Summary
        - The team agreed the pilot scope and the start date.
        - [10:06:00] Mike sends the test accounts before the holidays.

        ## Facts and numbers
        1. 42 hours left in the pilot budget
        """
        let old = """
        # Call notes: Orbit weekly with the client
        **Participants:** Mike Johnson, Emily Clark

        ## Summary
        - [10:01:00] The team agreed the pilot scope.
        - David sends the test accounts by Friday.

        ### Promises
        * **Emily Clark**: send the security checklist [10:06:00]
        """
        func detail(_ body: String) -> TeamCalls.Detail? {
            TeamCalls.detail((try? JSONSerialization.data(withJSONObject: [
                "id": "pb329-call", "owner_id": "u-mike", "title": "Orbit weekly with the client", "duration_s": 539,
                "started_at": "2026-12-22T08:00:05Z", "call_type": "client", "summary": ["body_md": body],
                "analysis": ["tips_shown": 6, "tips_rated_useful": 3, "tips_not_useful": 1, "ask_now_count": 1, "talk_ratio_me": 0.42,
                             "sheet_topics_hit": 3, "sheet_topics_total": 4]] as [String: Any])) ?? Data())
        }
        // the page is closed between shots, so each opens fresh (its tab and notes are the page's own state)
        let close: () -> Void = { [unowned self] in HomeNav.shared.path = []; self.next(after: 0.5) }
        for tab in ["summary", "discussed", "decisions", "tasks", "analysis"] {
            steps.append(close)
            steps.append { [unowned self] in
                TeamCallPage.shotDetail = detail(notes).map { ($0, "Mike Johnson") }
                self.r4Route(.teamCall("pb329-org", "pb329-call", tab), "pb329-\(tab)-\(tt)")
            }
        }
        steps.append(close)
        steps.append { [unowned self] in
            TeamCallPage.shotDetail = detail(old).map { ($0, "Mike Johnson") }
            self.r4Route(.teamCall("pb329-org", "pb329-call", "summary"), "pb329-old-summary-\(tt)")
        }
        steps.append { [unowned self] in TeamCallPage.shotDetail = nil; HomeNav.shared.path = []; self.next() }
    }

    /// PB-330: a lead's tasks and comments, from fixed answers (no request). The lead's page (Summary and Tasks): the
    /// honest label, Add task, Comment on each task with a server id, the lead's own task with a comment. The member's
    /// call page (Summary and Tasks): the lead's task with "Added by Emily", its comment, a declined task folded away.
    /// Files: pb330-lead-<tab>-<theme>[-uk].png and pb330-member-past-<tab>-<theme>[-uk].png. Demo names only.
    func pb330(_ theme: String, uk: Bool) {
        let tt = theme + (uk ? "-uk" : "")
        func item(_ id: String, _ kind: String, _ text: String, task: String? = nil, assignee: String = "", due: String = "",
                  state: String = "active", edit: Bool, decline: Bool) -> [String: Any] {
            ["id": id, "kind": kind, "task_id": task.map { $0 as Any } ?? NSNull(), "text": text, "assignee": assignee, "due_date": due, "status": "open",
             "state": state, "author": ["user_id": "u-emily", "name": "Emily Parker"], "created_at": "2026-12-23T09:00:00Z", "rev": 1,
             "can_edit": edit, "can_decline": decline]
        }
        func list(_ items: [[String: Any]], canAdd: Bool) -> LeadItems.List? {
            LeadItems.list((try? JSONSerialization.data(withJSONObject: ["enabled": true, "can_add": canAdd, "items": items] as [String: Any])) ?? Data(), status: 200)
        }
        let leadList = list([item("li-1", "task", "Book the pilot kickoff with the client", assignee: "Mike Carter", due: "2026-12-30", edit: true, decline: false),
                             item("li-2", "comment", "Please confirm the five users by Friday", task: "t-1", edit: true, decline: false),
                             item("li-3", "comment", "Good, add the owner", task: "li-1", edit: true, decline: false)], canAdd: true)
        let memberList = list([item("li-1", "task", "Book the pilot kickoff with the client", assignee: "Mike Carter", due: "2026-12-30", edit: true, decline: true),
                               item("li-3", "comment", "Good, add the owner", task: "li-1", edit: false, decline: true),
                               item("li-4", "task", "Draft the pilot budget", state: "declined", edit: true, decline: true)], canAdd: false)
        let notes = """
        # Call notes: Orbit weekly with the client
        **Participants:** ours: Mike Carter; theirs: Emily Clark

        ## Meeting notes

        ### TL;DR
        The pilot starts on January 12 with five users.

        ### Action items
        - [10:05:00] **I**: Send the test account list (due: 2026-12-26)
        """
        let detail = TeamCalls.detail((try? JSONSerialization.data(withJSONObject: [
            "id": "pb330-call", "owner_id": "u-mike", "title": "Orbit weekly with the client", "duration_s": 539,
            "started_at": "2026-12-22T08:00:05Z", "call_type": "client", "summary": ["body_md": notes],
            "tasks": [["id": "t-1", "text": "Send the test account list", "assignee": "Mike Carter", "due_date": "2026-12-26", "status": "open"],
                      ["id": "t-2", "text": "Share the security checklist", "assignee": "Emily Clark", "status": "open"]]] as [String: Any])) ?? Data())
        let close: () -> Void = { [unowned self] in HomeNav.shared.path = []; self.next(after: 0.5) }
        for tab in ["summary", "tasks"] {
            steps.append(close)
            steps.append { [unowned self] in
                LeadItemsStore.shot = leadList.map { ["pb330-call": $0] }
                TeamCallPage.shotDetail = detail.map { ($0, "Mike Carter") }
                self.r4Route(.teamCall("pb330-org", "pb330-call", tab), "pb330-lead-\(tab)-\(tt)")
            }
        }
        steps.append { [unowned self] in
            TeamCallPage.shotDetail = nil; HomeNav.shared.path = []
            if let r = self.demoCall { Self.writeDemoNotes(r.file); Self.r2Demo(r.file) }
            LeadItemsStore.shot = memberList.map { ["pb330-member": $0] }
            LeadItemsStore.shotMemberCall = "pb330-member"
            self.next(after: 0.3)
        }
        for tab in ["summary", "tasks"] { steps.append { [unowned self] in self.r2Past(tab, theme, prefix: "pb330-member") } }
        steps.append { [unowned self] in
            LeadItemsStore.shot = nil; LeadItemsStore.shotMemberCall = nil; HomeNav.shared.path = []; self.next()
        }
    }

    static func r2Stem(_ f: String) -> String { f.hasSuffix(".md") ? String(f.dropLast(3)) : f }

    /// A demo follow-up draft (no AI in shot mode) and the Sales picture written only for the Sales shot. Demo names only.
    static func r2Demo(_ file: String) {
        let m = FollowUpModel.of(file)
        m.subject = "Orbit weekly, Nov 17: the export screen and the pilot"
        m.body = """
        Hi Emily,

        Thanks for the time today. A short recap so we stay on the same page:

        - The export screen goes to production on Tuesday.
        - The pilot starts on November 10 with five users, once David sends the test accounts by Friday.
        - The CSV download and scheduled emails go through a change request; I will send the options this week.

        One open question on our side: who signs off the change request with you?

        Best,
        Mike
        """
    }

    static let r2Sales: [String: Any] = [
        "method": "bant",
        "criteria": [
            ["criterion": "budget", "what": "", "quote": "", "state": "unknown"],
            ["criterion": "authority", "what": "Emily decides on the pilot; David signs off security. A contract over $50K goes to their CFO.", "quote": "Anything past fifty goes to our CFO. (David Kim, 10:22)", "state": "known"],
            ["criterion": "need", "what": "Reporting takes two people a full day each week; they want it under an hour.", "quote": "Mondays are just gone for two of my people. (Emily Clark, 10:08)", "state": "known"],
            ["criterion": "timeline", "what": "A pilot in Q1 is likely; the exact start depends on the security review.", "quote": "If security is happy, January works. (Emily Clark, 10:31)", "state": "partial"]
        ],
        "objections": [
            ["what": "We tried a reporting tool in 2024 and nobody used it.", "answer": "the pilot starts with one team and the users in the loop from week one."],
            ["what": "Our data can't leave the US.", "answer": "hosting in the US region; Mike sends the security pack."],
            ["what": "The price looks high for 40 seats.", "answer": ""]
        ],
        "next_step": ["what": "Pilot scoping call with Emily and David", "due": "Thu 19 Nov, 15:00", "owner": "Mike"],
        "scorecard": ["open_questions": 2, "pm_talk_share": 0.38],
        // PB-113 (SX6): the prep's plan and the questions, so the shot shows plan vs fact and the next-call list
        "plan": ["budget", "authority", "timeline"],
        "asks": ["budget": "Is there a budget for this already?", "timeline": "When would you like this to be live?"]
    ]

    /// PB-15 A8: the Analysis tab's run (Regular, 64%), with every level mark, quotes and phrases.
    static let r2Analysis: [String: Any] = [
        "version": 1,
        "runs": [[
            "id": "shot-run-1", "at": "2026-11-17T10:45:00Z", "preset": "regular", "preset_source": "personal",
            "route": "claude", "model": "claude",
            "result": [
                "state": "scored", "score": 64,
                "summary": "A pilot scoping call with Emily: the goal and the decisions were clear, the tasks had no dates.",
                "went_well": ["goal", "decisions"], "next_time": ["tasks", "recap"],
                "criteria": [
                    ["criterion": "goal", "level": 2, "code": "", "explanation": "The goal was said in the first minute.",
                     "evidence": [["quote": "Today I'd like us to agree on the pilot scope", "t": "10:01:12"]], "better": ""],
                    ["criterion": "agenda", "level": "na", "code": "", "explanation": "A short call with one topic.", "evidence": [], "better": ""],
                    ["criterion": "everyone_heard", "level": 1, "code": "", "explanation": "Emily spoke for a third of the call and was asked one question.",
                     "evidence": [["quote": "Emily, does that work for your security team?", "t": "10:22:40"]],
                     "better": "Emily, what would your security team need to see before January?"],
                    ["criterion": "decisions", "level": 2, "code": "", "explanation": "The pilot team and the start month were said out loud.",
                     "evidence": [["quote": "So we start with the reporting team in January", "t": "10:31:05"]], "better": ""],
                    ["criterion": "tasks", "level": 0, "code": "", "explanation": "Mike offered to send the security pack, but no date was given.",
                     "evidence": [], "better": "I'll send the security pack by Thursday."],
                    ["criterion": "open_questions", "level": 1, "code": "", "explanation": "The price question was parked, the owner was not named.",
                     "evidence": [["quote": "Let's come back to the price next week", "t": "10:36:20"]], "better": "Emily, can you check the budget before our next call?"],
                    ["criterion": "recap", "level": "not_observed", "code": "no_evidence", "explanation": "", "evidence": [],
                     "better": "To recap: the reporting team in January, the security pack by Thursday."]
                ]
            ]
        ]]
    ]

    /// One past call shot: the tab, with the Sales picture for "sales" and the notes moved away for "none".
    func r2Past(_ tab: String, _ tt: String, width: CGFloat = 1280, prefix: String = "r2") {
        guard let r = demoCall else { next(); return }
        let fm = FileManager.default
        let sales = CallLayout.sidecar(Self.r2Stem(r.file), ".sales.json")
        let notes = CallNotes.path(r.file), aside = notes + ".r2aside"
        if tab == "sales", let d = try? JSONSerialization.data(withJSONObject: Self.r2Sales, options: [.prettyPrinted]) { try? d.write(to: URL(fileURLWithPath: sales)) }
        let analysis = CallAnalysisRuns.path(transcript: r.file)      // PB-15 A8
        if tab == "analysis", let d = try? JSONSerialization.data(withJSONObject: Self.r2Analysis, options: [.prettyPrinted]) {
            try? fm.createDirectory(atPath: (analysis as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
            try? d.write(to: URL(fileURLWithPath: analysis))
        }
        if tab == "none", fm.fileExists(atPath: notes) { try? fm.moveItem(atPath: notes, toPath: aside) }
        CallPageView.shotTab = tab == "none" ? "summary" : tab
        HomeNav.shared.path = []; HomeNav.shared.followUp = nil
        if HomeWindow.window == nil { HomeWindow.show(delegate: AppDelegate()) }
        HomeWindow.window?.setContentSize(NSSize(width: width, height: width < 1000 ? 1500 : (tab == "transcript" ? 900 : 1100)))
        CallPageWindow.show(file: r.file)
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.7) { NotificationCenter.default.post(name: .pnShotTab, object: tab == "none" ? "summary" : tab) }
        ShotDemoState.settle(after: 2.2) { [self] in
            if let win = HomeWindow.window { capture(win, "\(prefix)-past-\(tab)-\(tt)\(L10n.lang == "uk" ? "-uk" : "")") }
            CallPageView.shotTab = nil
            if tab == "sales" { try? fm.removeItem(atPath: sales) }
            if tab == "analysis" { try? fm.removeItem(atPath: analysis) }
            if tab == "none", fm.fileExists(atPath: aside) { try? fm.moveItem(atPath: aside, toPath: notes) }
            next()
        }
    }

    /// One upcoming call shot (the planned demo call, no Meeting Sheet).
    func r2Up(_ tab: String, _ tt: String, width: CGFloat = 1280, prefix: String = "r2") {
        UpcomingCallPage.shotTab = tab
        HomeNav.shared.path = []; HomeNav.shared.followUp = nil
        if HomeWindow.window == nil { HomeWindow.show(delegate: AppDelegate()) }
        HomeWindow.window?.setContentSize(NSSize(width: width, height: width < 1000 ? 1500 : 1000))
        UpcomingPages.open(planned)
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.7) { NotificationCenter.default.post(name: .pnShotTab, object: tab) }
        ShotDemoState.settle(after: 2.2) { [self] in
            if let win = HomeWindow.window { capture(win, "\(prefix)-up-\(tab)-\(tt)\(L10n.lang == "uk" ? "-uk" : "")") }
            UpcomingCallPage.shotTab = nil
            next()
        }
    }

    /// PB-77: the Volya screens of Task 4 group 1 in this mode (files volya-<screen>-<mode>[-uk].png): Home at 820 and 1200
    /// (home()) and at the window's minimum 680 pt, where the header must keep every action; the menu bar panel before and
    /// during a call; Tracker, All past calls, Statistics, the Team tab and a series. The style goes back afterwards.
    func volyaGroup1(_ theme: String, uk: Bool) {
        let tt = theme + (uk ? "-uk" : "")
        steps.append { [unowned self] in PNThemeModel.shared.style = .volya; self.next(after: 0.6) }
        if !uk {
            steps.append { [unowned self] in HomeView.shotState = ""; self.home("volya-" + tt) }
            steps.append { [unowned self] in self.menuPanel("volya-" + tt, live: false) }
            steps.append { [unowned self] in self.menuPanel("volya-" + tt, live: true) }
            for (r, n) in [(HomeNav.Route.tracker, "tracker"), (.pastCalls, "past"), (.stats, "stats"), (.team, "team")] {
                steps.append { [unowned self] in self.r4Route(r, "volya-\(n)-\(tt)") }
            }
            steps.append { [unowned self] in
                HomeNav.shared.path = []
                if let r = self.demoCall { self.r4Route(.series(r.file), "volya-series-\(tt)") } else { self.next() }
            }
        }
        steps.append { [unowned self] in
            HomeNav.shared.path = []
            if HomeWindow.window == nil { HomeWindow.show(delegate: AppDelegate()) }
            HomeWindow.window?.setContentSize(NSSize(width: 680, height: 900))
            ShotDemoState.settle(after: 1.6) { [self] in
                if let w = HomeWindow.window { capture(w, "volya-home-680-\(tt)"); w.close(); HomeWindow.window = nil }
                next()
            }
        }
        steps.append { [unowned self] in HomeNav.shared.path = []; PNThemeModel.shared.style = PNStyle.buildDefault; self.next() }
    }

    /// PB-163 (design review): the states the gate captures for Missed calls, in both modes and both languages.
    /// Files: pb163-home-1-<style>-<tt> (1 Missed row, short reason), pb163-home-3-<style>-<tt> (3 rows, a reason at the
    /// 160-character cap), pb163-narrow-<style>-<tt> (820 pt: the long title and the hero line), pb163-past-<style>-<tt>
    /// (All past calls with the Missed section head), pb163-menubar-short/long-<style>-<tt> (the menu bar panel: Up next
    /// with the prep failure reason, short and at the cap), for the default style, Broadsheet (its own hero line) and Volya (narrow at its 680 pt minimum).
    /// The next call has a title no demo record has, so no demo preparation is attached to it.
    /// PB-278: Home with no label (Prod) and with the variant file's "Dev" label, wide and at the Volya style's minimum
    /// 680 pt, for design review. Files: pb278-home-<prod|dev>-<theme>.png and pb278-home-dev-680-<theme>.png.
    func pb278(_ theme: String) {
        _ = PNFonts.once
        let devText = "Dev"
        // Prod opens in the default style (Broadsheet); Dev opened in Volya until 24.12 (now Daybook, variants/volya.json defaultStyle); these shots keep Volya, the style PB-278 was reviewed in, so each is drawn in its own
        for (name, text, width, style) in [("prod", "", CGFloat(1280), PNStyle.buildDefault), ("dev", devText, 1280, PNStyle.volya),
                                           ("dev-680", devText, 680, PNStyle.volya), ("dev-broadsheet", devText, 1280, PNStyle.buildDefault)] {
            steps.append { [unowned self] in
                PNThemeModel.shared.style = style; VariantBadgeText.shotOverride = text
                self.next(after: 0.6)
            }
            steps.append { [unowned self] in self.pb163Home("pb278-home-\(name)-\(theme)", width: width) }
        }
        steps.append { [unowned self] in
            VariantBadgeText.shotOverride = nil; PNThemeModel.shared.style = PNStyle.buildDefault
            HomeWindow.window?.close(); HomeWindow.window = nil; HomeNav.shared.path = []
            self.next()
        }
    }

    func pb163(_ theme: String, uk: Bool) {
        _ = PNFonts.once
        let tt = theme + (uk ? "-uk" : "")
        let short = "OpenAI API: key rejected (401)"
        let long = "OpenAI API: key rejected (401). Check the key in Settings, AI, then press Prepare brief again. Until then the call has "
            + "no brief, and the tips during the call use only the notes of earlier calls in this series."
        var styles = [PNStyle.buildDefault]
        for x in [PNStyle.broadsheet, .volya] where !styles.contains(x) { styles.append(x) }      // Broadsheet has its own hero line
        for st in styles {
            let s = st.rawValue + "-" + tt
            steps.append { [unowned self] in PNThemeModel.shared.style = st; self.next(after: 0.6) }
            steps.append { [unowned self] in Self.pb163Seed(missed: 1, reason: short); self.pb163Home("pb163-home-1-" + s, width: 1280) }
            steps.append { [unowned self] in self.pb163Menu("pb163-menubar-short-" + s) }
            steps.append { [unowned self] in Self.pb163Seed(missed: 3, reason: long); self.pb163Home("pb163-home-3-" + s, width: 1280) }
            steps.append { [unowned self] in self.pb163Menu("pb163-menubar-long-" + s) }
            steps.append { [unowned self] in self.pb163Home("pb163-narrow-" + s, width: st == .volya ? 680 : 820) }
            steps.append { [unowned self] in self.r4Route(.pastCalls, "pb163-past-" + s) }
        }
        steps.append { [unowned self] in
            HomeWindow.window?.close(); HomeWindow.window = nil; HomeNav.shared.path = []
            for m in UpNext.shared.items { UpNext.shared.remove(m) }
            PNThemeModel.shared.style = PNStyle.buildDefault; self.next()
        }
    }

    /// Demo data of pb163(): `missed` calls never started (today and yesterday, ended), the next call with a failed
    /// preparation and its reason, and a later call. Shot mode runs on its own demo folder, so Up next is replaced.
    static func pb163Seed(missed: Int, reason: String) {
        let now = ShotDemo.now
        func ev(_ id: String, _ t: String, _ s: Date, _ mins: Double) -> CalendarService.CalEvent {
            .init(id: id, seriesKey: "cal:" + id, title: t, start: s, end: s.addingTimeInterval(mins * 60), calendar: "Work",
                  account: "mike.johnson@gmail.example", color: .systemBlue, attendees: ["Emily Clark", "David Kim"], link: nil, recurring: true)
        }
        let next = ev("pb163-next", "Vendor sync", now.addingTimeInterval(25 * 60), 30)
        let later = ev("pb163-later", "Team retro", now.addingTimeInterval(3 * 3600), 45)
        CalendarService.shared.useDemo([next, later])
        for m in UpNext.shared.items { UpNext.shared.remove(m) }
        let titles = [("PM stand-up", -3.0), ("Quarterly planning with Emily Clark and David Kim: the export rollout, the pilot accounts and the release checklist", -5.0),
                      ("Design review", -26.0)]
        for (t, h) in titles.prefix(missed) {
            let m = StartCallModel()
            m.target = "project:orbit-saas-launch"; m.language = "en"; m.title = t
            m.callDate = now.addingTimeInterval(h * 3600); m.callEnd = m.callDate.addingTimeInterval(30 * 60)
            UpNext.shared.save(m)
        }
        let f = StartCallModel()
        f.applyEvent(next)
        f.target = "project:orbit-saas-launch"; f.language = "en"
        f.prepFailed = true; f.prepFailReason = UpNext.safeReason(reason)
        UpNext.shared.save(f)
    }

    /// The menu bar panel on the pb163() data, captured as `name`: Up next and Later come from AheadCall.list() through
    /// a copy of the fillPanel mapping (MenuBar.swift is not touched, PB-164), so the shot shows the real rule (the
    /// missed calls are not Up next) and the prep failure reason under the title.
    func pb163Menu(_ name: String) {
        let app = AppDelegate()
        let c = MenuBarPanelController(app: app, button: nil)
        let calls = AheadCall.list().map { a -> MenuBarModel.Call in
            let target = a.model.map { $0.target.isEmpty ? "" : $0.targetName } ?? ""
            let note = [target, a.event?.timeRange ?? ""].filter { !$0.isEmpty }.joined(separator: " · ")
            return MenuBarModel.Call(id: a.id, title: a.title, startsAt: a.start,
                                     state: a.model.map { UpNext.shared.prepState($0) } ?? .none, note: note, ahead: a)
        }
        c.model.next = calls.first
        c.model.later = Array(calls.dropFirst().prefix(2))
        c.model.monthSpend = 12.40
        c.model.monthCap = 100
        keep.append(c); keep.append(app)
        guard let w = c.windowForShots() else { next(); return }
        ShotDemoState.settle(after: 1.0) { [self] in
            c.place()
            capture(w, name)
            w.orderOut(nil)
            next()
        }
    }

    /// Home at `width` on the pb163() data, captured as `name`.
    func pb163Home(_ name: String, width: CGFloat) {
        HomeView.shotState = ""
        CallHistory.shared.scan()
        HomeNav.shared.path = []
        HomeWindow.window?.close(); HomeWindow.window = nil
        HomeWindow.show(delegate: AppDelegate())
        ShotDemoState.settle(after: 1.6) { [self] in
            guard let w = HomeWindow.window else { next(); return }
            w.setContentSize(NSSize(width: width, height: 1100))
            ShotDemoState.settle(after: 0.9) { [self] in
                capture(w, name)
                next()
            }
        }
    }

    /// One picture of Home on the demo day of home(): 1280 pt wide like the boards, and 820 pt for the narrow layout.
    func homeR1(_ theme: String, state: String, narrow: Bool) {
        let now = ShotDemo.now
        let hour = StartCallModel.nextFullHour()
        func ev(_ id: String, _ t: String, _ s: Date, _ mins: Double, _ acc: String, _ cal: String, _ c: NSColor, _ rec: Bool, _ who: [String]) -> CalendarService.CalEvent {
            .init(id: id, seriesKey: rec ? "cal:" + id : "title:" + StartCallModel.slugify(t), title: t, start: s, end: s.addingTimeInterval(mins * 60),
                  calendar: cal, account: acc, color: c, attendees: who, link: nil, recurring: rec)
        }
        let evs = [ev("e1", "Northwind all-hands", now.addingTimeInterval(-10 * 60), 40, "mike@northwind.example", "Northwind", .systemPurple, true, []),
                   ev("e2", "Orbit weekly with the client", now.addingTimeInterval(5 * 60), 30, "mike.johnson@gmail.example", "Work", .systemBlue, true, ["Emily Clark", "David Kim"]),
                   ev("e3", "Team retro", hour, 45, "mike@northwind.example", "Northwind", .systemPurple, false, ["Sarah Lee"]),
                   ev("e4", "Orbit pilot review", Calendar.current.date(byAdding: .day, value: 1, to: hour) ?? hour, 30, "mike.johnson@gmail.example", "Work", .systemBlue, true, ["Emily Clark"])]
        CalendarService.shared.useDemo(evs)
        planned.calEventID = "e3"
        UpNext.shared.save(planned)
        CallHistory.shared.scanSync()
        HomeNav.shared.path = []
        HomeWindow.window?.close(); HomeWindow.window = nil
        HomeWindow.show(delegate: AppDelegate())
        ShotDemoState.settle(after: 1.6) { [self] in
            guard let w = HomeWindow.window else { next(); return }
            w.setContentSize(NSSize(width: 1280, height: 900))
            ShotDemoState.settle(after: 0.9) { [self] in
                capture(w, "home024-\(state)-\(theme)")
                if narrow { w.setContentSize(NSSize(width: 820, height: 1240)) }
                ShotDemoState.settle(after: narrow ? 0.9 : 0.1) { [self] in
                    if narrow { capture(w, "home024-narrow-\(theme)") }
                    w.close(); HomeWindow.window = nil
                    next()
                }
            }
        }
    }

    /// Redesign 0.23.0 (blocks 1-7): Home, Settings, the menu-bar panel and the tips window in its states, once per style.
    /// Files: <screen>-<style>-<mode>.png (Ukrainian: light only, to check the fallback of Barlow for Cyrillic).
    func redesignShots(_ theme: String, uk: Bool = false) {
        // review 18.11: are the bundled faces resolvable by PostScript name in this process?
        _ = PNFonts.once
        log("fonts: " + ["BarlowCondensed-ExtraBold", "Barlow-Regular", "InterTight-Black", "JetBrainsMono-SemiBold",
                         "HankenGrotesk-SemiBold", "Inter-Regular"]
            .map { "\($0)=\(NSFont(name: $0, size: 12) != nil)" }.joined(separator: " "))
        let base = "window.setStatus({state:'recording',title:'Orbit weekly with the client',started_at:new Date(Date.now()-18*60000).toISOString()";
        // The Ukrainian pass hung twice right after Roadbook (18.11, cause not found): it covers Classic and Roadbook only
        // (Roadbook is where Barlow falls back for Cyrillic), so Broadsheet and Volya are skipped there.
        for st in PNStyle.allCases where !(uk && (st == .broadsheet || st == .volya || st == .daybook)) {
            let t = st.rawValue + "-" + theme
            steps.append { [unowned self] in PNThemeModel.shared.style = st; self.next(after: 0.6) }
            steps.append { [unowned self] in HomeView.shotState = ""; self.home(t) }
            steps.append { [unowned self] in self.settings("general", t) }
            steps.append { [unowned self] in SettingsWindow.window?.close(); self.menuPanel(t, live: true) }
            steps.append { [unowned self] in self.tipsExtra(t, js: "LiveTips.setStyle('\(st.rawValue)');" + base + "});", name: "rd-tips-live", size: NSSize(width: 1040, height: 640)) }
            steps.append { [unowned self] in self.tipsExtra(t, js: "LiveTips.setStyle('\(st.rawValue)');" + base + ",tips_paused:'on'});", name: "rd-tips-paused", size: NSSize(width: 560, height: 620)) }
            steps.append { [unowned self] in self.tipsExtra(t, js: "LiveTips.setStyle('\(st.rawValue)');" + base + ",mic:'muted'});", name: "rd-tips-micoff", size: NSSize(width: 560, height: 620)) }
            steps.append { [unowned self] in self.tipsExtra(t, js: "LiveTips.setStyle('\(st.rawValue)');window.setStatus({state:'standby',title:'Orbit weekly with the client'});", name: "rd-tips-ready", size: NSSize(width: 560, height: 620)) }
        }
        steps.append { [unowned self] in PNThemeModel.shared.style = PNStyle.buildDefault; self.next() }
    }

    /// The tips window in a given state and size (Pacenote 0.8: 380, 560, 1000 px, ready, menu, brief).
    /// 0.10.0 co-driver (owner 2026-11-12): the prompter card on a new topic, a question someone else asked that is being
    /// searched ("heard"), and the same question answered in place. Demo names only.
    static let codriverJS: String = {
        let base = """
          const hms = (s) => new Date(Date.now() - s * 1000).toTimeString().slice(0, 8);
          window.addItems([
            {kind:'tip', uid:'cd1', t:hms(70), at:hms(70), level:'info', trigger:'topic_primer', topic:'pilot test accounts',
             gist:'\u{1F4CC} Pilot test accounts: Emily owes the list, due Friday, not sent yet.',
             items:['Kickoff 21 Oct: 5 pilot users, names from the client', 'Our QA covers week one, then their team'],
             phrase:'Emily, can we get the five pilot names by Friday? Then QA starts on Monday.', note:'kickoff notes, 21 Oct'},
            {kind:'tip', uid:'cd2', t:hms(40), at:hms(40), level:'orange', trigger:'question_any', topic:'export date',
             gist:'\u{1F7E0} David asks: When does the export go live?',
             why:'He asked Sarah, who is still checking. The decision of 30 Sep moved the release to Tuesday, after the Monday review.',
             phrase:'Tuesday, after the review on Monday. Sarah, correct me if that moved.', note:'decision log, 30 Sep'},
        """
        return base
    }()
    func codriverShots(_ theme: String) {
        let heard = "{kind:'answer', uid:'cd3', t:hms(4), at:hms(4), level:'orange', trigger:'heard', pending:true, who:'Emily', q:'Does the pilot include the mobile app?', gist:'\u{1F50E} Emily asks: Does the pilot include the mobile app?', note:'heard the question, searching the project, a few seconds'}"
        let answered = "{kind:'answer', uid:'cd3', t:hms(1), at:hms(1), level:'info', trigger:'heard_answer', who:'Emily', q:'Does the pilot include the mobile app?', gist:'\u{1F50E} Web only in the pilot, mobile in phase 2', phrase:'Not in the pilot: it is the web app only. Mobile comes in phase 2, from January.', items:['Scope call 14 Oct: mobile moved to phase 2'], note:'Sources: scope-call-notes.md'}"
        let size = NSSize(width: 560, height: 760)
        steps.append { [unowned self] in self.tipsExtra(theme, js: Self.codriverJS + heard + "]);", name: "codriver-heard", size: size) }
        steps.append { [unowned self] in self.tipsExtra(theme, js: Self.codriverJS + answered + "]);", name: "codriver", size: size) }
        steps.append { [unowned self] in self.tipsExtra(theme, js: Self.codriverJS + answered + "]);", name: "codriver-wide", size: NSSize(width: 1040, height: 680)) }
    }

    func tipsExtra(_ theme: String, js: String, name: String, size: NSSize = NSSize(width: 1040, height: 680), presentation: Bool = false) {
        var pa = prompterArgs(["LiveTips", presentation ? "--prompter-demo-presentation" : "--prompter-demo"])
        pa.title = "Orbit weekly with the client"
        let c = PrompterController(args: pa)
        c.show()
        keep.append(c)
        ShotDemoState.settle(after: 3.0) { [self] in
            c.web.evaluateJavaScript("""
              try { \(Self.stillJS) window.setPrepDoc && window.setPrepDoc({text: \(Self.demoBriefJS), at: '09:40'}); \(js) } catch (e) {}
            """, completionHandler: nil)
            c.window.setContentSize(size)
            ShotDemoState.settle(after: 1.4) { [self] in
                capture(c.window, "\(name)-\(theme)", web: c.web) { [self] in c.window.close(); next() }
            }
        }
    }

    /// No entrance animation in a still picture: a capture during the card's fade-in showed an empty space.
    static let stillJS = "document.head.insertAdjacentHTML('beforeend', '<style>*{animation:none!important;transition:none!important}</style>');"

    static let demoBrief = """
    # Live Brief: Orbit weekly with the client (prep, today 11:00)

    **Goal:** agree the pilot plan and the export release date.

    ## Previous meetings
    - **Last week:** export scope agreed; Emily asked for test accounts (open). David asked who tests the pilot (partly answered).
    - **Action items:** Mike - send the test account list (not done); Sarah - export on dev (done).

    ## Checklist
    - [ ] Confirm the export release date (Tuesday after the review)
    - [ ] Who tests the pilot: our QA the first week, then their team
    - [ ] Send the test account list today

    ## Risks
    - Pilot slips if the test accounts are late.

    Sources: kickoff notes, export spec, 2 previous calls, 4 corrections.
    """
    static var demoBriefJS: String {
        let d = (try? JSONSerialization.data(withJSONObject: [demoBrief])) ?? Data("[\"\"]".utf8)
        let s = String(data: d, encoding: .utf8) ?? "[\"\"]"
        return String(s.dropFirst().dropLast())
    }

    /// Read prep: the preparation document window before the call.
    func prepDoc(_ theme: String) {
        let path = out.appendingPathComponent("demo-prep.brief.md").path
        try? Self.demoBrief.write(toFile: path, atomically: true, encoding: .utf8)
        ShotDemoState.stamp(path)      // PB-2: written in out, outside the stamped demo folder
        PrepDocWindow.show(path: path, title: "Orbit weekly with the client")
        ShotDemoState.settle(after: 1.6) { [self] in
            if let w = PrepDocWindow.windows[path] { capture(w, "prep-doc-\(theme)"); w.close(); PrepDocWindow.windows[path] = nil }
            try? FileManager.default.removeItem(atPath: path)
            next()
        }
    }

    /// The menu bar panel (Pacenote 0.8, F1) on demo data: between calls and during one.
    /// 0.9.6: Settings > AI scrolled page by page (the limits per provider, the call agent, economy mode sit below the
    /// first screen), and the menu bar panel with the economy leaf, off and on.
    func spendShots(_ theme: String) {
        steps.append { [unowned self] in
            var c = SettingsWindow.model.config
            c.callAgent.enabled = true; c.callAgent.proactive = true
            c.providerBudgets.claude.monthlyUSD = 40; c.providerBudgets.openai.monthlyUSD = 20
            SettingsWindow.model.config = c
            SpendWatch.shotConnected = ["claude", "openai"]
            SettingsWindow.show(tab: "ai")
            ShotDemoState.settle(after: 1.6) { [self] in
                guard let w = SettingsWindow.window else { next(); return }
                @MainActor func scrolls(_ v: NSView) -> [NSScrollView] { ((v as? NSScrollView).map { [$0] } ?? []) + v.subviews.flatMap(scrolls) }
                let sv = (w.contentView.map(scrolls) ?? []).max { ($0.documentView?.frame.height ?? 0) < ($1.documentView?.frame.height ?? 0) }
                guard let sv = sv, let doc = sv.documentView else { capture(w, "spend-ai-0-\(theme)"); next(); return }
                let page = max(200, sv.contentView.bounds.height - 80)
                let pages = min(8, Int((doc.frame.height / page).rounded(.up)))
                @MainActor func shot(_ i: Int) {
                    guard i < pages else { next(); return }
                    let y = min(CGFloat(i) * page, max(0, doc.frame.height - sv.contentView.bounds.height))
                    sv.contentView.scroll(to: NSPoint(x: 0, y: doc.isFlipped ? y : doc.frame.height - sv.contentView.bounds.height - y))
                    sv.reflectScrolledClipView(sv.contentView)
                    ShotDemoState.settle(after: 0.6) { [self] in
                        capture(w, "spend-ai-\(i)-\(theme)")
                        shot(i + 1)
                    }
                }
                shot(0)
            }
        }
        for eco in [false, true] {
            steps.append { [unowned self] in
                let app = AppDelegate()
                let c = MenuBarPanelController(app: app, button: nil)
                let m = c.model
                m.agentOn = true
                m.economy = eco
                m.monthSpend = 12.40
                m.monthCap = 100
                keep.append(c); keep.append(app)
                guard let w = c.windowForShots() else { next(); return }
                ShotDemoState.settle(after: 1.0) { [self] in
                    c.place()
                    capture(w, "spend-menu-\(eco ? "economy" : "normal")-\(theme)")
                    w.orderOut(nil)
                    next()
                }
            }
        }
    }

    func menuPanel(_ theme: String, live: Bool) {
        let app = AppDelegate()
        let c = MenuBarPanelController(app: app, button: nil)
        let m = c.model
        func call(_ title: String, _ inMin: Double, _ st: UpNext.PrepState) -> MenuBarModel.Call {
            let d = ShotDemo.now.addingTimeInterval(inMin * 60)
            return MenuBarModel.Call(id: title, title: title, startsAt: d, state: st, note: "Orbit SaaS Launch",
                                     ahead: AheadCall(id: title, event: nil, model: nil, start: d))
        }
        m.isLive = live
        m.isRecording = live
        m.elapsed = "32:14"
        m.liveTitle = "Orbit weekly with the client"
        m.liveLine = "Orbit SaaS Launch · " + L("menubar.status.callLine", ["lines": "42", "tips": "3", "cost": "0.21", "cap": "2"])
        m.next = call("Orbit weekly with the client", 8, .none)
        m.later = [call("Team retro", 125, .ready), call("Release checklist review", 245, .running)]
        m.monthSpend = 12.40
        m.monthCap = 100
        m.lastCallLine = L("menubar.lastCall", ["cost": "0.47", "n": "6"])
        m.thisCallSpend = 0.21
        keep.append(c); keep.append(app)
        guard let w = c.windowForShots() else { next(); return }
        ShotDemoState.settle(after: 1.0) { [self] in
            c.place()
            capture(w, live ? "menubar-panel-live-\(theme)" : "menubar-panel-\(theme)")
            w.orderOut(nil)
            next()
        }
    }

    /// First launch: the splash with the brand (Pacenote 0.8).
    func splash(_ theme: String) {
        OnboardingWindow.show()
        OnboardingWindow.model.step = .welcome
        ShotDemoState.settle(after: 1.4) { [self] in
            if let w = OnboardingWindow.window { capture(w, "onboarding-0-welcome-\(theme)"); w.close() }
            next()
        }
    }

    /// First run: every onboarding step.
    func onboarding(_ st: OnboardingModel.Step, _ theme: String) {
        OnboardingWindow.show()
        OnboardingWindow.model.step = st
        ShotDemoState.settle(after: 1.4) { [self] in
            if let w = OnboardingWindow.window { capture(w, "onboarding-\(st.rawValue)-\(st)-\(theme)") }
            if st == OnboardingModel.Step.allCases.last { OnboardingWindow.window?.close() }
            next()
        }
    }

    /// 0.23.0: the pictures for the Pacenote website in Roadbook (the site's default style): the co-driver card,
    /// the presentation window, the tips window during a call and Home. Files site-*-<theme>(-uk).png.
    func siteShots(_ theme: String) {
        let rb = "LiveTips.setStyle('roadbook');"
        let answered = "{kind:'answer', uid:'cd3', t:hms(1), at:hms(1), level:'info', trigger:'heard_answer', who:'Emily', q:'Does the pilot include the mobile app?', gist:'\u{1F50E} Web only in the pilot, mobile in phase 2', phrase:'Not in the pilot: it is the web app only. Mobile comes in phase 2, from January.', items:['Scope call 14 Oct: mobile moved to phase 2'], note:'Sources: scope-call-notes.md'}"
        let live = "window.setStatus({state:'recording',title:'Orbit weekly with the client',started_at:new Date(Date.now()-18*60000).toISOString()});"
        steps.append { [unowned self] in PNThemeModel.shared.style = .roadbook; self.next(after: 0.6) }
        steps.append { [unowned self] in self.tipsExtra(theme, js: rb + Self.codriverJS + answered + "]);", name: "site-codriver", size: NSSize(width: 560, height: 760)) }
        let talk = """
          LiveTips.openTab('transcript');
          window.setSpeakers({clusters:{S1:{name:'Emily C.',seconds:40,side:'client'},S2:{name:'David K.',seconds:22,side:'client'}},
            roster:[{name:'Emily C.',side:'client'},{name:'David K.',side:'client'},{name:'Sarah L.',side:'team'}]});
          window.addTranscript(['- Channels: Me = microphone, Other = system audio',
            '[10:31:02] Me (en): Thanks for joining. In 25 minutes we cover where the pilot is and the rollout plan.',
            '[10:31:20] Emily C. [S1] (en): Great. Can we start with what the pilot showed?',
            '[10:31:26] Me (en): Sure, slide two has the numbers.']);
          """
        steps.append { [unowned self] in self.tipsExtra(theme, js: rb + talk, name: "site-tips-presentation", size: NSSize(width: 1040, height: 560), presentation: true) }
        steps.append { [unowned self] in self.tipsExtra(theme, js: rb + live + Self.p092JS, name: "site-tips-live", size: NSSize(width: 1040, height: 640)) }
        steps.append { [unowned self] in HomeView.shotState = ""; self.home("site-" + theme) }
    }

    func tips(_ theme: String, presentation: Bool) {
        var pa = prompterArgs(["LiveTips", presentation ? "--prompter-demo-presentation" : "--prompter-demo"])
        pa.title = "Orbit weekly with the client"
        let c = PrompterController(args: pa)
        c.show()
        keep.append(c)
        ShotDemoState.settle(after: 3.0) { [self] in
            if !presentation {   // the transcript pane with named speakers, as during a call
                c.web.evaluateJavaScript("""
                  try { \(Self.stillJS) LiveTips.openTab('transcript');
                  window.setSpeakers({clusters:{S1:{name:'Emily C.',seconds:40,side:'client'},S2:{name:'David K.',seconds:22,side:'client'}},
                    roster:[{name:'Emily C.',side:'client'},{name:'David K.',side:'client'},{name:'Sarah L.',side:'team'}]});
                  window.addTranscript(['- Channels: Me = microphone, Other = system audio',
                    '[10:31:02] Emily C. [S1] (en): When is the export live for our users?',
                    '[10:31:09] Me (en): It is on dev now, production on Tuesday after the review.',
                    '[10:31:20] David K. [S2] (en): And who tests the pilot?',
                    '[10:31:26] Me (en): Our QA covers the first week, then your team.']); } catch (e) {}
                """, completionHandler: nil)
            }
            // The same size in both themes, so the dark and light pictures match on the site.
            c.window.setContentSize(presentation ? NSSize(width: 1040, height: 560) : NSSize(width: 1040, height: 640))
            if !presentation { DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) { c.window.setContentSize(NSSize(width: 1040, height: 640)) } }
            ShotDemoState.settle(after: 1.2) { [self] in
                capture(c.window, presentation ? "tips-presentation-\(theme)" : "tips-\(theme)", web: c.web) { [self] in
                    c.window.close()
                    next()
                }
            }
        }
    }

    func capture(_ w: NSWindow, _ name: String, web: WKWebView? = nil, done: (() -> Void)? = nil) {
        // PB-2: a web window waits for its page and fonts before the picture (native windows wait in ShotDemoState.settle).
        guard let web = web else { captureNow(w, name, done: done); return }
        ShotDemoState.webReady(web) { [self] in captureNow(w, name, web: web, done: done) }
    }

    func captureNow(_ w: NSWindow, _ name: String, web: WKWebView? = nil, done: (() -> Void)? = nil) {
        guard let frame = w.contentView?.superview, let base = frame.bitmapImageRepForCachingDisplay(in: frame.bounds) else { done?(); return }
        // Always 2x (sharp on retina screens), whatever the scale of the screen the window is on.
        let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: Int(frame.bounds.width * 2), pixelsHigh: Int(frame.bounds.height * 2),
                                   bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                   colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0) ?? base
        rep.size = frame.bounds.size
        frame.cacheDisplay(in: frame.bounds, to: rep)
        func save() {
            let file = L10n.lang == "uk" ? name + "-uk" : name
            if let png = rep.representation(using: .png, properties: [:]) { try? png.write(to: out.appendingPathComponent(file + ".png")) }
            log("saved " + file)
            done?()
        }
        guard let web = web else { save(); return }
        web.takeSnapshot(with: nil) { img, _ in
            MainActor.assumeIsolated {
                if let img = img, let ctx = NSGraphicsContext(bitmapImageRep: rep) {
                    var r = web.convert(web.bounds, to: frame)
                    if frame.isFlipped { r.origin.y = frame.bounds.height - r.maxY }
                    NSGraphicsContext.saveGraphicsState()
                    NSGraphicsContext.current = ctx
                    img.draw(in: r)
                    NSGraphicsContext.restoreGraphicsState()
                }
                save()
            }
        }
    }

    // MARK: 0.8.5 boards (LT_SHOTS_ONLY=p085)

    static var talkBase: String { demoRoot + "/work/Northwind Studio/Orbit SaaS Launch/live/prep-" + day() + "-1400-orbit-pilot-demo" }

    func demoPresentationModel(_ phase: DeckSetup.Phase) -> StartCallModel {
        let m = StartCallModel()
        m.target = "project:orbit-saas-launch"
        m.language = "en"
        m.title = "Orbit pilot review"
        m.callType = "presentation"
        m.audience = "client"
        m.context = "Goal: agree the pilot launch date.\nParticipants: Emily Clark, David Kim."
        var d = DeckSetup()
        d.path = "/Users/Shared/LiveTipsDemo/Orbit-pilot-review.key"
        if phase == .ready {
            let sl = DemoTalk.slides.map { DeckSlide(n: $0["n"] as? Int ?? 0, title: $0["title"] as? String ?? "", text: "") }
            d.info = DeckInfo(file: d.path!, format: "Keynote", slides: sl, readAt: ShotDemo.now.addingTimeInterval(-120), dir: Self.demoRoot + "/decks/none")
            d.speakers = ["Ann Lee"]
            for n in [1, 14] { d.owners[n] = DeckOwners.all }
            for n in 5...9 { d.owners[n] = "Ann Lee" }
            d.durationFromCalendar = false
        }
        if phase == .none { d.path = nil }
        d.phase = phase
        m.deck = d
        return m
    }

    /// 0.8.7 screens: Home, call page, series, Settings (General, Projects, Integrations, Notion, HubSpot, AI), What
    /// Pacenote can do, Start call with Sales, the onboarding steps, the call window with the Deal tab.
    func p087(_ theme: String) {
        steps.append { [unowned self] in self.home(theme) }
        steps.append { [unowned self] in self.startCall(theme) }
        steps.append { [unowned self] in self.homePage("p087-call-page-\(theme)") { if let r = self.demoCall { CallPageWindow.show(file: r.file) } } }
        steps.append { [unowned self] in self.homePage("p087-followup-\(theme)") { if let r = self.demoCall { FollowUpWindow.show(file: r.file) } } }
        steps.append { [unowned self] in self.homePage("p087-series-\(theme)") { if let r = self.demoCall { SeriesWindow.show(record: r) } } }
        steps.append { [unowned self] in self.window("p087-features-\(theme)") { FeaturesWindow.show() } }
        for tab in ["general", "projects", "integrations", "notion", "hubspot", "ai"] { steps.append { [unowned self] in self.settings(tab, theme) } }
        for st in OnboardingModel.Step.allCases where st != .welcome { steps.append { [unowned self] in self.onboarding(st, theme) } }
        let deal = "LiveTips.setState({deal:{name:'BANT',chip:true,known:2,total:4,criteria:[{key:'budget',name:'Budget',state:'known',what:'Northwind set aside a budget for Q1',quote:'we have money for this',t:'10:04'},{key:'authority',name:'Authority',state:'partial',what:'Emily Clark decides with the CFO',quote:'',t:''},{key:'need',name:'Need',state:'known',what:'Reports take two days a week',quote:'',t:''},{key:'timeline',name:'Timeline',state:'unknown',what:'',quote:'',t:''}],objections:['Price is high for a pilot'],nextStep:'Demo for the CFO on Friday',signals:['Asked about onboarding']}}); LiveTips.openTab('deal');"
        steps.append { [unowned self] in self.tipsExtra(theme, js: deal, name: "p087-tips-deal") }
    }

    /// 0.9.0: Home with everything connected, without a calendar, without Claude and on the first launch.
    func p090(_ theme: String) {
        for st in ["", "nocal", "noai", "first"] {
            steps.append { [unowned self] in
                HomeView.shotState = st
                self.home(theme)
            }
            steps.append { [unowned self] in
                // home() names its pictures home-<theme>; keep each state under its own name
                let uk = L10n.lang == "uk" ? "-uk" : ""
                for n0 in ["home-\(theme)", "home-wide-\(theme)"] {
                    let n = n0 + uk
                    let a = self.out.appendingPathComponent(n + ".png"), b = self.out.appendingPathComponent("p090-" + (st.isEmpty ? "all" : st) + "-" + n + ".png")
                    try? FileManager.default.removeItem(at: b); try? FileManager.default.moveItem(at: a, to: b)
                }
                self.next(after: 0.2)
            }
        }
        steps.append { [unowned self] in HomeView.shotState = ""; self.settings("usage", theme) }
        steps.append { [unowned self] in self.settings("help", theme) }
        steps.append { [unowned self] in self.settings("ai", theme) }
        steps.append { [unowned self] in self.settings("modules", theme) }
        steps.append { [unowned self] in self.homePage("p090-upcoming-\(theme)") { UpcomingPages.open(self.planned) } }
        steps.append { [unowned self] in self.homePage("p090-call-page-\(theme)") { if let r = self.demoCall { CallPageWindow.show(file: r.file) } } }
        steps.append { [unowned self] in self.homePage("p090-tracker-\(theme)") { HomeNav.shared.open(.tracker) } }
        steps.append { [unowned self] in self.menuPanel(theme, live: false) }
        steps.append { [unowned self] in self.tipsExtra(theme, js: "window.setPrep({state:'ready',made:'15:58',before:true});", name: "p090-tips-brief", size: NSSize(width: 560, height: 620)) }
        steps.append { [unowned self] in self.tipsExtra(theme, js: "window.setPrep({state:'running',progress:0.4});", name: "p090-tips-preparing", size: NSSize(width: 560, height: 620)) }
    }

    /// 0.9.2 (owner): the site hero, Home and a live call with the agenda, a ready answer to a statement and the transcript.
    func p092(_ theme: String) {
        steps.append { [unowned self] in HomeView.shotState = ""; self.home(theme) }
        steps.append { [unowned self] in self.tipsExtra(theme, js: Self.p092JS, name: "p092-live", size: NSSize(width: 1040, height: 640)) }
    }

    static let p092JS = """
      var hm = function (s) { return new Date(Date.now() - s * 1000).toTimeString().slice(0, 8); };
      window.setSpeakers({clusters:{S1:{name:'Emily C.',seconds:52,side:'client'},S2:{name:'David K.',seconds:30,side:'client'}},
        roster:[{name:'Emily C.',side:'client'},{name:'David K.',side:'client'},{name:'Sarah L.',side:'team'}]});
      window.addTranscript(['[10:32:40] Emily C. [S1] (en): Honestly, we still have no test accounts for the pilot.']);   // the demo window has the first lines
      window.addItems([
        {kind:'agenda', items:[{id:'g1',text:'Export release date',state:'done',done:true},{id:'g2',text:'Who tests the pilot',state:'done',done:true},
          {id:'g3',text:'Test accounts from the client',state:'now',cur:true},{id:'g4',text:'Agree the pilot start date',state:'todo'},
          {id:'g5',text:'Next review',state:'todo'}]},
        {t:hm(12), src:hm(18), kind:'tip', level:'orange', trigger:'answer_in_primary', uid:'p092a', engine:'app',
         gist:'🟠 No test accounts yet: there is a plan', phrase:'Your IT sends 5 accounts by Friday; we start Monday with ours.',
         items:['Kick-off notes 21.10: 5 accounts by Friday'], note:'kickoff-notes.md'}]);
      LiveTips.openTab('transcript');
      """

    /// 0.8.7: pages pushed inside Home (call page, follow-up panel, series) are captured from the Home window.
    /// 2026-11-05 (call page redesign): the page of the demo call on every tab, wide and narrow, with demo notes,
    /// and the upcoming call page on its tabs.
    func callPageShots(_ theme: String) {
        // 0.9.5: the menu bar icon, idle and during a call (the red dot), on a light or dark bar, 8x
        steps.append { [unowned self] in
            let dark = theme == "dark"
            for (rec, n) in [(false, "idle"), (true, "recording")] {
                let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: 288, pixelsHigh: 192, bitsPerSample: 8, samplesPerPixel: 4,
                                           hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
                rep.size = NSSize(width: 288, height: 192)
                NSGraphicsContext.saveGraphicsState()
                NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
                NSAppearance(named: dark ? .darkAqua : .aqua)!.performAsCurrentDrawingAppearance {
                    (dark ? NSColor(white: 0.16, alpha: 1) : NSColor(white: 0.93, alpha: 1)).setFill()
                    NSRect(x: 0, y: 0, width: 288, height: 192).fill()
                    let img = Brand.menuBarImage(recording: rec)
                    let r = NSRect(x: 72, y: 24, width: 144, height: 144)
                    if img.isTemplate {          // macOS tints a template with the bar's text colour
                        let t = NSImage(size: img.size, flipped: false) { b in
                            img.draw(in: b); (dark ? NSColor.white : NSColor.black).set(); b.fill(using: .sourceAtop); return true
                        }
                        t.draw(in: r)
                    } else { img.draw(in: r) }
                }
                NSGraphicsContext.restoreGraphicsState()
                if let png = rep.representation(using: .png, properties: [:]) { try? png.write(to: self.out.appendingPathComponent("menubar-\(n)-\(theme).png")) }
            }
            self.next(after: 0.1)
        }
        for (tab, w) in [("setup", 1280.0), ("brief", 1280.0), ("tasks", 1280.0), ("earlier", 1280.0), ("tasks", 900.0)] {
            steps.append { [unowned self] in
                UpcomingCallPage.shotTab = tab
                HomeNav.shared.path = []; HomeNav.shared.followUp = nil
                if HomeWindow.window == nil { HomeWindow.show(delegate: AppDelegate()) }
                HomeWindow.window?.setContentSize(NSSize(width: w, height: 860))
                UpcomingPages.open(self.planned)
                ShotDemoState.settle(after: 2.0) { [self] in
                    let uk = L10n.lang == "uk" ? "-uk" : ""
                    if let win = HomeWindow.window { capture(win, "upcoming-\(tab)-\(Int(w))-\(theme)\(uk)") }
                    UpcomingCallPage.shotTab = nil
                    next()
                }
            }
        }
        steps.append { [unowned self] in
            if let r = self.demoCall { Self.writeDemoNotes(r.file) }
            self.next(after: 0.2)
        }
        for (tab, w, h) in [("summary", 1280.0, 1180.0), ("summary", 900.0, 1180.0), ("discussed", 1280.0, 1180.0), ("decisions", 1280.0, 760.0), ("tasks", 1280.0, 760.0),
                            ("risks", 1280.0, 760.0), ("transcript", 1280.0, 900.0), ("export", 1280.0, 1180.0)] {
            steps.append { [unowned self] in
                CallPageView.shotTab = tab == "export" ? "summary" : tab
                CallPageView.shotExport = tab == "export"     // 0.9.5.2: the export panel in Preview
                HomeNav.shared.path = []; HomeNav.shared.followUp = nil
                if HomeWindow.window == nil { HomeWindow.show(delegate: AppDelegate()) }
                HomeWindow.window?.setContentSize(NSSize(width: w, height: h))
                if let r = self.demoCall { CallPageWindow.show(file: r.file) }
                ShotDemoState.settle(after: 2.0) { [self] in
                    let uk = L10n.lang == "uk" ? "-uk" : ""
                    if let win = HomeWindow.window { capture(win, "callpage-\(tab)-\(Int(w))-\(theme)\(uk)") }
                    CallPageView.shotTab = nil; CallPageView.shotExport = false
                    next()
                }
            }
        }
    }

    /// Demo call notes in the after-call format (rules/notes.yaml) and a longer demo transcript. Demo names only.
    static func writeDemoNotes(_ transcript: String) {
        let notes = """
        # Call notes: Orbit weekly with the client
        ## Meeting notes
        ### TL;DR
        The export screen is merged and ships on Tuesday. The pilot starts on November 10 with five users if David sends the test accounts by Friday. The finance team's CSV download and scheduled emails need a change request against the 42 hours left.
        ### Decisions
        - [10:04:10] **Emily Clark**: The export screen goes to production on Tuesday.
        - [10:19:40] **Emily Clark, you**: The CSV download and scheduled emails go through a change request, not into the pilot.
        ### Action items
        - [10:06:29] **David Kim**: send the test accounts (due: Friday)
        - [10:12:05] **Mike Johnson**: get the penetration test summary from Redwood Security (due: Friday)
        - [10:19:52] **Emily Clark**: write the change request options for the CSV download and scheduled emails
        ### Open questions
        - [10:06:18] Approval of the pilot account template by David's manager.
        - [10:11:30] Legal approval of the data retention statement.
        ### Topics
        #### Export screen and payment retries [10:00:21]
        Outcome: merged to main; ships Tuesday.
        - [10:00:21] Mike: the export screen is merged to main since Monday.
        - [10:00:30] Failed card payments retry after 1, 6 and 24 hours, then the subscription goes past due and the customer gets an email.
        #### Pilot readiness and test accounts [10:06:12]
        Outcome: the pilot starts November 10 if the accounts come by Friday.
        - [10:06:18] David's manager wants one more approval, as the accounts reach finance data.
        - [10:06:29] David can send them Friday if the permissions list comes today.
        #### Security checklist [10:11:02]
        Outcome: five of seven items done.
        - [10:11:30] Open: the Redwood Security penetration test summary and the data retention statement.
        #### New requests: CSV download and scheduled email [10:18:02]
        Outcome: a change request against the 42 hours left in the pilot budget.
        - [10:18:02] Emily brought both from the finance team.
        - [10:18:40] Sarah needs two more days of testing for CSV formats, encoding and big files.
        ## Summary
        The team reviewed the export screen, payment retries, the security checklist and pilot readiness. The pilot starts on November 10 with five users on staging; production follows on November 18. The finance team asked for a CSV download and scheduled emails, which would need a change request against the **42 hours** left in the pilot budget.
        ## Topics
        - **Export screen and payment retries (10:01-10:05)**: Mike said the export screen is merged to main. Failed card payments retry three times (after 1, 6 and 24 hours), then the subscription goes past due and the customer gets an email.
          - "The export screen is done and merged to the main branch since Monday."
          - "The subscription goes to past due and the customer gets an email. No automatic cancellation."
        - **Pilot readiness and test accounts (10:06)**: David has not sent the test accounts: his manager wants one more approval because the accounts reach finance data.
          - "My manager wants one more approval, because the accounts need access to the finance data."
        - **Security checklist (10:11)**
        - Five of seven items are done.
        - Open: the penetration test summary from Redwood Security (promised by Friday) and the data retention statement.
        - **New requests: CSV download and scheduled email (10:18)**: Emily brought both from the finance team. Sarah needs two more days of testing for CSV formats, encoding and big files.
          - "They asked for a CSV download. They do not want to open the report in the browser."
          - "If the CSV comes in, I need two more days of testing."
        ## Decisions
        - Export goes to production on Tuesday
        ## Open after the call
        - Approval of the pilot account template by David's manager.
        - Legal approval of the data retention statement.
        - Penetration test summary from Redwood Security.
        - Change request options for the CSV download and scheduled emails.
        """
        try? notes.write(toFile: CallNotes.path(transcript), atomically: true, encoding: .utf8)
        let talk = [("10:00:05", "Me", "Can everyone hear me? Good. Let's start with the export screen."),
                    ("10:00:21", "Mike Johnson", "The export screen is done and merged to the main branch since Monday."),
                    ("10:00:30", "Mike Johnson", "When a card payment fails, we retry three times. After one hour, after six hours, and after twenty four hours."),
                    ("10:02:40", "David Kim", "And after the third failure?"),
                    ("10:02:44", "Mike Johnson", "The subscription goes to past due and the customer gets an email. No automatic cancellation."),
                    ("10:06:12", "Me", "David, where are we with the test accounts?"),
                    ("10:06:18", "David Kim", "My manager wants one more approval, because the accounts need access to the finance data."),
                    ("10:06:29", "David Kim", "If the permissions list comes today, then Friday."),
                    ("10:18:02", "Emily Clark", "They asked for a CSV download. They do not want to open the report in the browser.")]
        let body = "# Live Transcript: Orbit weekly with the client\n\n- Project: demo\n\n" + talk.map { "[\($0.0)] \($0.1) (en): \($0.2)" }.joined(separator: "\n") + "\n"
        try? body.write(toFile: transcript, atomically: true, encoding: .utf8)
    }

    /// A silent recording of the demo call (25 minutes), so the page of the call has its player.
    static func writeDemoRecording(_ transcript: String) {
        let folder = RecordingFiles.folder(transcript: transcript), name = RecordingFiles.stem(transcript: transcript) + ".m4a"
        guard let day = CallHistory.shared.records.first(where: { $0.file == transcript })?.start,
              let start = Calendar.current.date(bySettingHour: 10, minute: 0, second: 0, of: day),
              let format = AVAudioFormat(standardFormatWithSampleRate: 16000, channels: 1),
              let second = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 16000) else { return }
        try? FileManager.default.createDirectory(atPath: folder, withIntermediateDirectories: true)
        second.frameLength = 16000
        let path = (folder as NSString).appendingPathComponent(name)
        if let f = try? AVAudioFile(forWriting: URL(fileURLWithPath: path), settings: [AVFormatIDKey: kAudioFormatMPEG4AAC, AVSampleRateKey: 16000, AVNumberOfChannelsKey: 1]) {
            for _ in 0..<1500 { try? f.write(from: second) }
        }
        var part = RecordingMeta.Part(file: name, kind: "audio", started: start)
        part.seconds = 1500; part.bytes = 6_000_000
        var m = RecordingMeta()
        m.title = "Orbit weekly with the client"; m.parts = [part]
        m.save(RecordingFiles.metaPath(transcript: transcript))
    }

    func homePage(_ name: String, open: () -> Void) {
        HomeNav.shared.path = []; HomeNav.shared.followUp = nil
        if HomeWindow.window == nil { HomeWindow.show(delegate: AppDelegate()) }   // shot mode has no AppDelegate of its own
        HomeWindow.window?.setContentSize(NSSize(width: 1440, height: 860))           // wide enough for the follow-up inspector
        open()
        ShotDemoState.settle(after: 2.0) { [self] in
            if let w = HomeWindow.window { capture(w, name) } else { log("no Home for " + name) }
            HomeNav.shared.followUp = nil
            next()
        }
    }

    func p085(_ theme: String) {
        // P1: Regular and Presentation (blocks 1 and 2 fixed, the type section last); P2: the four deck states.
        steps.append { [unowned self] in self.startCall(theme) }
        for (phase, name) in [(DeckSetup.Phase.ready, "p1-start-presentation"), (.none, "p2-deck-not-attached"),
                              (.reading(6, 14), "p2-deck-reading"), (.failed(L("deck.err.keynote")), "p2-deck-error")] {
            steps.append { [unowned self] in
                StartCallWindow.show(delegate: AppDelegate(), prepared: self.demoPresentationModel(phase))
                ShotDemoState.settle(after: 2.0) { [self] in
                    if let w = StartCallWindow.window {
                        if let sv = (w.contentView?.subviews.first?.subviews.first as? NSScrollView) ?? nil { sv.contentView.scroll(to: NSPoint(x: 0, y: 360)) }
                        capture(w, "\(name)-\(theme)"); w.close()
                    }
                    next()
                }
            }
        }
        // P3: the talk; P4: Prepare again (the sheet in its own window for the picture).
        steps.append { [unowned self] in
            var o = (try? JSONSerialization.jsonObject(with: Data(DemoTalk.json.utf8))) as? [String: Any] ?? [:]
            var sl = DemoTalk.slides
            if sl.count > 2 { sl[2]["edited"] = true }
            o["slides"] = sl
            TalkFiles.save(o, Self.talkBase + ".slides.json")
            self.window("p3-talk-\(theme)") { TalkWindow.show(base: Self.talkBase, title: "Orbit pilot review", call: self.demoPresentationModel(.ready)) }
        }
        steps.append { [unowned self] in
            TalkWindow.windows[Self.talkBase] = nil; TalkWindow.models[Self.talkBase] = nil
            let tm = TalkModel(base: Self.talkBase, title: "Orbit pilot review", call: self.demoPresentationModel(.ready))
            self.keep.append(tm)
            self.window("p4-prepare-again-\(theme)") {
                let w = NSWindow(contentViewController: NSHostingController(rootView: Localized { PrepareAgainSheet(model: tm, onStart: {}) }))
                w.tabbingMode = .disallowed      // 0.8.7 (A1): never tabs
                w.isReleasedWhenClosed = false; w.center(); w.makeKeyAndOrderFront(nil)
            }
        }
        // P5: presentation mode (wide with the rail, Move to slide?, a colleague's block, the handoff, empty, menu).
        let st = "window.setStatus({state:'recording',call_type:'presentation',title:'Orbit pilot review',system_audio:'ok',mic:'ok',started_at:new Date(Date.now()-580000).toISOString()});"
        steps.append { [unowned self] in self.tipsExtra(theme, js: st, name: "p5-presentation", size: NSSize(width: 1040, height: 700), presentation: true) }
        steps.append { [unowned self] in self.tipsExtra(theme, js: st + "window.addItems([{kind:'move_ask',n:5,topic:'Support rollout',section:'sl5'}]);", name: "p5-move-ask", size: NSSize(width: 560, height: 700), presentation: true) }
        steps.append { [unowned self] in self.tipsExtra(theme, js: st + "window.addItems([{kind:'outline_pos',cur:'sl7',slide:7},{kind:'timeline',plan:1500,elapsed:860,slide:7,slide_el:30,slide_sec:90,behind:40,advice:null}]);", name: "p5-colleague", size: NSSize(width: 560, height: 640), presentation: true) }
        steps.append { [unowned self] in self.tipsExtra(theme, js: st + "window.addItems([{kind:'outline_pos',cur:'sl9',slide:9}]);", name: "p5-handoff", size: NSSize(width: 560, height: 700), presentation: true) }
        steps.append { [unowned self] in self.tipsExtra(theme, js: "window.setStatus({state:'recording',call_type:'presentation',title:'Orbit pilot review',system_audio:'ok',mic:'ok',started_at:new Date(Date.now()-40000).toISOString()});document.getElementById('moreBtn').click();", name: "p5-empty-menu", size: NSSize(width: 560, height: 560)) }
        // P6: rehearsal (intro).
        steps.append { [unowned self] in self.window("p6-rehearsal-\(theme)") { RehearsalWindow.show(base: Self.talkBase, title: "Orbit pilot review") } }
        // P7: right after End call.
        let after = "window.setStatus({state:'stopped',title:'Orbit weekly with the client'});LiveTips.setAfter({title:'Orbit weekly with the client',when:'Today 10:00',dur:'32 min',people:'Emily Clark, David Kim',notion:'https://www.notion.so/demo',series:{name:'Orbit weekly with the client',n:4,next:'Fri 10:00'},decisions:['Pilot starts 4 Nov with 3 teams','Support joins after SSO'],onMe:['Send the test account list by Fri'],open:['Who signs off the security review'],draft:{subject:'Orbit weekly, 29 Oct: summary',body:'Hi Emily, David,\\n\\nThanks for today. We agreed the pilot starts on 4 Nov with three teams, and support joins once SSO is ready. I will send the test account list by Friday. One open point: who signs off the security review on your side?\\n\\nBest, Mike',busy:false,error:'',instructions:[]},lessons:2});"
        steps.append { [unowned self] in self.tipsExtra(theme, js: after, name: "p7-after-call", size: NSSize(width: 560, height: 900)) }
        steps.append { [unowned self] in self.tipsExtra(theme, js: after.replacingOccurrences(of: "draft:{subject", with: "draftX:{subject"), name: "p7-write-draft", size: NSSize(width: 560, height: 700)) }
        // The title bar: End call, then Ended + New call (the window's own button height, line and inset).
        steps.append { [unowned self] in self.tipsExtra(theme, js: "", name: "titlebar-live", size: NSSize(width: 560, height: 300)) }
        steps.append { [unowned self] in
            var pa = prompterArgs(["LiveTips", "--prompter-demo"]); pa.title = "Orbit weekly with the client"
            let c = PrompterController(args: pa); c.show(); self.keep.append(c)
            ShotDemoState.settle(after: 2.5) { [self] in
                c.showCallEnded(["saved": true, "file": "/tmp/demo.md", "lines": 42])
                c.window.setContentSize(NSSize(width: 560, height: 300))
                ShotDemoState.settle(after: 1.2) { [self] in
                    capture(c.window, "titlebar-ended-\(theme)", web: c.web) { [self] in c.window.close(); next() }
                }
            }
        }
        // P8: recording problems.
        let rec = "window.setStatus({state:'recording',title:'Orbit weekly with the client',system_audio:'ok',mic:'ok',started_at:new Date(Date.now()-900000).toISOString()});"
        steps.append { [unowned self] in self.tipsExtra(theme, js: rec + "window.setStatus({state:'recording',title:'Orbit weekly with the client',system_audio:'silent',mic:'ok',mic_silent_s:1,call_silent_s:42,mic_level:0.45,call_level:0,started_at:new Date(Date.now()-900000).toISOString()});", name: "p8-cant-hear", size: NSSize(width: 560, height: 620)) }
        steps.append { [unowned self] in self.tipsExtra(theme, js: rec + "window.setStatus({state:'recording',title:'Orbit weekly with the client',system_audio:'silent',mic:'silent',mic_silent_s:38,call_silent_s:41,mic_level:0,call_level:0,started_at:new Date(Date.now()-900000).toISOString()});", name: "p8-not-recording", size: NSSize(width: 560, height: 620)) }
    }
}

import AppKit
import AVFoundation
import LiveTipsCore
// PB-144: one export for the whole app target, so every file sees PNTheme, PN, the buttons, the cards and the mark.
@_exported import PacenoteDesign

// M0 skeleton. `LiveTips --probe` prints permission state as JSON and exits (used by the TCC
// persistence test across two signed builds). Without arguments it runs as a menu bar app.

func micStatus() -> String {
    switch AVCaptureDevice.authorizationStatus(for: .audio) {
    case .authorized: return "authorized"
    case .denied: return "denied"
    case .restricted: return "restricted"
    case .notDetermined: return "not_determined"
    @unknown default: return "unknown"
    }
}

func probe(request: Bool) {
    let info = Bundle.main.infoDictionary ?? [:]
    var out: [String: Any] = [
        "bundle_id": Bundle.main.bundleIdentifier ?? "none",
        "version": info["CFBundleShortVersionString"] ?? "dev",
        "build": info["CFBundleVersion"] ?? "dev",
        "mic": micStatus(),
    ]
    if request && micStatus() == "not_determined" {
        let sem = DispatchSemaphore(value: 0)
        AVCaptureDevice.requestAccess(for: .audio) { _ in sem.signal() }
        _ = sem.wait(timeout: .now() + 60)
        out["mic_after_request"] = micStatus()
    }
    if let data = try? JSONSerialization.data(withJSONObject: out, options: [.sortedKeys]),
       let s = String(data: data, encoding: .utf8) {
        print(s)
    }
}


/// Runs the bundled audiocap helper for each source and reports bytes captured and its log tail.
/// Launch through LaunchServices (`open -W LiveTips.app --args --capture-test 5`) so that macOS
/// attributes the permission prompts to LiveTips and not to Terminal.
func captureTest(seconds: Int) {
    let helper = Bundle.main.bundleURL.appendingPathComponent("Contents/Helpers/audiocap").path
    var out: [String: Any] = ["mic_permission": micStatus(), "seconds": seconds]
    for source in ["mic", "system"] {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: helper)
        p.arguments = ["--source", source, "--seconds", String(seconds)]
        let so = Pipe(), se = Pipe()
        p.standardOutput = so
        p.standardError = se
        var bytes = 0
        var peak: Float = 0
        do {
            try p.run()
            let data = so.fileHandleForReading.readDataToEndOfFile()
            p.waitUntilExit()
            bytes = data.count
            data.withUnsafeBytes { raw in
                for v in raw.bindMemory(to: Float.self) where abs(v) > peak { peak = abs(v) }
            }
            let err = String(data: se.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8) ?? ""
            out[source] = ["bytes": bytes, "peak": Double(peak), "exit": Int(p.terminationStatus),
                           "log_tail": Array(err.split(separator: "\n").suffix(4)).map(String.init)]
        } catch {
            out[source] = ["error": "\(error)"]
        }
    }
    out["mic_permission_after"] = micStatus()
    let dir = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Logs/LiveTips")
    try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
    if let data = try? JSONSerialization.data(withJSONObject: out, options: [.sortedKeys, .prettyPrinted]) {
        try? data.write(to: dir.appendingPathComponent("capture-test.json"))
        print(String(data: data, encoding: .utf8) ?? "")
    }
}

/// Stealth test: a floating window like the prompter, excluded from screen sharing and screenshots
/// (`sharingType = .none`, best effort). `--stealth-window off` shows the same window shareable.
final class StealthDelegate: NSObject, NSApplicationDelegate {
    let hidden: Bool
    var window: NSWindow?
    init(hidden: Bool) { self.hidden = hidden }

    func applicationDidFinishLaunching(_ notification: Notification) {
        let w = NSPanel(contentRect: NSRect(x: 200, y: 600, width: 420, height: 160),
                        styleMask: [.titled, .closable, .nonactivatingPanel], backing: .buffered, defer: false)
        w.title = "Pacenote stealth test"
        w.level = .floating
        w.sharingType = hidden ? .none : .readOnly
        let label = NSTextField(labelWithString: hidden
            ? "STEALTH ON: this window should NOT appear\nin screen sharing or screenshots."
            : "STEALTH OFF: this window SHOULD appear\nin screen sharing and screenshots.")
        label.font = .systemFont(ofSize: 18, weight: .semibold)
        label.frame = NSRect(x: 20, y: 50, width: 380, height: 60)
        w.contentView?.addSubview(label)
        w.makeKeyAndOrderFront(nil)
        window = w
    }
}

/// `--prompter` hosts the tips window for given files; `--prompter-demo` shows sample tips.
final class PrompterAppDelegate: NSObject, NSApplicationDelegate {
    let pargs: PrompterArgs
    var controller: PrompterController?
    init(pargs: PrompterArgs) { self.pargs = pargs }
    func applicationDidFinishLaunching(_ notification: Notification) {
        MainActor.assumeIsolated {
            let c = PrompterController(args: pargs)
            c.show()
            controller = c
        }
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
}

func prompterArgs(_ args: [String]) -> PrompterArgs {
    var a = PrompterArgs()
    var it = args.dropFirst().makeIterator()
    while let k = it.next() {
        switch k {
        case "--tips": a.tips = it.next() ?? ""
        case "--inbox": a.inbox = it.next() ?? ""
        case "--status": a.status = it.next() ?? ""
        case "--html": a.html = it.next() ?? ""
        case "--control": a.control = it.next() ?? ""
        case "--title": a.title = it.next() ?? a.title
        case "--prompter-demo": a.demo = true
        case "--prompter-demo-presentation": a.demo = true; a.demoPresentation = true
        default: break
        }
    }
    if a.html.isEmpty, let res = Bundle.main.resourceURL?.appendingPathComponent("tips/index.html").path {   // Pacenote 0.8
        a.html = res
    }
    if a.demo {
        let tmp = NSTemporaryDirectory()
        a.tips = tmp + "livetips-app-demo.tips.jsonl"
        a.inbox = tmp + "livetips-app-demo.inbox.jsonl"
        try? FileManager.default.removeItem(atPath: ThreadInbox.threadsFile(forTips: a.tips))   // ask threads: a fresh demo
        a.title = a.demoPresentation ? L("tips.demo.presentation") : L("tips.demo.title")
        // 2026-10-26: every element of the current window, so a change can be checked without a call.
        var demo = [
            #"{"t":"10:30:00","kind":"speech","uid":"speech","level":"info","gist":"🟢 Your speech: since Monday","phrase":"Two projects, short: the export is on dev, the pilot starts Monday.","items":["Export: on dev, production Tuesday","Pilot: 5 users from Monday","Blocker: test accounts from the client","Ask: confirm the pilot list today"],"engine":"app"}"#,
            #"{"t":"10:31:10","kind":"situation","topic":"export release plan","owner":"Dana","mine":true,"floor":"Dana","asks":[{"t":"10:31:05","who":"Dana","what":"send the test account list","type":"request"}],"actions":[{"what":"send the test account list","due":"today","from":"Dana"},{"what":"confirm the pilot users","due":"Friday","from":"PM"}],"decisions":["export goes to production on Tuesday"],"speech_done":[0]}"#,
            #"{"t":"10:31:40","src":"10:31:36","kind":"tip","level":"red","gist":"🎯 Dana asks: when is the export live?","detail":"The release plan puts production after Monday's review.","phrase":"It is on dev now; production on Tuesday after the review.","items":["Review: Monday 15:00"],"source":"Release plan · Oct 24","engine":"app"}"#,
            #"{"t":"10:33:12","src":"10:33:08","kind":"tip","level":"orange","gist":"🟠 Room question: who tests the pilot?","phrase":"Our QA covers the first week, then the client team.","engine":"app"}"#,
            #"{"t":"10:34:00","kind":"answer","level":"info","q":"find: pilot users","gist":"🔎 Pilot: 5 users, list from the client","detail":"Names by Friday, the client sends them.","items":["Kick-off notes 21.10: 5 users, names by Friday"],"source":"Kick-off notes · Oct 21","engine":"app"}"#,
            #"{"t":"10:40:00","kind":"wrapup","uid":"call-picture","level":"info","gist":"📋 Call summary","items":["Decision: export goes to production on Tuesday","On me: send the test account list (today)","Not said from the speech: Blocker: test accounts from the client"],"note":"from the call picture, unchecked","engine":"app"}"#,
        ]
        if a.demoPresentation {
            // 0.8.5: the 14-slide demo talk, slide 4 now, 1:10 behind with one advice (P5).
            demo.insert(contentsOf: DemoTalk.items(), at: 0)
        }
        // 0.8.1: the demo times move to now (the last item at now), so the cards read "2m", not "460m".
        let shift = Int(Date().timeIntervalSince(Calendar.current.startOfDay(for: Date()))) - (10 * 3600 + 40 * 60)
        demo = demo.map { line in
            var out = line
            let re = try! NSRegularExpression(pattern: #""(\d{2}):(\d{2}):(\d{2})""#)
            for m in re.matches(in: line, range: NSRange(line.startIndex..., in: line)).reversed() {
                let ns = line as NSString
                let v = (Int(ns.substring(with: m.range(at: 1)))! * 3600 + Int(ns.substring(with: m.range(at: 2)))! * 60
                         + Int(ns.substring(with: m.range(at: 3)))! + shift + 86400) % 86400
                out = (out as NSString).replacingCharacters(in: m.range, with: String(format: "\"%02d:%02d:%02d\"", v / 3600, v / 60 % 60, v % 60))
            }
            return out
        }
        try? (demo.joined(separator: "\n") + "\n").write(toFile: a.tips, atomically: true, encoding: .utf8)
        try? "".write(toFile: a.inbox, atomically: true, encoding: .utf8)
    }
    return a
}

// PB-144: the themes and the shared components are in the PacenoteDesign package, which ships no font files. The app's
// fonts are in Contents/Resources/Fonts; outside the bundle (swift run, a debug build) the sources' Resources/Fonts.
// Set before any view draws (the shot modes below never reach AppDelegate).
PNFonts.directories.append(URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
    .deletingLastPathComponent().appendingPathComponent("Resources/Fonts"))

let args = CommandLine.arguments
// 0.10.0 (Meeting Sheet, smoke): `LiveTips --render-sheet-shots <outdir>` draws the Meeting Sheet screens offscreen
// into PNG files on demo data in <outdir>/work and exits (developer flag, see SheetShots.swift).
if let i = args.firstIndex(of: "--render-sheet-shots") {
    let out = i + 1 < args.count ? args[i + 1] : NSTemporaryDirectory() + "pacenote-sheet-shots"
    ShotDemo.start()        // PB-2: a frozen clock and fixed component and permission state, the same pictures every run
    SheetShots.prepare(out: out)
    let app = NSApplication.shared
    let d = MainActor.assumeIsolated { SheetShots(out: URL(fileURLWithPath: out)) }
    app.delegate = d
    app.setActivationPolicy(.accessory)
    app.run()
}
if let i = args.firstIndex(of: "--shots") {
    ShotDemo.start()        // PB-2: a frozen clock and fixed component and permission state, the same pictures every run
    ShotMode.prepareDemo()
    let app = NSApplication.shared
    let d = MainActor.assumeIsolated { ShotMode(out: URL(fileURLWithPath: i + 1 < args.count ? args[i + 1] : NSTemporaryDirectory() + "livetips-shots")) }
    app.delegate = d
    app.setActivationPolicy(.regular)
    app.run()
}
if args.contains("--prompter") || args.contains("--prompter-demo") {
    let app = NSApplication.shared
    let d = PrompterAppDelegate(pargs: prompterArgs(args))
    app.delegate = d
    app.setActivationPolicy(.regular)
    app.run()
}
if let i = args.firstIndex(of: "--stealth-window") {
    let hidden = !(i + 1 < args.count && args[i + 1] == "off")
    let app = NSApplication.shared
    let d = StealthDelegate(hidden: hidden)
    app.delegate = d
    app.setActivationPolicy(.regular)
    app.run()
}
// PB-428: `LiveTips --check-delete-window` measures the Delete call window's fitting size (see CallDeleteWindowCheck.swift).
if args.contains("--check-delete-window") {
    _ = NSApplication.shared
    exit(MainActor.assumeIsolated { CallDeleteWindowCheck.run() })
}
if let i = args.firstIndex(of: "--capture-test") {
    let n = i + 1 < args.count ? Int(args[i + 1]) ?? 5 : 5
    captureTest(seconds: n)
    exit(0)
}
// 0.9.1 QA: `LiveTips --google-selftest [<link>] [--meet <ISO start> <minutes>]` signs in with the connected Google
// accounts, lists calendars and events, reads the link into a temporary folder and prints only counts and sizes.
if let i = args.firstIndex(of: "--google-selftest") {
    let link = i + 1 < args.count && !args[i + 1].hasPrefix("--") ? args[i + 1] : ""
    var meetStart: Date?, meetMin = 60.0
    if let m = args.firstIndex(of: "--meet"), m + 1 < args.count {
        meetStart = ISO8601DateFormatter().date(from: args[m + 1])
        if m + 2 < args.count { meetMin = Double(args[m + 2]) ?? 60 }
    }
    MainActor.assumeIsolated {
        Task { @MainActor in
            let g = GoogleService.shared
            g.reload()
            await g.refreshAll()
            var out: [String: Any] = ["accounts": g.accounts.count, "scopesOK": g.accounts.map { $0.has(GoogleScopes.all.filter { $0 != "openid" }) },
                                      "calendars": g.calendars.count, "events": g.events.count, "errors": g.lastError.count]
            if !link.isEmpty {
                let dir = NSTemporaryDirectory() + "pacenote-google-selftest"
                let r = await g.readLinks(in: link, folder: dir)
                out["read"] = r.files.map { ["kind": $0.0.kind.rawValue, "bytes": ((try? FileManager.default.attributesOfItem(atPath: $0.1)[.size]) as? Int) ?? 0] }
                out["problems"] = r.problems.map { String($0.split(separator: ":").last ?? "").trimmingCharacters(in: .whitespaces) }
                for f in r.files { try? FileManager.default.removeItem(atPath: f.1) }
            }
            if let st = meetStart {
                do {
                    switch try await g.meet(code: nil, start: st, end: st.addingTimeInterval(meetMin * 60)) {
                    case .none: out["meet"] = "none"
                    case .one(let m): out["meet"] = ["participants": m.participants.count, "transcriptLines": m.transcript.split(separator: "\n").count]
                    case .ask(let list): out["meet"] = ["ask": list.count]
                    }
                } catch { out["meet"] = "error: " + error.localizedDescription }
            }
            let d = (try? JSONSerialization.data(withJSONObject: out, options: [.sortedKeys])) ?? Data()
            print(String(data: d, encoding: .utf8) ?? "{}")
            exit(0)
        }
    }
    RunLoop.main.run()
}
if let i = args.firstIndex(of: "--rec-bench") {      // 0.9.5 QA: call recording sizes, see CallRecorder.swift
    let out = i + 1 < args.count ? args[i + 1] : NSTemporaryDirectory() + "pacenote-rec-bench"
    let sec = i + 2 < args.count ? Double(args[i + 2]) ?? 15 : 15
    _ = NSApplication.shared
    RecBench.run(out: out, seconds: sec)
}
if let i = args.firstIndex(of: "--rec-drive-test"), i + 1 < args.count {   // 0.9.5 QA: does Google Drive process this video?
    let file = args[i + 1]
    let outPath = i + 2 < args.count ? args[i + 2] : NSTemporaryDirectory() + "pacenote-drive-test.json"
    MainActor.assumeIsolated {
        Task { @MainActor in
            let g = GoogleService.shared
            g.reload()
            await g.refreshAll()
            let r = await DriveRecordings.shared.testUpload(path: file)
            let d = (try? JSONSerialization.data(withJSONObject: r, options: [.sortedKeys, .prettyPrinted])) ?? Data()
            try? d.write(to: URL(fileURLWithPath: outPath))
            exit(0)
        }
    }
    RunLoop.main.run()
}
if let i = args.firstIndex(of: "--drive-b7b-test"), i + 2 < args.count {   // 0.11.0 QA: B7b against the live Drive
    let file = args[i + 1], outPath = args[i + 2]
    MainActor.assumeIsolated {
        Task { @MainActor in
            let g = GoogleService.shared
            g.reload()
            await g.refreshAll()
            let r = await DriveRecordings.shared.testB7b(path: file)
            let d = (try? JSONSerialization.data(withJSONObject: r, options: [.sortedKeys, .prettyPrinted])) ?? Data()
            try? d.write(to: URL(fileURLWithPath: outPath))
            exit(0)
        }
    }
    RunLoop.main.run()
}
if let i = args.firstIndex(of: "--call-folders-dry-run"), i + 1 < args.count {   // 0.26.2 (B6): what the launch migration would move
    let cfg = AppConfig.load(from: AppPaths.config)
    let text = CallMigration.preview(registry: ProjectRegistry.load(from: AppPaths.projects), appRoot: cfg.effectiveAppRoot(appSupport: AppPaths.support.path))
    try? text.write(toFile: args[i + 1], atomically: true, encoding: .utf8)
    exit(0)
}
if let i = args.firstIndex(of: "--drive-b7b-cleanup"), i + 2 < args.count {   // 0.11.0 QA: test files to the Drive trash
    let outPath = args[i + 1], ids = Array(args[(i + 2)...])
    MainActor.assumeIsolated {
        Task { @MainActor in
            let g = GoogleService.shared
            g.reload()
            await g.refreshAll()
            let r = await DriveRecordings.shared.testTrash(ids)
            let d = (try? JSONSerialization.data(withJSONObject: r, options: [.sortedKeys, .prettyPrinted])) ?? Data()
            try? d.write(to: URL(fileURLWithPath: outPath))
            exit(0)
        }
    }
    RunLoop.main.run()
}
if let i = args.firstIndex(of: "--account-test"), i + 1 < args.count {   // B7 QA: sign in, me, devices, refresh, sign out
    let outPath = args[i + 1]
    MainActor.assumeIsolated {
        Task { @MainActor in
            let a = PacenoteAccount.shared
            var out: [String: Any] = ["server": a.base.absoluteString, "app_version": PacenoteAccount.appVersion]
            func done() {
                let d = (try? JSONSerialization.data(withJSONObject: out, options: [.sortedKeys, .prettyPrinted])) ?? Data()
                try? d.write(to: URL(fileURLWithPath: outPath)); exit(0)
            }
            a.startSignIn()
            for _ in 0..<600 where !a.signedIn {      // up to 5 minutes for the browser
                if case .failed(let e) = a.signIn { out["sign_in_error"] = e; done() }
                try? await Task.sleep(nanoseconds: 500_000_000)
            }
            guard let s = a.session else { out["sign_in_error"] = "timeout"; done(); return }
            out["signed_in"] = true; out["email_domain"] = String(s.email.split(separator: "@").last ?? "")
            await a.refreshInfo()
            out["me_ok"] = a.me != nil; out["orgs"] = a.me?.orgs.map { ["kind": $0.kind, "role": $0.role, "plan": $0.plan] } ?? []
            out["devices"] = a.devices.count; out["this_device_listed"] = a.devices.contains { $0.current }
            out["problem_after_me"] = a.problem ?? ""
            // two requests at once after the access token expires: one refresh only, the session survives
            a.expireAccessForTest()
            async let x: String? = try? a.accessToken()
            async let y: String? = try? a.accessToken()
            let (t1, t2) = await (x, y)
            out["refresh_both_ok"] = t1 != nil && t2 != nil; out["refresh_same_token"] = t1 != nil && t1 == t2
            await a.refreshInfo()
            out["me_after_refresh_ok"] = a.me != nil && a.signedIn
            out["problem_after_refresh"] = a.problem ?? ""
            if args.contains("--keep") { out["kept_signed_in"] = true; done() }
            await a.signOut(everywhere: false)
            out["signed_out"] = !a.signedIn; out["notice"] = a.notice ?? ""
            done()
        }
    }
    RunLoop.main.run()
}
if args.contains("--probe") {
    probe(request: args.contains("--request"))
    exit(0)
}
CarryOverRunner.runAtLaunch()       // PB-278: before AppDelegate reads the support folder (Dev line: copy the old Volya settings once)
let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.run()

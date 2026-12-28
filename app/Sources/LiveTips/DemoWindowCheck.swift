import AppKit
import LiveTipsCore
import SwiftUI

// PB-446: the demo window check. `ShotMode` runs it only when named, alone, with LT_SHOTS_ONLY=pb446, and
// ends `--shots` with exit code 2 when a check fails (every line in shots.log, the result lines also on stderr).
// It opens Help > Demo call and Help > Demo presentation for real, through the menu's own entry (`AppDelegate.openDemo`),
// once with the components absent and once present (the engine paths of the config: a missing program, then an existing
// executable and folder, so `EngineGate.installed` says 0 and 1), with the PB-444 probe allowed for the check
// (`PrompterController.probeInShots`), and prints one line per window, numbers only:
//   demo <call|presentation> components <0|1>: probe <13 numbers of the page's probe + failed parts> applog <lines> view <web|fallback> paint <colours>
// `paint` is the number of distinct colours on a 24 x 24 grid of the web view's snapshot (1 = one plain colour, a white
// window; -1 = no snapshot). A window fails the check when its page has no script, no visible text, paints one colour,
// or was replaced by the fallback view, or when the probe never came. The probe's numbers are in the order documented
// at PrompterController.demoProbeJS.
// Fix round 2: two control windows (the call demo, components present) whose page is spoiled after it loaded:
//   control blank: the page's body is emptied (the page answers but shows nothing; caught by PB-444's code 3)
//   control stall: the page's script runs forever (the page loaded and then never answers again; the hole the review
//                  found: no time limit after didFinish, so the window stayed white with no line in app.log)
// Each must end in the fallback view with a "page did not load" line in app.log within `controlLimit`.
// The stall control runs last: its web process stays busy until the window is gone.
@MainActor
enum DemoWindowCheck {
    static let limit: Double = 24
    static let controlLimit: Double = 30

    static func paint(_ img: NSImage?) -> Int {
        guard let img, let cg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) else { return -1 }
        let rep = NSBitmapImageRep(cgImage: cg)
        guard rep.pixelsWide > 1, rep.pixelsHigh > 1 else { return -1 }
        var seen = Set<Int>()
        for gy in 0..<24 {
            for gx in 0..<24 {
                let x = (rep.pixelsWide - 1) * gx / 23, y = (rep.pixelsHigh - 1) * gy / 23
                guard let c = rep.colorAt(x: x, y: y)?.usingColorSpace(.sRGB) else { continue }
                let q = { (v: CGFloat) in Int((max(0, min(1, v)) * 15).rounded()) }
                seen.insert(q(c.redComponent) << 12 | q(c.greenComponent) << 8 | q(c.blueComponent) << 4 | q(c.alphaComponent))
            }
        }
        return seen.count
    }

    static func run(report: @escaping @MainActor (String) -> Void, finished: @escaping @MainActor (Bool) -> Void) {
        var failed = false
        func check(_ ok: Bool, _ what: String) {
            report((ok ? "ok   " : "FAIL ") + what)
            if !ok { failed = true }
        }
        let fm = FileManager.default
        let root = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("pb446-\(UUID().uuidString)")
        let dir = root.appendingPathComponent("sidecar"), py = dir.appendingPathComponent("python")
        try? fm.createDirectory(at: dir, withIntermediateDirectories: true)
        fm.createFile(atPath: py.path, contents: Data("#!/bin/sh\n".utf8), attributes: [.posixPermissions: 0o755])
        let model = SettingsWindow.model, engine0 = model.config.engine
        let delegate = AppDelegate()
        PrompterController.probeInShots = true
        func tidy() {
            PrompterController.probeInShots = false
            PrompterController.probeSink = nil
            delegate.tips?.window?.close()
            model.config.engine = engine0
            try? fm.removeItem(at: root)
        }
        func logLines(_ marker: String) -> Int {
            AppLog.queue.sync {}
            let text = (try? String(contentsOfFile: (AppLog.logs as NSString).appendingPathComponent("app.log"), encoding: .utf8)) ?? ""
            return text.components(separatedBy: "\n").filter { $0.contains(marker) }.count
        }
        func probeLines() -> Int { logLines("tips window: demo page probe") }
        func failLines() -> Int { logLines("tips window: page did not load (") }

        var cases: [(flag: String, name: String, present: Bool, control: String?)] = []
        for present in [false, true] {
            cases.append(("--prompter-demo", "call", present, nil)); cases.append(("--prompter-demo-presentation", "presentation", present, nil))
        }
        cases.append(("--prompter-demo", "call", false, nil))     // a fifth window: the first one again, to tell the order from the components
        cases.append(("--prompter-demo", "call", true, "blank"))
        cases.append(("--prompter-demo", "call", true, "stall"))

        func walk(_ i: Int) {
            if i >= cases.count {
                check(true, "\(cases.count) demo windows opened through the menu's entry")
                tidy(); finished(!failed); return
            }
            let c = cases[i]
            var e = AppConfig.Engine()
            e.sidecarPython = c.present ? py.path : root.appendingPathComponent("absent/python").path
            e.sidecarDir = c.present ? dir.path : root.appendingPathComponent("absent").path
            model.config.engine = e
            let installed = EngineGate.installed(model.config.engine)
            let before = probeLines(), failedBefore = failLines()
            var numbers: String?
            var done = false
            PrompterController.probeSink = { numbers = $0 }
            delegate.openDemo(c.flag)
            let started = Date()
            guard let w = delegate.tips else { check(false, "demo \(c.name): no window"); tidy(); finished(false); return }
            func goOn() {
                w.window.close()
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { MainActor.assumeIsolated { walk(i + 1) } }
            }

            if let ctl = c.control {
                // the page loads as usual, then it is spoiled: emptied (blank) or kept busy forever (stall)
                var spoiled = false
                func pollControl() {
                    let t = Date().timeIntervalSince(started)
                    let fallback = w.window.contentView !== w.web
                    if fallback || t > controlLimit {
                        let tag = "control \(ctl)"
                        report("\(tag): view \(fallback ? "fallback" : "web") applog-failed \(failLines() - failedBefore) seconds \(Int(t.rounded()))")
                        check(fallback, "\(tag): a demo page that \(ctl == "blank" ? "shows nothing" : "stops answering") after it loaded is replaced by the fallback view")
                        check(failLines() - failedBefore >= 1, "\(tag): app.log got the page did not load line")
                        goOn(); return
                    }
                    if !spoiled && w.pageReady && t > 1.5 {
                        spoiled = true
                        let js = ctl == "blank" ? "document.body.innerHTML = ''; 0" : "setTimeout(function () { for (;;) {} }, 0); 0"
                        w.web.evaluateJavaScript(js, completionHandler: nil)
                    }
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { MainActor.assumeIsolated { pollControl() } }
                }
                pollControl()
                return
            }

            func finish(_ timedOut: Bool) {
                guard !done else { return }
                done = true
                PrompterController.probeSink = nil
                func line(_ n: String, _ paint: Int) {
                    let view = w.window.contentView === w.web ? "web" : "fallback"
                    let logged = probeLines() - before
                    let tag = "demo \(c.name) components \(installed ? 1 : 0)"
                    report("\(tag): probe \(n) applog \(logged) view \(view) paint \(paint)")
                    let p = n.split(separator: " ").map { Int($0) ?? -1 }
                    check(installed == c.present, "\(tag): the components are \(c.present ? "present" : "absent") on disk")
                    check(p.count >= 13 && p[0] == 1 && p[2] > 0 && view == "web" && !timedOut, "\(tag): the page started, shows text and is not replaced (script \(p.first ?? -1), text \(p.count > 2 ? p[2] : -1), view \(view), probe came \(!timedOut))")
                    check(paint != 1, "\(tag): the window paints more than one colour (\(paint))")
                    check(logged >= 1, "\(tag): app.log got the probe line (\(logged))")
                    goOn()
                }
                let n = numbers.map { $0.isEmpty ? "empty" : $0 } ?? "none"     // none: no probe came in time (the page never answered)
                if w.window.contentView === w.web, let web = w.web {
                    var lined = false      // a snapshot that never comes back does not hold the step: paint -1 after 3 s
                    func once(_ p: Int) { if !lined { lined = true; line(n, p) } }
                    web.takeSnapshot(with: nil) { img, _ in MainActor.assumeIsolated { once(paint(img)) } }
                    DispatchQueue.main.asyncAfter(deadline: .now() + 3) { MainActor.assumeIsolated { once(-1) } }
                } else {
                    line(n, -1)
                }
            }
            func poll() {
                if numbers != nil { DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) { MainActor.assumeIsolated { finish(false) } }; return }
                if Date().timeIntervalSince(started) > limit { finish(true); return }
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { MainActor.assumeIsolated { poll() } }
            }
            poll()
        }
        walk(0)
    }
}

extension ShotMode {
    /// PB-446: the result lines (one per window, numbers only) go to shots.log and stderr, a failure ends --shots with exit code 2.
    func demoWindowProbe() {
        var fails: [String] = []
        func err(_ m: String) { FileHandle.standardError.write((m + "\n").data(using: .utf8)!) }
        DemoWindowCheck.run(report: { [unowned self] line in
            self.log("pb446 " + line); err("pb446 " + line)
            if line.hasPrefix("FAIL") { fails.append(String(line.dropFirst(5))) }
        }, finished: { [unowned self] ok in
            if ok { let m = "pb446 demo window check: OK, 0 failed"; self.log(m); err(m); self.next(); return }
            let m = "FAILED pb446 demo window check, \(fails.count) failed: " + fails.prefix(8).joined(separator: "; ")
            self.log(m); err(m)
            exit(2)
        })
    }
}

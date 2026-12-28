import AppKit
import LiveTipsCore
import SwiftUI

// PB-446: the demo window check. `ShotMode` runs it as the first step of `--shots` (alone with LT_SHOTS_ONLY=pb446) and
// ends `--shots` with exit code 2 when a check fails (every line in shots.log, the result lines also on stderr).
// It opens Help > Demo call and Help > Demo presentation for real, through the menu's own entry (`AppDelegate.openDemo`),
// once with the components absent and once present (the engine paths of the config: a missing program, then an existing
// executable and folder, so `EngineGate.installed` says 0 and 1), with the PB-444 probe allowed for the check
// (`PrompterController.probeInShots`), and prints one line per window, numbers only:
//   demo <call|presentation> components <0|1>: probe <13 numbers of the page's probe + failed parts> applog <lines> view <web|fallback>
// A window fails the check when its page has no script, no visible text, or was replaced by the fallback view, or when
// the probe never came. The probe's numbers are in the order documented at PrompterController.demoProbeJS.
@MainActor
enum DemoWindowCheck {
    static let limit: Double = 16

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
        func probeLines() -> Int {
            AppLog.queue.sync {}
            let text = (try? String(contentsOfFile: (AppLog.logs as NSString).appendingPathComponent("app.log"), encoding: .utf8)) ?? ""
            return text.components(separatedBy: "\n").filter { $0.contains("tips window: demo page probe") }.count
        }

        var cases: [(flag: String, name: String, present: Bool)] = []
        for present in [false, true] {
            cases.append(("--prompter-demo", "call", present)); cases.append(("--prompter-demo-presentation", "presentation", present))
        }
        cases.append(("--prompter-demo", "call", false))     // a fifth window: the first one again, to tell the order from the components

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
            let before = probeLines()
            var numbers: String?
            var done = false
            PrompterController.probeSink = { numbers = $0 }
            delegate.openDemo(c.flag)
            let started = Date()
            func finish(_ timedOut: Bool) {
                guard !done else { return }
                done = true
                PrompterController.probeSink = nil
                guard let w = delegate.tips else { check(false, "demo \(c.name): no window"); tidy(); finished(false); return }
                func line(_ n: String) {
                    let view = w.window.contentView === w.web ? "web" : "fallback"
                    let logged = probeLines() - before
                    let tag = "demo \(c.name) components \(installed ? 1 : 0)"
                    report("\(tag): probe \(n) applog \(logged) view \(view)")
                    let p = n.split(separator: " ").map { Int($0) ?? -1 }
                    check(installed == c.present, "\(tag): the components are \(c.present ? "present" : "absent") on disk")
                    check(p.count >= 13 && p[0] == 1 && p[2] > 0 && view == "web" && !timedOut, "\(tag): the page started, shows text and is not replaced (script \(p.first ?? -1), text \(p.count > 2 ? p[2] : -1), view \(view), probe came \(!timedOut))")
                    check(logged >= 1, "\(tag): app.log got the probe line (\(logged))")
                    w.window.close()
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { MainActor.assumeIsolated { walk(i + 1) } }
                }
                if let n = numbers { line(n); return }
                line("none")      // no probe came in time (the page never answered): a failed window, the step goes on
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
            let m = "FAILED pb446 demo window check, \(fails.count) failed: " + fails.prefix(6).joined(separator: "; ")
            self.log(m); err(m)
            exit(2)
        })
    }
}

import Foundation
import LiveTipsCore
import WebKit

/// PB-2: the fixed component and permission state of the shot modes (`--shots`, `--render-sheet-shots`), so onboarding,
/// Settings > Components and Settings > AI draw the same on every run and on every Mac. Only with `ShotDemo.active`
/// (set in `main.swift`); the live checks (setup.sh check, Ollama, spctl, disk sizes, permissions) are skipped then.
/// Demo state: every required part installed, the call agent installed, the link downloader and the local model not
/// installed, the app notarized, the permissions granted (OnboardingModel).
@MainActor
enum ShotDemoState {
    static let sizesMB: [String: Int64] = ["python": 48, "core": 12, "venv": 690, "recorder": 9, "tips": 3, "whisper": 1540,
                                           "localai": 2270, "voices": 96, "agent": 320]

    /// The demo folder of the running shot mode (`/Users/Shared/LiveTipsDemo` or `<out>/work`), set by its prepare step.
    nonisolated(unsafe) static var root: String?

    /// File dates on the frozen clock: every file and folder in the demo folder written after the frozen instant (by
    /// the real clock) gets the frozen instant minus 10 minutes, so a brief's "ready at", a preparation's age and the
    /// call history read the same times every run. Called after the demo files are written and before every picture.
    nonisolated static func stampFiles() {
        guard let base = ShotDemo.frozen, let root else { return }
        let fm = FileManager.default, t = base.addingTimeInterval(-600)
        guard let e = fm.enumerator(atPath: root) else { return }
        var paths: [String] = []
        while let rel = e.nextObject() as? String { paths.append(root + "/" + rel) }
        for p in paths {
            guard let m = (try? fm.attributesOfItem(atPath: p))?[.modificationDate] as? Date, m > base else { continue }
            try? fm.setAttributes([.modificationDate: t, .creationDate: t], ofItemAtPath: p)
        }
    }

    /// One file on the frozen clock, for demo files written outside `root` (the preparation document in `out`).
    nonisolated static func stamp(_ path: String) {
        guard let base = ShotDemo.frozen else { return }
        let t = base.addingTimeInterval(-600)
        try? FileManager.default.setAttributes([.modificationDate: t, .creationDate: t], ofItemAtPath: path)
    }

    /// A folder the shot mode may delete before a run: absent, or holding what an earlier shot run wrote (its marker or
    /// its support config). Any other folder at `<out>/work` is left alone.
    nonisolated static func isShotWorkFolder(_ path: String) -> Bool {
        let fm = FileManager.default
        guard fm.fileExists(atPath: path) else { return true }
        return fm.fileExists(atPath: path + "/" + workMarker) || fm.fileExists(atPath: path + "/support/config.json")
    }
    nonisolated static let workMarker = ".pacenote-sheet-shots"

    static func apply() {
        guard ShotDemo.active else { return }
        let s = SetupWindow.model
        s.steps = s.steps.map { var x = $0; x.state = .ok; x.detail = ""; return x }
        s.tools = s.tools.map { var x = $0; x.state = .ok; x.detail = ""; return x }
        let oc = OptionalComponents.shared
        oc.states = ["agent": .installed("0.1"), "link_downloader": .missing]
        oc.sizes = sizesMB.mapValues { $0 * 1_000_000 }
        AppSignature.shared.kind = .notarized
    }

    /// Waits for content before a capture: after `seconds`, the background loads started so far (the call history, Home's
    /// caches, the stores) finish and their results reach the main thread, then one more main-loop pass for the layout.
    /// At most `limit` seconds more, so a long background job never stops the run.
    static func settle(after seconds: Double, limit: Double = 5, _ then: @escaping @MainActor () -> Void) {
        DispatchQueue.main.asyncAfter(deadline: .now() + seconds) {
            var fired = false
            let fire = { @MainActor in if !fired { fired = true; then() } }
            let g = DispatchGroup()
            for q in [BackgroundIO.pollQueue, BackgroundIO.sheetQueue, BackgroundIO.registerQueue, BackgroundIO.saveQueue] {
                g.enter(); q.async { g.leave() }
            }
            g.enter(); BackgroundIO.workQueue.async(flags: .barrier) { g.leave() }
            g.notify(queue: BackgroundIO.workQueue) {
                stampFiles()
                DispatchQueue.main.async { MainActor.assumeIsolated { fire() } }
            }
            DispatchQueue.main.asyncAfter(deadline: .now() + limit) {
                MainActor.assumeIsolated {
                    // a picture taken before the loads finished explains a flaky shot
                    if !fired { NSLog("PB-2 shot demo: background loads still running after %.1f s, capturing anyway", limit) }
                    fire()
                }
            }
        }
    }

    /// Waits until the page is loaded and its fonts are ready (at most `limit` seconds), then `then`.
    static func webReady(_ web: WKWebView, limit: Double = 3, _ then: @escaping @MainActor () -> Void) {
        let start = Date()
        func poll() {
            web.evaluateJavaScript("document.readyState === 'complete' && (!document.fonts || document.fonts.status === 'loaded')") { r, _ in
                MainActor.assumeIsolated {
                    if (r as? Bool) == true { then(); return }
                    if Date().timeIntervalSince(start) > limit {
                        NSLog("PB-2 shot demo: page or fonts not ready after %.1f s, capturing anyway", limit)
                        then(); return
                    }
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.1) { MainActor.assumeIsolated { poll() } }
                }
            }
        }
        poll()
    }
}

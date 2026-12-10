import AppKit
import LiveTipsCore

/// PB-206 (0.32.0 S3, A5): the Screen & System Audio Recording switch makes macOS offer "Quit & Reopen" and sometimes
/// quit the app without reopening it. Before the prompt the app says so, writes a marker file (the time) and starts a
/// detached shell that outlives it (the warning is the caption next to the button on the step, no NSAlert); at the next launch the marker is read once (resume on the permissions step) and
/// removed. If the app quit and nobody reopened it, the shell opens it a few seconds later (only while the marker is
/// still there). The onboarding step itself is saved by OnboardingModel.step (stepKey), as before.
@MainActor
enum ScreenGrantFlow {
    /// true when this launch followed a fresh marker: the onboarding says "Pacenote reopened".
    static private(set) var reopened = false
    private static var watcherStartedAt: Date?
    private static var armed = false

    static var markerURL: URL { AppPaths.support.appendingPathComponent(".screen-grant-pending") }

    /// The click on "Allow screen recording": the marker, then the macOS prompt. The step has already said, next to the
    /// button, that macOS may quit and reopen the app (design r1: no second warning).
    static func request() {
        guard !ScreenPermission.granted() else { return }
        arm()
        if !ScreenPermission.request() { ScreenPermission.openSettings() }
    }

    static func arm() {
        guard !ShotDemo.active else { return }
        let text = String(Date().timeIntervalSince1970)
        do { try text.write(to: markerURL, atomically: true, encoding: .utf8) } catch {
            AppLog.app("screen grant: could not save the marker (\(error.localizedDescription))"); return
        }
        armed = true
        AppLog.app("screen grant: prompt armed, step \(UserDefaults.standard.integer(forKey: OnboardingModel.stepKey))")
        startWatcher()
    }

    /// Nothing waits for a prompt any more (granted while the app was alive, or the person left the step). Called from
    /// the permissions timer every 2 s, so it touches the disk only when this run armed the marker.
    static func disarm() {
        guard armed else { return }
        armed = false
        try? FileManager.default.removeItem(at: markerURL)     // our own marker file
        AppLog.app("screen grant: marker cleared")
    }

    /// The person chose Quit (the app menu, the menu bar panel): that quit is theirs, so the relauncher must not bring the
    /// app back. macOS's own Quit & Reopen does not come through these items and keeps the marker.
    static func quitByPerson() {
        disarm()
        NSApp.terminate(nil)
    }

    /// At launch: was the last exit during a permission prompt? Reads the marker once and removes it.
    static func consumeAtLaunch() {
        let text = try? String(contentsOf: markerURL, encoding: .utf8)
        guard text != nil else { return }
        try? FileManager.default.removeItem(at: markerURL)
        let armed = ScreenGrantRelaunch.parse(marker: text)
        reopened = ScreenGrantRelaunch.isFresh(armedAt: armed, now: Date().timeIntervalSince1970)
        AppLog.app("screen grant: launch after a prompt, fresh=\(reopened)")
    }

    /// The onboarding step to open on, with the marker taken into account.
    static func resumeStep(saved: Int?, count: Int) -> Int {
        ScreenGrantRelaunch.resumeStep(saved: saved, count: count, permissions: OnboardingModel.Step.permissions.rawValue,
                                       armedAt: reopened ? Date().timeIntervalSince1970 : nil, now: Date().timeIntervalSince1970)
    }

    private static func startWatcher() {
        // one watcher covers the whole window; a later arming after it ran out starts another
        if let s = watcherStartedAt, Date().timeIntervalSince(s) < ScreenGrantRelaunch.window - 30 { return }
        watcherStartedAt = Date()
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/bin/sh")
        p.arguments = ["-c", ScreenGrantRelaunch.watcherScript(pid: ProcessInfo.processInfo.processIdentifier,
                                                              marker: markerURL.path, bundle: Bundle.main.bundlePath)]
        p.standardInput = FileHandle.nullDevice; p.standardOutput = FileHandle.nullDevice; p.standardError = FileHandle.nullDevice
        do { try p.run() } catch { AppLog.app("screen grant: relauncher did not start (\(error.localizedDescription))"); watcherStartedAt = nil }
    }

}

import Foundation

/// PB-206 (0.32.0 S3): where the running copy of the app lives, and what to do about it. Pure logic; the move itself
/// (copy, verify, relaunch) is LiveTips/MoveToApplications.swift.
///
/// A copy started from a disk image is read-only: Sparkle cannot replace it and the engine folder follows a mount that
/// disappears. A quarantined app opened from Downloads runs from a random read-only mount (App Translocation) with the
/// same two problems. Both are fixed by living in /Applications.
public enum AppLocation {
    public enum Kind: Equatable {
        case applications       // /Applications or ~/Applications: where it should be
        case translocated       // macOS runs a quarantined app from /private/var/folders/.../AppTranslocation/<id>/d/
        case diskImage          // a read-only volume under /Volumes (a mounted DMG)
        case downloads          // ~/Downloads
        case other              // anywhere else (a work folder, the Desktop, an external disk): the person's choice
        case notABundle         // swift run, a debug build, CoreChecks: not an .app
    }

    public static func classify(path: String, home: String, isReadOnlyVolume: Bool = false) -> Kind {
        let p = trimmed(path)
        guard p.hasSuffix(".app") else { return .notABundle }
        if p.contains("/AppTranslocation/") { return .translocated }
        let h = trimmed(home)
        if p.hasPrefix("/Applications/") || (!h.isEmpty && p.hasPrefix(h + "/Applications/")) { return .applications }
        if p.hasPrefix("/Volumes/") && isReadOnlyVolume { return .diskImage }
        if !h.isEmpty && p.hasPrefix(h + "/Downloads/") { return .downloads }
        return .other
    }

    /// Whether to ask now. A disk image and a translocated copy always ask (they cannot update); a copy in Downloads
    /// asks until the person says "Not now" for that exact path, then stays quiet until the app is somewhere else.
    public static func shouldOffer(kind: Kind, path: String, declinedPath: String?) -> Bool {
        switch kind {
        case .diskImage, .translocated: return true
        case .downloads: return declinedPath.map { trimmed($0) != trimmed(path) } ?? true
        case .applications, .other, .notABundle: return false
        }
    }

    /// Where the copy goes: the same file name in the Applications folder.
    public static func destination(bundleName: String, applications: String = "/Applications") -> String {
        trimmed(applications) + "/" + bundleName
    }

    /// The temporary name next to the destination: the copy is checked under this name and renamed only when it passes.
    public static func partialName(bundleName: String, token: String) -> String { ".\(bundleName).moving-\(token)" }

    /// The copy is the same app: same identifier, same build, an executable of the same size.
    public static func copyMatches(sourceID: String, sourceBuild: String, sourceExecutableBytes: Int64,
                                   copyID: String?, copyBuild: String?, copyExecutableBytes: Int64?) -> Bool {
        guard let copyID, let copyBuild, let copyExecutableBytes else { return false }
        return copyID == sourceID && copyBuild == sourceBuild && copyExecutableBytes == sourceExecutableBytes && sourceExecutableBytes > 0
    }

    private static func trimmed(_ s: String) -> String {
        var t = s
        while t.count > 1 && t.hasSuffix("/") { t.removeLast() }
        return t
    }
}

/// PB-206 (0.32.0 S3, A4 A5): macOS may quit the app (and reopen it) right after Screen & System Audio Recording is
/// switched on. The step is saved by the onboarding itself; this is the marker that says "a permission prompt is open",
/// the step to resume on and the one-shot relauncher for the case where macOS quits the app and does not reopen it.
public enum ScreenGrantRelaunch {
    /// How long a marker counts: the person has this long to turn the switch on and answer "Quit & Reopen".
    public static let window: TimeInterval = 300

    public static func isFresh(armedAt: TimeInterval?, now: TimeInterval) -> Bool {
        guard let a = armedAt else { return false }
        return now >= a && now - a <= window
    }

    /// The marker file holds the arming time (seconds since 1970) as text.
    public static func parse(marker: String?) -> TimeInterval? {
        guard let m = marker?.trimmingCharacters(in: .whitespacesAndNewlines), let v = Double(m), v > 0 else { return nil }
        return v
    }

    /// Which onboarding step to open. A fresh marker with no saved step goes to the permissions step; otherwise the
    /// saved step (clamped) as before. `permissions` is the raw value of that step.
    public static func resumeStep(saved: Int?, count: Int, permissions: Int, armedAt: TimeInterval?, now: TimeInterval) -> Int {
        if saved == nil && isFresh(armedAt: armedAt, now: now) { return min(max(0, permissions), max(count - 1, 0)) }
        return OnboardingResume.step(saved: saved, count: count)
    }

    /// Steps on which the marker may stay armed; leaving them disarms it (nothing is waiting for a prompt any more).
    public static func keepsArmed(stepRaw: Int, permissions: Int, calls: Int) -> Bool { stepRaw == permissions || stepRaw == calls }

    /// The detached shell that outlives the app: waits for `pid` to end (up to the window), waits a few seconds for
    /// macOS to reopen the app by itself, and opens the app only when the marker is still there. The new process
    /// removes the marker at launch, so a reopen by macOS is never doubled; plain `open` (no -n) only activates a
    /// running app.
    public static func watcherScript(pid: Int32, marker: String, bundle: String) -> String {
        let limit = Int(window * 2)
        return "i=0; while kill -0 \(pid) 2>/dev/null; do i=$((i+1)); [ $i -gt \(limit) ] && exit 0; sleep 0.5; done; sleep 4; "
            + "if [ -f \(shellQuote(marker)) ]; then rm -f \(shellQuote(marker)); /usr/bin/open \(shellQuote(bundle)); fi"
    }

    public static func shellQuote(_ s: String) -> String { "'" + s.replacingOccurrences(of: "'", with: "'\\''") + "'" }
}

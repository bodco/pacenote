import AppKit
import LiveTipsCore

/// PB-206 (0.32.0 S3, A4): the first start from a disk image, Downloads or a translocated path offers to move the app to
/// /Applications and open the copy. The copy is made next to the destination under a temporary name, checked, stripped
/// of the download quarantine (so macOS does not translocate it again) and renamed; the original is never touched. A
/// copy that is already in /Applications is replaced only after a question, and the old one goes to the Trash.
/// Sparkle needs nothing special: it updates the bundle the running process was started from (UpdateService creates
/// SPUStandardUpdaterController with the default host, no bundle path is saved), so the copy in /Applications updates itself.
@MainActor
enum MoveToApplications {
    static let declinedKey = "moveToApplicationsDeclined"
    private static var working = false

    static func offerIfNeeded() {
        guard !ShotDemo.active, !working else { return }
        let url = Bundle.main.bundleURL
        let ro = (try? url.resourceValues(forKeys: [.volumeIsReadOnlyKey]).volumeIsReadOnly) ?? false
        let kind = AppLocation.classify(path: url.path, home: NSHomeDirectory(), isReadOnlyVolume: ro)
        let d = UserDefaults.standard
        guard AppLocation.shouldOffer(kind: kind, path: url.path, declinedPath: d.string(forKey: declinedKey)) else { return }
        AppLog.app("move to Applications: offered (\(kind)) from \(url.path)")
        let place: String
        switch kind {
        case .diskImage: place = L("move.where.diskImage")
        case .downloads: place = L("move.where.downloads")
        default: place = L("move.where.translocated")
        }
        let a = NSAlert()
        a.messageText = L("move.title", ["app": appName])
        a.informativeText = L("move.body", ["app": appName, "where": place])
        a.addButton(withTitle: L("move.move"))
        a.addButton(withTitle: L("move.notNow"))
        NSApp.activate(ignoringOtherApps: true)
        guard a.runModal() == .alertFirstButtonReturn else {
            d.set(url.path, forKey: declinedKey)
            AppLog.app("move to Applications: not now")
            return
        }
        move(from: url)
    }

    private static var appName: String { (Bundle.main.infoDictionary?["CFBundleName"] as? String) ?? "Pacenote" }

    private static func move(from source: URL) {
        let fm = FileManager.default
        let name = source.lastPathComponent
        let dest = URL(fileURLWithPath: AppLocation.destination(bundleName: name))
        var replaceOld = false
        if fm.fileExists(atPath: dest.path) {
            let runningCopy = NSRunningApplication.runningApplications(withBundleIdentifier: Bundle.main.bundleIdentifier ?? "")
                .first { $0.bundleURL?.standardizedFileURL == dest.standardizedFileURL }
            let a = NSAlert()
            a.messageText = L("move.exists.title", ["app": appName])
            a.informativeText = L(runningCopy != nil ? "move.exists.running" : "move.exists.body", ["app": appName])
            a.addButton(withTitle: L("move.exists.open"))
            if runningCopy == nil { a.addButton(withTitle: L("move.exists.replace")) }
            a.addButton(withTitle: L("common.cancel"))
            let r = a.runModal()
            if r == .alertFirstButtonReturn {
                if let runningCopy {        // already running: bring it forward, never a second instance
                    runningCopy.activate()
                    NSApp.terminate(nil)
                } else { relaunch(dest) }
                return
            }
            guard runningCopy == nil, r == .alertSecondButtonReturn else { return }
            replaceOld = true
        }
        let replace = replaceOld
        working = true
        let token = String(UUID().uuidString.prefix(8))
        let partial = URL(fileURLWithPath: AppLocation.destination(bundleName: AppLocation.partialName(bundleName: name, token: token)))
        // A modal session, so nothing else in the launch (engine paths, the updater, the sign-in window) starts in a
        // copy that is about to quit; it ends when the copy has been made and checked.
        let panel = ProgressPanel(L("move.progress", ["app": appName]))
        DispatchQueue.global(qos: .userInitiated).async {
            let r = copyAndCheck(source: source, partial: partial)
            DispatchQueue.main.async { MainActor.assumeIsolated { panel.finish(r) } }
        }
        panel.runModal()
        func fail(_ why: String) {
            working = false
            try? FileManager.default.removeItem(at: partial)      // our own unfinished copy, nothing else
            UserDefaults.standard.set(source.path, forKey: declinedKey)      // a failed move does not ask again on every launch
            AppLog.app("move to Applications: failed (\(why))")
            let a = NSAlert()
            a.messageText = L("move.failed.title", ["app": appName])
            a.informativeText = L("move.failed.body", ["why": why])
            a.runModal()
        }
        switch panel.result {
        case .none: fail("no result")
        case .some(.failure(let why)): fail(why.description)
        case .some(.success):
            do {
                if replace { try FileManager.default.trashItem(at: dest, resultingItemURL: nil) }     // never deleted: the Trash
                try FileManager.default.moveItem(at: partial, to: dest)
                AppLog.app("move to Applications: copied to \(dest.path)")
                relaunch(dest)
            } catch { fail(error.localizedDescription) }
        }
    }

    /// Off the main thread. Copy, take off the quarantine, check that the copy is the same app.
    nonisolated private static func copyAndCheck(source: URL, partial: URL) -> Result<Void, MoveError> {
        let fm = FileManager.default
        do { try fm.copyItem(at: source, to: partial) } catch { return .failure(MoveError(error.localizedDescription)) }
        _ = run("/usr/bin/xattr", ["-dr", "com.apple.quarantine", partial.path])      // the copy is the person's own choice, not a new download
        func info(_ app: URL) -> (id: String?, build: String?, exeBytes: Int64?) {
            guard let d = NSDictionary(contentsOf: app.appendingPathComponent("Contents/Info.plist")) else { return (nil, nil, nil) }
            let exe = d["CFBundleExecutable"] as? String ?? ""
            let attrs = try? fm.attributesOfItem(atPath: app.appendingPathComponent("Contents/MacOS/" + exe).path)
            let size = (attrs?[.size] as? NSNumber)?.int64Value
            return (d["CFBundleIdentifier"] as? String, d["CFBundleVersion"] as? String, size)
        }
        let s = info(source), c = info(partial)
        guard AppLocation.copyMatches(sourceID: s.id ?? "", sourceBuild: s.build ?? "", sourceExecutableBytes: s.exeBytes ?? 0,
                                      copyID: c.id, copyBuild: c.build, copyExecutableBytes: c.exeBytes) else {
            return .failure(MoveError(L("move.failed.verify")))
        }
        // a signed original must give a signed copy
        if run("/usr/bin/codesign", ["--verify", "--deep", "--strict", source.path]) == 0,
           run("/usr/bin/codesign", ["--verify", "--deep", "--strict", partial.path]) != 0 {
            return .failure(MoveError(L("move.failed.verify")))
        }
        return .success(())
    }

    struct MoveError: Error, CustomStringConvertible {
        let description: String
        init(_ d: String) { description = d }
    }

    nonisolated private static func run(_ tool: String, _ args: [String]) -> Int32 {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: tool)
        p.arguments = args
        p.standardOutput = FileHandle.nullDevice; p.standardError = FileHandle.nullDevice
        guard (try? p.run()) != nil else { return -1 }
        p.waitUntilExit()
        return p.terminationStatus
    }

    /// Opens the copy as a new instance (this one is still running), then quits this one. If the copy cannot open, this
    /// copy stays and says so; the original is never removed.
    private static func relaunch(_ app: URL) {
        let c = NSWorkspace.OpenConfiguration()
        c.createsNewApplicationInstance = true
        c.activates = true
        NSWorkspace.shared.openApplication(at: app, configuration: c) { _, error in
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    working = false
                    if let error {
                        AppLog.app("move to Applications: could not open the copy (\(error.localizedDescription))")
                        let a = NSAlert()
                        a.messageText = L("move.failed.title", ["app": appName])
                        a.informativeText = L("move.failed.body", ["why": error.localizedDescription])
                        a.runModal()
                    } else {
                        AppLog.app("move to Applications: opened \(app.path), quitting this copy")
                        NSApp.terminate(nil)
                    }
                }
            }
        }
    }
}

/// A small modal window with a spinner while the copy runs; `finish` stores the result and ends the session.
@MainActor
private final class ProgressPanel {
    private let window: NSWindow
    private(set) var result: Result<Void, MoveToApplications.MoveError>?
    init(_ text: String) {
        let label = NSTextField(labelWithString: text)
        let spinner = NSProgressIndicator()
        spinner.style = .spinning; spinner.isIndeterminate = true; spinner.startAnimation(nil)
        let stack = NSStackView(views: [spinner, label])
        stack.orientation = .horizontal; stack.spacing = 12; stack.edgeInsets = NSEdgeInsets(top: 20, left: 24, bottom: 20, right: 24)
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 320, height: 80), styleMask: [.titled], backing: .buffered, defer: false)
        window.contentView = stack
        window.title = Bundle.main.infoDictionary?["CFBundleName"] as? String ?? "Pacenote"
        window.isReleasedWhenClosed = false
    }
    func runModal() { window.center(); NSApp.activate(ignoringOtherApps: true); NSApp.runModal(for: window); window.orderOut(nil) }
    func finish(_ r: Result<Void, MoveToApplications.MoveError>) { result = r; NSApp.stopModal() }
}

import AppKit
import AVFoundation
import EventKit
import LiveTipsCore

/// PB-205 (0.32.0 S2): the process and file side of LiveTipsCore.SystemCheck. One probe of the audio helper shared by
/// CallEngine.ensureAudioHelper (a call start), the first onboarding screen and Copy diagnostics. Everything that reads
/// a file or starts a process is nonisolated: callers run it off the main thread.
enum SystemProbe {
    struct Outcome {
        /// nil: the helper starts. Otherwise what macOS did to it.
        var failure: SystemCheck.Probe?
        /// The line PB-200 writes to logs/recorder.log ("killed by signal 9, stderr: ..."), empty when it starts.
        var note = ""
    }

    /// Runs `<bin> --help` and waits up to `timeout` s. Still running after that, or any normal exit, counts as "starts";
    /// a kill by a signal or a start error is a failure (the same rule CallEngine always had).
    nonisolated static func probeHelper(at bin: String, timeout: TimeInterval = 4) -> Outcome {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: bin)
        p.arguments = ["--help"]
        p.standardOutput = FileHandle.nullDevice
        let err = Pipe()
        p.standardError = err
        do { try p.run() } catch {
            return Outcome(failure: SystemCheck.Probe(startErrno: errnoOf(error)), note: "could not start: \(error.localizedDescription)")
        }
        let deadline = Date().addingTimeInterval(timeout)
        while p.isRunning && Date() < deadline { usleep(50_000) }
        if p.isRunning {   // PB-216: still running at the deadline is waiting for macOS approval, never a success
            p.terminate(); usleep(200_000); if p.isRunning { kill(p.processIdentifier, SIGKILL) }
            return Outcome(failure: SystemCheck.Probe(), note: HelperProbe.logNote(.stillRunning))
        }
        guard p.terminationReason == .uncaughtSignal else { return Outcome() }
        // dyld names the needed macOS near the top, before a long "tried:" list: classify on up to 4 KB, log the last 600 bytes
        let all = String(decoding: err.fileHandleForReading.readDataToEndOfFile().prefix(4096), as: UTF8.self)
            .trimmingCharacters(in: .whitespacesAndNewlines)
        let tail = String(decoding: Array(all.utf8.suffix(600)), as: UTF8.self)
        return Outcome(failure: SystemCheck.Probe(signal: p.terminationStatus, stderr: all),
                       note: "killed by signal \(p.terminationStatus)" + (tail.isEmpty ? "" : ", stderr: " + tail))
    }

    /// Permission errors of Process.run: a POSIX EPERM or EACCES, or the Cocoa "no permission" codes.
    nonisolated static func errnoOf(_ e: Error) -> Int32? {
        let ns = e as NSError
        if ns.domain == NSPOSIXErrorDomain { return Int32(ns.code) }
        if let u = ns.userInfo[NSUnderlyingErrorKey] as? NSError, u.domain == NSPOSIXErrorDomain { return Int32(u.code) }
        if ns.domain == NSCocoaErrorDomain && [257, 513].contains(ns.code) { return 13 }
        return nil
    }

    /// The helper the app ships (before any component is installed): Contents/Helpers/audiocap.
    nonisolated static var bundledHelper: String? {
        let p = Bundle.main.bundleURL.appendingPathComponent("Contents/Helpers/audiocap").path
        return FileManager.default.isExecutableFile(atPath: p) ? p : nil
    }

    nonisolated static var appleSilicon: Bool {
        var v: Int32 = 0, size = MemoryLayout<Int32>.size
        sysctlbyname("hw.optional.arm64", &v, &size, nil, 0)
        return v == 1
    }

    nonisolated static func sysctlString(_ name: String) -> String {
        var size = 0
        guard sysctlbyname(name, nil, &size, nil, 0) == 0, size > 0 else { return "" }
        var buf = [CChar](repeating: 0, count: size)
        guard sysctlbyname(name, &buf, &size, nil, 0) == 0 else { return "" }
        return String(cString: buf)
    }

    nonisolated static func osVersion() -> (major: Int, minor: Int, patch: Int) {
        let v = ProcessInfo.processInfo.operatingSystemVersion
        return (v.majorVersion, v.minorVersion, v.patchVersion)
    }

    /// The first onboarding screen: this Mac against the supported range, plus the minimum macOS of the bundled helper.
    /// The helper is read, never started: in a downloaded app it waits for Gatekeeper's Open Anyway (PB-214) and a
    /// run would put that prompt on screen in the middle of onboarding and hang past the probe time.
    nonisolated static func systemCheck() -> SystemCheck.Result {
        let v = osVersion()
        var state = SystemCheck.HelperState.notProbed
        if let bin = bundledHelper, let d = try? Data(contentsOf: URL(fileURLWithPath: bin), options: .mappedIfSafe) {
            let running = "\(v.major).\(v.minor).\(v.patch)"
            if let needed = SystemCheck.minos(ofMachO: d).first(where: { SystemCheck.isNewer($0, than: running) }) {
                state = .failed(.newerMacOS(needed: needed))
            } else { state = .starts }
        }
        return SystemCheck.check(os: (v.major, v.minor), appleSilicon: appleSilicon, helper: state)
    }

    /// Name and minimum macOS of every helper: the files of Contents/Helpers in the app and of bin/ in the app folder.
    nonisolated static func helperMinos(appRoot: String) -> [(name: String, minos: String)] {
        var out: [(name: String, minos: String)] = []
        let fm = FileManager.default
        for (label, dir) in [("bundled", Bundle.main.bundleURL.appendingPathComponent("Contents/Helpers").path),
                             ("installed", (appRoot as NSString).appendingPathComponent("bin"))] {
            for f in ((try? fm.contentsOfDirectory(atPath: dir)) ?? []).sorted() {
                let path = (dir as NSString).appendingPathComponent(f)
                guard fm.isExecutableFile(atPath: path), let d = try? Data(contentsOf: URL(fileURLWithPath: path), options: .mappedIfSafe) else { continue }
                let m = SystemCheck.minos(ofMachO: d)
                if !m.isEmpty { out.append(("\(label) \(f)", m.joined(separator: "/"))) }
            }
        }
        return out
    }

    /// The helper error card: the cause and the instruction for that cause. "Run Setup again" is never offered: the
    /// call start already reinstalls the core once, so it cannot help here. Every cause ends with Copy diagnostics.
    nonisolated static func helperMessage(_ c: SystemCheck.Cause) -> String {
        let v = SystemCheck.versionText(osVersion())
        switch c {
        case .newerMacOS(let need?): return helperError(L("sys.helper.newer", ["have": v, "need": need]))
        case .newerMacOS(nil): return helperError(L("sys.helper.newerUnknown", ["have": v]))
        case .signature: return helperError(L("sys.helper.signature"))
        case .permission: return helperError(L("sys.helper.permission"))
        case .other: return helperError(L("sys.helper.other"))
        }
    }

    /// PB-243: the texts of the helper error card given so far, so a window that shows a start error as plain text
    /// (the call form, the call's page) knows to put Copy diagnostics next to it, and the menu bar panel's notice gets
    /// it as its action. The start answers with a String (launchAsync), so the text itself is the mark.
    private static let helperLock = NSLock()
    private nonisolated(unsafe) static var helperTexts: Set<String> = []

    /// Marks `text` as a helper error card and gives it back.
    nonisolated static func helperError(_ text: String) -> String {
        helperLock.lock(); defer { helperLock.unlock() }
        helperTexts.insert(text.trimmingCharacters(in: .whitespacesAndNewlines))
        return text
    }

    /// True when `text` is a helper error card this run gave (it gets the Copy diagnostics button).
    nonisolated static func isHelperError(_ text: String) -> Bool {
        let t = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !t.isEmpty else { return false }
        helperLock.lock(); defer { helperLock.unlock() }
        return helperTexts.contains(t)
    }

    /// The first onboarding screen's lines: (ok, text) per check; the helper line only when it was probed.
    nonisolated static func lines(_ r: SystemCheck.Result) -> [(ok: Bool, text: String)] {
        let v = SystemCheck.versionText(osVersion())
        var out: [(ok: Bool, text: String)] = []
        if case .macOSTooOld = r.macOS {
            out.append((false, L("sys.check.macTooOld", ["have": v, "need": "\(SystemCheck.minMacOS.major).\(SystemCheck.minMacOS.minor)"])))
        } else { out.append((true, L("sys.check.mac", ["have": v]))) }
        out.append(r.chip == .ok ? (true, L("sys.check.chip")) : (false, L("sys.check.intel")))
        switch r.helper {
        case .helper(let c)?: out.append((false, helperMessage(c)))
        case .ok?: out.append((true, L("sys.check.helper")))
        default: break
        }
        return out
    }

    /// The last `bytes` of a text file, from a whole line.
    nonisolated static func tail(of path: String, bytes: Int = 64_000) -> String {
        guard let h = FileHandle(forReadingAtPath: path) else { return "" }
        defer { try? h.close() }
        let size = (try? h.seekToEnd()) ?? 0
        try? h.seek(toOffset: size > UInt64(bytes) ? size - UInt64(bytes) : 0)
        let s = String(decoding: h.readDataToEndOfFile(), as: UTF8.self)
        return size > UInt64(bytes) ? String(s.drop(while: { $0 != "\n" }).dropFirst()) : s
    }
}

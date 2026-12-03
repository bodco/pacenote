import Foundation
import LiveTipsCore

/// Writes `data` (the same length as the file) in place and puts the file's modification time back, so its FileStamp
/// (modification time, size, inode) is unchanged: a cloud folder finishing a sync of the same version.
func rewriteKeepingStamp(_ path: String, _ data: Data) {
    var st = stat()
    guard stat(path, &st) == 0 else { expect(false, "PB-164 r10: stat \(path)"); return }
    guard let h = FileHandle(forWritingAtPath: path) else { expect(false, "PB-164 r10: open \(path)"); return }
    h.write(data)
    h.closeFile()
    var times = [st.st_atimespec, st.st_mtimespec]
    _ = utimensat(AT_FDCWD, path, &times, 0)
}

/// PB-164 review round 10: one check per blocker, each failing on the code before the fix.
func mainThreadRound10PB164() {
    let fm = FileManager.default
    let tmp = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("pb164-r10-\(UUID().uuidString)")
    try? fm.createDirectory(at: tmp, withIntermediateDirectories: true)
    defer { try? fm.removeItem(at: tmp) }
    let src = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
    let tree = MainThreadCallGraph.sources(root: src)

    // Finding 1: the call page's switch line (and every AppLog line) found the log folder through the config on the
    // caller's thread: a `stat` of config.json on the main thread after the page was shown.
    // (a) AppLog.write / AppLog.app reach no file access on the calling thread (the folder is found on the log queue)
    let logHits = MainThreadCallGraph.hits(sources: tree, roots: ["AppLog.write", "AppLog.app"])
    for h in logHits where !h.sinks.isEmpty {
        expect(false, "PB-164 r10 finding 1: \(h.root) touches the file system on the caller's thread: \(h.path)")
    }
    // (b) the guard follows property reads now: a read one property away is caught, `.case(` is not a call
    func roots(_ code: String) -> Set<String> {
        let helper = """
        enum Disk {
            static func read() -> Data? { FileManager.default.contents(atPath: "/tmp/x") }
            static var folder: String { String(read()?.count ?? 0) }
            static func settings(_ t: String) -> Data? { read() }
        }
        enum Paths { static func probe(path: String) -> Int { var st = 0; return stat(path, &st) } }
        """
        let hits = MainThreadCallGraph.hits(sources: [("LiveTipsCore/Disk.swift", helper), ("LiveTips/HomeFixture.swift", code)])
        return Set(hits.map { String($0.root.split(separator: " ").first ?? "") })
    }
    expect(roots("@MainActor final class HomeP {\n    func go() { _ = Disk.folder }\n}") == ["HomeP.go"],
           "PB-164 r10 guard: a read behind a computed property (`Type.prop`) is caught")
    expect(roots("@MainActor final class HomeQ {\n    var here: String { String(Disk.read()?.count ?? 0) }\n    func go() { _ = here.count }\n}") == ["HomeQ.go", "HomeQ.here"],
           "PB-164 r10 guard: a bare read of the type's own computed property is caught")
    expect(roots("@MainActor final class HomeR {\n    func go() { _ = Paths.probe(path: \"/tmp\") }\n}") == ["HomeR.go"],
           "PB-164 r10 guard: a stat( counts as file access")
    expect(roots("@MainActor final class HomeS {\n    enum A { case settings(String) }\n    func go() -> A { .settings(\"x\") }\n}").isEmpty,
           "PB-164 r10 guard: `.settings(` (an enum case) is not a call of a settings function")
    expect(roots("@MainActor final class HomeT {\n    let d = Disk.self\n    func go() {\n        _ = d\n            .settings(\"x\")\n    }\n}") == ["HomeT.go"],
           "PB-164 r10 guard: a chain continued on a new line (`d` then `.settings(`) is still followed")

    // Finding 1 at its root: with the app's refresher on, a main-thread config or projects load is a memory read.
    do {
        AppConfig.resetCache(); ProjectRegistry.resetCache()
        let cfgURL = tmp.appendingPathComponent("config.json"), regURL = tmp.appendingPathComponent("projects.json")
        var c = AppConfig(); c.workRoot = "/tmp/r10-first"
        try? JSONEncoder().encode(c).write(to: cfgURL, options: .atomic)
        var r = ProjectRegistry(); r.lastUsed = "project:northwind"
        try? JSONEncoder().encode(r).write(to: regURL, options: .atomic)
        expect(Thread.isMainThread, "PB-164 r10: CoreChecks runs these on the main thread")
        ConfigRefresh.start(config: cfgURL, projects: regURL)
        defer { AppConfig.mainServesCache = false; ProjectRegistry.mainServesCache = false; AppConfig.resetCache(); ProjectRegistry.resetCache() }
        let readsAfterStart = AppConfig.mainReadCount, regReadsAfterStart = ProjectRegistry.mainReadCount
        expect(readsAfterStart == 1 && regReadsAfterStart == 1, "PB-164 r10: the refresher's start reads each file once")
        // the files change on disk; the main thread keeps its memory copy and reads nothing
        c.workRoot = "/tmp/r10-second-longer"; r.lastUsed = "project:orbit-renewal"
        try? JSONEncoder().encode(c).write(to: cfgURL, options: .atomic)
        try? JSONEncoder().encode(r).write(to: regURL, options: .atomic)
        for _ in 0..<20 {
            expect(AppConfig.load(from: cfgURL).workRoot == "/tmp/r10-first", "PB-164 r10: a main-thread config load serves memory")
            expect(ProjectRegistry.load(from: regURL).lastUsed == "project:northwind", "PB-164 r10: a main-thread projects load serves memory")
        }
        expect(AppConfig.mainReadCount == readsAfterStart && ProjectRegistry.mainReadCount == regReadsAfterStart,
               "PB-164 r10: 40 main-thread loads with a warm cache read no file (config \(AppConfig.mainReadCount), projects \(ProjectRegistry.mainReadCount))")
        // the refresher (off main) picks the change up; the main thread then sees it
        let done = DispatchSemaphore(value: 0)
        expect(ConfigRefresh.refresh(config: cfgURL, projects: regURL) { done.signal() }, "PB-164 r10: a refresh starts")
        expect(done.wait(timeout: .now() + 5) == .success, "PB-164 r10: the refresh ends")
        expect(AppConfig.load(from: cfgURL).workRoot == "/tmp/r10-second-longer", "PB-164 r10: after a refresh the main thread sees the new config")
        expect(ProjectRegistry.load(from: regURL).lastUsed == "project:orbit-renewal", "PB-164 r10: after a refresh the main thread sees the new projects")
        // a save is seen at once (no refresh needed)
        c.workRoot = "/tmp/r10-saved"
        try? c.save(to: cfgURL)
        expect(AppConfig.load(from: cfgURL).workRoot == "/tmp/r10-saved", "PB-164 r10: a save is seen on the main thread at once")
        expect(AppConfig.mainReadCount == readsAfterStart, "PB-164 r10: still no main-thread file read")
    }

    // Finding 3: a failed projects.json read never hides the projects until the file changes.
    do {
        ProjectRegistry.resetCache()
        let url = tmp.appendingPathComponent("projects-r10.json")
        var r = ProjectRegistry(); r.lastUsed = "project:northwind"
        try? JSONEncoder().encode(r).write(to: url, options: .atomic)
        let path = url.path
        func offMain<T>(_ f: @escaping () -> T) -> T {
            var out: T?
            let s = DispatchSemaphore(value: 0)
            DispatchQueue.global().async { out = f(); s.signal() }
            s.wait()
            return out!
        }
        try? fm.setAttributes([.posixPermissions: 0o000], ofItemAtPath: path)
        let unreadable = FileManager.default.isReadableFile(atPath: path) == false
        let during = offMain { ProjectRegistry.load(from: url) }
        try? fm.setAttributes([.posixPermissions: 0o644], ofItemAtPath: path)
        if unreadable {
            expect(during.lastUsed == nil || during.lastUsed == "", "PB-164 r10 finding 3: an unreadable file with nothing cached gives an empty registry")
            let after = offMain { ProjectRegistry.load(from: url) }
            expect(after.lastUsed == "project:northwind", "PB-164 r10 finding 3: the next read after access is back finds the projects (same stamp)")
        } else {
            expect(false, "PB-164 r10 finding 3: could not make the file unreadable for the check (running as root?)")
        }
        // a last good registry is kept through a later failed read
        var r2 = r; r2.lastUsed = "project:orbit"
        try? JSONEncoder().encode(r2).write(to: url, options: .atomic)
        try? fm.setAttributes([.posixPermissions: 0o000], ofItemAtPath: path)
        let kept = offMain { ProjectRegistry.load(from: url) }
        try? fm.setAttributes([.posixPermissions: 0o644], ofItemAtPath: path)
        expect(kept.lastUsed == "project:northwind", "PB-164 r10 finding 3: a failed read keeps the last good registry")
        expect(offMain { ProjectRegistry.load(from: url) }.lastUsed == "project:orbit", "PB-164 r10 finding 3: then the new file is read")
        // A File Provider replacement can temporarily make the same path disappear.
        let away = url.appendingPathExtension("syncing")
        do {
            try fm.moveItem(at: url, to: away)
            expect(offMain { ProjectRegistry.load(from: url) }.lastUsed == "project:orbit",
                   "PB-164 r11: a missing projects file keeps the last good registry")
            r2.lastUsed = "project:northwind"
            try JSONEncoder().encode(r2).write(to: url, options: .atomic)
            expect(offMain { ProjectRegistry.load(from: url) }.lastUsed == "project:northwind",
                   "PB-164 r11: the registry retries after the file reappears")
        } catch { expect(false, "PB-164 r11: set up a temporarily missing registry: \(error)") }
        // a half-synced file that does not decode, then the same bytes length repaired in place with the same stamp
        // (modification time, size, inode): the next read finds the projects
        ProjectRegistry.resetCache()
        let good = (try? JSONEncoder().encode(r)) ?? Data()
        var bad = good; bad[bad.count - 1] = UInt8(ascii: "]")
        try? good.write(to: url, options: .atomic)
        rewriteKeepingStamp(path, bad)
        let broken = offMain { ProjectRegistry.load(from: url) }
        expect(broken.lastUsed == nil || broken.lastUsed == "", "PB-164 r10 finding 3: a registry that does not decode gives an empty one")
        let before = FileStamp.of(path: path)
        rewriteKeepingStamp(path, good)
        expect(FileStamp.of(path: path) == before && before != nil, "PB-164 r10 finding 3: the repair kept the file's stamp")
        expect(offMain { ProjectRegistry.load(from: url) }.lastUsed == "project:northwind",
               "PB-164 r10 finding 3: a registry repaired with the same stamp is read (the failed read was not remembered as good)")
        ProjectRegistry.resetCache()
    }
    // the same for config.json (a decode failure used to store the defaults under the new stamp)
    do {
        AppConfig.resetCache()
        let url = tmp.appendingPathComponent("config-r10.json")
        var c = AppConfig(); c.workRoot = "/tmp/r10-config"
        let good = (try? JSONEncoder().encode(c)) ?? Data()
        var bad = good; bad[bad.count - 1] = UInt8(ascii: "]")
        try? good.write(to: url, options: .atomic)
        rewriteKeepingStamp(url.path, bad)
        func offMainLoad() -> AppConfig {
            var out = AppConfig()
            let s = DispatchSemaphore(value: 0)
            DispatchQueue.global().async { out = AppConfig.load(from: url); s.signal() }
            s.wait()
            return out
        }
        expect(offMainLoad().workRoot != "/tmp/r10-config", "PB-164 r10: a config that does not decode gives the fallback")
        rewriteKeepingStamp(url.path, good)
        expect(offMainLoad().workRoot == "/tmp/r10-config", "PB-164 r10: a config repaired with the same stamp is read again")
        // with the refresher on and nothing good cached, a broken file never sends the main thread back to the disk
        AppConfig.resetCache(); ProjectRegistry.resetCache()
        rewriteKeepingStamp(url.path, bad)
        let regURL = tmp.appendingPathComponent("projects-r10-broken.json")
        try? Data("{\"projects\": [".utf8).write(to: regURL, options: .atomic)
        ConfigRefresh.start(config: url, projects: regURL)
        defer { AppConfig.mainServesCache = false; ProjectRegistry.mainServesCache = false; AppConfig.resetCache(); ProjectRegistry.resetCache() }
        let n0 = AppConfig.mainReadCount, p0 = ProjectRegistry.mainReadCount
        for _ in 0..<20 { _ = AppConfig.load(from: url); _ = ProjectRegistry.load(from: regURL) }
        expect(AppConfig.mainReadCount == n0 && ProjectRegistry.mainReadCount == p0,
               "PB-164 r10: 40 main-thread loads of broken files read no file (config \(AppConfig.mainReadCount - n0), projects \(ProjectRegistry.mainReadCount - p0))")
        rewriteKeepingStamp(url.path, good)
        let done = DispatchSemaphore(value: 0)
        ConfigRefresh.refresh(config: url, projects: regURL) { done.signal() }
        _ = done.wait(timeout: .now() + 5)
        expect(AppConfig.load(from: url).workRoot == "/tmp/r10-config", "PB-164 r10: after the file is repaired, the next refresh gives the main thread the config")
    }

    // Finding 4: Transcribe waits for a call the moment it starts (memory state), not only after the next status poll.
    expect(CallLiveState.blocksTranscribe(engineRunning: true, startPending: false, polledLive: false),
           "PB-164 r10 finding 4: a running recorder blocks Transcribe before any poll")
    expect(CallLiveState.blocksTranscribe(engineRunning: false, startPending: true, polledLive: false),
           "PB-164 r10 finding 4: a start in progress blocks Transcribe")
    expect(CallLiveState.blocksTranscribe(engineRunning: false, startPending: false, polledLive: true),
           "PB-164 r10 finding 4: a recorder this app does not own (polled) blocks Transcribe")
    expect(!CallLiveState.blocksTranscribe(engineRunning: false, startPending: false, polledLive: false),
           "PB-164 r10 finding 4: no call, no wait")
    let transcribe = (try? String(contentsOf: src.appendingPathComponent("LiveTips/TranscribeWindow.swift"), encoding: .utf8)) ?? ""
    if let r = transcribe.range(of: "var duringCall: Bool {") {
        let body = String(transcribe[r.upperBound...].prefix(400))
        expect(body.contains("CallLiveState.blocksTranscribe(") && body.contains("CallEngine.shared.isRunning")
               && body.contains("CallStartState.shared.starting"),
               "PB-164 r10 finding 4: TranscribeModel.duringCall reads the recorder and a pending start in memory")
    } else { expect(false, "PB-164 r10 finding 4: TranscribeModel.duringCall exists") }

    // Finding 5 (acceptance 6): the stall watch writes a heartbeat once a minute (tools/stall_report.py reads it).
    expect(StallMeter.heartbeatLine(longestMs: 31, screen: "home") == "watch: alive, longest wait 31 ms (screen home)",
           "PB-164 r10 finding 5: the heartbeat line has the shape stall_report.py reads")
    expect(!StallMeter.heartbeatDue(last: 100, now: 159.9) && StallMeter.heartbeatDue(last: 100, now: 160),
           "PB-164 r10 finding 5: one heartbeat a minute")
    let watch = (try? String(contentsOf: src.appendingPathComponent("LiveTips/Responsiveness.swift"), encoding: .utf8)) ?? ""
    expect(watch.contains("StallMeter.heartbeatDue(") && watch.contains("StallMeter.heartbeatLine("),
           "PB-164 r10 finding 5: MainThreadWatch writes the heartbeat")
    expect(transcribe.contains("AnalyticsTracker.shared.screen(\"transcribe_window\")"),
           "PB-164 r10 finding 5: the Transcribe window names its screen, so its stalls and heartbeats can be measured")
}

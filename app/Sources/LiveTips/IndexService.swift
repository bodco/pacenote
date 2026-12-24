import Combine
import CoreServices
import Foundation
import IOKit.ps
import LiveTipsCore

/// Keeps each project's search index fresh (M1 step 6). PB-168: the index lives under Application Support
/// (IndexLocation.dir, <support>/index/<key>), never in the project folder; an old <project>/.livetips-index is only read.
/// - FSEvents watch the project folders (and their extra folders); a changed project is reindexed
///   after 60 s of quiet with `lt index <root>` (incremental: only new or changed files).
/// - Never during a call: the indexer is paused (SIGSTOP) while the recorder runs, so Whisper and the
///   tips engine keep the CPU, and continues (SIGCONT) after the call.
/// - One writer at a time per project: `lt index` and the recorder take the flock on
///   <support>/index/<key>/lock (semantic.IndexLock), so the app, the recorder and the Cowork skill
///   never write the same index at once (the second one waits up to 2 min, then reports busy).
/// - 0.9.6: only on mains power. On battery nothing starts, and a running `lt index` gets SIGTERM: it
///   commits what it already embedded and the project runs again once the Mac is plugged in
///   (defaults key `indexOnBattery` = true turns this off). Changes in folders the index skips
///   (rules/index.yaml > skip_dirs, skip_dir_globs, hidden folders, each folder's .livetipsignore)
///   do not trigger a reindex.
/// - PB-166 (owner, 02.12): a call, a preparation and a Meeting Sheet build hold indexing
///   (LiveTipsCore/IndexGentle.swift). The running `lt index` is stopped while one lasts and continued when the last
///   one ends (signals only on a change of the reasons; battery keeps its SIGTERM above), the hold file tells a running
///   evidence pass to stop embedding and wait, and the embedding server leaves the background band meanwhile.
///   `lt index` itself runs at background priority in small batches with pauses and waits under load. Progress
///   ("Indexing 120 of 800 files", "Paused: preparation") shows under Search this folder; while a pass runs the app's
///   own CPU goes to logs/index.log once a minute.
final class IndexService: @unchecked Sendable {
    nonisolated(unsafe) static let shared = IndexService()

    private var stream: FSEventStreamRef?
    private var roots: [String: [String]] = [:]          // project root -> watched folders (root + extras)
    private var changedAt: [String: Date] = [:]          // project root -> last change seen
    private var forced = Set<String>()
    private var running: Process?
    private var runningRoot: String?
    private var paused = false                           // a call (CallEngine pause / resume)
    private var stoppingForBattery = false
    /// PB-166: what holds project memory now (main thread). Read by EvidenceService before a pass starts.
    private(set) var holdReasons: [IndexGentle.Reason] = []
    private var retry = IndexRetry()                      // PB-191: backoff per project for the same failure
    private var settledKey = ""                          // PB-191: the installed set at the last finished check
    private var stoppedForHold = false                   // the running lt index got SIGSTOP for a hold
    private var observers: [AnyCancellable] = []
    private(set) var progress: [String: (done: Int, total: Int)] = [:]   // project root -> files done of the pass
    private var cpuMark: (cpu: Double, wall: Date)?
    private var lastGentleLog = Date.distantPast
    private var ignores: [String: IgnoreList] = [:]      // watched folder -> its .livetipsignore
    private var timer: Timer?
    private(set) var results: [String: String] = [:]     // project root -> "Updated 14:05" / problem
    var appRoot = ""
    var python = ""
    var enabled = true                                   // Local AI on: the index needs the embedding engine
    private let scanQueue = DispatchQueue(label: "pacenote.index.scan", qos: .utility)
    private var scanInFlight = false
    private var lastScanKey = ""
    private var lastScanAt = Date.distantPast

    /// Watches the projects whose index switch is on. Projects without an index yet are built once.
    /// Folder existence and `.livetipsignore` checks run off the main thread.
    func configure(projects: [Project], appRoot: String, python: String, enabled: Bool) {
        self.appRoot = appRoot
        self.python = python
        self.enabled = enabled
        if timer == nil {
            timer = Timer.scheduledTimer(withTimeInterval: 15, repeats: true) { [weak self] _ in let s = ActionTrail.span(UITimerPolicy.tickName("index")); self?.tick(); s.end() }
        }
        if observers.isEmpty {                           // PB-166: a preparation or a Meeting Sheet build holds at once
            MainActor.assumeIsolated {
                // @Published sends before the value is stored: read it on the next turn of the main queue
                let again: (Bool) -> Void = { [weak self] _ in DispatchQueue.main.async { self?.applyHold() } }
                observers = [PrepRunner.shared.$running.removeDuplicates().sink(receiveValue: again),
                             SheetRunner.shared.$running.removeDuplicates().sink(receiveValue: again)]
            }
        }
        let specs = projects.filter { $0.index.enabled && !$0.root.isEmpty }.map { ($0.root, $0.index.extra) }
        let key = "\(appRoot)|\(enabled)|" + specs.map { $0.0 + ":" + $0.1.joined(separator: ",") }.joined(separator: ";")
        guard !scanInFlight, key != lastScanKey || Date().timeIntervalSince(lastScanAt) >= 30 else { return }
        scanInFlight = true
        lastScanKey = key
        let support = IndexLocation.support(buildSupport: AppPaths.support)   // a path only, no file access
        scanQueue.async { [weak self] in
            let fm = FileManager.default
            var r: [String: [String]] = [:]
            var missingIdx: [String] = []
            for (root, extra) in specs where fm.fileExists(atPath: root) {
                r[root] = [root] + extra.filter { fm.fileExists(atPath: $0) }
                if !IndexLocation.exists(support: support, root: root) { missingIdx.append(root) }   // PB-168
            }
            var newIgnores: [String: IgnoreList] = [:]
            for w in r.values.flatMap({ $0 }) { newIgnores[w] = IgnoreList(folder: w) }
            DispatchQueue.main.async { [weak self] in
                guard let self else { return }
                self.scanInFlight = false
                self.lastScanAt = Date()
                for root in missingIdx { self.forced.insert(root) }
                if r != self.roots {
                    self.roots = r
                    self.ignores = newIgnores
                    self.restartStream()
                }
            }
        }
    }

    /// PB-166: the hold reasons now, and what changes with them. Main thread only.
    func applyHold() {
        guard Thread.isMainThread else { DispatchQueue.main.async { self.applyHold() }; return }
        let now: [IndexGentle.Reason] = MainActor.assumeIsolated {
            IndexGentle.reasons(call: paused, preparation: PrepRunner.shared.running, meetingSheet: SheetRunner.shared.running,
                                onPower: Self.onACPower(), allowBattery: UserDefaults.standard.bool(forKey: "indexOnBattery"))
        }
        let old = holdReasons
        let c = IndexGentle.change(from: old, to: now)
        holdReasons = now
        // PB-340: an index request never runs at interactive priority. The indexer is stopped here before the server's
        // band lifts (below); it continues or starts only after the background band request was answered or timed out
        // (backgroundBand, off the main thread), and while it runs unheld each tick sends the background band again.
        if let p = running, p.isRunning {
            if IndexGentle.stopsIndexer(now), !stoppedForHold { kill(p.processIdentifier, SIGSTOP); stoppedForHold = true }
            else if !IndexGentle.stopsIndexer(now), stoppedForHold {
                // the server may have quit while lt waited; started here it runs at normal priority, woken by the
                // niced lt it would inherit nice 10 and serve the next call with it. PB-164 (round 11): the start waits up
                // to a second for the server's answer, so it runs off the main thread and lt continues after it; a hold
                // that came meanwhile (stoppedForHold again) keeps it stopped
                stoppedForHold = false
                let pid = p.processIdentifier
                LocalAIService.startQueue.async {
                    LocalAIService.shared.ensure()
                    Self.backgroundBand()                // PB-340: the band is down before lt sends its next request
                    DispatchQueue.main.async { [weak self] in
                        guard let self else { return }
                        if IndexGentle.interactive(self.holdReasons) { LocalAIService.shared.setInteractive(true) }   // a hold came meanwhile
                        guard self.running === p, p.isRunning, !self.stoppedForHold else { return }
                        kill(pid, SIGCONT)
                    }
                }
            }
        } else {
            stoppedForHold = false
        }
        if IndexGentle.interactive(now) { LocalAIService.shared.setInteractive(true) }   // again each tick: a server woken later
        else if c.interactive == false || isIndexing { LocalAIService.shared.setInteractive(false) }   // PB-340: a lost request
        let memNow = now.filter { $0 != .battery }, memOld = old.filter { $0 != .battery }
        if memNow != memOld {
            writeHoldFile(memNow)                        // written with the reasons, removed when none is left
        } else if !memNow.isEmpty, Date().timeIntervalSince(holdWrittenAt) > 3600 {
            writeHoldFile(memNow)                        // a long hold is written again hourly (6-hour stale rule)
        }
        if now != old {
            AppLog.app("index hold: " + (now.isEmpty ? "none" : now.map(\.rawValue).joined(separator: ",")))
        }
        if c.released { holdReleased() }
    }

    /// PB-166: the last reason ended, so a queued project memory pass may start (EvidenceService.drain, which still
    /// reads its project files on the main thread when a pass starts). PB-164 (round 11): a named step, so the call
    /// graph guard can tell it apart: a call start (`pause`) adds a reason and never releases (checked in CoreChecks with
    /// IndexGentle.change), and a timer tick releases only once, when the hold ends.
    private func holdReleased() {
        MainActor.assumeIsolated { EvidenceService.shared.drain() }
    }

    private let holdIO = DispatchQueue(label: "pacenote.index.hold", qos: .utility)   // serial: writes keep their order

    private var holdWrittenAt = Date.distantPast

    private func writeHoldFile(_ r: [IndexGentle.Reason]) {
        holdWrittenAt = Date()
        let path = IndexGentle.holdPath(statePath: AIRoute.statePath)
        let data = r.isEmpty ? nil : IndexGentle.holdPayload(r, pid: getpid(), at: Date())
        holdIO.async {
            guard let data else { try? FileManager.default.removeItem(atPath: path); return }
            try? FileManager.default.createDirectory(atPath: (path as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
            try? data.write(to: URL(fileURLWithPath: path), options: .atomic)
        }
    }

    /// PB-166 criterion 4: while `lt index` or an evidence pass runs, the app's own CPU (percent of one core) once a
    /// minute to logs/index.log, against IndexGentle.appCPUBudgetPct. Stalls over 250 ms are in logs/app.log.
    private func logGentle() {
        let busy = isIndexing || MainActor.assumeIsolated { !EvidenceService.shared.running.isEmpty }
        guard busy else { cpuMark = nil; return }
        var u = rusage()
        getrusage(RUSAGE_SELF, &u)
        let cpu = Double(u.ru_utime.tv_sec + u.ru_stime.tv_sec) + Double(u.ru_utime.tv_usec + u.ru_stime.tv_usec) / 1e6
        guard let m = cpuMark else { cpuMark = (cpu, Date()); return }
        guard Date().timeIntervalSince(lastGentleLog) >= IndexGentle.logEvery else { return }
        var load = [0.0, 0.0, 0.0]
        getloadavg(&load, 3)
        let pct = IndexGentle.cpuPercent(cpuSeconds: cpu - m.cpu, wallSeconds: Date().timeIntervalSince(m.wall))
        let line = IndexGentle.logLine(appCPU: pct, load1: load[0], cores: ProcessInfo.processInfo.activeProcessorCount,
                                       reasons: holdReasons, interactive: IndexGentle.interactive(holdReasons))
        let path = (appRoot as NSString).appendingPathComponent("logs/index.log")
        let text = "\(ISO8601DateFormatter().string(from: Date())) \(line)\n"
        DispatchQueue.global(qos: .utility).async {      // no file IO on the main thread (PB-164)
            guard let h = FileHandle.forAppending(path: path) else { return }
            h.write(Data(text.utf8))
            try? h.close()
        }
        cpuMark = (cpu, Date())
        lastGentleLog = Date()
    }

    /// The line under Search this folder: progress of a running pass, why it waits, or the last result.
    func statusText(_ root: String) -> String? {
        if runningRoot == root, isIndexing {
            if let r = holdReasons.first(where: { $0 != .battery }) { return L("idx.paused." + r.rawValue) }
            if let p = progress[root] { return L("idx.progress", ["done": "\(p.done)", "total": "\(p.total)"]) }
            return L("idx.running")
        }
        return results[root]
    }

    func reindex(_ root: String) { retry.reset(root: root); forced.insert(root); tick() }
    func reindexAll() { retry.resetAll(); roots.keys.forEach { forced.insert($0) }; tick() }
    var isIndexing: Bool { running?.isRunning ?? false }
    var indexingRoot: String? { isIndexing ? runningRoot : nil }

    /// Called by CallEngine when a call starts and ends. PB-166: one of the hold reasons; the indexer continues only
    /// when no other reason (a preparation, a Meeting Sheet build) is left.
    func pause() {
        paused = true
        applyHold()
    }

    func resume() {
        paused = false
        applyHold()
        tick()
    }

    // MARK: - internals

    private func restartStream() {
        if let s = stream { FSEventStreamStop(s); FSEventStreamInvalidate(s); FSEventStreamRelease(s); stream = nil }
        let paths = roots.values.flatMap { $0 }
        guard !paths.isEmpty else { return }
        var ctx = FSEventStreamContext(version: 0, info: Unmanaged.passUnretained(self).toOpaque(),
                                       retain: nil, release: nil, copyDescription: nil)
        let cb: FSEventStreamCallback = { _, info, n, pathsPtr, _, _ in
            guard let info else { return }
            let me = Unmanaged<IndexService>.fromOpaque(info).takeUnretainedValue()
            let arr = unsafeBitCast(pathsPtr, to: NSArray.self) as? [String] ?? []
            me.changed(Array(arr.prefix(n)))
        }
        let flags = UInt32(kFSEventStreamCreateFlagUseCFTypes | kFSEventStreamCreateFlagFileEvents | kFSEventStreamCreateFlagNoDefer)
        guard let s = FSEventStreamCreate(nil, cb, &ctx, paths as CFArray, FSEventStreamEventId(kFSEventStreamEventIdSinceNow), 5, flags) else { return }
        FSEventStreamSetDispatchQueue(s, DispatchQueue.main)
        FSEventStreamStart(s)
        stream = s
    }

    /// Changes inside the index itself and git internals do not count. PB-195: a file in live/ counts only when the
    /// indexer reads it (IndexWatch.liveIndexed: a finished call's transcript and summary), so a call becomes searchable.
    static func ignored(_ path: String) -> Bool {
        if IndexWatch.isLive(path) && !IndexWatch.liveIndexed(path) { return true }
        return ["/.livetips-index", "/.git/", "/node_modules/", "/.DS_Store"].contains { path.contains($0) }
    }

    /// Same folder rules as recorder/src/semantic.py (rules/index.yaml > skip_dirs, skip_dir_globs, skip_hidden).
    static let skipDirs: Set<String> = [".git", "node_modules", "repos", "_archived", ".livetips-index", "__pycache__",
                                        ".venv", "venv", ".idea", ".vscode", ".Trash", ".cache", "Secrets", "secrets",
                                        "_to_delete", "_archive", "_Archive", "runs", "_judge", "worktrees"]
    static let skipDirGlobs = ["wt-*"]

    /// True when the change is under a folder the index never enters (checked on the folders of the path,
    /// relative to the watched folder; the file name itself is left to the indexer).
    static func skippedFolder(_ rel: [String]) -> Bool {
        rel.dropLast().contains { d in
            d.hasPrefix(".") || skipDirs.contains(d) || skipDirGlobs.contains { fnmatch($0, d, 0) == 0 }
        }
    }

    /// A small subset of .gitignore, same as semantic.load_ignore: `name` or `name/` at any depth,
    /// a slash inside or in front anchors the pattern to the folder, globs, # comments, no negation.
    struct IgnoreList {
        var names: [(String, Bool)] = []                 // (pattern, folders only)
        var anchored: [(String, Bool)] = []
        init(folder: String) {
            let f = (folder as NSString).appendingPathComponent(".livetipsignore")
            guard let text = try? String(contentsOfFile: f, encoding: .utf8) else { return }
            for line in text.components(separatedBy: .newlines) {
                var pat = line.trimmingCharacters(in: .whitespaces)
                if pat.isEmpty || pat.hasPrefix("#") || pat.hasPrefix("!") { continue }
                let dirOnly = pat.hasSuffix("/")
                while pat.hasSuffix("/") { pat.removeLast() }
                let lead = pat.hasPrefix("/")
                while pat.hasPrefix("/") { pat.removeFirst() }
                if pat.isEmpty { continue }
                if lead || pat.contains("/") { anchored.append((pat, dirOnly)) } else { names.append((pat, dirOnly)) }
            }
        }
        /// rel: path components relative to the folder; the last one may be a file or a folder.
        func matches(_ rel: [String]) -> Bool {
            guard !rel.isEmpty, !(names.isEmpty && anchored.isEmpty) else { return false }
            for i in 0..<rel.count {
                let isLast = i == rel.count - 1          // unknown kind: folder-only patterns still apply to parents
                for (pat, dirOnly) in names where (!dirOnly || !isLast) && fnmatch(pat, rel[i], 0) == 0 { return true }
                let prefix = rel[0...i].joined(separator: "/")
                for (pat, dirOnly) in anchored where (!dirOnly || !isLast) && fnmatch(pat, prefix, 0) == 0 { return true }
            }
            return false
        }
    }

    private func changed(_ paths: [String]) {
        for path in paths where !Self.ignored(path) {
            for (root, watched) in roots {
                guard let w = watched.first(where: { path.hasPrefix($0 + "/") || path == $0 }) else { continue }
                let rel = path == w ? [] : String(path.dropFirst(w.count + 1)).split(separator: "/").map(String.init)
                if rel.last == ".livetipsignore" {
                    ignores[w] = IgnoreList(folder: w)   // the list changed: reload it and reindex (files may drop out)
                    changedAt[root] = Date()
                    continue
                }
                if Self.skippedFolder(rel) || (ignores[w]?.matches(rel) ?? false) { continue }
                changedAt[root] = Date()
                if IndexWatch.isLive(path) { continue }          // PB-195: a call reindexes, but starts no project memory pass
                MainActor.assumeIsolated { EvidenceService.shared.folderChanged(root: root) }   // PB-52 S5: debounced 10 minutes
            }
        }
    }

    /// Mains power (desktops without a battery report AC too). Unknown counts as AC.
    static func onACPower() -> Bool {
        guard let snap = IOPSCopyPowerSourcesInfo()?.takeRetainedValue(),
              let type = IOPSGetProvidingPowerSourceType(snap)?.takeUnretainedValue() else { return true }
        return (type as String) == kIOPMACPowerKey
    }

    private var powerOK: Bool { UserDefaults.standard.bool(forKey: "indexOnBattery") || Self.onACPower() }

    private func tick() {
        guard Thread.isMainThread else { DispatchQueue.main.async { self.tick() }; return }
        applyHold()                                      // PB-166: battery and a missed change are picked up here
        logGentle()
        let power = powerOK
        if !power, !stoppingForBattery, let p = running, p.isRunning, let r = runningRoot {
            stoppingForBattery = true
            forced.insert(r)                             // runs again (incremental) once plugged in
            kill(p.processIdentifier, SIGTERM)           // lt index commits what it embedded, then exits
            // during a hold the indexer is SIGSTOPped: it acts on SIGTERM when the hold ends and it continues
        }
        guard enabled, holdReasons.isEmpty, power, !launching, !(running?.isRunning ?? false), !python.isEmpty else { return }
        let lt = (appRoot as NSString).appendingPathComponent("bin/lt")
        let quiet = changedAt.filter { Date().timeIntervalSince($0.value) > 60 }.map(\.key)
        forced = forced.filter { roots[$0] != nil }
        // PB-191: components that install now hold every run; a project that failed waits its backoff (30 s, 1 min, 5 min,
        // then until the components change). The first project that may run is taken, so one failing project holds no other.
        let (installing, key) = componentsState()
        let candidates = Array(forced) + quiet.filter { !forced.contains($0) }
        guard !installing else { return }
        guard let root = candidates.first(where: { retry.verdict(root: $0, componentsKey: key, installing: false, now: Date()) == .run }),
              let watched = roots[root] else { return }
        // PB-164 (fix round 11, owner 03.12): the program check, the engine start (it waits up to a second for the
        // server), the log and the launch run on the scan queue; the main thread only picks the project and keeps the
        // state. One launch at a time (`launching`); a hold or the battery that comes meanwhile keeps the project queued.
        launching = true
        let (py, root0) = (python, appRoot)
        scanQueue.async { [weak self] in
            guard FileManager.default.fileExists(atPath: lt) else {
                DispatchQueue.main.async { self?.launching = false }      // no lt yet: the project stays queued
                return
            }
            // 0.26.3: the engine sleeps between uses; `lt` would also wake it. On the engine's own start queue (one start at
            // a time), waited for here on the scan queue so lt starts after it, as before
            // PB-340: and puts it in the background band (waiting for the answer) before lt sends a request
            LocalAIService.startQueue.sync { LocalAIService.shared.ensure(); Self.backgroundBand() }
            let logPath = (root0 as NSString).appendingPathComponent("logs/index.log")
            let log = FileHandle.forAppending(path: logPath)
            log?.write("== \(Date()) lt index \(root)\n".data(using: .utf8)!)
            DispatchQueue.main.async { self?.launch(root: root, watched: watched, lt: lt, python: py, appRoot: root0, log: log) }
        }
    }

    private var launching = false

    /// PB-340: the built-in server's background band, waiting for its answer (up to the 0.8 s fetch timeout; a lost one
    /// is sent again by the next tick while lt index runs, see applyHold). Never on the main
    /// thread: only from the engine's start queue, right before `lt index` continues or starts. A server that is not
    /// running needs nothing (it starts in the background band).
    private static func backgroundBand() {
        guard LocalAIService.shared.embedded else { return }
        _ = LocalAIService.get(LocalAIService.builtinURL + "/api/priority?mode=background")
    }

    /// PB-191: (a component install or refresh runs now, the set of installed components). Main thread.
    private func componentsState() -> (installing: Bool, key: String) {
        MainActor.assumeIsolated {
            let m = SetupWindow.model
            let oc = OptionalComponents.shared.states.values.contains { if case .installing = $0 { return true }; return false }
            let installing = m.busy || oc || m.steps.contains { $0.state == .installing } || ComponentRefresher.shared.installing != nil
            let settled = !m.steps.contains { $0.state == .checking || $0.state == .unknown || $0.state == .installing }
            settledKey = IndexRetry.componentsKey(okSteps: m.steps.filter { $0.state == .ok }.map(\.id), settled: settled, previous: settledKey)
            return (installing, settledKey)
        }
    }

    /// The `lt index` run itself, on the main thread with its log already open (the state it changes lives here).
    private func launch(root: String, watched: [String], lt: String, python: String, appRoot: String, log: FileHandle?) {
        launching = false
        guard enabled, holdReasons.isEmpty, powerOK, !(running?.isRunning ?? false), !componentsState().installing else {
            forced.insert(root)                          // a hold or the battery came meanwhile: the project runs later
            if IndexGentle.interactive(holdReasons) { LocalAIService.shared.setInteractive(true) }   // PB-340: after backgroundBand
            try? log?.close()
            return
        }
        forced.remove(root)
        changedAt[root] = nil
        let p = Process()
        p.executableURL = URL(fileURLWithPath: python)
        p.arguments = [lt, "index", root] + watched.dropFirst().flatMap { ["--extra", $0] }
        p.currentDirectoryURL = URL(fileURLWithPath: appRoot)
        p.qualityOfService = .background                 // 0.16.2: the index is never urgent
        // PB-166: stdout through a pipe, so the progress lines ("[120/800] ...") show under Search this folder
        let out = Pipe()
        let errBox = ErrorBox()                          // PB-191: written by the pipe handler, read when the process ends
        var pending = ""
        out.fileHandleForReading.readabilityHandler = { [weak self] h in
            let d = h.availableData
            guard !d.isEmpty else { h.readabilityHandler = nil; return }
            log?.write(d)
            pending += String(decoding: d, as: UTF8.self)
            let lines = pending.components(separatedBy: "\n")
            pending = lines.last ?? ""
            if let p = lines.dropLast().reversed().lazy.compactMap(IndexGentle.progress(line:)).first {
                DispatchQueue.main.async { self?.progress[root] = p }
            }
            if let e = lines.dropLast().last(where: { $0.hasPrefix("ERROR:") }) { errBox.set(e) }   // PB-191: what the failure says
        }
        p.standardOutput = out
        p.standardError = log
        progress[root] = nil
        p.terminationHandler = { [weak self] proc in
            DispatchQueue.main.async {
                guard let self else { return }
                self.progress[root] = nil
                self.stoppedForHold = false
                let f = DateFormatter(); f.dateFormat = "HH:mm"
                if self.stoppingForBattery {
                    self.stoppingForBattery = false      // keep the previous result; the root is queued again
                } else {
                    self.results[root] = proc.terminationStatus == 0 ? L("idx.updated", ["time": f.string(from: Date())]) : L("idx.failed")
                    if proc.terminationStatus == 0 {
                        self.retry.succeeded(root: root)
                    } else if proc.terminationReason == .exit {
                        // PB-191: the same error again waits longer; one log line per state, no secrets (lt prints none).
                        // The pipe handler may still hold the last ERROR line: no new launch (`launching`) for 0.3 s, then count it.
                        self.launching = true
                        self.forced.insert(root)         // queued again: tick starts it when the backoff allows
                        DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) {
                            self.launching = false
                            let key = self.componentsState().key
                            if let line = self.retry.failed(root: root, signature: errBox.value, componentsKey: key, now: Date()) {
                                AppLog.app(line)
                            }
                        }
                    }
                }
                self.running = nil
                self.runningRoot = nil
            }
        }
        do { try p.run(); running = p; runningRoot = root } catch { results[root] = L("idx.cantStart", ["err": error.localizedDescription]) }
    }
}

/// PB-191: the last ERROR line of one `lt index` run, written by the pipe's handler queue and read on the main thread.
private final class ErrorBox: @unchecked Sendable {
    private let lock = NSLock()
    private var line: String?
    func set(_ s: String) { lock.lock(); line = s; lock.unlock() }
    var value: String? { lock.lock(); defer { lock.unlock() }; return line }
}

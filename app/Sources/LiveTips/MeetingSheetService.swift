import AppKit
import Combine
import LiveTipsCore
import SwiftUI
import UserNotifications

// 0.10.0 (Meeting Sheet, phase 4): the UI side of the sidecar `python -m livetips_m0.sheet <cmd> --request <json>`
// (contract: research/pacenote-meeting-sheet-build-plan-2026-11-12.md). Where the sheet of a call lives, a small
// cache of loaded sheets, the CLI runner (one-shot and streaming for build / refresh), the route check used by
// Quick, Expert and Start call (every AI route counts, not Claude Code only), the settings of Settings > Meeting
// Sheet, the series memory of Quick prep and the reminder before a call. SheetRunner (pipeline) may take over the
// build queue later; this adapter only needs the CLI.

// MARK: - Files of a call

@MainActor
enum SheetFiles {
    static let dayFormat: DateFormatter = { let f = DateFormatter(); f.dateFormat = "yyyy-MM-dd"; return f }()
    static let baseFormat: DateFormatter = { let f = DateFormatter(); f.dateFormat = "yyyy-MM-dd-HHmm"; return f }()

    static func liveFolder(_ m: StartCallModel) -> String? {
        guard let r = m.root, !r.isEmpty else { return nil }
        return (r as NSString).appendingPathComponent("live")
    }

    /// <root>/live/prep-<yyyy-MM-dd-HHmm>-<slug>: the base a new sheet is written to (the same name the recorder adopts).
    static func newBase(for m: StartCallModel) -> String? {
        guard let live = liveFolder(m) else { return nil }
        let slug = StartCallModel.slugify(m.effectiveTitle)
        // call folders: live/<date>-<slug>/prep-<date-time>-<slug>.*, service files go to .work/ (CallLayout.sidecar)
        return (CallLayout.folder(live: live, date: dayFormat.string(from: m.callDate), slug: slug, create: true) as NSString)
            .appendingPathComponent("prep-\(baseFormat.string(from: m.callDate))-\(slug)")
    }

    /// All sheets of this call's series in its project, newest name first: (path, day in the name).
    nonisolated static func seriesSheetsOnDisk(live: String, effectiveTitle: String) -> [(path: String, day: String)] {
        let slug = StartCallModel.slugify(effectiveTitle)
        return CallLayout.prepFiles(live: live, suffix: ".sheet.json")
            .compactMap { full -> (String, String)? in
                let n = (full as NSString).lastPathComponent
                let core = String(n.dropFirst(5).dropLast(".sheet.json".count))      // yyyy-MM-dd-HHmm-<slug>
                guard core.count > 16 else { return nil }
                let rest = String(core.dropFirst(16))
                guard rest == slug || StartCallModel.titleMatch(rest, effectiveTitle) else { return nil }
                return (full, String(core.prefix(10)))
            }
            .sorted { ($0.0 as NSString).lastPathComponent > ($1.0 as NSString).lastPathComponent }
    }

    static func seriesSheets(_ m: StartCallModel) -> [(path: String, day: String)] {
        guard let live = liveFolder(m) else { return [] }
        return seriesSheetsOnDisk(live: live, effectiveTitle: m.effectiveTitle)
    }

    nonisolated static func findPathOnDisk(prepBase: String?, live: String?, effectiveTitle: String, day: String) -> String? {
        let fm = FileManager.default
        if let b = prepBase, fm.fileExists(atPath: CallLayout.sidecar(b, ".sheet.json")) { return CallLayout.sidecar(b, ".sheet.json") }
        guard let live else { return nil }
        return seriesSheetsOnDisk(live: live, effectiveTitle: effectiveTitle).first { $0.day == day }?.path
    }

    nonisolated static func findEarlierOnDisk(live: String?, effectiveTitle: String, day: String) -> String? {
        guard let live else { return nil }
        return seriesSheetsOnDisk(live: live, effectiveTitle: effectiveTitle).first { $0.day < day }?.path
    }

    nonisolated static func versionsOnDisk(of sheetPath: String) -> [(n: Int, path: String)] {
        let base = String(sheetPath.dropLast(".sheet.json".count))
        let dir = (base as NSString).deletingLastPathComponent, name = (base as NSString).lastPathComponent
        guard let names = try? FileManager.default.contentsOfDirectory(atPath: dir) else { return [] }
        return names.compactMap { n -> (Int, String)? in
            guard n.hasPrefix(name + ".sheet.v"), n.hasSuffix(".json"),
                  let v = Int(n.dropFirst(name.count + 8).dropLast(5)) else { return nil }
            return (v, (dir as NSString).appendingPathComponent(n))
        }.sorted { $0.0 > $1.0 }
    }

    /// The sheet of this call (cached, refreshed off the main thread).
    static func path(for m: StartCallModel) -> String? {
        SheetCache.shared.cachedPath(for: m)
    }

    static func findPath(for m: StartCallModel) -> String? {
        findPathOnDisk(prepBase: m.prepBase, live: liveFolder(m), effectiveTitle: m.effectiveTitle, day: dayFormat.string(from: m.callDate))
    }

    /// The newest sheet of the series before this call's day (cached, refreshed off the main thread).
    static func earlier(for m: StartCallModel) -> String? {
        SheetCache.shared.cachedEarlier(for: m)
    }

    /// <base>.sheet.v<N>.json, newest first (cached, refreshed off the main thread).
    static func versions(of sheetPath: String) -> [(n: Int, path: String)] {
        SheetCache.shared.cachedVersions(of: sheetPath)
    }

    nonisolated static func base(of sheetPath: String) -> String { String(sheetPath.dropLast(".sheet.json".count)) }
}

/// Loaded sheets, paths, and version lists cached in memory and refreshed off the main thread.
@MainActor
final class SheetCache: ObservableObject {
    static let shared = SheetCache()
    @Published private(set) var version = 0

    private var map: [String: (mtime: Date, checkedAt: Date, sheet: MeetingSheet?)] = [:]
    private var sheetLoading = Set<String>()
    private var sheetEdits: [String: Int] = [:]
    private var pathCache: [UUID: (checkedAt: Date, path: String?)] = [:]
    private var pathLoading = Set<UUID>()
    private var earlierCache: [UUID: (checkedAt: Date, day: String, path: String?)] = [:]
    private var earlierLoading = Set<UUID>()
    private var versionsCache: [String: (checkedAt: Date, list: [(n: Int, path: String)])] = [:]
    private var versionsLoading = Set<String>()

    func cachedPath(for m: StartCallModel) -> String? {
        let id = m.id
        if let entry = pathCache[id] {
            if Date().timeIntervalSince(entry.checkedAt) >= 3 { refreshPath(for: m) }
            return entry.path
        }
        refreshPath(for: m)
        return nil
    }

    func refreshPath(for m: StartCallModel, force: Bool = false, done: (@MainActor (String?) -> Void)? = nil) {
        let id = m.id
        if !force, pathLoading.contains(id) { return }
        pathLoading.insert(id)
        let prepBase = m.prepBase
        let live = SheetFiles.liveFolder(m)
        let title = m.effectiveTitle
        let day = SheetFiles.dayFormat.string(from: m.callDate)
        let prev = pathCache[id]?.path
        BackgroundIO.sheetQueue.async {
            let found = SheetFiles.findPathOnDisk(prepBase: prepBase, live: live, effectiveTitle: title, day: day)
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    self.pathLoading.remove(id)
                    let changed = self.pathCache[id] == nil || prev != found
                    self.pathCache[id] = (Date(), found)
                    if changed { self.version += 1 }
                    done?(found)
                }
            }
        }
    }

    func cachedEarlier(for m: StartCallModel) -> String? {
        let id = m.id
        let day = SheetFiles.dayFormat.string(from: m.callDate)
        if let entry = earlierCache[id], entry.day == day {
            if Date().timeIntervalSince(entry.checkedAt) >= 3 { refreshEarlier(for: m, day: day) }
            return entry.path
        }
        refreshEarlier(for: m, day: day)
        return nil
    }

    private func refreshEarlier(for m: StartCallModel, day: String) {
        let id = m.id
        guard !earlierLoading.contains(id) else { return }
        earlierLoading.insert(id)
        let live = SheetFiles.liveFolder(m)
        let title = m.effectiveTitle
        let prev = earlierCache[id]?.path
        BackgroundIO.sheetQueue.async {
            let found = SheetFiles.findEarlierOnDisk(live: live, effectiveTitle: title, day: day)
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    self.earlierLoading.remove(id)
                    let changed = self.earlierCache[id] == nil || prev != found
                    self.earlierCache[id] = (Date(), day, found)
                    if changed { self.version += 1 }
                }
            }
        }
    }

    func cachedVersions(of sheetPath: String) -> [(n: Int, path: String)] {
        if let entry = versionsCache[sheetPath] {
            if Date().timeIntervalSince(entry.checkedAt) >= 5 { refreshVersions(of: sheetPath) }
            return entry.list
        }
        refreshVersions(of: sheetPath)
        return []
    }

    private func refreshVersions(of sheetPath: String) {
        guard !sheetPath.isEmpty, !versionsLoading.contains(sheetPath) else { return }
        versionsLoading.insert(sheetPath)
        let prev = versionsCache[sheetPath]?.list.map(\.path)
        BackgroundIO.sheetQueue.async {
            let list = SheetFiles.versionsOnDisk(of: sheetPath)
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    self.versionsLoading.remove(sheetPath)
                    let changed = prev == nil || prev != list.map(\.path)
                    self.versionsCache[sheetPath] = (Date(), list)
                    if changed { self.version += 1 }
                }
            }
        }
    }

    func load(_ path: String) -> MeetingSheet? {
        if let entry = map[path] {
            if Date().timeIntervalSince(entry.checkedAt) >= 3 { loadAsync(path) }
            return entry.sheet
        }
        loadAsync(path)
        return nil
    }

    func loadAsync(_ path: String, force: Bool = false, done: (@MainActor (MeetingSheet?, [(n: Int, path: String)]) -> Void)? = nil) {
        guard !path.isEmpty else { done?(nil, []); return }
        if !force, sheetLoading.contains(path) { return }
        sheetLoading.insert(path)
        let edit = sheetEdits[path]
        let prevMtime = force ? nil : map[path]?.mtime
        let prevSheet = map[path]?.sheet
        BackgroundIO.sheetQueue.async {
            let m = (try? FileManager.default.attributesOfItem(atPath: path))?[.modificationDate] as? Date
            let versions = SheetFiles.versionsOnDisk(of: path)
            if let m, let pm = prevMtime, pm == m {
                DispatchQueue.main.async {
                    MainActor.assumeIsolated {
                        self.sheetLoading.remove(path)
                        guard self.sheetEdits[path] == edit else { return }
                        if var e = self.map[path] { e.checkedAt = Date(); self.map[path] = e }
                        self.versionsCache[path] = (Date(), versions)
                        done?(prevSheet, versions)
                    }
                }
                return
            }
            let loaded: MeetingSheet? = m == nil ? nil : (try? MeetingSheetIO.load(path))
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    self.sheetLoading.remove(path)
                    guard self.sheetEdits[path] == edit else { return }
                    let stored = self.map[path]
                    self.map[path] = (m ?? .distantPast, Date(), loaded)
                    self.versionsCache[path] = (Date(), versions)
                    // PB-270: a forced reload of an unchanged file must not bump `version` (the page observes it)
                    if stored == nil || stored?.mtime != (m ?? .distantPast) || stored?.sheet != loaded { self.version += 1 }
                    done?(loaded, versions)
                }
            }
        }
    }

    func save(_ s: MeetingSheet, to path: String) -> Bool {
        do { try MeetingSheetIO.save(s, to: path) } catch { return false }
        map[path] = (Date(), Date(), s)
        version += 1
        return true
    }

    func writeAsync(_ s: MeetingSheet, to path: String, layBack raw: Data? = nil, keepPrevious: Bool = false,
                    done: @escaping @MainActor (Bool, Data?) -> Void) {
        sheetEdits[path, default: 0] += 1
        let edit = sheetEdits[path]
        map[path] = (Date(), Date(), s)
        version += 1
        BackgroundIO.sheetQueue.async {
            let url = URL(fileURLWithPath: (path as NSString).expandingTildeInPath)
            let before = keepPrevious ? try? Data(contentsOf: url) : nil
            var ok = true
            do {
                try MeetingSheetIO.save(s, to: path, restoringUnknownKeysFrom: raw)
            } catch {
                ok = false
            }
            let m = (try? FileManager.default.attributesOfItem(atPath: path))?[.modificationDate] as? Date
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    if self.sheetEdits[path] == edit {
                        if ok, let m { self.map[path] = (m, Date(), s) }
                        else { self.map.removeValue(forKey: path); self.version += 1 }
                    }
                    done(ok, before)
                }
            }
        }
    }

    /// PB-164 (fix round 2): what Get ready needs before its wizard is built, read fresh off the main thread: the call's
    /// sheet (Verbatim and custom blocks come back from it), the series' earlier sheet (the preset of a repeat sales
    /// call) and the remembered series setup (preset, mode, sources). The caches are seeded before `done` runs, so
    /// SheetDraft's lookups answer from memory with fresh values.
    struct Preload {
        var path: String?
        var sheet: MeetingSheet?
        var earlier: String?
        var earlierSheet: MeetingSheet?
    }

    func preload(for m: StartCallModel, done: @escaping @MainActor (Preload) -> Void) {
        let id = m.id
        let prepBase = m.prepBase, live = SheetFiles.liveFolder(m), title = m.effectiveTitle
        let day = SheetFiles.dayFormat.string(from: m.callDate)
        let needSeries = !SheetSeriesMemory.shared.loaded
        BackgroundIO.sheetQueue.async {
            let fm = FileManager.default
            let mtime: (String) -> Date? = { (try? fm.attributesOfItem(atPath: $0))?[.modificationDate] as? Date }
            let path = SheetFiles.findPathOnDisk(prepBase: prepBase, live: live, effectiveTitle: title, day: day)
            let pathM = path.flatMap(mtime)
            let sheet = path.flatMap { try? MeetingSheetIO.load($0) }
            let versions = path.map { SheetFiles.versionsOnDisk(of: $0) } ?? []
            let earlier = SheetFiles.findEarlierOnDisk(live: live, effectiveTitle: title, day: day)
            let earlierM = earlier.flatMap(mtime)
            let earlierSheet = earlier.flatMap { try? MeetingSheetIO.load($0) }
            let series = needSeries ? SheetSeriesMemory.readDisk() : nil
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    let now = Date()
                    self.pathCache[id] = (now, path)
                    self.earlierCache[id] = (now, day, earlier)
                    if let p = path, let pm = pathM {
                        self.map[p] = (pm, now, sheet)
                        self.versionsCache[p] = (now, versions)
                    }
                    if let e = earlier, let em = earlierM { self.map[e] = (em, now, earlierSheet) }
                    if let series { SheetSeriesMemory.shared.seed(series) }
                    self.version += 1
                    done(Preload(path: path, sheet: sheet, earlier: earlier, earlierSheet: earlierSheet))
                }
            }
        }
    }

    /// 0.10.0 (Meeting Sheet, hardening): the file changed outside the cache (a version swapped in).
    func forget(_ path: String) {
        map[path] = nil
        versionsCache[path] = nil
        version += 1
    }

    /// The readiness of a call's sheet, nil when it has none (zero main-thread file I/O).
    func badge(for m: StartCallModel) -> ReadinessBadge? {
        guard let p = cachedPath(for: m), let s = load(p) else { return nil }
        return s.readinessBadge
    }
}

// MARK: - The sidecar CLI

enum SheetCLI {
    struct Result { var code: Int32; var json: [String: Any]?; var lines: [[String: Any]]; var text: String }

    static func now() -> String { ISO8601DateFormatter().string(from: Date()) }

    /// The request file: <app root>/state/sheet/<id>.request.json (or <base>.sheet.request.json for a build).
    static func writeRequest(_ req: [String: Any], to path: String) -> Bool {
        try? FileManager.default.createDirectory(atPath: (path as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
        guard let d = try? JSONSerialization.data(withJSONObject: req, options: [.prettyPrinted, .sortedKeys]) else { return false }
        return (try? d.write(to: URL(fileURLWithPath: path), options: .atomic)) != nil
    }

    static var stateDir: String {
        let c = Thread.isMainThread
            ? (AppConfig.cached(from: AppPaths.config) ?? AppConfig.load(from: AppPaths.config))
            : AppConfig.load(from: AppPaths.config)
        return ((c.effectiveAppRoot(appSupport: AppPaths.support.path) as NSString).appendingPathComponent("state") as NSString).appendingPathComponent("sheet")
    }

    static var appRoot: String {
        let c = Thread.isMainThread
            ? (AppConfig.cached(from: AppPaths.config) ?? AppConfig.load(from: AppPaths.config))
            : AppConfig.load(from: AppPaths.config)
        return c.effectiveAppRoot(appSupport: AppPaths.support.path)
    }

    static func process(_ cmd: String, _ args: [String]) -> Process? {
        let c = AppConfig.load(from: AppPaths.config)
        guard !c.engine.sidecarPython.isEmpty, !c.engine.sidecarDir.isEmpty else { return nil }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: c.engine.sidecarPython)
        p.arguments = ["-m", "livetips_m0.sheet", cmd] + args
        p.currentDirectoryURL = URL(fileURLWithPath: c.engine.sidecarDir)
        var env = AIRoute.env(job: "prep", config: c)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        EvidencePrep.env(&env, on: EvidenceFlag.on(c), support: AppPaths.support.path)     // PB-53 G3: the store's folder
        p.environment = env
        return p
    }

    /// One-shot command on a background thread; done on the main thread. The last JSON object of stdout is `json`.
    /// `started`: the process, on the caller's thread before it runs, for a caller that must be able to end it.
    static func run(_ cmd: String, request: [String: Any]? = nil, args: [String] = [], started: ((Process) -> Void)? = nil, done: @escaping (Result) -> Void) {
        if SheetShots.active { return }      // 0.10.0 (Meeting Sheet, smoke): offscreen pictures never start the sidecar
        // PB-99: the request file, the config and the child's environment (Keychain reads) are made off the main thread,
        // so Get ready opens at once; only a caller that must hold the process (`started`) gets it made here, as before
        let noEngine = EngineGate.sentence      // PB-430: the shared sentence; the views add Install next to it
        func make() -> (Process?, Result?) {
            var a = args
            if let r = request {
                let path = (stateDir as NSString).appendingPathComponent("\(cmd)-\(UUID().uuidString.prefix(8)).request.json")
                guard writeRequest(r, to: path) else { return (nil, Result(code: 3, json: nil, lines: [], text: "request")) }
                a = ["--request", path] + a
            }
            guard let p = process(cmd, a) else { return (nil, Result(code: 127, json: nil, lines: [], text: noEngine)) }
            return (p, nil)
        }
        var early: Process?
        if let started {
            let (p, failed) = make()
            guard let p else { done(failed ?? Result(code: 127, json: nil, lines: [], text: noEngine)); return }
            started(p)
            early = p
        }
        DispatchQueue.global().async {
            let p: Process
            if let e = early { p = e } else {
                let (made, failed) = make()
                guard let made else { DispatchQueue.main.async { done(failed ?? Result(code: 127, json: nil, lines: [], text: noEngine)) }; return }
                p = made
            }
            let o = Pipe(), e = Pipe()
            p.standardOutput = o; p.standardError = e
            var r = Result(code: 127, json: nil, lines: [], text: "")
            // PB-430: the shared components check, here off the main thread, before the tool starts
            guard ComponentsGate.installedOnDisk(python: p.executableURL?.path ?? "", dir: p.currentDirectoryURL?.path ?? "") else {
                r.text = noEngine
                DispatchQueue.main.async { done(r) }
                return
            }
            do {
                try p.run()
                let out = o.fileHandleForReading.readDataToEndOfFile()
                let err = e.fileHandleForReading.readDataToEndOfFile()
                p.waitUntilExit()
                r = parse(out, code: p.terminationStatus)
                if r.json == nil { r.text = String(decoding: err.suffix(600), as: UTF8.self) }
            } catch {
                // PB-430: the launch error is logged (domain and number); a missing program is the components sentence
                let text = EngineGate.launchFailed("sheet " + cmd, error, fallback: "")
                r.text = EngineGate.isSentence(text) ? text : ""
            }
            DispatchQueue.main.async { done(r) }
        }
    }

    static func parse(_ data: Data, code: Int32) -> Result {
        let text = String(decoding: data, as: UTF8.self)
        // One pretty-printed object (most commands) or JSON lines (progress, then the result).
        if let o = try? JSONSerialization.jsonObject(with: data) as? [String: Any] { return Result(code: code, json: o, lines: [o], text: text) }
        var lines: [[String: Any]] = []
        for l in text.split(separator: "\n") where l.hasPrefix("{") && l.hasSuffix("}") {
            if let o = try? JSONSerialization.jsonObject(with: Data(l.utf8)) as? [String: Any] { lines.append(o) }
        }
        return Result(code: code, json: lines.last, lines: lines, text: text)
    }

    /// The error a result carries, for a status line ("... not implemented yet" while the pipeline is being built).
    static func error(_ r: Result) -> String? {
        if let e = r.json?["error"] as? String { return e }
        if r.code != 0 { return r.text.isEmpty ? L("sheet.ui.err.engine", ["code": "\(r.code)"]) : String(r.text.suffix(300)) }
        return nil
    }

    /// PB-430: the error for a status line in the preparation form (Sources, the project folder): the components
    /// sentence alone (the view adds Install), the engine's own message inside `key`, or for a stopped engine the
    /// readable "stopped (code N)" inside `key` with its error class in the log (never its raw output, which may name files).
    static func formError(_ r: Result, key: String, what: String) -> String? {
        if r.json?["error"] == nil, EngineGate.isSentence(r.text) { return r.text }
        if let e = r.json?["error"] as? String { return L(key, ["e": e]) }
        guard r.code != 0 else { return nil }
        if !r.text.isEmpty { AppLog.app("sheet \(what): stopped (code \(r.code), \(Analytics.errorCode(message: r.text)))") }
        return L(key, ["e": L("sheet.ui.err.engine", ["code": "\(r.code)"])])
    }
}

/// A build or a refresh that streams progress: {"progress":0.4,"stage":"...","source_id":...}, then {"done":true,"sheet":path}.
@MainActor
final class SheetJob: ObservableObject, Identifiable {
    let id = UUID()
    let callID: UUID?
    let kind: String                      // build | refresh
    @Published var progress: Double = 0
    @Published var stage = ""
    @Published var sourceState: [String: String] = [:]     // source id -> reading | read | failed | skipped
    @Published var sourceNote: [String: String] = [:]
    @Published var pass: Int?
    @Published var passes: Int?
    @Published var done = false
    @Published var failed: String?
    @Published var sheetPath: String?
    @Published var notifyWhenDone = false
    let started = Date()
    /// 0.25 (review): when the job ended, so "Built in" does not grow on every redraw.
    var finishedAt: Date?
    private var process: Process?
    var title = ""

    init(callID: UUID?, kind: String) { self.callID = callID; self.kind = kind }

    func start(_ req: [String: Any], requestPath: String) {
        // 0.10.0 (Meeting Sheet, round 2): the sidecar reads Retry / Skip from this job's control file
        var req = req
        // PB-53 G3 (S3): a refresh from `.sheet.request.json` carries the flag only while it is on (one helper with
        // SheetRunner, so the block is never dropped by a request sent without it, nor sent after the flag went off)
        EvidenceService.shared.prepare(&req, choices: nil)
        _ = SheetCLI.writeRequest(["actions": [Any]()], to: ownControlPath)
        req["control"] = ownControlPath
        req["control_wait_s"] = 30
        guard SheetCLI.writeRequest(req, to: requestPath) else { failed = "request"; return }
        guard let p = SheetCLI.process(kind, ["--request", requestPath]) else { failed = EngineGate.sentence; return }     // PB-430
        let o = Pipe(), e = Pipe()
        p.standardOutput = o; p.standardError = e
        process = p
        o.fileHandleForReading.readabilityHandler = { [weak self] h in
            let d = h.availableData
            guard !d.isEmpty else { return }
            let text = String(decoding: d, as: UTF8.self)
            DispatchQueue.main.async { MainActor.assumeIsolated { self?.consume(text) } }
        }
        p.terminationHandler = { [weak self] pr in
            let err = String(decoding: e.fileHandleForReading.readDataToEndOfFile().suffix(400), as: UTF8.self)
            DispatchQueue.main.async { MainActor.assumeIsolated { self?.finish(code: pr.terminationStatus, err: err) } }
        }
        do { try p.run() } catch { failed = EngineGate.launchFailed("sheet " + kind, error, fallback: L("prep.err.cantStart")) }     // PB-430
    }

    private var buffer = ""
    private func consume(_ text: String) {
        buffer += text
        while let r = buffer.range(of: "\n") {
            let line = String(buffer[..<r.lowerBound]); buffer.removeSubrange(..<r.upperBound)
            guard let o = try? JSONSerialization.jsonObject(with: Data(line.utf8)) as? [String: Any] else { continue }
            if let p = o["progress"] as? Double { progress = p }
            if let s = o["stage"] as? String { stage = s }
            if let n = o["pass"] as? Int { pass = n }
            if let n = o["passes"] as? Int { passes = n }
            if let sid = o["source_id"] as? String {
                // 0.10.0 (round 2): a denied / unsupported source is failed (Retry / Skip), a skipped one skipped
                let acc = o["access"] as? String ?? ""
                let bad = acc == "denied" || acc == "unsupported"
                sourceState[sid] = (o["state"] as? String) ?? (o["skipped"] as? Bool == true ? "skipped" : (o["error"] != nil || bad) ? "failed" : "read")
                if let note = (o["error"] as? String) ?? (o["note"] as? String) { sourceNote[sid] = note }
                else if bad { sourceNote[sid] = L("sheet.ui.access." + acc) }
            }
            if let e = o["error"] as? String, o["source_id"] == nil { failed = e }
            if o["done"] as? Bool == true { done = true; sheetPath = o["sheet"] as? String; progress = 1 }
        }
    }

    private func finish(code: Int32, err: String) {
        if !buffer.isEmpty { consume("\n") }
        process = nil
        if !done && failed == nil { failed = code == 0 ? L("sheet.ui.err.noResult") : (err.isEmpty ? L("sheet.ui.err.engine", ["code": "\(code)"]) : err) }
        // 0.26.3: "No module named ..." is the engine Python, not the PM: heal it, then Try again works
        if let f = failed, SetupModel.isModuleError(f) {
            failed = L("sheet.ui.err.moduleMissing")
            SetupModel.healEnginePython { [weak self] healed in if healed { self?.failed = L("sheet.ui.err.healed") } }
        }
        SheetJobs.shared.finished(self)
    }

    func stop() {
        if following { PrepRunner.shared.cancel(); sink = nil } else { process?.terminate() }
        failed = L("sheet.ui.build.stopped")
    }

    // MARK: following SheetRunner (pipeline): Prepare and Refresh of a call go through it

    private var sink: AnyCancellable?
    private var sawRunning = false
    private var sawPending = false            // 0.10.0 (Meeting Sheet, hardening)
    private var prepSink: AnyCancellable?     // PB-122-int-I: the server step of an M2 / M3 project runs in PrepRunner
    private var sawPrepRunning = false
    private(set) var following = false

    /// Mirror SheetRunner's state while it builds this call's sheet (queued in Up next until it starts).
    func follow(_ r: SheetRunner) {
        following = true
        sink = r.objectWillChange.sink { [weak self] _ in
            DispatchQueue.main.async { MainActor.assumeIsolated { self?.sync(r) } }
        }
        prepSink = PrepRunner.shared.objectWillChange.sink { [weak self] _ in
            DispatchQueue.main.async { MainActor.assumeIsolated { self?.sync(r) } }
        }
        sync(r)
    }

    private func sync(_ r: SheetRunner) {
        guard let id = callID, !done, failed == nil else { return }
        // PB-122-int-I: the server step (retrieve and download, M2 and M3) runs before the build: show its progress, and when
        // it ends without a build (offline, signed out, Stop) the job fails with the reason instead of staying at "0% Starting"
        let pr = PrepRunner.shared
        if !r.running, r.pendingSwitch == nil, !sawRunning {
            if pr.running, pr.callID == id {
                sawPrepRunning = true
                progress = pr.progress
                stage = pr.stage
            } else if sawPrepRunning {
                sawPrepRunning = false
                // only an explicit failure of the step ends the job: a step that ended well hands over to the build
                if let f = pr.failure, !f.isEmpty {
                    sink = nil; prepSink = nil
                    failed = Self.serverStepFailure(failure: f, result: pr.result)
                    SheetJobs.shared.finished(self)
                    return
                }
            }
        }
        if r.running && r.callID == id {
            sawRunning = true
            progress = r.progress
            stage = r.detail.isEmpty ? r.stage : r.stage + " · " + (r.detail as NSString).lastPathComponent
            pass = r.pass > 0 ? r.pass : nil
            passes = r.passes > 0 ? r.passes : nil
            for (k, v) in r.sources {
                sourceState[k] = v.status == "ok" ? "reading" : v.status.isEmpty ? "reading" : v.status
                if v.access == "denied" || v.access == "unsupported" { sourceState[k] = "failed"; sourceNote[k] = L("sheet.ui.access." + v.access) }
            }
        } else if let p = r.pendingSwitch, p.callID == id || r.callID == id {
            sawPending = true
            stage = r.result                       // the route question is open (inline in the UI); still waiting
        } else if sawPending && !sawRunning {
            // 0.10.0 (Meeting Sheet, hardening): Not now (or Stop) on the route question: no build comes, the job ends
            // (it used to stay "Building 0%" and block Prepare)
            sink = nil
            failed = r.result.isEmpty ? L("sheet.switch.declined") : r.result
            SheetJobs.shared.finished(self)
        } else if sawRunning {
            sink = nil
            if let p = r.sheetPath, FileManager.default.fileExists(atPath: p) {
                for (k, v) in sourceState where v == "reading" { sourceState[k] = "read" }
                sheetPath = p; progress = 1; done = true
            } else {
                failed = r.result.isEmpty ? L("sheet.ui.err.noResult") : r.result
            }
            SheetJobs.shared.finished(self)
        } else if let m = UpNext.shared.items.first(where: { $0.id == id }), UpNext.shared.prepState(m) == .queued {
            stage = L("badge.queued")
        }
    }

    /// PB-122-int-I: the line a job shows when the server step ended without a build: the step's own reason.
    nonisolated static func serverStepFailure(failure: String?, result: String) -> String {
        SheetJobFailureText.line(failure: failure, result: result) ?? L("sheet.ui.err.noResult")
    }

    /// Retry or skip one source that failed: the sidecar takes a small control file next to the request.
    private var ownControlPath: String { (SheetCLI.stateDir as NSString).appendingPathComponent("control-\(id.uuidString.prefix(8)).json") }

    func control(_ action: String, source: String) {
        sourceState[source] = action == "skip" ? "skipped" : "reading"
        // a build SheetRunner runs reads the runner's control file; a CLI job its own (both: sheet/build.py Control)
        let path = following ? (SheetRunner.controlPath ?? ownControlPath) : ownControlPath
        // 0.10.0 (round 2): the file is {"actions": [...]} (sheet/build.py Control); read it in that shape
        let o = (try? JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: path)))) as? [String: Any]
        let list = SheetPipeline.controlActions(o?["actions"] as? [[String: String]] ?? [], add: action, source: source)
        _ = SheetCLI.writeRequest(["actions": list], to: path)
    }
}

@MainActor
final class SheetJobs: ObservableObject {
    static let shared = SheetJobs()
    @Published var jobs: [SheetJob] = []

    func job(for callID: UUID) -> SheetJob? { jobs.last { $0.callID == callID && !$0.done && $0.failed == nil } }
    func last(for callID: UUID) -> SheetJob? { jobs.last { $0.callID == callID } }

    /// A build or refresh that SheetRunner runs (Prepare in Quick / Expert, Refresh on the page).
    @discardableResult
    func follow(kind: String, call: StartCallModel) -> SheetJob {
        let j = SheetJob(callID: call.id, kind: kind)
        j.title = call.effectiveTitle
        jobs.append(j)
        j.follow(SheetRunner.shared)
        return j
    }

    /// A one-off job run here through the CLI (a refresh of a sheet with no call in Up next).
    @discardableResult
    func start(kind: String, request: [String: Any], call: StartCallModel?, title: String) -> SheetJob {
        let j = SheetJob(callID: call?.id, kind: kind)
        j.title = title
        jobs.append(j)
        let base = (request["out"] as? String) ?? ((SheetCLI.stateDir as NSString).appendingPathComponent(j.id.uuidString))
        j.start(request, requestPath: CallLayout.sidecar(base, ".sheet.request.json"))
        return j
    }

    func finished(_ j: SheetJob) {
        if j.finishedAt == nil { j.finishedAt = Date() }
        objectWillChange.send()
        if let p = j.sheetPath, let id = j.callID, let m = UpNext.shared.items.first(where: { $0.id == id }) {
            m.prepBase = SheetFiles.base(of: p); m.prepFailed = false
        }
        if j.notifyWhenDone {
            let c = UNMutableNotificationContent()
            c.title = j.done ? L("sheet.ui.notif.built", ["title": j.title]) : L("sheet.ui.notif.failed", ["title": j.title])
            c.body = j.failed ?? L("sheet.ui.notif.builtBody")
            UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: SheetReminder.idPrefix + "built-" + (j.callID?.uuidString ?? ""), content: c, trigger: nil))
        }
    }
}

// MARK: - Routes: every AI route counts (fixes Start call's Claude-Code-only check)

@MainActor
enum SheetRoutes {
    static let all = [AIRoute.code, AIRoute.codex, AIRoute.api, AIRoute.openai, AIRoute.gemini, AIRoute.local]

    /// Settings > AI > Preparation.
    /// PB-192: the route the runners really use (AIRoute.effective: the chosen AI when it is there, else the first that is),
    /// so the hint never names Claude Code for a person whose preparation runs on the API key.
    static var preferred: String { AIRoute.effective(SettingsWindow.model.config).ai.prep }

    /// Can this route build a sheet now? nil = yes, else the reason in one line.
    static func problem(_ r: String) -> String? {
        if ProcessInfo.processInfo.environment["LT_SUPPORT_DIR"] != nil { return ["noai", "first"].contains(HomeView.shotState) ? L("sheet.ui.route.noAI") : nil }
        let runner = PrepRunner.shared
        switch r {
        case AIRoute.code:
            if PrepRunner.claudePath == nil { return L("call.hint.noClaudeCode") }
            if runner.loggedIn == false { return L("call.hint.notSignedIn") }
        case AIRoute.api: if !runner.hasAPIKey { return L("call.hint.noKey") }
        case AIRoute.openai: if !runner.hasOpenAIKey { return L("sheet.ui.route.noKey", ["route": AIRoute.name(r)]) }
        case AIRoute.gemini: if !runner.hasGeminiKey { return L("sheet.ui.route.noKey", ["route": AIRoute.name(r)]) }
        case AIRoute.codex: if CodexAccount.cliPath == nil { return L("sheet.ui.route.notSet", ["route": AIRoute.name(r)]) }
        default: break
        }
        if let s = AIRoute.rejectedState(r, AIRoute.rejected()) { return AIRoute.name(r) + ": " + s }   // PB-97
        // PB-96: out only until its next check (reset time or 15 minutes), the same rule the runs use (AIRoute.due)
        if !AIRoute.due(r) { return L("sheet.ui.route.down", ["route": AIRoute.name(r)]) }
        return nil
    }

    static func ready(_ r: String) -> Bool { problem(r) == nil }

    /// The route a call prepares on: the preferred one. Never switched silently: when it is out, the UI asks.
    static func firstReady() -> String? { ([preferred] + all).first { ready($0) } }

    /// One pass of the model in tokens, for the Size step when the sidecar does not say (rules/ai.yaml has the truth).
    static func window(_ r: String) -> Int {
        switch r {
        case AIRoute.codex, AIRoute.openai: return 272_000
        case AIRoute.gemini: return 1_000_000
        case AIRoute.local: return 64_000
        default: return 200_000
        }
    }
}

// MARK: - Settings > Meeting Sheet

@MainActor
final class SheetPrefs: ObservableObject {
    static let shared = SheetPrefs()
    private let d = UserDefaults.standard

    @Published var rules: [SheetModeRule] { didSet { save("sheetModeRules", rules) } }
    @Published var focus: [String] { didSet { d.set(focus, forKey: "sheetFocusFields") } }
    @Published var staleMonths: Int { didSet { d.set(staleMonths, forKey: "sheetStaleMonths") } }
    /// 0.10.0 (Meeting Sheet, folders): a folder source gives the preparation its files changed in the last N days.
    @Published var folderDays: Int { didSet { d.set(folderDays, forKey: "sheetFolderDays") } }
    nonisolated static var storedFolderDays: Int { UserDefaults.standard.object(forKey: "sheetFolderDays") as? Int ?? SheetFolders.defaultDays }
    @Published var remindMinutes: Int { didSet { d.set(remindMinutes, forKey: "sheetRemindMinutes") } }
    /// Always Quick or always Expert for every call ("" = by the rules).
    @Published var forced: String { didSet { d.set(forced, forKey: "sheetModeForced") } }

    static let defaultFocus = ["Budget", "Decision maker", "Next step", "Red flags"]

    private init() {
        rules = (d.data(forKey: "sheetModeRules").flatMap { try? JSONDecoder().decode([SheetModeRule].self, from: $0) }) ?? SheetModeRule.defaults
        focus = d.stringArray(forKey: "sheetFocusFields") ?? Self.defaultFocus
        staleMonths = d.object(forKey: "sheetStaleMonths") as? Int ?? 6
        folderDays = d.object(forKey: "sheetFolderDays") as? Int ?? SheetFolders.defaultDays
        remindMinutes = d.object(forKey: "sheetRemindMinutes") as? Int ?? 30
        forced = d.string(forKey: "sheetModeForced") ?? ""
    }

    private func save<T: Encodable>(_ key: String, _ v: T) { if let data = try? JSONEncoder().encode(v) { d.set(data, forKey: key) } }

    /// The mode a call opens in (S1a note: Quick for a series with an earlier sheet, internal calls, stand-ups and
    /// client syncs; Expert for a new external domain, a sales intro and presentations).
    func mode(for m: StartCallModel, preset: SheetPresetInfo?) -> SheetMode {
        if forced == "quick" { return .quick }
        if forced == "expert" { return .expert }
        let theirs = SheetDraft.theirPeople(m)   // 0.14.0: empty on an internal call
        let known: [String] = SheetFiles.earlier(for: m).flatMap { SheetCache.shared.load($0) }?.participants?.theirs?.compactMap(\.domain) ?? []
        return SheetModeDecider.decide(rules: rules, preset: preset?.id ?? SheetDraft.suggestedPreset(m), presetBase: preset?.base,
                                       presetMode: preset?.mode ?? "quick", earlierSheet: SheetFiles.earlier(for: m) != nil,
                                       theirDomains: theirs.compactMap(\.domain), knownDomains: known, theirCount: theirs.count)
    }
}

/// A preset from `python -m livetips_m0.sheet presets` (shared and the user's own).
struct SheetPresetInfo: Identifiable, Equatable {
    var id: String; var name: String; var mode: String; var blocks: [String]; var readiness: [String]
    var source: String; var base: String?; var method: String?
    var mine: Bool { source != "shared" }
}

@MainActor
final class SheetLibrary: ObservableObject {
    static let shared = SheetLibrary()
    @Published var presets: [SheetPresetInfo] = SheetLibrary.fallback
    @Published var blockTitles: [String: String] = [:]
    @Published var blockFields: [String: String] = [:]
    @Published var methods: [String] = ["bant", "spiced", "meddic", "meddpicc", "gpctba", "spin", "sandler", "challenger", "general"]   // S1
    @Published var ruleGaps: [String: String] = [:]
    @Published var loaded = false
    @Published var note = ""

    static let fallback: [SheetPresetInfo] = [
        .init(id: "sales_intro", name: "Sales intro", mode: "expert", blocks: ["header", "my_focus", "overview", "company", "signals", "tech_stack", "contact", "qualification", "stakeholders", "fit", "competitors", "objections", "history", "questions", "best_outcome", "red_lines", "gaps"], readiness: [], source: "shared"),
        .init(id: "upsell", name: "Upsell", mode: "quick", blocks: ["header", "my_focus", "overview", "company", "fit", "history", "project_context", "action_items", "questions", "best_outcome", "red_lines", "gaps"], readiness: [], source: "shared"),
        .init(id: "repeat_call", name: "Repeat call", mode: "quick", blocks: ["header", "my_focus", "overview", "company", "signals", "contact", "qualification", "stakeholders", "mutual_plan", "competitors", "objections", "history", "questions", "best_outcome", "gaps"], readiness: [], source: "shared"),
        .init(id: "client_sync", name: "Client sync", mode: "quick", blocks: ["header", "my_focus", "overview", "history", "project_context", "agenda", "action_items", "questions", "best_outcome", "red_lines", "gaps"], readiness: [], source: "shared"),
        .init(id: "internal_presentation", name: "Internal or presentation", mode: "expert", blocks: ["header", "my_focus", "overview", "agenda", "structure_roles", "red_lines", "gaps"], readiness: [], source: "shared"),
        .init(id: "standup", name: "Stand-up", mode: "quick", blocks: ["header", "standup_since", "standup_today", "standup_blockers", "standup_waiting"], readiness: [], source: "shared"),
        .init(id: "interview", name: "Interview", mode: "expert", blocks: ["header", "my_focus", "overview", "interview_candidate", "interview_role", "questions", "red_lines", "structure_roles", "gaps"], readiness: [], source: "shared"),
        .init(id: "blank", name: "Blank", mode: "quick", blocks: ["header", "my_focus"], readiness: [], source: "shared"),
    ]

    func preset(_ id: String) -> SheetPresetInfo? { presets.first { $0.id == id } }
    func title(_ type: String) -> String { blockTitles[type] ?? SheetEdit.blockTitle(BlockType(rawValue: type)) }

    func reload() {
        SheetCLI.run("presets", args: ["--app-root", SheetCLI.appRoot]) { r in
            guard let j = r.json, let ps = j["presets"] as? [[String: Any]] else { self.note = SheetCLI.error(r) ?? ""; return }
            self.presets = ps.compactMap { p in
                guard let id = p["id"] as? String else { return nil }
                return SheetPresetInfo(id: id, name: p["name"] as? String ?? id, mode: p["mode"] as? String ?? "quick",
                                       blocks: p["blocks"] as? [String] ?? [], readiness: p["readiness"] as? [String] ?? [],
                                       source: p["source"] as? String ?? "shared", base: p["base"] as? String, method: p["method"] as? String)
            }
            if let b = j["blocks"] as? [String: [String: Any]] {
                self.blockTitles = b.compactMapValues { $0["title"] as? String }
                self.blockFields = b.compactMapValues { $0["fields"] as? String }
            }
            if let m = j["methods"] as? [String], !m.isEmpty { self.methods = m }
            if let rr = j["readiness_rules"] as? [String: [String: Any]] { self.ruleGaps = rr.compactMapValues { $0["gap"] as? String } }
            self.loaded = true
        }
    }

    /// save | rename | duplicate | delete of a user preset (delete moves the file aside, never rm).
    func change(_ req: [String: Any], done: @escaping (String?) -> Void = { _ in }) {
        var r = req; r["app_root"] = SheetCLI.appRoot
        SheetCLI.run("presets", request: r) { res in
            let e = SheetCLI.error(res)
            if e == nil { self.reload() }
            done(e)
        }
    }
}

/// PB-101 (owner 24.11): the PM's personal library of custom blocks, reusable in any call (one JSON file in the app's
/// support folder, never synced). A block added to a call is a copy; Save to library writes the call's version back.
@MainActor
final class CustomBlockStore: ObservableObject {
    static let shared = CustomBlockStore()
    @Published private(set) var library: CustomBlockLibrary
    private static var url: URL { AppPaths.support.appendingPathComponent("meeting-sheet-custom-blocks.json") }

    private init() { library = CustomBlockLibrary.load(Self.url) }

    /// Adds the block, or updates the library block with this id. Returns the library id.
    @discardableResult
    func save(title: String, settings: SheetCustom, id: String?) -> String {
        var l = library
        let nid = l.save(title: title, settings: settings, id: id)
        commit(l)
        return nid
    }

    func duplicate(_ id: String) { var l = library; l.duplicate(id, suffix: L("sheet.ui.custom.copySuffix")); commit(l) }
    func delete(_ id: String) { var l = library; l.delete(id); commit(l) }

    /// PB-101 (review round 2): the library file could not be written (the change stays only until the app quits).
    @Published private(set) var saveFailed = false

    private func commit(_ l: CustomBlockLibrary) {
        library = l
        do { try l.save(to: Self.url); saveFailed = false } catch {
            saveFailed = true
            NSLog("Pacenote: custom block library not saved: %@", String(describing: type(of: error)))
        }
    }
}

// MARK: - Quick prep remembers the series (the S1a "Next time Pacenote remembers this setup")

@MainActor
final class SheetSeriesMemory {
    static let shared = SheetSeriesMemory()
    /// PB-53 G3 (S3): `evidence` is optional and nil with the flag off, so older files decode and a PM who never
    /// touched the block writes nothing new.
    struct Entry: Codable { var preset: String; var mode: String; var route: String; var sources: [[String: String]]; var language: String?; var savedAt: Date
        var evidence: EvidencePrep.Choices? = nil }
    private var map: [String: Entry] = [:]
    private var path: URL { AppPaths.support.appendingPathComponent("sheet-series.json") }
    /// PB-164 (fix round 2): the file is read off the main thread by SheetCache.preload (Get ready); a lookup before
    /// that (the screenshot mode, a sheet run) still reads it once, as before.
    private(set) var loaded = false

    private init() {}

    nonisolated static func readDisk() -> [String: Entry] {
        let dec = JSONDecoder(); dec.dateDecodingStrategy = .iso8601
        let url = AppPaths.support.appendingPathComponent("sheet-series.json")
        guard let d = try? Data(contentsOf: url), let m = try? dec.decode([String: Entry].self, from: d) else { return [:] }
        return m
    }

    /// The preloaded file; ignored once loaded (a remember() made since then is newer than the read).
    func seed(_ m: [String: Entry]) {
        guard !loaded else { return }
        map = m
        loaded = true
    }

    private func ensureLoaded() { if !loaded { seed(Self.readDisk()) } }

    func lookup(_ m: StartCallModel) -> Entry? {
        ensureLoaded()
        return SeriesMemory.shared.keys(for: m).lazy.compactMap { self.map[$0] }.first
    }

    func remember(_ m: StartCallModel, _ e: Entry) {
        ensureLoaded()
        for k in SeriesMemory.shared.keys(for: m) { map[k] = e }
        let enc = JSONEncoder(); enc.dateEncodingStrategy = .iso8601; enc.outputFormatting = [.prettyPrinted, .sortedKeys]
        if let d = try? enc.encode(map) {
            let url = path
            BackgroundIO.sheetQueue.async { try? d.write(to: url, options: .atomic) }    // PB-164: serial queue keeps the order
        }
    }
}

// MARK: - Opening a source

@MainActor
enum SheetOpen {
    /// A click on a source number: a link opens in the browser, a file in its default app (Finder when it is a folder).
    static func source(_ s: SheetSource, locator: FactLocator? = nil) {
        if let u = locator?.url ?? s.uri, let url = URL(string: u), url.scheme != nil { NSWorkspace.shared.open(url); return }
        if let p = s.path {
            let full = (p as NSString).expandingTildeInPath
            if FileManager.default.fileExists(atPath: full) {
                if StartCallModel.isDir(full) { NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: full)]) }
                else { NSWorkspace.shared.open(URL(fileURLWithPath: full)) }
            }
        }
    }

    static func reveal(_ path: String) { NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)]) }
}

// MARK: - Labels: icon and text, never colour alone

enum SheetLabels {
    static func status(_ f: SheetFact) -> (text: String, icon: String, color: Color)? {
        switch f.status {
        case .notFound where f.askOnCall:      // PB-112 (SX5): Sales on, a criterion to ask about, not a dead end
            return (L("sheet.ui.status.askOnCall"), "questionmark.bubble", PN.C.pending)
        case .notFound: return (L("sheet.ui.status.notFound"), "questionmark.circle", PN.C.pending)
        case .needsCheck: return (L("sheet.ui.status.check"), "exclamationmark.circle", PN.C.pending)
        case .conflict: return (L("sheet.ui.status.conflict"), "arrow.left.arrow.right.circle", PN.C.pending)
        case .stale: return (L("sheet.ui.status.old"), "clock.arrow.circlepath", PN.C.onMe)
        case .edited: return (L("sheet.ui.status.edited"), "pencil.circle", PN.C.docs)
        default: return nil
        }
    }

    static func readiness(_ b: ReadinessBadge) -> (text: String, color: Color, fill: Color) {
        switch b.state {
        case .some(.ready): return (L("sheet.ui.ready.ready"), PN.C.turn, PN.C.turn)
        case .some(.almost): return (L("sheet.ui.ready.almost"), PN.C.pending, PN.C.pendingFill)
        case .some(.notReady): return (L("sheet.ui.ready.notReady"), PN.C.pending, PN.C.pendingFill)
        default: return (L("sheet.ui.ready.unknown"), PN.C.text3, PN.C.text3)
        }
    }

    static func readinessLine(_ b: ReadinessBadge) -> String {
        let t = readiness(b).text
        return b.gaps > 0 ? t + " · " + L("sheet.ui.gaps", ["n": "\(b.gaps)"]) : t
    }

    static func access(_ s: SheetSource) -> (text: String, icon: String, color: Color) {
        switch s.access {
        case .ok: return (L("sheet.ui.access.ok"), "checkmark.circle.fill", PN.C.turn)
        case .denied: return (L("sheet.ui.access.denied"), "lock.circle", PN.C.pending)
        case .unsupported: return (L("sheet.ui.access.unsupported"), "nosign", PN.C.pending)
        default: return (L("sheet.ui.access.pending"), "hourglass", PN.C.text3)
        }
    }

    static func used(_ u: SourceUse) -> String { L("sheet.ui.used." + u.rawValue) }

    /// PB-116: "Read in full" / "Cut: 2,000 of 5,310 rows read (size limit)" / "Not read: ..." for a source with a read state.
    static func read(_ r: SourceRead?) -> String? {
        guard let r else { return nil }
        let l = r.line
        // round 3 (owner 26.11): "Read in full · 2 hidden sheets skipped"
        return ([L(l.key, l.args)] + [r.hiddenLine.map { L($0.key, $0.args) }].compactMap { $0 }).joined(separator: " · ")
    }

    static func fix(_ a: FixAction) -> String { L("sheet.ui.fix." + a.rawValue) }

    static func icon(_ t: SourceType) -> String {
        switch t {
        case .file, .folderFile: return "doc"
        case .gdoc, .gsheet, .gslides, .driveFile: return "doc.richtext"
        case .notion: return "n.square"
        case .web, .webPage, .webSearch: return "globe"
        case .linkedin, .linkedinManual: return "person.crop.square"
        case .text, .transcript: return "text.alignleft"
        case .prevCall: return "clock.arrow.circlepath"
        case .tracker: return "checklist"
        case .crm: return "person.2"
        case .projectState, .digest, .folder: return "folder"
        default: return "doc"
        }
    }

    static func kind(_ t: SourceType) -> String { L("sheet.ui.src." + t.rawValue) }

    static func tokens(_ n: Int?) -> String {
        guard let n = n else { return "" }
        return n >= 1000 ? L("sheet.ui.tokensK", ["n": String(format: n >= 10000 ? "%.0f" : "%.1f", Double(n) / 1000)]) : L("sheet.ui.tokens", ["n": "\(n)"])
    }

    static func date(_ iso: String?) -> String {
        guard let s = iso else { return "" }
        let f = ISO8601DateFormatter()
        let d = f.date(from: s) ?? { let g = DateFormatter(); g.dateFormat = "yyyy-MM-dd"; return g.date(from: String(s.prefix(10))) }()
        guard let d else { return s }
        let o = DateFormatter(); o.locale = Locale(identifier: L10n.lang == "uk" ? "uk_UA" : "en_US")
        o.setLocalizedDateFormatFromTemplate(s.count > 10 ? "MMMdHHmm" : "MMMd")
        return o.string(from: d)
    }
}

/// The readiness pill (Ready / Almost · 2 gaps / Not ready): bright orange in both themes when not ready.
struct SheetReadinessPill: View {
    let badge: ReadinessBadge
    var body: some View {
        let l = SheetLabels.readiness(badge)
        Label(SheetLabels.readinessLine(badge), systemImage: badge.symbol)
            .font(PN.sys(11, .semibold)).foregroundStyle(l.color)
            .padding(.horizontal, 7).padding(.vertical, 2)
            .background(l.fill.opacity(0.16), in: RoundedRectangle(cornerRadius: PN.r(99)))
            .lineLimit(1).fixedSize()
    }
}

/// Home and the call pages: a call whose sheet is built shows its readiness instead of "Brief ready".
@MainActor
enum SheetBadges {
    static func state(_ m: StartCallModel?, _ st: CallState) -> CallState {
        guard st == .ready, let m, let b = SheetCache.shared.badge(for: m) else { return st }
        return b.state == .ready || b.state == nil ? .ready : .notReady
    }

    static func text(_ m: StartCallModel?, _ st: CallState) -> String? {
        guard st == .ready, let m, let b = SheetCache.shared.badge(for: m) else { return nil }
        return SheetLabels.readinessLine(b)
    }
}

// MARK: - The reminder before a call (S7)

@MainActor
final class SheetReminder {
    static let shared = SheetReminder()
    static let idPrefix = "pn-sheet-"
    static let category = "pn-sheet-cat"
    static let openGaps = "pn-sheet-open-gaps"
    private var timer: Timer?
    /// 0.10.0 (Meeting Sheet, hardening): kept between app starts, so a restart does not send a reminder again.
    private static let sentKey = "sheet.remind.sent"
    private var sent: [String] = UserDefaults.standard.stringArray(forKey: SheetReminder.sentKey) ?? []

    func start() {
        let open = UNNotificationAction(identifier: Self.openGaps, title: L("sheet.ui.remind.openGaps"), options: [.foreground])
        let cat = UNNotificationCategory(identifier: Self.category, actions: [open], intentIdentifiers: [], options: [])
        UNUserNotificationCenter.current().getNotificationCategories { have in
            UNUserNotificationCenter.current().setNotificationCategories(have.filter { $0.identifier != SheetReminder.category }.union([cat]))
        }
        timer?.invalidate()
        timer = Timer.scheduledTimer(withTimeInterval: 60, repeats: true) { _ in let span = ActionTrail.span(UITimerPolicy.tickName("sheet_reminder")); defer { span.end() }; MainActor.assumeIsolated { SheetReminder.shared.tick() } }
    }

    /// PB-249: when each call's sheet last asked the engine to catch up with the same day (call key -> time).
    private var sameDayAsked: [String: Date] = [:]

    /// PB-249 (call review 11.12): in the hour before a prepared call the engine lays the same day's calls (an internal
    /// sync, a rehearsal's coach lessons) into the cached sheet (`sheet sameday`). The engine decides everything (the
    /// window, newer calls, what is applied already) and does nothing when nothing is new; asked every 5 minutes per
    /// call, never while a build of that call runs. Independent of the reminder setting.
    private func catchUpSameDay() {
        let now = Date()
        for m in UpNext.shared.visible {
            let left = m.callDate.timeIntervalSince(ShotDemo.now) / 60
            // the sheet on disk (cached lookup; a sheet built the evening before may have no prepBase on the call)
            guard left > 0, left <= 60, let path = SheetFiles.path(for: m), SheetJobs.shared.job(for: m.id) == nil else { continue }
            let base = SheetFiles.base(of: path)
            let key = m.id.uuidString + "@" + SheetFiles.baseFormat.string(from: m.callDate)
            if let last = sameDayAsked[key], now.timeIntervalSince(last) < 300 { continue }
            sameDayAsked[key] = now
            // no "now": the engine takes the Mac's local clock, the one the sheet and the call names use.
            // PB-164: the request file, the config read and the process start stay off the main thread (this runs
            // from the reminder's timer); main only reads memory here.
            let config = SettingsWindow.model.config        // in memory; the route is SheetRoutes.preferred, made off main
            BackgroundIO.sheetQueue.async {
                let route = AIRoute.effective(config).ai.prep
                SheetCLI.run("sameday", request: ["base": base, "route": route, "app_root": SheetCLI.appRoot]) { r in
                    guard r.json?["done"] as? Bool == true else { return }
                    MainActor.assumeIsolated { SheetCache.shared.refreshPath(for: m, force: true) }
                }
            }
        }
        sameDayAsked = sameDayAsked.filter { now.timeIntervalSince($0.value) < 2 * 3600 }
    }

    func tick() {
        guard !ShotDemo.active else { return }      // PB-2: no reminder notifications from the shot demo
        catchUpSameDay()
        let minutes = SheetPrefs.shared.remindMinutes
        guard minutes > 0 else { return }
        struct Candidate {
            var id: UUID
            var key: String
            var left: Double
            var title: String
            var prepBase: String?
            var live: String?
            var day: String
        }
        var cands: [Candidate] = []
        for m in UpNext.shared.visible {
            let left = m.callDate.timeIntervalSince(ShotDemo.now) / 60
            let key = m.id.uuidString + "@" + SheetFiles.baseFormat.string(from: m.callDate)
            guard left > 0, left <= Double(minutes), !sent.contains(key) else { continue }
            cands.append(Candidate(id: m.id, key: key, left: left, title: m.effectiveTitle,
                                   prepBase: m.prepBase, live: SheetFiles.liveFolder(m),
                                   day: SheetFiles.dayFormat.string(from: m.callDate)))
        }
        guard !cands.isEmpty else { return }
        BackgroundIO.sheetQueue.async {
            var due: [(Candidate, MeetingSheet)] = []
            for c in cands {
                if let p = SheetFiles.findPathOnDisk(prepBase: c.prepBase, live: c.live, effectiveTitle: c.title, day: c.day),
                   let s = try? MeetingSheetIO.load(p) {
                    due.append((c, s))
                }
            }
            guard !due.isEmpty else { return }
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    for (cand, s) in due {
                        guard !self.sent.contains(cand.key) else { continue }
                        self.sent = SheetPipeline.rememberSent(self.sent, add: cand.key)
                        UserDefaults.standard.set(self.sent, forKey: Self.sentKey)
                        let b = s.readinessBadge
                        let c = UNMutableNotificationContent()
                        c.title = L("sheet.ui.remind.title", ["n": "\(Int(cand.left.rounded()))", "title": cand.title])
                        if b.gaps == 0 { c.body = L("sheet.ui.remind.ready") } else {
                            let gaps = (s.readiness?.gaps ?? []).prefix(2).map(\.text).joined(separator: ", ")
                            c.body = L("sheet.ui.remind.gaps", ["state": SheetLabels.readiness(b).text, "n": "\(b.gaps)", "gaps": gaps])
                            c.categoryIdentifier = Self.category
                        }
                        UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: Self.idPrefix + cand.id.uuidString, content: c, trigger: nil))
                    }
                }
            }
        }
    }

    /// A click on the reminder (or on Open the gaps): the call's page on the Readiness tab.
    /// 0.10.0 (Meeting Sheet, hardening): the "ready" notification (pn-sheet-built-<id>) opens the call's sheet tab.
    static func open(_ id: String) {
        guard let t = SheetPipeline.notificationTarget(id, prefix: idPrefix),
              let m = UpNext.shared.items.first(where: { $0.id.uuidString == t.call }) else { return }
        if let app = NSApp.delegate as? AppDelegate { HomeWindow.show(delegate: app) }
        UpcomingCallPage.openTab[m.id.uuidString] = t.tab
        UpcomingPages.open(m)
    }
}

import Foundation
import LiveTipsCore

/// Shared background queues for file and folder I/O so views and timers stay off the main thread.
enum BackgroundIO {
    static let pollQueue = DispatchQueue(label: "pacenote.bg.poll", qos: .utility)
    static let workQueue = DispatchQueue(label: "pacenote.bg.work", qos: .userInitiated, attributes: .concurrent)
    static let sheetQueue = DispatchQueue(label: "pacenote.bg.sheet", qos: .userInitiated)
    static let registerQueue = DispatchQueue(label: "pacenote.bg.register", qos: .userInitiated)
    /// PB-164 (fix round 7): serial, so saves of one file land in the order they were made; `flushSaves` waits for
    /// them when the app quits.
    static let saveQueue = DispatchQueue(label: "pacenote.bg.save", qos: .utility)
    static func flushSaves() { saveQueue.sync {} }
}

/// Main-thread store for `AppConfig`. Decodes once at launch (through `AppConfig.load`'s stamp cache),
/// updates immediately when Settings saves, and refreshes from background polls when `config.json` changes.
@MainActor
final class AppConfigStore: ObservableObject {
    static let shared = AppConfigStore()

    @Published private(set) var config: AppConfig

    private init() {
        self.config = AppConfig.cached(from: AppPaths.config) ?? AppConfig.load(from: AppPaths.config)
        AppConfig.onSave = { url, saved in
            guard url.standardizedFileURL == AppPaths.config.standardizedFileURL else { return }
            if Thread.isMainThread {
                MainActor.assumeIsolated { AppConfigStore.shared.apply(saved) }
            } else {
                DispatchQueue.main.async { MainActor.assumeIsolated { AppConfigStore.shared.apply(saved) } }
            }
        }
    }

    func apply(_ cfg: AppConfig) {
        if cfg != config { config = cfg }
    }

    /// PB-164 (fix round 5): a config read in the background is published only if no save happened since the read
    /// began; a save publishes its own config through `onSave`.
    func apply(_ cfg: AppConfig, generation: Int) {
        guard AppConfig.isCurrent(generation, for: AppPaths.config) else { return }
        apply(cfg)
    }

    /// Reads `AppConfig` on the background poll queue and publishes any change.
    func refreshInBackground() {
        BackgroundIO.pollQueue.async {
            let (cfg, gen) = AppConfig.loadVersioned(from: AppPaths.config)
            DispatchQueue.main.async { MainActor.assumeIsolated { self.apply(cfg, generation: gen) } }
        }
    }
}

/// Main-thread store for `ProjectRegistry`. Mirrors `AppConfigStore` for `projects.json`.
@MainActor
final class ProjectRegistryStore: ObservableObject {
    static let shared = ProjectRegistryStore()

    @Published private(set) var registry: ProjectRegistry

    private init() {
        self.registry = ProjectRegistry.cached(from: AppPaths.projects) ?? ProjectRegistry.load(from: AppPaths.projects)
        ProjectRegistry.onSave = { url, saved in
            guard url.standardizedFileURL == AppPaths.projects.standardizedFileURL else { return }
            if Thread.isMainThread {
                MainActor.assumeIsolated { ProjectRegistryStore.shared.apply(saved) }
            } else {
                DispatchQueue.main.async { MainActor.assumeIsolated { ProjectRegistryStore.shared.apply(saved) } }
            }
        }
    }

    func apply(_ reg: ProjectRegistry) {
        if reg != registry { registry = reg }
    }

    func refreshInBackground() {
        BackgroundIO.pollQueue.async {
            let (reg, gen) = ProjectRegistry.loadVersioned(from: AppPaths.projects)
            DispatchQueue.main.async {
                MainActor.assumeIsolated { if ProjectRegistry.isCurrent(gen, for: AppPaths.projects) { self.apply(reg) } }
            }
        }
    }
}

/// Thread-safe in-memory cache of AI route files, economy mode, local Ollama models, and CLI executable paths.
/// Populated on background queues and on writes so main-thread views and timers never touch the file system.
final class AIRouteCache: @unchecked Sendable {
    static let shared = AIRouteCache()

    private let lock = NSLock()
    private var routesRaw: [String: Any] = [:]
    private var economyOn = false
    private var localModels: [String] = []
    private var claudePathValue: String?
    private var codexPathValue: String?
    private var cliChecked = false

    func routes() -> [String: Any] {
        lock.lock(); defer { lock.unlock() }
        return routesRaw
    }

    func updateRoutes(_ raw: [String: Any]) {
        lock.lock(); routesRaw = raw; lock.unlock()
    }

    func isEconomyOn() -> Bool {
        lock.lock(); defer { lock.unlock() }
        return economyOn
    }

    func updateEconomy(_ on: Bool) {
        lock.lock(); economyOn = on; lock.unlock()
    }

    func downloadedLocalModels() -> [String] {
        lock.lock(); defer { lock.unlock() }
        return localModels
    }

    func updateLocalModels(_ models: [String]) {
        lock.lock(); localModels = models; lock.unlock()
    }

    func claudePath() -> String? {
        lock.lock()
        let checked = cliChecked
        let val = claudePathValue
        lock.unlock()
        if checked || Thread.isMainThread { return val }
        let found = PrepRunner.findClaudePath()
        lock.lock(); claudePathValue = found; lock.unlock()
        return found
    }

    func codexPath() -> String? {
        lock.lock()
        let checked = cliChecked
        let val = codexPathValue
        lock.unlock()
        if checked || Thread.isMainThread { return val }
        let found = CodexAccount.findCLIPath()
        lock.lock(); codexPathValue = found; lock.unlock()
        return found
    }

    func updateCLI(claude: String?, codex: String?) {
        lock.lock()
        claudePathValue = claude
        codexPathValue = codex
        cliChecked = true
        lock.unlock()
    }

    // PB-164 (fix round 2): the main-thread lookups (CLI paths, local models, routes) are empty until a first read.
    // AIRoute.autoAssign must not decide on them before that, or it saves changed AI routes at launch.
    private var gate = PrimeGate<@MainActor () -> Void>()

    var primed: Bool { lock.lock(); defer { lock.unlock() }; return gate.isOpen }

    /// Reads everything the main-thread lookups need, on the calling (background) queue, then runs the waiters on main.
    func prime() {
        let cfg = AppConfig.load(from: AppPaths.config)
        let stateDir = ((cfg.effectiveAppRoot(appSupport: AppPaths.support.path)) as NSString).appendingPathComponent("state")
        let routes = AIRoute.readFromDisk(statePath: (stateDir as NSString).appendingPathComponent("ai-routes.json"))
        let econ = Economy.isOn(stateDir: stateDir)
        let models = LocalLLM.downloaded()
        let claude = PrepRunner.findClaudePath(), codex = CodexAccount.findCLIPath()
        lock.lock()
        routesRaw = routes
        economyOn = econ
        localModels = models
        claudePathValue = claude
        codexPathValue = codex
        cliChecked = true
        let ready = gate.open()
        lock.unlock()
        DispatchQueue.main.async { MainActor.assumeIsolated { for w in ready { w() } } }
    }

    /// Runs `f` now when primed, else once `prime()` has finished.
    @MainActor func whenPrimed(_ f: @escaping @MainActor () -> Void) {
        lock.lock()
        let now = gate.enter(f)
        lock.unlock()
        if now { f() }
    }
}

/// PB-333: one state file's path and FileStamp, taken on the poll queue.
struct PolledStamp: Equatable, Sendable {
    var path: String
    var stamp: FileStamp?
    static func of(_ path: String) -> PolledStamp { PolledStamp(path: path, stamp: FileStamp.of(path: path)) }
}

/// PB-333: the stamps of the state files whose values are not Equatable (status, resumable call, rebuilds). A file whose
/// stamp did not change since the last publish is not published again.
struct LiveStatusStamps: Equatable, Sendable {
    var status: PolledStamp
    var resumable: PolledStamp
    var rebuilds: PolledStamp
}

/// Snapshot of background-polled live state shared by the menu bar, Home, call pages, and Transcribe window.
@MainActor
final class LiveStatusStore: ObservableObject {
    static let shared = LiveStatusStore()

    struct RestoredNotionCall: Equatable {
        var file: String
        var config: String
        var projectDir: String?
        var scheduledAt: String?
        var title: String?
    }

    @Published private(set) var status = EngineStatus()
    @Published private(set) var isLive = false
    @Published private(set) var monthSpent: Double = 0
    @Published private(set) var engineProblems: [String] = []
    @Published private(set) var mirrorStatus = MirrorStatus()
    @Published private(set) var mirrorMode = "none"
    @Published private(set) var mirrorNeedsAttention = false
    @Published private(set) var prepEstimateSeconds: Int?
    @Published private(set) var economyOn = false
    @Published private(set) var micMutedFile = false
    @Published private(set) var liveHasBrief = false
    /// The sheet and the brief beside the running call's transcript, when they are there (Open the Meeting Sheet).
    @Published private(set) var liveSheetPath: String?
    @Published private(set) var liveBriefPath: String?
    @Published private(set) var resumable: ResumableCall?
    @Published private(set) var resumableFileExists = false
    @Published private(set) var rebuilds: [String: ResumedRebuild] = [:]
    @Published private(set) var restoredNotionCall: RestoredNotionCall?
    @Published private(set) var briefExists: [String: Bool] = [:]

    private var inFlight = false
    /// PB-333: the stamps of the three state files as of the last publish; nil before the first one.
    private var stamps: LiveStatusStamps?
    private var lastSlowCheck = Date.distantPast
    private var lastMirrorWorkRoot = ""

    private init() {}

    func setEconomy(_ on: Bool) {
        economyOn = on
        AIRouteCache.shared.updateEconomy(on)
    }

    func setResumable(_ s: ResumableCall?, fileExists: Bool) {
        resumable = s
        resumableFileExists = fileExists
    }

    func setRebuilds(_ r: [String: ResumedRebuild]) {
        rebuilds = r
    }

    func markBriefExists(_ base: String, exists: Bool) {
        if briefExists[base] != exists { briefExists[base] = exists }
    }

    /// Reads status, config, registry, spend, continue state, brief presence, and slow folder state
    /// in a single coalesced pass on `BackgroundIO.pollQueue`, then publishes to the main thread.
    func poll(upNextBases: [String], liveFile: String?, engineRunning: Bool, needRestoreNotion: Bool,
              completion: (@MainActor (AppConfig, ProjectRegistry, EngineStatus, Bool, Double) -> Void)? = nil) {
        guard !inFlight else { return }
        inFlight = true
        let doSlow = Date().timeIntervalSince(lastSlowCheck) >= 30
        let prevMirrorStatus = mirrorStatus
        let prevMirrorMode = mirrorMode
        let prevMirrorAttention = mirrorNeedsAttention
        let prevPrepEstimate = prepEstimateSeconds
        let prevMirrorRoot = lastMirrorWorkRoot
        let prevStamps = stamps

        BackgroundIO.pollQueue.async {
            let fm = FileManager.default
            let (cfg, cfgGen) = AppConfig.loadVersioned(from: AppPaths.config)
            let (reg, regGen) = ProjectRegistry.loadVersioned(from: AppPaths.projects)
            let appRoot = cfg.effectiveAppRoot(appSupport: AppPaths.support.path)
            let stateDir = (appRoot as NSString).appendingPathComponent("state")

            // PB-333: stamped before the reads, so a write during a read shows as a change on the next poll (never stale)
            let statusPath = (stateDir as NSString).appendingPathComponent("status.json")
            let newStamps = LiveStatusStamps(status: .of(statusPath),
                                        resumable: .of((stateDir as NSString).appendingPathComponent(ResumableCall.fileName)),
                                        rebuilds: .of((stateDir as NSString).appendingPathComponent(ResumedRebuild.fileName)))
            let st = EngineStatus.load(path: statusPath)
            let live = CallLiveState.isLive(engineRunning: engineRunning, statusState: st.state)
            let month = SpendLedger.monthSpent()
            let micMuted = fm.fileExists(atPath: (appRoot as NSString).appendingPathComponent("control/mic_muted"))
            let econ = Economy.isOn(stateDir: stateDir)
            let routesRaw = AIRoute.readFromDisk(statePath: (stateDir as NSString).appendingPathComponent("ai-routes.json"))

            let lastCallPath = (stateDir as NSString).appendingPathComponent("last-call.json")
            let lastCallDict = ((try? JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: lastCallPath)))) as? [String: Any]) ?? [:]

            let resPath = (stateDir as NSString).appendingPathComponent(ResumableCall.fileName)
            let rebPath = (stateDir as NSString).appendingPathComponent(ResumedRebuild.fileName)
            let resumable = ResumableCall.load(path: resPath)
            let resumableExists = resumable.map { fm.fileExists(atPath: $0.file) } ?? false
            let rebuilds = ResumedRebuild.load(path: rebPath)

            var restored: RestoredNotionCall?
            if needRestoreNotion {
                let notionPath = (stateDir as NSString).appendingPathComponent("last-notion-call.json")
                if let data = fm.contents(atPath: notionPath),
                   let d = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
                   let f = d["file"] as? String, fm.fileExists(atPath: f) {
                    restored = RestoredNotionCall(file: f, config: (d["config"] as? String) ?? "",
                                                  projectDir: d["project_dir"] as? String,
                                                  scheduledAt: d["scheduled_at"] as? String,
                                                  title: d["title"] as? String)
                }
            }

            var briefs: [String: Bool] = [:]
            for b in upNextBases {
                briefs[b] = fm.fileExists(atPath: CallLayout.sidecar(b, ".brief.md"))
            }

            var liveSheet: String?, liveBrief: String?
            if let lf = liveFile, !lf.isEmpty {
                let stem = lf.hasSuffix(".md") ? String(lf.dropLast(3)) : lf
                let sheet = CallLayout.sidecar(stem, ".sheet.json"), brief = CallLayout.sidecar(stem, ".brief.md")
                if fm.fileExists(atPath: sheet) { liveSheet = sheet }
                if fm.fileExists(atPath: brief) { liveBrief = brief }
            }

            var probs: [String] = []
            if !fm.fileExists(atPath: (appRoot as NSString).appendingPathComponent("src/transcriber.py")) {
                probs.append(L("eng.noCore", ["path": appRoot]))
            }
            if cfg.engine.python.isEmpty || !fm.isExecutableFile(atPath: cfg.engine.python) {
                probs.append("Recorder Python not set")
            }

            var mStatus = prevMirrorStatus
            var mMode = prevMirrorMode
            var mAttention = prevMirrorAttention
            var prepEst = prevPrepEstimate
            var slowRan = false
            if doSlow || cfg.workRoot != prevMirrorRoot {
                slowRan = true
                let claude = PrepRunner.findClaudePath()
                let codex = CodexAccount.findCLIPath()
                AIRouteCache.shared.updateCLI(claude: claude, codex: codex)
                AIRouteCache.shared.updateLocalModels(LocalLLM.downloaded())
                if !cfg.workRoot.isEmpty {
                    mMode = NotionMirrorService.mode(workRoot: cfg.workRoot)
                    mStatus = MirrorStatus.load(workRoot: cfg.workRoot)
                    mAttention = mMode == "pacenote" && ["failed", "stale"].contains(mStatus.health())
                } else {
                    mMode = "none"
                    mStatus = MirrorStatus()
                    mAttention = false
                }
                prepEst = Self.readPrepEstimate(ledgerPath: (stateDir as NSString).appendingPathComponent("spend-ledger.jsonl"))
            }

            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    self.inFlight = false
                    // PB-333: the publish runs every 2 s and was outside every span, so a stall line could not name it.
                    // This times the sets and the sinks that run at once on them; SwiftUI's re-render comes later, outside it
                    // (ended before the completion, which has its own menu_bar.refresh span)
                    let span = ActionTrail.span("live_status.publish")
                    // PB-164 (fix round 6): a save during this read makes all of it stale (the state folder, the
                    // problems, the budget come from the old config): nothing is published, the next tick reads again
                    guard AppConfig.isCurrent(cfgGen, for: AppPaths.config),
                          ProjectRegistry.isCurrent(regGen, for: AppPaths.projects) else { span.end(); return }
                    AIRouteCache.shared.updateRoutes(routesRaw)
                    AIRouteCache.shared.updateEconomy(econ)
                    CallEngine.shared.updateCachedLastCall(lastCallDict)
                    if slowRan {
                        self.lastSlowCheck = Date()
                        self.lastMirrorWorkRoot = cfg.workRoot
                    }
                    AppConfigStore.shared.apply(cfg, generation: cfgGen)
                    ProjectRegistryStore.shared.apply(reg)
                    // PB-333 (the likely cause of the tester's stalls, named from the code, no sample): every @Published
                    // set sends objectWillChange, equal value or not, and Home (its window is kept after it closes), Up
                    // next and Transcribe observe this store, so ~14 sets every 2 s (10 s on battery) can make SwiftUI
                    // rebuild them each poll, after this span and so outside every timed step. Only a changed value is set now; the three state
                    // files without Equatable values are set when their stamp changed (or on the first poll).
                    let changed = { (a: PolledStamp, b: PolledStamp?) in b == nil || a != b }
                    if changed(newStamps.status, prevStamps?.status) { self.status = st }
                    if self.isLive != live { self.isLive = live }
                    if self.monthSpent != month { self.monthSpent = month }
                    if self.engineProblems != probs { self.engineProblems = probs }
                    if self.mirrorStatus != mStatus { self.mirrorStatus = mStatus }
                    if self.mirrorMode != mMode { self.mirrorMode = mMode }
                    if self.mirrorNeedsAttention != mAttention { self.mirrorNeedsAttention = mAttention }
                    if self.prepEstimateSeconds != prepEst { self.prepEstimateSeconds = prepEst }
                    if self.economyOn != econ { self.economyOn = econ }
                    if self.micMutedFile != micMuted { self.micMutedFile = micMuted }
                    let hasBrief = liveSheet != nil || liveBrief != nil
                    if self.liveHasBrief != hasBrief { self.liveHasBrief = hasBrief }
                    if self.liveSheetPath != liveSheet { self.liveSheetPath = liveSheet }
                    if self.liveBriefPath != liveBrief { self.liveBriefPath = liveBrief }
                    if changed(newStamps.resumable, prevStamps?.resumable) { self.resumable = resumable }
                    if self.resumableFileExists != resumableExists { self.resumableFileExists = resumableExists }
                    if changed(newStamps.rebuilds, prevStamps?.rebuilds) { self.rebuilds = rebuilds }
                    self.stamps = newStamps
                    if let r = restored {
                        if self.restoredNotionCall != r { self.restoredNotionCall = r }
                        CallEngine.shared.applyRestoredLastCall(r)
                    } else if needRestoreNotion {
                        if self.restoredNotionCall != nil { self.restoredNotionCall = nil }
                    }
                    for (k, v) in briefs {
                        if self.briefExists[k] != v { self.briefExists[k] = v }
                    }
                    span.end()
                    completion?(cfg, reg, st, live, month)
                }
            }
        }
    }

    private nonisolated static func readPrepEstimate(ledgerPath: String) -> Int? {
        // PB-341: the last 10 preparations sit at the end: the tail of the newest archive (the month just began) and of the
        // current file, not the whole ledger on every slow poll
        var text = ""
        for p in [AIUsageLedger.archives(of: ledgerPath).last, ledgerPath].compactMap({ $0 }) { text += tailText(p, bytes: 1_048_576) }
        return text.isEmpty ? nil : PrepEstimate.seconds(ledger: text)
    }

    /// The last `bytes` of a file as text, from the start of its first whole line; "" when it cannot be read.
    private nonisolated static func tailText(_ path: String, bytes: UInt64) -> String {
        guard let fh = FileHandle(forReadingAtPath: path) else { return "" }
        defer { try? fh.close() }
        guard let size = try? fh.seekToEnd() else { return "" }
        let start = size > bytes ? size - bytes : 0
        try? fh.seek(toOffset: start)
        guard var data = try? fh.readToEnd() else { return "" }
        if start > 0, let nl = data.firstIndex(of: 10) { data = data[(nl + 1)...] }
        return String(decoding: data, as: UTF8.self)
    }
}

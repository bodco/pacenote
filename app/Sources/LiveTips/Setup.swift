import AppKit
import LiveTipsCore
import SwiftUI

/// First-run setup: installs what Live Tips needs next to the app (Python modules, the recorder
/// core, local models) and shows each step with a tick. Steps already in place are only checked.
@MainActor
final class SetupModel: ObservableObject {
    struct Step: Identifiable {
        let id: String
        var title: String { L("setup.step.\(id).title") }
        var why: String { L("setup.step.\(id).why") }
        let optional: Bool
        var state: State = .unknown
        var detail = ""
        enum State { case unknown, checking, ok, missing, installing, failed }
    }

    /// 0.24.1 (F1, decisions 10 and 11): the base set, all of it installed by one Install (bge-m3 and voices too).
    @Published var steps: [Step] = SetupPlan.base.map { Step(id: $0, optional: false) }
    /// The command line tools of the accounts (Claude Code, Codex): not components, installed when an account is connected.
    @Published var tools: [Step] = SetupPlan.accountTools.map { Step(id: $0, optional: true) }
    @Published var log: [String] = []
    /// PB-187: set when the last install did not end and the missing parts are continued (shown under the parts list).
    @Published var resumeNote: String?
    /// 0.26.3: a move of the app folder waits for the install and runs when it ends.
    @Published var busy = false { didSet { if oldValue && !busy && pinDepth == 0 { AppFolderMover.runPending() } } }
    /// 0.26.3: the app folder of the running installs and checks: every step goes to the same folder even when the
    /// work folder changes meanwhile (an install split between two folders left a Python without its packages). A
    /// check can overlap an install, so the pin counts its runs and the last one to end releases it.
    private var pinnedRoot: String?
    private var pinDepth = 0
    /// A move of the app folder waits while this is true.
    var holdsAppFolder: Bool { busy || pinDepth > 0 }
    private func pinRoot() {
        if pinDepth == 0 { pinnedRoot = config.effectiveAppRoot(appSupport: AppPaths.support.path) }
        pinDepth += 1
    }
    private func unpinRoot() {
        pinDepth = max(0, pinDepth - 1)
        guard pinDepth == 0 else { return }
        pinnedRoot = nil
        if !busy { AppFolderMover.runPending() }
    }
    // The one loader (0.24.1, F1): what runs, its fraction and bytes, the whole run's progress and time left.
    @Published var running: String?
    @Published var stepFraction = 0.0
    @Published var stepBytes: (done: Int64, total: Int64)?
    @Published var runSteps: [String] = []
    @Published var runDone: Set<String> = []
    @Published var runStarted: Date? { didSet { etaHold = EtaHold() } }
    /// PB-207: the time left only goes down (fed by progress events, read by every loader on screen).
    private var etaHold = EtaHold()
    private func feedEta() {
        guard let s = runStarted else { return }
        etaHold.feed(raw: SetupPlan.eta(fraction: overall, elapsed: Date().timeIntervalSince(s)))
    }

    var config: AppConfig { AppConfig.load(from: AppPaths.config) }
    var appRoot: String { pinnedRoot ?? config.effectiveAppRoot(appSupport: AppPaths.support.path) }
    var script: String { Bundle.main.path(forResource: "setup", ofType: "sh") ?? "" }
    var allRequiredOK: Bool { steps.allSatisfy { $0.optional || $0.state == .ok } }
    /// What a call cannot start without (decision 9).
    var callBlockingMissing: [String] { steps.filter { SetupPlan.callBlocking.contains($0.id) && $0.state != .ok }.map(\.id) }
    var checked: Bool { !steps.contains { $0.state == .unknown || $0.state == .checking } }

    var overall: Double {
        SetupPlan.overall(steps: runSteps, done: runDone, running: running, fraction: stepFraction)
    }
    var etaSeconds: TimeInterval? { runStarted == nil ? nil : etaHold.value }

    func step(_ id: String) -> Step? { steps.first { $0.id == id } ?? tools.first { $0.id == id } }
    func update(_ id: String, _ f: (inout Step) -> Void) {
        if let i = steps.firstIndex(where: { $0.id == id }) { f(&steps[i]) }
        else if let i = tools.firstIndex(where: { $0.id == id }) { f(&tools[i]) }
    }

    private var processes: [String: Process] = [:]
    @Published private(set) var stopping = false
    @Published private(set) var cancelled = false

    func installAddOn(_ step: String, onLine: @escaping (String) -> Void) async -> Int32 {
        guard !busy, processes.isEmpty else { return -1 }
        pinRoot()
        defer { unpinRoot() }
        return await run("install", step, onLine: onLine)
    }

    func cancelInstall() {
        guard let running, !stopping else { return }
        stopping = true
        cancelProcess(running)
    }

    func cancelProcess(_ step: String) {
        guard let process = processes[step], process.isRunning else { return }
        let pid = process.processIdentifier
        // Foundation launches Process in its own group. Check before signaling descendants.
        kill(getpgid(pid) == pid ? -pid : pid, SIGKILL)
    }

    /// PB-187: the install marker (install.pending) is read, written and removed only here, in order, off the main thread.
    nonisolated static let markerIO = DispatchQueue(label: "pm.bodco.pacenote.setup.marker", qos: .utility)

    static var whisperHub: URL {
        let env = ProcessInfo.processInfo.environment
        let home = env["HF_HOME"] ?? ((env["XDG_CACHE_HOME"] ?? NSHomeDirectory() + "/.cache") + "/huggingface")
        return URL(fileURLWithPath: env["HF_HUB_CACHE"] ?? env["HUGGINGFACE_HUB_CACHE"] ?? (home + "/hub"))
    }

    func run(_ mode: String, _ step: String, onLine: @escaping (String) -> Void) async -> Int32 {
        let installing = mode == "install"
        guard !installing || processes[step] == nil else { return -1 }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/bin/bash")
        p.arguments = [script, mode, step]
        var env = ProcessInfo.processInfo.environment
        env["APPROOT"] = appRoot
        env["BUNDLE"] = Bundle.main.resourcePath ?? ""
        env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
        env["PACENOTE_WHISPER_HUB"] = Self.whisperHub.path
        let destination = step == "codex" ? NSHomeDirectory() + "/.local/bin" : appRoot
        let scratch = URL(fileURLWithPath: destination).appendingPathComponent(".install-" + UUID().uuidString)
        let whisperScratch = Self.whisperHub.appendingPathComponent(scratch.lastPathComponent)
        if installing {
            do { try FileManager.default.createDirectory(at: scratch, withIntermediateDirectories: true) }
            catch { onLine(error.localizedDescription); return -1 }
            env["PACENOTE_INSTALL_STAGE"] = scratch.path
            env["TMPDIR"] = scratch.path
            env["PACENOTE_WHISPER_STAGE"] = whisperScratch.path
        }
        p.environment = env
        let pipe = Pipe()
        p.standardOutput = pipe
        p.standardError = pipe
        do { try p.run() }
        catch {
            if installing { try? FileManager.default.removeItem(at: scratch) }
            onLine(error.localizedDescription)
            return -1
        }
        if installing { processes[step] = p }
        let rc: Int32 = await withCheckedContinuation { cont in
            DispatchQueue.global(qos: .utility).async {
                var pending = Data()
                while true {
                    let data = pipe.fileHandleForReading.availableData
                    if data.isEmpty { break }
                    pending.append(data)
                    while let newline = pending.firstIndex(of: 10) {
                        let line = String(decoding: pending[..<newline], as: UTF8.self)
                        pending.removeSubrange(...newline)
                        if !line.isEmpty { DispatchQueue.main.async { onLine(line) } }
                    }
                }
                if !pending.isEmpty {
                    let line = String(decoding: pending, as: UTF8.self)
                    DispatchQueue.main.async { onLine(line) }
                }
                p.waitUntilExit()
                if installing {
                    try? FileManager.default.removeItem(at: scratch)
                    if step == "whisper" { try? FileManager.default.removeItem(at: whisperScratch) }
                }
                DispatchQueue.main.async { cont.resume(returning: p.terminationStatus) }
            }
        }
        if installing { processes[step] = nil }
        return rc
    }

    private func setState(_ id: String, from out: String) {
        update(id) {
            $0.state = out.hasPrefix("OK") ? .ok : .missing
            $0.detail = String(out.split(separator: " ", maxSplits: 1).dropFirst().first ?? "")
        }
    }

    func checkAll() async {
        guard !ShotDemo.active else { return }       // PB-2: the shot modes keep the fixed demo state (ShotDemoState)
        pinRoot()
        defer { unpinRoot() }
        for id in steps.map(\.id) + tools.map(\.id) {
            update(id) { $0.state = .checking }
            setState(id, from: await checkStep(id))
        }
        if allRequiredOK { applyEngineSettings() }
        Self.checkEngineVersion()
        noteInterruptedInstall()
        AppLog.app("components checked (app folder \(appRoot)): " + steps.map { "\($0.id)=\($0.state == .ok ? "ok" : "missing")" }.joined(separator: " "))
    }

    /// PB-187: one `setup.sh check`; the verdict line is returned, and setup.log gets one line saying why the part is OK
    /// or missing (the path or the versions that were looked at). Secrets are never part of it (paths and versions only).
    private func checkStep(_ id: String) async -> String {
        var reading = CheckReading()
        _ = await run("check", id) { reading.feed($0) }
        AppLog.setup(reading.logLine(step: id))
        return reading.verdict
    }

    /// PB-187: a run that did not end (the app quit during a download) leaves install.pending in the app folder. The
    /// next launch says so in the window: what is still missing is installed, what is in place is not downloaded again.
    /// Scratch folders of the killed run are cleared (only when nothing installs now).
    private func noteInterruptedInstall() {
        guard !busy, processes.isEmpty, pinDepth <= 1 else { return }
        let root = appRoot, hub = Self.whisperHub
        let missing = steps.filter { $0.state != .ok }.map(\.id)
        Self.markerIO.async { [weak self] in      // file access stays off the main thread (PB-164), in order with the run's marker
            let marker = URL(fileURLWithPath: root).appendingPathComponent(InstallResume.markerName)
            let text = try? String(contentsOf: marker, encoding: .utf8)
            if text != nil { try? FileManager.default.removeItem(at: marker) }
            // scratch of a killed run, only when this launch found its marker (another Pacenote copy's live stage is never touched)
            for dir in text == nil ? [] : [URL(fileURLWithPath: root), hub] {
                for name in (try? FileManager.default.contentsOfDirectory(atPath: dir.path)) ?? [] where InstallResume.isScratch(name) {
                    let url = dir.appendingPathComponent(name)
                    let modified = (try? url.resourceValues(forKeys: [.contentModificationDateKey]))?.contentModificationDate
                    if modified.map({ Date().timeIntervalSince($0) > 120 }) ?? false { try? FileManager.default.removeItem(at: url) }
                }
            }
            let remaining = InstallResume.remaining(marker: text, missing: missing)
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    guard let self, !self.busy else { return }
                    if !remaining.isEmpty {
                        // PB-207: plain names (the group of each part), once each
                        var names: [String] = []
                        for r in remaining {
                            let n = RequiredGroup.all.first { $0.steps.contains(r) }?.title ?? self.step(r)?.title ?? r
                            if !names.contains(n) { names.append(n) }
                        }
                        let note = L("setup.interrupted", ["steps": names.joined(separator: ", ")])
                        self.resumeNote = note
                        self.log.append(note)
                        AppLog.setup("interrupted install found, continues with: " + remaining.joined(separator: ","))
                    } else if text != nil { self.resumeNote = nil }
                }
            }
        }
    }

    /// One install step with its output in the window, in logs/setup.log, and the loader's numbers. Returns ok.
    @discardableResult
    private func install(_ id: String) async -> Bool {
        guard let title = step(id)?.title else { return false }
        update(id) { $0.state = .installing }
        running = id; stepFraction = 0; stepBytes = nil
        log.append("> " + title)
        AppLog.setup("> install \(id)")
        let t0 = Date()
        var lines: [String] = []
        let rc = await run("install", id) { [weak self] l in
            guard let self, !self.stopping else { return }
            if let p = SetupPlan.parse(l) {
                self.stepFraction = p.fraction
                if let b = p.bytes, let t = p.total { self.stepBytes = (b, t) }
                self.feedEta()
                return                                 // progress lines stay out of the log
            }
            self.log.append(l); lines.append(l)
            if self.log.count > 400 { self.log.removeFirst(100) }
            AppLog.setup("  " + l)
        }
        let out = await checkStep(id)
        setState(id, from: out)
        let ok = out.hasPrefix("OK")
        if stopping {
            cancelled = true
            runDone.insert(id); running = nil; stepFraction = 0; stepBytes = nil
            return false
        }
        if !ok { update(id) { $0.state = .failed } }
        let secs = Int(Date().timeIntervalSince(t0).rounded())
        let code = ok ? "" : SetupPlan.errorCode(step: id, log: lines)
        AppLog.setup("< \(id) rc=\(rc) \(ok ? "ok" : "failed " + code) \(secs)s check: \(out)")
        AppLog.app("install \(id): \(ok ? "ok" : "failed (\(code))") in \(secs) s")
        var props: [String: Any] = ["step": id, "ok": ok, "seconds": secs]
        if !ok { props["code"] = code }
        AnalyticsTracker.shared.track("install_component", props)
        runDone.insert(id); running = nil; stepFraction = 0; stepBytes = nil
        feedEta()
        return ok
    }

    /// One component or account tool on request (the CLI of an account when it is connected).
    func installOne(_ id: String) async {
        guard step(id) != nil, !busy, processes.isEmpty else { return }
        busy = true
        pinRoot()
        defer { unpinRoot(); busy = false; running = nil; stopping = false }
        guard await confirmDownload([id]) else { return }
        cancelled = false
        runSteps = [id]; runDone = []; runStarted = Date()
        AppLog.header("setup.log", "install \(id)", extra: AppLog.runtimeExtra)
        await install(id)
        if allRequiredOK { applyEngineSettings(); ComponentsInstalled.post() }      // PB-430 (part 2): the screens check again
        EvidenceService.shared.engineRepaired()   // PB-165: a reinstalled engine is tried at once, not after the backoff
        AnalyticsTracker.shared.snapshotIfDue(force: true)
    }

    /// 0.24.1 (F1): installs every missing part of the base set. A failure no longer stops the run: the steps that need
    /// the failed one are marked with why, the others still install (the first outside user's install stopped at the
    /// tips engine and never reached Whisper).
    func installMissing(includeOptional: Bool = true) async {
        guard !busy, processes.isEmpty else { return }
        busy = true
        pinRoot()
        defer { unpinRoot(); busy = false; running = nil; stopping = false }
        let todo = steps.filter { $0.state != .ok }.map(\.id)
        guard !todo.isEmpty, await confirmDownload(todo) else { return }
        cancelled = false
        resumeNote = nil
        runSteps = todo; runDone = []; runStarted = Date()
        AppLog.header("setup.log", "install \(todo.joined(separator: ","))", extra: AppLog.runtimeExtra)
        // PB-187: written now, removed when the run ends; a file found at the next launch means it was cut short.
        // Off the main thread (PB-164) on one serial queue, so the launch read, this write and the remove keep their order.
        let markerRoot = appRoot, markerText = InstallResume.marker(for: todo)
        Self.markerIO.async {
            let marker = URL(fileURLWithPath: markerRoot).appendingPathComponent(InstallResume.markerName)
            try? markerText.write(to: marker, atomically: true, encoding: .utf8)
        }
        defer {
            Self.markerIO.async {
                try? FileManager.default.removeItem(at: URL(fileURLWithPath: markerRoot).appendingPathComponent(InstallResume.markerName))
            }
        }
        var failed = Set<String>()
        for id in todo {
            if let b = SetupPlan.blockedBy(id, failed: failed) {
                let need = RequiredGroup.all.first { $0.steps.contains(b) }?.title ?? step(b)?.title ?? b
                update(id) { $0.state = .failed; $0.detail = L("setup.blocked", ["step": need]) }
                failed.insert(id); runDone.insert(id)
                log.append(L("setup.blocked", ["step": need]) + ": " + (step(id)?.title ?? id))
                AnalyticsTracker.shared.track("install_component", ["step": id, "ok": false, "seconds": 0, "code": "blocked"])
                continue
            }
            let ok = await install(id)
            if stopping { break }
            if !ok { failed.insert(id) }
        }
        if allRequiredOK {
            applyEngineSettings()
            Self.healEnginePython()
            LocalAIService.shared.apply()
            ComponentsInstalled.post()           // PB-430 (part 2): the screens that remember an engine error check again
            log.append(L("setup.log.allSet"))
        } else if !failed.isEmpty {
            log.append(L("setup.log.someFailed", ["n": "\(failed.count)"]))
        }
        EvidenceService.shared.engineRepaired()   // PB-165: a reinstalled engine is tried at once, not after the backoff
        AnalyticsTracker.shared.snapshotIfDue(force: true)
    }

    /// PB-131 (owner 26.11): after an app update, Python, the venv and the recorder and tips packages are checked and
    /// the out-of-date ones installed again, in that order, with no download dialog (a part that is not installed at
    /// all is Setup's). `canRun` (no call, no transcription; never this run's own busy flag) is asked before every
    /// check and install (ComponentRefresh.run). The first failure ends it: what failed keeps its previous version
    /// (setup.sh), the steps after it are not touched, and the row shows the reason with Retry (Settings > Components);
    /// logs/setup.log has the output. When nothing was out of date no row changes.
    /// Fix round 1: `installing` gets the step being installed (nil at the end), so calls and transcriptions wait for it.
    func refreshAfterUpdate(canRun: () -> Bool, installing: (String?) -> Void) async -> ComponentRefresh.Outcome {
        guard !busy, processes.isEmpty else { return .waiting(updated: []) }
        busy = true
        pinRoot()
        defer { unpinRoot(); busy = false; running = nil; stopping = false }
        cancelled = false
        var logged = false
        let r = await ComponentRefresh.run(canRun: canRun, installing: installing, check: { id in
            return await self.checkStep(id)
        }, install: { id in
            if !logged { AppLog.header("setup.log", "update after app update", extra: AppLog.runtimeExtra); logged = true }
            self.runSteps = [id]; self.runDone = []; self.runStarted = Date()
            return await self.install(id)
        })
        switch r {
        case .done: if logged { AppLog.app("update after app update: done (\(r.updated.joined(separator: ",")))") }
        case .waiting: AppLog.setup("update after app update: waits for the call or the transcription to end")
        case .failed(let id, _): AppLog.app("update after app update: \(id) failed, its previous version stays")
        }
        // Something changed: every row is checked again, so Settings shows one true state (a failed row keeps Retry).
        if logged {
            let failed: String? = { if case .failed(let id, _) = r { return id }; return nil }()
            for id in steps.map(\.id) where id != failed {
                setState(id, from: await checkStep(id))
            }
        }
        return r
    }

    private func confirmDownload(_ steps: [String]) async -> Bool {
        let downloading = steps.filter { $0 != "core" && $0 != "venv" }
        guard !downloading.isEmpty else { return true }
        let bytes = downloading.reduce(Int64(0)) { $0 + Int64(SetupPlan.weight($1)) }
        let destination = steps.contains("codex") || steps.contains("claude") ? NSHomeDirectory() : appRoot
        let homeFree = DiskSpace.free(at: URL(fileURLWithPath: destination))
        let free = steps.contains("whisper") ? min(homeFree, DiskSpace.free(at: Self.whisperHub)) : homeFree
        let purpose = steps.contains("whisper") || steps.contains("localai") ? L("download.localSetup") : ""
        return await DownloadPreflight.confirm(steps: steps, bytes: bytes, free: free, purpose: purpose)
    }

    /// Points the app at what setup installed, unless the PM set other engines on purpose.
    func applyEngineSettings() { Self.repairEnginePaths() }

    /// The engine paths follow the app (also at every launch: a renamed or moved app must not leave the tips engine
    /// pointing at a folder that is gone).
    /// PB-156: through the Settings model when there is one (it saves the file and would otherwise write its older copy
    /// over the repair later); the success line is written only when the file really holds the repaired paths.
    static func repairEnginePaths() {
        let live = SettingsModel.live
        var c = live?.config ?? AppConfig.load(from: AppPaths.config)
        let root = c.effectiveAppRoot(appSupport: AppPaths.support.path)
        let fm = FileManager.default
        guard let e = c.engine.resolved(defaultPython: (root as NSString).appendingPathComponent(".venv/bin/python"),
                                        bundleEngine: ((Bundle.main.resourcePath ?? "") as NSString).appendingPathComponent("engine/spikes/m0"),
                                        exists: { fm.fileExists(atPath: $0) }) else { return }
        let what = AppConfig.Engine.repairLabel(from: c.engine, to: e) ?? "python"
        if let live {
            live.config.engine = e
            if AppConfig.load(from: AppPaths.config).engine == e {
                AppLog.app("engine paths: now the running app's (\(what) changed)")
            } else {
                AppLog.app("engine paths: could not save the running app's (\(what))")
            }
            return
        }
        c.engine = e
        do {
            try c.save(to: AppPaths.config)
            AppLog.app("engine paths: now the running app's (\(what) changed)")
        } catch {
            AppLog.app("engine paths: could not save the running app's (\(what)): \(error.localizedDescription)")
        }
    }

    /// PB-156: the engine's version against the app's ("<version>-<build>", the VERSION file bundle.sh writes). Nil
    /// when they match or nothing can be compared (a developer checkout, a dev binary).
    @Published private(set) var engineVersionMismatch: String?

    /// PB-156: the running app's "<version>-<build>", as bundle.sh writes it into the engine's VERSION ("" in a dev binary).
    nonisolated static var appVersionLabel: String {
        let info = Bundle.main.infoDictionary
        let ver = info?["CFBundleShortVersionString"] as? String ?? "", build = info?["CFBundleVersion"] as? String ?? ""
        return ver.isEmpty || build.isEmpty ? "" : "\(ver)-\(build)"
    }

    /// PB-156: checked at launch (after `repairEnginePaths`) and with Check again; a mismatch goes to app.log and
    /// Settings > Components shows it on the engine row instead of Installed.
    static func checkEngineVersion() {
        let app = appVersionLabel
        let dir = AppConfig.load(from: AppPaths.config).engine.sidecarDir
        let m = AppConfig.Engine.versionMismatch(sidecarDir: dir, appVersion: app,
                                                 read: { try? String(contentsOfFile: $0, encoding: .utf8) })
        if let m, m != SetupWindow.model.engineVersionMismatch {
            AppLog.app("engine version mismatch: app \(app), engine \(m) (\((dir as NSString).abbreviatingWithTildeInPath))")
        }
        SetupWindow.model.engineVersionMismatch = m
    }

    /// 0.26.3: the engine Python must import what the engine needs. A config left pointing at another Python (it
    /// exists, so `repairEnginePaths` keeps it) made the Meeting Sheet and the meeting notes fail with "No module named
    /// 'anthropic'" while Settings > Components said Installed. The interpreters run off the main thread; the config is
    /// read and saved on the main thread. `done(true)` when the engine was switched to setup's own Python.
    static func healEnginePython(done: (@MainActor (Bool) -> Void)? = nil) {
        let c0 = AppConfig.load(from: AppPaths.config)
        let venv = (c0.effectiveAppRoot(appSupport: AppPaths.support.path) as NSString).appendingPathComponent(".venv/bin/python")
        let engine = c0.engine
        DispatchQueue.global(qos: .utility).async {
            let healed = engine.healed(defaultPython: venv, works: Self.pythonWorks)
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    guard let h = healed, AppConfig.load(from: AppPaths.config).engine == engine else { done?(false); return }
                    Self.editConfig { $0.engine.python = h.python; $0.engine.sidecarPython = h.sidecarPython }
                    AppLog.app("engine python healed: the engine now runs setup's own Python")
                    done?(true)
                }
            }
        }
    }

    /// 0.26.3: one change of the config: through Settings when it is open (it saves the file and would otherwise
    /// write its older copy over this change), else in the file.
    static func editConfig(_ f: (inout AppConfig) -> Void) {
        if let m = SettingsModel.live { var c = m.config; f(&c); if c != m.config { m.config = c }; return }
        var c = AppConfig.load(from: AppPaths.config)
        f(&c)
        try? c.save(to: AppPaths.config)
    }

    /// True when `py` runs and finds the engine's modules (10 s at most).
    nonisolated static func pythonWorks(_ py: String) -> Bool {
        guard FileManager.default.isExecutableFile(atPath: py) else { return false }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: py)
        p.arguments = AppConfig.Engine.probeArgs
        p.standardOutput = FileHandle.nullDevice
        p.standardError = FileHandle.nullDevice
        do { try p.run() } catch { return false }
        let deadline = Date().addingTimeInterval(10)
        while p.isRunning && Date() < deadline { Thread.sleep(forTimeInterval: 0.05) }
        if p.isRunning { p.terminate(); return false }
        return p.terminationStatus == 0
    }

    /// 0.26.3: an engine error that means the Python cannot find a module.
    static func isModuleError(_ s: String) -> Bool {
        let l = s.lowercased()
        return l.contains("no module named") || l.contains("modulenotfounderror")
    }
}

struct SetupView: View {
    @ObservedObject var model: SetupModel

    @State private var showLog = false

    // 2026-10-26 (owner): the welcome tour's look: header, one soft card, one big button.
    // PB-9 (R6): the head of the service windows, the parts as a flat block (a white card in Volya), the button in the style.
    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            ServiceHead(title: L("setup.title"), sub: L("setup.subtitle"))
            ServiceCard(padding: 6) {
                ForEach(model.steps) { s in
                    HStack(alignment: .top, spacing: 10) {
                        icon(s.state).frame(width: 18)
                        VStack(alignment: .leading, spacing: 2) {
                            Text(s.title)
                            Text(s.why).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                        }
                        Spacer()
                        Text(s.detail).font(PN.Font.caption).foregroundStyle(PN.C.text3).lineLimit(1)
                    }
                    .padding(.vertical, 6)
                }
            }
            SetupLoader(model: model, showButton: false, problemBlock: true)
            DisclosureGroup(L("home.week.details"), isExpanded: $showLog) {
                ScrollViewReader { proxy in
                    ScrollView {
                        VStack(alignment: .leading, spacing: 1) {
                            ForEach(Array(model.log.enumerated()), id: \.offset) { i, l in
                                Text(l).font(PN.sys(12, mono: true)).textSelection(.enabled).id(i)
                            }
                        }.frame(maxWidth: .infinity, alignment: .leading).padding(6)
                    }
                    .frame(height: 110)
                    .background(RoundedRectangle(cornerRadius: LT.radius).fill(LT.cardFill))
                    .onChange(of: model.log.count) { proxy.scrollTo(model.log.count - 1) }
                }
            }
            .font(PN.sys(.callout, 12)).foregroundStyle(PN.C.text3)
            if !showLog, let last = model.log.last {
                Text(last).font(PN.Font.caption.monospaced()).foregroundStyle(PN.C.text3).lineLimit(1).frame(maxWidth: .infinity, alignment: .leading)
            }
            Spacer(minLength: 0)
            ServiceFooter {
                HStack(spacing: 10) {
                    Button(L("about.components.check")) { Task { await model.checkAll() } }.buttonStyle(.pnTertiary).foregroundStyle(PN.C.text3)
                        .disabled(model.busy)
                    if !model.failureShown { CopyDiagnosticsButton() }     // PB-243: a failed part shows its own, next to Retry
                    Spacer()
                    let symbol: String? = model.allRequiredOK ? "checkmark" : (model.busy ? nil : "arrow.down")
                    Button { Task { await model.installMissing() } } label: {
                        HStack(spacing: 6) {
                            if let symbol { Image(systemName: symbol).accessibilityHidden(true) }
                            Text(model.allRequiredOK ? L("setup.allInstalled") : (model.busy ? L("setup.installing") : L("setup.installAll")))
                        }
                        .frame(minWidth: 200)
                    }
                    .buttonStyle(.pnPrimary)
                    .keyboardShortcut(.defaultAction)
                    .disabled(model.busy || model.allRequiredOK)
                }
            }
        }
        .padding(.horizontal, 28).padding(.vertical, 22)
        .frame(width: 640, height: 640)
        .task { await model.checkAll() }
    }

    @ViewBuilder func icon(_ s: SetupModel.Step.State) -> some View {
        switch s {
        case .ok: Image(systemName: "checkmark.circle.fill").foregroundStyle(PN.C.turn)
        case .missing: Image(systemName: "circle").foregroundStyle(PN.C.text3)
        case .failed: Image(systemName: "xmark.circle.fill").foregroundStyle(PN.C.danger)
        case .checking, .installing: PNSpinner(size: 16)
        case .unknown: Image(systemName: "circle.dotted").foregroundStyle(PN.C.text3)
        }
    }
}

/// 0.24.1 (F1, decision 3): one loader for the whole base set, wherever it is installed from (onboarding, the
/// Setup window, a call that cannot start yet): the part that is installing, MB of MB for downloads, percent of the
/// whole run and time left; what failed with its reason and one Retry. Never a browser or Terminal.
struct SetupLoader: View {
    @ObservedObject var model: SetupModel
    var showButton = true
    var compact = false
    var problemBlock = false

    var failed: [SetupModel.Step] { model.steps.filter { $0.state == .failed } }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            if !model.busy, !model.allRequiredOK, let note = model.resumeNote {
                Text(note).font(PN.Font.caption).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true)
            }
            if model.busy, model.running != nil {
                ProgressView(value: model.overall).tint(PN.C.brand)
                    .accessibilityLabel(L("setup.loader.a11y", ["pct": "\(Int(model.overall * 100))"]))
                HStack(spacing: 6) {
                    Text(nowLine).font(PN.Font.caption).foregroundStyle(PN.C.text2).lineLimit(1)
                    Spacer()
                    Text(rightLine).font(PN.Font.caption.monospacedDigit()).foregroundStyle(PN.C.text3).lineLimit(1)
                    Button(L(model.stopping ? "download.stopping" : "common.cancel")) { model.cancelInstall() }
                        .buttonStyle(.pnTertiary).disabled(model.stopping)
                }
            } else if model.cancelled && !model.busy && showButton && !model.allRequiredOK {
                Text(L("download.cancelled")).font(PN.Font.caption).foregroundStyle(PN.C.text2)
                HStack(alignment: .top, spacing: 8) {     // PB-243: a part that also failed keeps Copy diagnostics (failureShown)
                    Button(L("setup.retry")) { Task { await model.installMissing() } }.buttonStyle(.pnSecondary)
                    if !failed.isEmpty { CopyDiagnosticsButton() }
                }
            } else if !model.busy && !failed.isEmpty {
                // PB-9 (R6): in the service windows what failed sits on their error block, Retry with it;
                // Settings, the call banner and the AI account connection keep the plain rows until their own step
                if problemBlock { ServiceProblem { failedRows } } else { failedRows }
            } else if showButton && !model.busy && model.checked && !model.allRequiredOK {
                Button(L("setup.installAll")) { Task { await model.installMissing() } }.buttonStyle(.pnPrimary)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .onReceive(Timer.publish(every: 1, on: .main, in: .common).autoconnect()) { _ in let span = ActionTrail.span(UITimerPolicy.tickName("setup_busy")); defer { span.end() }; if model.busy { model.objectWillChange.send() } }
    }

    @ViewBuilder var failedRows: some View {
        ForEach(failed.filter { f in    // PB-207: one row per plain-named group (the first failed step is the cause)
            guard let g = RequiredGroup.all.first(where: { $0.steps.contains(f.id) }) else { return true }
            return failed.first { g.steps.contains($0.id) }?.id == f.id
        }) { s in
            HStack(alignment: .top, spacing: 6) {
                Image(systemName: "xmark.circle.fill").foregroundStyle(PN.C.danger).accessibilityHidden(true)
                Text((RequiredGroup.all.first { $0.steps.contains(s.id) }?.title ?? s.title) + (s.detail.isEmpty ? "" : ": " + s.detail)).font(PN.Font.caption).foregroundStyle(PN.C.text2)
                    .lineLimit(compact ? 1 : 3).fixedSize(horizontal: false, vertical: !compact)
            }
        }
        HStack(alignment: .top, spacing: 8) {     // PB-243: Copy diagnostics next to Retry
            Button(L("setup.retry")) { Task { await model.installMissing() } }.buttonStyle(.pnSecondary)
            CopyDiagnosticsButton()
        }
    }

    var nowLine: String {
        guard let id = model.running, let s = model.step(id) else { return L("setup.installing") }
        let n = model.runSteps.firstIndex(of: id).map { $0 + 1 } ?? 1
        // PB-207: the loader names the part in plain words (the group it belongs to); the Setup window keeps the technical title
        let name = RequiredGroup.all.first { $0.steps.contains(id) }?.title ?? s.title
        return L("setup.loader.now", ["step": name, "n": "\(n)", "total": "\(model.runSteps.count)"])
    }

    var rightLine: String {
        var parts: [String] = []
        if let b = model.stepBytes, b.total > 0 {
            parts.append(L("setup.loader.mb", ["done": "\(b.done / 1_000_000)", "total": "\(b.total / 1_000_000)"]))
        }
        parts.append("\(Int(model.overall * 100)) %")
        if let e = model.etaSeconds { parts.append(L("setup.loader.eta", ["t": SetupPlan.etaText(e)])) }
        return parts.joined(separator: " · ")
    }
}

/// 0.24.1 (F1): no Python on this Mac is no longer the PM's problem: Pacenote downloads its own (about 25 MB). The
/// python.org page and its steps are gone (decision 2: the PM never leaves the onboarding).
struct PythonInstallHint: View {
    @ObservedObject var setup = SetupWindow.model
    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(L("setup.python.own")).font(PN.Font.caption).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true)
            Button(L("setup.installAll")) { Task { await setup.installMissing() } }.buttonStyle(.pnSecondary).disabled(setup.busy)
        }
        .padding(.top, 4)
    }
}

extension SetupModel {
    /// PB-243: SetupLoader is drawing failed parts with their own Copy diagnostics, so the screen adds no second one.
    var failureShown: Bool { !busy && steps.contains { $0.state == .failed } }
    var pythonMissing: Bool { steps.first { $0.id == "python" }.map { $0.state == .missing || $0.state == .failed } ?? false }
}

@MainActor
final class SetupWindow {
    static var window: NSWindow?
    static let model = SetupModel()

    static func show() {
        if window == nil {
            let w = NSWindow(contentViewController: NSHostingController(rootView: Localized { SetupView(model: model) }))
            w.tabbingMode = .disallowed      // 0.8.7 (A1): never tabs
            w.title = L("setup.window.title")
            w.isReleasedWhenClosed = false
            window = w
        }
        window?.title = L("setup.window.title")
        window?.center()
        window?.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }
}


/// 2026-10-29 (owner): how this copy of the app is signed. A beta signed by its developer but not notarized by Apple
/// opens only after "Open Anyway" (System Settings > Privacy & Security); onboarding and About say so.
@MainActor
final class AppSignature: ObservableObject {
    static let shared = AppSignature()
    enum Kind { case unknown, notarized, developer, unsigned }
    @Published var kind: Kind = .unknown

    func check() {
        guard !ShotDemo.active else { return }       // PB-2: fixed in the shot modes (ShotDemoState)
        let path = Bundle.main.bundlePath
        DispatchQueue.global().async {
            let p = Process()
            p.executableURL = URL(fileURLWithPath: "/usr/sbin/spctl")
            p.arguments = ["--assess", "--type", "execute", "-vv", path]
            let o = Pipe(); p.standardOutput = o; p.standardError = o
            var text = ""
            if (try? p.run()) != nil { p.waitUntilExit(); text = String(data: o.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8) ?? "" }
            let k: Kind = text.contains("Notarized") ? .notarized : text.contains("no usable signature") || text.contains("not signed") ? .unsigned : .developer
            DispatchQueue.main.async { self.kind = k }
        }
    }
    var line: String {
        switch kind {
        case .notarized: return L("sign.notarized")
        case .developer: return L("sign.developer")
        case .unsigned: return L("sign.unsigned")
        case .unknown: return ""
        }
    }
}

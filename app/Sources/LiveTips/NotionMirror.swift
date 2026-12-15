import Foundation
import LiveTipsCore

/// Runs notion-mirror/ for the user. M1 copied the script to <work>/Tools/notion-mirror; PB-167 (owner, 02.12) builds it
/// in: the app runs the mirror.py inside the app bundle with its config, state and logs in the app's own folder
/// (Application Support/<app>/notion-mirror), with the Notion connection the app already has. No launchd job and no tool
/// folder, so moving folders or machines does not stop it.
/// - Schedule: every 2 hours from 7:00 to 22:00 (NotionMirrorBuiltin.due), from the built-in run's own last-run.json.
/// - Background priority (Process.qualityOfService = .background: low CPU and throttled disk). A call, a preparation or a
///   Meeting Sheet build pauses a running mirror (SIGSTOP, SIGCONT after) and holds a run that has not started yet.
/// - A mirror the app ran from <work>/Tools (managed_by live-tips) moves in by itself at launch; a mirror the person runs
///   with their own job is moved in only on "Move into Pacenote", after Check found every database with the app's
///   connection (a hidden database would be marked lost and leave project memory, PB-88). The old folder and its
///   launchd job are never changed: docs say how to switch the job off.
/// INT5 (S3): without Control Tower the mirror runs in Pacenote mode: the config's "pacenote" section (Pacenote's root
/// page and the databases chosen in Settings, rewritten before every run) and the plain pages shared with Pacenote,
/// all under <work>/_notion/. The token is checked (and refreshed on a 401) before every run.
final class NotionMirrorService: @unchecked Sendable {
    nonisolated(unsafe) static let shared = NotionMirrorService()
    private var running: Process?
    private var timer: Timer?
    private var watch: Timer?                      // every 5 s while a run is running or waiting
    private var pending: (args: [String], done: (@Sendable (Bool, String) -> Void)?)?
    private(set) var paused = false
    private(set) var lastMessage = ""
    /// Between run() and the process start (the token check is async): a second run must not start in that gap.
    private var starting = false
    var isRunning: Bool { starting || (running?.isRunning ?? false) }
    var isWaiting: Bool { pending != nil }

    // MARK: folders

    static var builtinDir: String { AppPaths.support.appendingPathComponent(NotionMirrorBuiltin.folder).path }
    static var builtinConfig: String { (builtinDir as NSString).appendingPathComponent("mirror.config.json") }
    static var hasBuiltin: Bool { FileManager.default.fileExists(atPath: builtinConfig) }

    /// The M1 folder and the usual place of a mirror the person runs with their own job.
    static func legacyDir(workRoot: String) -> String {
        ((workRoot as NSString).expandingTildeInPath as NSString).appendingPathComponent("Tools/notion-mirror")
    }

    /// The mirror's folder (config, state/state.json, logs): the built-in one once it exists.
    static func dir(workRoot: String) -> String { hasBuiltin ? builtinDir : legacyDir(workRoot: workRoot) }
    static func configPath(workRoot: String) -> String { (dir(workRoot: workRoot) as NSString).appendingPathComponent("mirror.config.json") }

    private static func readJSON(_ path: String) -> [String: Any]? {
        guard let d = FileManager.default.contents(atPath: path) else { return nil }
        return try? JSONSerialization.jsonObject(with: d) as? [String: Any]
    }

    private static func writeJSON(_ o: [String: Any], _ path: String) {
        if let out = try? JSONSerialization.data(withJSONObject: o, options: [.prettyPrinted, .sortedKeys]) {
            try? out.write(to: URL(fileURLWithPath: path), options: .atomic)
        }
    }

    /// "managed" (the app runs it: built in, or an M1 copy that moves in at launch), "external" (the person's own job
    /// in <work>/Tools/notion-mirror), "none".
    static func mode(workRoot: String) -> String {
        if hasBuiltin { return "managed" }
        guard !workRoot.isEmpty, let o = readJSON((legacyDir(workRoot: workRoot) as NSString).appendingPathComponent("mirror.config.json"))
        else { return "none" }
        return (o["managed_by"] as? String) == NotionMirrorBuiltin.managedBy ? "managed" : "external"
    }

    /// The built-in run's own result (the shared MIRROR_STATUS.md may come from the person's old job).
    static func lastRun() -> NotionMirrorBuiltin.LastRun? {
        NotionMirrorBuiltin.LastRun.decode(FileManager.default.contents(atPath: (builtinDir as NSString).appendingPathComponent(NotionMirrorBuiltin.lastRunFile)))
    }

    private var config: AppConfig { AppConfig.load(from: AppPaths.config) }
    private var token: String? { NotionAuth.token() }

    // MARK: schedule

    func startSchedule() {
        guard timer == nil else { return }
        if !Self.hasBuiltin { Self.moveInManaged(config) }     // an M1 copy in <work>/Tools moves in at launch
        timer = Timer.scheduledTimer(withTimeInterval: 600, repeats: true) { [weak self] _ in let span = ActionTrail.span(UITimerPolicy.tickName("notion_mirror")); defer { span.end() }; self?.tick() }
    }

    /// A call (or the recorder getting ready), a preparation or a Meeting Sheet build.
    private var busyNow: Bool {
        let st = EngineStatus.load(path: CallEngine.shared.statusPath).state
        let (prep, sheet) = MainActor.assumeIsolated { (PrepRunner.shared.running, SheetRunner.shared.running) }
        return NotionMirrorBuiltin.busy(callRunning: CallEngine.shared.isRunning, engineState: st, preparation: prep, meetingSheet: sheet)
    }

    private func tick() {
        let c = config
        guard Self.hasBuiltin || Self.moveInManaged(c), !isRunning, pending == nil, !busyNow else { return }
        let h = Calendar.current.component(.hour, from: Date())
        guard NotionMirrorBuiltin.due(now: Date(), lastFinished: Self.lastRun()?.finishedAt, hour: h) else { return }
        run([], done: nil)
    }

    /// An M1 copy the app ran from <work>/Tools moves in: its config and state (so no long first run); the old folder
    /// stays as it was. True when the built-in mirror exists afterwards.
    @discardableResult
    static func moveInManaged(_ c: AppConfig) -> Bool {
        guard !c.workRoot.isEmpty else { return false }
        let old = legacyDir(workRoot: c.workRoot)
        guard let o = readJSON((old as NSString).appendingPathComponent("mirror.config.json")),
              (o["managed_by"] as? String) == NotionMirrorBuiltin.managedBy else { return false }
        install(o, from: old, workRoot: c.workRoot)
        AppLog.app("notion mirror: moved the app's copy in from <work>/Tools/notion-mirror")
        return true
    }

    /// Writes the built-in config and copies the old state (pages, user and title caches, lost pages) once.
    private static func install(_ cfg: [String: Any], from oldDir: String?, workRoot: String) {
        let fm = FileManager.default
        let stateDir = (builtinDir as NSString).appendingPathComponent("state")
        try? fm.createDirectory(atPath: stateDir, withIntermediateDirectories: true)
        if let old = oldDir {
            let src = (old as NSString).appendingPathComponent("state/state.json")
            let dst = (stateDir as NSString).appendingPathComponent("state.json")
            if fm.fileExists(atPath: src) && !fm.fileExists(atPath: dst) { try? fm.copyItem(atPath: src, toPath: dst) }
        }
        writeJSON(NotionMirrorBuiltin.imported(cfg, workRoot: (workRoot as NSString).expandingTildeInPath), builtinConfig)
    }

    // MARK: set up, move in, check

    /// A new mirror: writes the built-in config, discovers the databases, then starts a full run.
    func setUp(configsDir: String, done: @escaping @Sendable (Bool, String) -> Void) {
        let c = config
        guard !c.workRoot.isEmpty else { done(false, L("set.workFirst") + "."); return }
        guard token != nil else { done(false, L("nm.tokenFirst")); return }
        if Self.mode(workRoot: c.workRoot) == "external" {
            done(false, L("nm.external", ["path": Self.legacyDir(workRoot: c.workRoot)]))
            return
        }
        if !Self.hasBuiltin && Self.moveInManaged(c) { run([], done: nil); done(true, L("nmb.running")); return }
        guard let ex = Bundle.main.resourceURL?.appendingPathComponent("notion-mirror/mirror.config.example.json").path,
              FileManager.default.fileExists(atPath: Self.scriptPath ?? "") else {
            done(false, L("nm.noMirror")); return
        }
        var cfg = Self.readJSON(ex) ?? [:]
        if let o = Self.readJSON(Self.builtinConfig) { cfg.merge(o) { _, new in new } }
        cfg["configs_dir"] = configsDir
        cfg = NotionMirrorPacenote.merged(cfg, section: Self.pacenoteSection(c))
        Self.install(cfg, from: nil, workRoot: c.workRoot)
        run(["--discover"]) { [weak self] ok, out in
            guard ok else { done(false, L("nm.noDbs", ["out": out])); return }
            self?.run(["--full"], done: nil)
            done(true, out + "\n" + L("nm.firstRun"))
        }
    }

    /// The config a person's own mirror uses: the one in <work>/Tools/notion-mirror, or a file they picked.
    static func ownConfig(workRoot: String, picked: String?) -> String {
        picked ?? (legacyDir(workRoot: workRoot) as NSString).appendingPathComponent("mirror.config.json")
    }

    /// Move into Pacenote: the person's own mirror (its databases, folders and options) becomes the built-in one, only
    /// when the app's connection sees every database and both write to the same work folder. The old folder and its
    /// job are not touched.
    func moveIn(configPath: String, done: @escaping @Sendable (Bool, String) -> Void) {
        let c = config
        guard !c.workRoot.isEmpty else { done(false, L("set.workFirst") + "."); return }
        guard let ext = Self.readJSON(configPath), ext["projects_ds"] != nil || ext["mode"] != nil || ext["databases"] != nil else {
            done(false, L("nmb.move.noConfig", ["path": configPath])); return
        }
        if NotionMirrorBuiltin.workRootDiffers(ext, appWorkRoot: c.workRoot) {
            done(false, L("nmb.move.otherFolder", ["theirs": (ext["work_root"] as? String) ?? "", "ours": c.workRoot])); return
        }
        check(cfg: ext) { verdict, _ in
            guard verdict == .ok else { done(false, Self.checkText(verdict, count: 0)); return }
            Self.install(ext, from: (configPath as NSString).deletingLastPathComponent, workRoot: c.workRoot)
            AppLog.app("notion mirror: moved the person's own mirror in")
            self.run([], done: nil)
            done(true, L("nmb.move.done"))
        }
    }

    /// Check: one read of every database the run reads (the config's and those linked from Projects) with the app's
    /// Notion connection; `done` gets the verdict and how many databases were read.
    func check(cfg given: [String: Any]? = nil, done: @escaping @Sendable (NotionMirrorBuiltin.Preflight, Int) -> Void) {
        let c = config
        guard let cfg = given ?? Self.readJSON(Self.configPath(workRoot: c.workRoot)) else { done(.ok, 0); return }
        let sources = NotionMirrorBuiltin.dataSources(cfg)
        let projectsID = NotionMirrorPacenote.mode(cfg) == "pacenote" ? nil : cfg["projects_ds"] as? String
        guard token != nil else { done(.noToken, 0); return }
        NotionAuth.ensureFresh { tok in
            guard let tok, !tok.isEmpty else { done(.noToken, 0); return }
            Task.detached(priority: .utility) {
                var results: [(name: String, code: Int)] = []
                var queue = sources
                var i = 0
                while i < queue.count {
                    let s = queue[i]; i += 1
                    do {
                        let r = try await NotionAPI.call(tok, "GET", "/data_sources/\(s.id)")
                        results.append((s.name, 200))
                        // the run also reads Workspaces and Inbox, linked from the Projects schema
                        if s.id == projectsID { queue += NotionMirrorBuiltin.linkedSources(cfg, projectsSchema: r) }
                    } catch let e as NSError {
                        results.append((s.name, e.domain == "Notion" ? e.code : 0))
                    }
                }
                let v = NotionMirrorBuiltin.preflight(results), n = results.count
                DispatchQueue.main.async { done(v, n) }
            }
        }
    }

    static func checkText(_ v: NotionMirrorBuiltin.Preflight, count: Int) -> String {
        switch v {
        case .ok: return count > 0 ? L("nmb.check.ok", ["n": "\(count)"]) : L("nmb.check.nothing")
        case .noToken: return L("nm.tokenFirst")
        case .auth: return L("nmb.err.auth")
        case .offline: return L("nmb.err.offline")
        case .notVisible(let names): return L("nmb.check.hidden", ["dbs": names.joined(separator: ", ")])
        case .other(let code): return L("nmb.check.other", ["code": "\(code)"])
        }
    }

    func syncNow() { run([], done: nil) }

    // MARK: running

    /// Pacenote's root page (from the OAuth connection) and the databases chosen in Settings.
    static func pacenoteSection(_ c: AppConfig) -> [String: Any] {
        let st = NotionAuth.store
        let root = st.has(.notionOAuth) ? NotionOAuthRecord.decode(st.get(.notionOAuth))?.rootPageID : nil
        return NotionMirrorPacenote.section(root: root, meetings: c.notionMeetingsDB, tasks: c.notionTasks.database,
                                            decisions: c.notionDecisionsDB, risks: c.notionRisksDB)
    }

    /// Before each run the built-in config gets the current "pacenote" section and the app's work folder.
    private static func refreshConfig(_ c: AppConfig) {
        guard let o = readJSON(builtinConfig) else { return }
        var n = NotionMirrorPacenote.merged(o, section: pacenoteSection(c))
        if !c.workRoot.isEmpty { n["work_root"] = (c.workRoot as NSString).expandingTildeInPath }
        writeJSON(n, builtinConfig)
    }

    /// The mirror inside the app bundle; it is never copied out.
    static var scriptPath: String? { Bundle.main.resourceURL?.appendingPathComponent("notion-mirror/mirror.py").path }

    /// The layout name from the mirror's config ("pacenote" or the projects layout); "" when there is none.
    static func layout(workRoot: String) -> String {
        guard let o = readJSON(configPath(workRoot: workRoot)), o["projects_ds"] != nil || o["mode"] != nil else { return "" }
        return NotionMirrorPacenote.mode(o)
    }

    /// Every run goes through here: the schedule, Run now, set up and move in. While busy it waits.
    private func run(_ args: [String], done: (@Sendable (Bool, String) -> Void)?) {
        guard token != nil else { fail(.noToken, L("nm.tokenFirst"), done); return }
        guard !isRunning else { done?(false, L("nmb.alreadyRunning")); return }
        if busyNow {
            pending = (args, done)
            startWatch()
            notify()
            return
        }
        starting = true
        NotionAuth.ensureFresh { [weak self] tok in
            self?.starting = false
            guard let tok, !tok.isEmpty else { self?.fail(.noToken, L("nm.tokenFirst"), done); return }
            self?.launch(args, token: tok, done: done)
        }
    }

    private func launch(_ args: [String], token tok: String, done: (@Sendable (Bool, String) -> Void)?) {
        let c = config
        guard Self.hasBuiltin else { fail(.noConfig, L("nmb.err.config"), done); return }
        guard let script = Self.scriptPath, FileManager.default.fileExists(atPath: script) else {
            fail(.noScript, L("nm.noMirror"), done); return
        }
        let python = c.engine.python.isEmpty ? "/usr/bin/python3" : c.engine.python
        guard FileManager.default.isExecutableFile(atPath: python) else {
            fail(.noPython(python), L("nmb.err.python", ["path": python]), done); return
        }
        Self.refreshConfig(c)
        let dir = Self.builtinDir
        let p = Process()
        p.executableURL = URL(fileURLWithPath: python)
        p.arguments = [script] + args
        p.currentDirectoryURL = URL(fileURLWithPath: dir)
        p.qualityOfService = .background         // PB-167: background CPU and disk priority
        var env = ProcessInfo.processInfo.environment
        env["NOTION_TOKEN"] = tok
        env["NOTION_MIRROR_CONFIG"] = Self.builtinConfig
        p.environment = env
        // Output goes to a file, not a pipe: a full run prints a lot and a full pipe would block it.
        let discover = args.first == "--discover"
        let outPath = (dir as NSString).appendingPathComponent(discover ? "discover.out" : "run.out")
        FileManager.default.createFile(atPath: outPath, contents: nil)
        let fh = FileHandle(forWritingAtPath: outPath)
        p.standardOutput = fh
        p.standardError = fh
        let started = Date()
        p.terminationHandler = { [weak self] proc in
            try? fh?.close()
            let out = (try? String(contentsOfFile: outPath, encoding: .utf8)) ?? ""
            let tail = out.split(separator: "\n").suffix(4).joined(separator: "\n")
            DispatchQueue.main.async {
                self?.lastMessage = tail
                if self?.running === proc { self?.running = nil; self?.paused = false }
                if !discover {
                    let st = MirrorStatus.load(workRoot: (Self.readJSON(Self.builtinConfig)?["work_root"] as? String) ?? c.workRoot)
                    let r = NotionMirrorBuiltin.outcome(exit: proc.terminationStatus, output: out, status: st,
                                                        startedAt: started, finishedAt: Date())
                    Self.writeJSON(r.json, (Self.builtinDir as NSString).appendingPathComponent(NotionMirrorBuiltin.lastRunFile))
                    AppLog.app("notion mirror: run finished, \(r.result), pages \(r.pages.map(String.init) ?? "-"), errors \(r.errors.count)")
                }
                done?(proc.terminationStatus == 0, tail)
                self?.notify()
                // PB-88: pages the mirror can no longer read leave project memory at once (nothing with the flag off)
                MainActor.assumeIsolated { EvidenceService.shared.mirrorFinished() }
            }
        }
        do {
            try p.run()
            running = p
            paused = false
            startWatch()
            notify()
        } catch {
            try? fh?.close()
            fail(.cannotStart(error.localizedDescription), L("nmb.err.start", ["text": error.localizedDescription]), done)
        }
    }

    /// A run that never started (no connection, no config or script, no Python, the launch failed): a FAILED last run
    /// with the reason, so the row shows it in plain words instead of an old "updated X ago" turning stale.
    private func fail(_ why: NotionMirrorBuiltin.NotStarted, _ text: String, _ done: (@Sendable (Bool, String) -> Void)?) {
        if Self.hasBuiltin {
            Self.writeJSON(NotionMirrorBuiltin.notStarted(why, at: Date()).json,
                           (Self.builtinDir as NSString).appendingPathComponent(NotionMirrorBuiltin.lastRunFile))
        }
        AppLog.app("notion mirror: run did not start, \(why)")
        lastMessage = text
        done?(false, text)
        notify()
    }

    /// Pauses a running mirror while busy and starts a waiting run when free.
    private func startWatch() {
        guard watch == nil else { return }
        watch = Timer.scheduledTimer(withTimeInterval: 5, repeats: true) { [weak self] _ in let s = ActionTrail.span(UITimerPolicy.tickName("notion_mirror_watch")); self?.watchTick(); s.end() }
        watchTick()
    }

    private func watchTick() {
        let busy = busyNow
        if let p = running, p.isRunning {
            if let s = NotionMirrorBuiltin.signal(paused: paused, busy: busy) {
                kill(p.processIdentifier, s == .stop ? SIGSTOP : SIGCONT)
                paused = s == .stop
                AppLog.app("notion mirror: \(paused ? "paused for a call or a preparation" : "continues")")
                notify()
            }
        } else if let w = pending, !busy {
            pending = nil
            run(w.args, done: w.done)
        }
        if running == nil && pending == nil { watch?.invalidate(); watch = nil }
    }

    /// The app quits: a paused mirror is continued first, so it can act on the terminate and does not keep its lock.
    func stopForQuit() {
        guard let p = running, p.isRunning else { return }
        if paused { kill(p.processIdentifier, SIGCONT) }
        p.terminate()
    }

    private func notify() { MainActor.assumeIsolated { SettingsModel.live?.refreshMirror() } }
}

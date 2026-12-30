import AppKit
import LiveTipsCore
import Network
import PacenoteCallsCore

/// Runs a call: the recorder core (transcriber, MLX Whisper, local layer) and the model-tips
/// engine, both as child processes of Live Tips so macOS permissions belong to the app.
/// M1-M2 core is Python (see SPEC 2.0); the protocol is the call files and app_root/control|state.
final class CallEngine {
    static let shared = CallEngine()
    init() { workspaceAppStart() }         // PB-122 app-T3: the app-start wipe (spec 4.2 item 5), off the main thread
    var recorder: Process?
    var sidecar: Process?
    /// PB-190: the error code (Analytics.errorCode) of the last 2 KB of one of the app's logs; never the text.
    func logTailCode(_ name: String) -> String {
        guard let tail = logTail(name) else { return "other" }
        return Analytics.errorCode(message: tail)
    }
    /// The last 2 KB of one of the app's logs (read it off the main thread), nil when there is no log.
    func logTail(_ name: String) -> String? {
        guard let h = FileHandle(forReadingAtPath: (appRoot as NSString).appendingPathComponent("logs/" + name)) else { return nil }
        defer { try? h.close() }
        let size = (try? h.seekToEnd()) ?? 0
        try? h.seek(toOffset: size > 2048 ? size - 2048 : 0)
        return String(decoding: (try? h.readToEnd()) ?? Data(), as: UTF8.self)
    }
    /// PB-430 (part 2): the notes of a call failed. No AI signed in (the engine's `no_ai` on its last line of this run in
    /// notes.log) says so with Settings > AI and that the notes can be made later on the call page; any other failure
    /// keeps `key` (or `key.other`). Never the log's words or path.
    func notifyNotesFailed(key: String) {
        DispatchQueue.global(qos: .utility).async {
            guard NoAIGate.notesNoAI(logTail: self.logTail("notes.log") ?? "") else {
                self.notifyFromLogTail("notes.log", key: key)
                return
            }
            AppLog.app("notes: no AI signed in")
            DispatchQueue.main.async {
                self.notify(AIGate.sentence + " " + L(key + ".noAI"), level: .error, settingsTab: NoAIGate.settingsTab)
            }
        }
    }
    /// PB-190: shows `key` (or `key.other`) as an error notice; the log is read off the main thread (PB-164).
    func notifyFromLogTail(_ log: String, key: String) {
        DispatchQueue.global(qos: .utility).async {
            let missing = self.logTailCode(log) == "module_missing"
            DispatchQueue.main.async {
                self.notify(L(missing ? key : key + ".other"), level: .error, settingsTab: missing ? "components" : nil)
            }
        }
    }
    /// PB-190: the start found the tips modules missing: the call is recorded and transcribed, the tips engine is not started.
    var tipsEngineBlocked = false
    var poll: Timer?
    var onReady: ((EngineStatus) -> Void)?

    var rawConfig: AppConfig {
        Thread.isMainThread
            ? (AppConfig.cached(from: AppPaths.config) ?? AppConfig.load(from: AppPaths.config))
            : AppConfig.load(from: AppPaths.config)
    }
    var config: AppConfig { AIRoute.effective(rawConfig) }   // 0.9.6 Б1: economy from the next call
    var appRoot: String { rawConfig.effectiveAppRoot(appSupport: AppPaths.support.path) }
    var statusPath: String { (appRoot as NSString).appendingPathComponent("state/status.json") }
    var isRunning: Bool { recorder?.isRunning ?? false }
    var isFinalizing: Bool { !isRunning && poll?.isValid == true }
    /// 2026-10-27 (Up next): the id of the call being recorded (StartCallModel.id); preparations join only it.
    var currentCallID: UUID?
    /// 2026-10-28 (owner): the calendar event of the live call, so Up next and Home never show it twice.
    var liveEventID: String?
    /// PB-145: the meeting lock of the live call (PacenoteCalls), so a host app on this Mac never starts the same
    /// meeting's call again; freed when the recorder ends (and by the system when the app quits).
    var meetingLock: MeetingCallLock?
    /// PB-164 (fix round 8): the live call's status reads, on their own queue (never behind other background work).
    static let statusQueue = DispatchQueue(label: "pacenote.call.status", qos: .userInitiated)
    /// PB-164 (fix round 8): the Continue offer's ends whose file steps run off the main thread now (main thread only).
    var offerEnding = Set<String>()
    var callContext = ""
    var callRequest: [String: Any] = [:]
    /// PB-121: Settings > Tip frequency as it was when this call started; a tips engine restart keeps it.
    var callTipFrequency = "normal"
    var callAgreementCheck = false     // PB-149: Settings > AI > Tips > Agreement check, read once per call
    var projectConfig = ""          // projects/<slug>.md of this call (Meetings DB and page IDs for Notion)
    var lastFile: String?
    var notionResult = ""      // last post-call Notion write: link or error
    var appTipsFile: String?   // the tips file the tips engine writes (--tips-out), for the post-call judge
    var judgeRunning: Process?
    /// PB-92 (CQ3): the calls waiting for the judge v2, one run at a time, never during a call. In memory: a queued
    /// slot left by a quit app expires in the judge (rules/quality.yaml > eligibility.expire_hours).
    var judgeQueue: [QualityJudge.Pending] = []
    private var judgeStopWhy: String?
    /// PB-92: what call_ended knew about the call (minutes, brief, type), for the judge's rules.
    /// Kept with the call's file: facts of a call the judge never queued never reach a later orphan call.
    private var judgeFacts: [String] = []
    private var judgeFactsFile: String?
    var sidecarRestarts = 0
    var projectRoot = ""
    /// PB-280: the call's project, for the live fallback's snapshot (M2 and M3 record into the workspace, not the project root).
    var liveRetrieveSlug: String?
    /// Ask threads (07.12): the call's project folder and the folders added to it; a source the PM clicks in a thread
    /// opens only inside them (ThreadSource.resolve).
    var threadRoots: [String] = []
    /// 2026-10-23: a visible confirmation that the call ended and the transcript is saved (menu, tips window).
    var lastCallSummary = ""
    var lastLines = 0
    /// PB-271: the recorder's asr_rtf and queue_peak of this call (status.json), sent as buckets with call_ended
    var lastAsrRtf: Double?
    var lastQueuePeak: Int?
    /// PB-465: the recorder's load mode, its reason and the speech model of this call (status.json), for call_ended
    var lastLoadMode: String?
    var lastLoadReason: String?
    var lastAsrModel: String?
    // 0.24.1 (F6, F7): the readiness answer of the call being started, End call time, the model load at the start
    var startReady = true
    /// PB-89: where the PM pressed Start (call_started.from, a start_from value; "" = not sent) and whether a
    /// preparation finished during this call joined it (call_ended.brief = late).
    var startFrom = ""
    private var lateBrief = false
    /// PB-91 (CQ2): what call_ended knew about the call (minutes, brief, type, sheet), for its quality.json.
    private var qualityArgs: [String] = []
    private var stopAt: Date?
    private var loadingSince: Date?
    private var sawLoading = false, sawRecording = false
    var liveSpent = 0.0, liveTips = 0
    var renamed: String?          // a new title given during the call (tips window)
    /// 2026-10-26 (owner): what the last call cost, for the menu: the tips engine during the call plus the
    /// Notion wrap-up after it (state/last-call.json, survives a restart).
    private let lastCallLock = NSLock()
    private var cachedLastCall: [String: Any] = [:]
    private var lastCallLoaded = false

    func updateCachedLastCall(_ value: [String: Any]) {
        lastCallLock.lock()
        cachedLastCall = value
        lastCallLoaded = true
        lastCallLock.unlock()
    }

    var lastCallPath: String { (appRoot as NSString).appendingPathComponent("state/last-call.json") }
    var lastCall: [String: Any] {
        get {
            lastCallLock.lock()
            let loaded = lastCallLoaded
            let cached = cachedLastCall
            lastCallLock.unlock()
            if loaded || Thread.isMainThread { return cached }
            let disk = ((try? JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: lastCallPath)))) as? [String: Any]) ?? [:]
            updateCachedLastCall(disk)
            return disk
        }
        set {
            updateCachedLastCall(newValue)
            let path = lastCallPath
            if let d = try? JSONSerialization.data(withJSONObject: newValue) {
                if Thread.isMainThread {
                    BackgroundIO.pollQueue.async { try? d.write(to: URL(fileURLWithPath: path)) }
                } else {
                    try? d.write(to: URL(fileURLWithPath: path))
                }
            }
        }
    }
    var lastCallLine: String {
        let d = lastCall
        guard let tips = d["tips_usd"] as? Double else { return "" }
        let notes = d["notes_usd"] as? Double ?? 0
        return L("menubar.lastCall", ["cost": String(format: "%.2f", tips + notes), "n": "\((d["tips"] as? Int) ?? 0)"])
    }
    /// The split of the last call's cost, shown as the menu line's tooltip.
    var lastCallDetail: String? {
        let d = lastCall
        guard let tips = d["tips_usd"] as? Double, let notes = d["notes_usd"] as? Double, notes > 0 else { return nil }
        return L("menubar.lastCall.detail", ["tips": String(format: "%.2f", tips), "notes": String(format: "%.2f", notes)])
    }
    /// A call begins: posted on the main thread before the recorder runs, by the one step every start goes through.
    static let callStarting = Notification.Name("LiveTipsCallStarting")
    static let callEnded = Notification.Name("LiveTipsCallEnded")
    /// PB-262: the call is saved and over for the PM (tips window, menu, history, Up next switch); callEnded follows
    /// when the transcript is complete (at once when nothing was left to transcribe).
    static let callSaved = Notification.Name("LiveTipsCallSaved")

    /// 0.24.1 (F6): the base set's missing steps, from its files (fast; setup.sh check is the exact one).
    var baseMissing: [String] {
        let fm = FileManager.default
        return BaseFiles.missing(appRoot: appRoot, home: NSHomeDirectory(), exists: { fm.fileExists(atPath: $0) },
                                 list: { (try? fm.contentsOfDirectory(atPath: $0)) ?? [] })
    }
    /// Everything a call needs is in place (onboarding resume, F2).
    var baseLikelyReady: Bool { baseMissing.allSatisfy { !SetupPlan.callBlocking.contains($0) } }

    /// 0.24.1 (F6, decision 9): one readiness answer for every start point (AppDelegate.launch, Home, the call page).
    @MainActor func readiness() -> CallReadiness.Verdict { readiness(missing: baseMissing) }
    /// PB-164 (fix round 8): the same answer from a base set check made off the main thread (`baseMissing`).
    @MainActor func readiness(missing: [String]) -> CallReadiness.Verdict {
        let c = AIRoute.effective(config)
        return CallReadiness.check(missing: missing, connected: AIRoute.connected(), routes: [c.ai.prep, c.ai.tips, c.ai.after])
    }

    func problems() -> [String] {
        let c = config
        var p: [String] = []
        let fm = FileManager.default
        if !fm.fileExists(atPath: (appRoot as NSString).appendingPathComponent("src/transcriber.py")) {
            p.append(L("eng.noCore", ["path": appRoot]))
        }
        if c.engine.python.isEmpty || !fm.isExecutableFile(atPath: c.engine.python) { p.append("Recorder Python not set") }
        return p
    }

    /// Security (audit 2026-10-27): the recorder runs from the app folder, which any process of this user can
    /// write, and it inherits the app's microphone and screen-audio permissions. Before every call the core
    /// files are compared with the signed copies inside Live Tips.app; a changed file is put back.
    func verifyCore() {
        guard let core = Bundle.main.resourceURL?.appendingPathComponent("core").path else { return }
        let fm = FileManager.default
        guard fm.fileExists(atPath: (core as NSString).appendingPathComponent("VERSION")) else { return }   // dev build
        var restored: [String] = []
        for rel in ["src/transcriber.py", "src/semantic.py", "src/fromfile.py", "src/fetchlink.py", "src/call_layout.py", "src/rehearsal_memory.py", "src/translate.py", "src/asr_choice.py", "src/heard_variants.py", "src/language_offer.py", "src/meeting_end.py", "bin/lt", "bin/read_delta.py", "bin/audiocap"] {
            let src = (core as NSString).appendingPathComponent(rel), dst = (appRoot as NSString).appendingPathComponent(rel)
            guard let a = fm.contents(atPath: src) else { continue }
            if fm.contents(atPath: dst) == a { continue }
            let tmp = (dst as NSString).deletingLastPathComponent + "/." + (rel as NSString).lastPathComponent + ".new"
            try? fm.removeItem(atPath: tmp)
            do {
                try fm.copyItem(atPath: src, toPath: tmp)
                // PB-214: copyItem keeps com.apple.quarantine of a downloaded bundle, and a quarantined helper that
                // the user has not approved waits for Gatekeeper (setup.sh strips it the same way).
                removexattr(tmp, "com.apple.quarantine", 0)
                _ = try fm.replaceItemAt(URL(fileURLWithPath: dst), withItemAt: URL(fileURLWithPath: tmp))
                try? fm.setAttributes([.posixPermissions: 0o755], ofItemAtPath: dst)
                restored.append(rel)
            } catch { try? fm.removeItem(atPath: tmp) }
        }
        if !restored.isEmpty {
            let logs = (appRoot as NSString).appendingPathComponent("logs/recorder.log")
            FileHandle.forAppending(path: logs)?.write("\n\(Date()) core files changed outside the app, restored: \(restored.joined(separator: ", "))\n".data(using: .utf8)!)
        }
    }

    /// The recorder's audio helper (bin/audiocap) must start. 2026-10-23: after an update the helper was
    /// killed by macOS at every launch (signature cached for the old file) and a call recorded nothing.
    /// A quick probe; on a kill the core is copied again (as a new file) and probed once more.
    func ensureAudioHelper() -> String? {
        let bin = (appRoot as NSString).appendingPathComponent("bin/audiocap")
        guard FileManager.default.isExecutableFile(atPath: bin) else { return nil }
        // PB-200: a failed probe writes why to logs/recorder.log (signal, exit code, the helper's stderr tail),
        // so "blocked by macOS" can be explained without Console.app (dyld: "built for a newer macOS", AMFI, etc.).
        func note(_ s: String) {
            let logs = (appRoot as NSString).appendingPathComponent("logs/recorder.log")
            FileHandle.forAppending(path: logs)?.write("\n\(Date()) audio helper probe failed: \(s)\n".data(using: .utf8)!)
        }
        // PB-205: the cause the card names comes from SystemCheck.classify of what macOS did to the helper.
        // PB-216: only an exit with code 0 is healthy. A helper still running at the deadline waits for macOS approval
        // (Gatekeeper, PB-214): it is killed and counted as a failure (HelperProbe.Failure.blockedBySecurity).
        var last: SystemCheck.Probe?
        var lastFailure: HelperProbe.Failure?
        func probe() -> Bool {
            let p = Process()
            p.executableURL = URL(fileURLWithPath: bin)
            p.arguments = ["--help"]
            p.standardOutput = FileHandle.nullDevice
            let err = Pipe()
            p.standardError = err
            do { try p.run() } catch {
                lastFailure = .notStarted; last = SystemCheck.Probe(startErrno: SystemProbe.errnoOf(error))
                note("could not start: \(error.localizedDescription)"); return false
            }
            let deadline = Date().addingTimeInterval(HelperProbe.probeSeconds)
            while p.isRunning && Date() < deadline { usleep(50_000) }
            let running = p.isRunning
            if running {
                p.terminate(); usleep(200_000)
                if p.isRunning { kill(p.processIdentifier, SIGKILL) }
            }
            let signaled = !running && p.terminationReason == .uncaughtSignal
            let o = HelperProbe.outcome(started: true, running: running, signaled: signaled,
                                        status: running ? 0 : p.terminationStatus)
            lastFailure = HelperProbe.failure(of: o)
            if HelperProbe.isHealthy(o) { return true }
            // dyld names the needed macOS near the top of stderr: classify on up to 4 KB, log the last 600 bytes
            let all = running ? "" : String(decoding: err.fileHandleForReading.availableData.prefix(4096), as: UTF8.self)
            if !running { last = signaled ? SystemCheck.Probe(signal: p.terminationStatus, stderr: all)
                                          : SystemCheck.Probe(exitCode: p.terminationStatus, stderr: all) }
            note(HelperProbe.logNote(o, stderrTail: String(decoding: Array(all.utf8.suffix(600)), as: UTF8.self)))
            return false
        }
        if probe() { return nil }
        // a bundled helper that needs a newer macOS is the same file after a reinstall: copying the core again cannot
        // help. A stale copy left by an older version can (the bundle holds a build for this macOS), so it is tried.
        var cause = last.map { SystemCheck.classify($0) } ?? .other
        if case .newerMacOS = cause {
            // read here, not in SystemProbe: this function is the known off-main file reader of the call start (PB-164 baseline)
            let inApp = Bundle.main.bundleURL.appendingPathComponent("Contents/Helpers/audiocap")
            let os = ProcessInfo.processInfo.operatingSystemVersion
            let running = "\(os.majorVersion).\(os.minorVersion).\(os.patchVersion)"
            if let d = try? Data(contentsOf: inApp, options: .mappedIfSafe),
               SystemCheck.minos(ofMachO: d).contains(where: { SystemCheck.isNewer($0, than: running) }) { return SystemProbe.helperMessage(cause) }
        }
        if let res = Bundle.main.resourcePath {
            let s = Process()
            s.executableURL = URL(fileURLWithPath: "/bin/bash")
            s.arguments = [(res as NSString).appendingPathComponent("setup.sh"), "install", "core"]
            var env = ProcessInfo.processInfo.environment
            env["APPROOT"] = appRoot
            env["BUNDLE"] = res
            s.environment = env
            try? s.run()
            s.waitUntilExit()
        }
        if probe() { return nil }
        // PB-216: a helper that did not answer is never taken as working (no silent empty recording); a hang gets its own text
        if lastFailure == .blockedBySecurity { return SystemProbe.helperError(L("eng.helperWaitingApproval")) }     // PB-243: gets Copy diagnostics
        // PB-205: otherwise the card names the cause and its fix (falls back to L("eng.helperBlocked") for .other)
        cause = last.map { SystemCheck.classify($0) } ?? cause
        return SystemProbe.helperMessage(cause)
    }

    /// PB-30: translate_cmd and translate_dir in <app folder>/config.json; empty when this call may not use the AI route.
    func writeTranslateConfig(allowed: Bool) {
        let path = (appRoot as NSString).appendingPathComponent("config.json")
        guard let d = try? Data(contentsOf: URL(fileURLWithPath: path)),
              var core = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any] else { return }
        let c = config
        for (k, v) in TranslateRoute.coreKeys(allowed: allowed, python: c.engine.sidecarPython, dir: c.engine.sidecarDir) { core[k] = v }
        if let out = try? JSONSerialization.data(withJSONObject: core, options: [.prettyPrinted, .sortedKeys]) {
            try? out.write(to: URL(fileURLWithPath: path), options: .atomic)
        }
    }

    /// PB-99: the slow part of a start (up to 4 s for the audio helper, 6 s for Local AI), run off the main thread by
    /// AppDelegate.launchAsync so the click shows at once; `start(preflighted: true)` then skips it. Reads files and
    /// starts processes only: nothing of the main actor.
    func preflight() -> String? {
        verifyCore()
        if let err = ensureAudioHelper() { return err }
        let local = LocalAIService.shared
        if config.localAI.enabled {
            if local.embedded { local.apply(start: true) }     // wakes the built-in engine; start() applies again, then at once
            _ = local.waitReady(timeout: 6)
        }
        return nil
    }

    /// Starts recording. `request` goes to control/start.json (project_dir, title, slug, langs, call_type, audience).
    private var usageStart: Date?        // 0.8.7 (M): for call_ended minutes
    func start(request: [String: Any], apiAllowed: Bool, preflighted: Bool = false, onReady: @escaping (EngineStatus) -> Void) -> String? {
        begin(request: request, apiAllowed: apiAllowed, preflighted: preflighted, resume: nil, onReady: onReady)
    }

    // PB-130 (Continue call) -------------------------------------------------------------------------------------------
    /// This start continues that call (the app's own flag: a refused resume writes no resumed_n in the status).
    var continuing: ResumableCall?
    /// The call part of a continued call (2, 3, ...) once the recorder accepted it; nil for a call never continued.
    var callPart: Int?
    /// When the part being recorded began (the recorded duration of a continued call).
    var partStarted: Date?
    /// Who ended the call: "end_call", "meeting_end", "up_next" (state/resumable-call.json and call_resumed).
    var endReason = "end_call"
    /// Today's 40 s auto-add of the call that just ended: Continue cancels it when it has not run yet.
    var autoAddWork: (file: String, work: DispatchWorkItem)?
    /// The transcript whose Continue was pressed and the recorder has not answered yet ("Continuing…").
    var continueStarting: String?
    var resumablePath: String { (appRoot as NSString).appendingPathComponent("state/" + ResumableCall.fileName) }
    var rebuildsPath: String { (appRoot as NSString).appendingPathComponent("state/" + ResumedRebuild.fileName) }

    /// One start (a new call, or a continued one), all on the calling thread: the old synchronous shape, used by
    /// Continue call. A new call starts through AppDelegate.launchAsync, which runs `prepareStart` off the main thread.
    func begin(request: [String: Any], apiAllowed: Bool, preflighted: Bool = false, resume: ResumableCall?, onReady: @escaping (EngineStatus) -> Void) -> String? {
        if let e = beginOpen(request: request, resume: resume) { return e }
        switch prepareStart(request: request, apiAllowed: apiAllowed, preflighted: preflighted, resume: resume) {
        case .refused(let e): return e
        case .ready(let files): return beginCommit(files, request: request, apiAllowed: apiAllowed, resume: resume, onReady: onReady)
        }
    }

    /// PB-164 (fix round 8): the start's first step on the main thread: the usage event and the one-call check. No file.
    func beginOpen(request: [String: Any], resume: ResumableCall?) -> String? {
        if isFinalizing { return L("tw.ending") }
        if resume == nil {      // PB-130: a continued call sends call_resumed, never a second call_started
            UsageLog.log("call_started", ["type": String(((request["call_type"] as? String) ?? "auto").prefix(20)),
                                          "sales": ((request["sales"] as? [String: Any])?["enabled"] as? Bool) ?? false,
                                          "has_brief": CallBriefSignal.chosen(request)])     // PB-89: was always false
        }
        usageStart = Date()
        EditLog.callType = String(((request["call_type"] as? String) ?? "").prefix(20))   // 0.9.4: kept with every correction
        if isRunning { return "A call is already running" }
        return nil
    }

    /// What the file step of a start hands to the main thread: the recorder, ready to run, and the call's project.
    struct StartFiles {
        let process: Process
        let project: Project?
        let tipFrequency: String
        let sheet: String            // PB-89: the Meeting Sheet mode of the chosen preparation (call_started.sheet)
        var projectDir: String? = nil   // PB-122 app-T3: the recorder's project directory (the workspace in M2 and M3)
    }
    enum StartPrep { case ready(StartFiles), refused(String) }

    /// PB-164 (fix round 8): every file and process step of a start, off the main thread for a new call (the app folder,
    /// the project registry and the recorder's log can wait seconds on a synced folder). Touches no main-thread state;
    /// the order is the one the start always had: the core check, the audio helper, Local AI, the translate command,
    /// control/start.json, the recorder's log header.
    func prepareStart(request: [String: Any], apiAllowed: Bool, preflighted: Bool, resume: ResumableCall?) -> StartPrep {
        if let first = problems().first { return .refused(first) }
        if !preflighted {
            verifyCore()
            if let err = ensureAudioHelper() { return .refused(err) }
        }
        let c = config
        LocalAIService.shared.apply(start: true)            // core config: semantic on/off, engine URL; 0.26.3: wake the engine
        if c.localAI.enabled && !preflighted { _ = LocalAIService.shared.waitReady(timeout: 6) }
        // PB-30 (D56): the recorder translates a line Whisper wrote in another language in the background: first the local
        // model, then the PM's own AI route through the tips engine's text command. The command goes into config.json
        // (the app's trusted file, never a call request) only when this call may use the AI; the route settings and the
        // key reach the recorder in its environment, the way they reach the tips engine.
        let translateRoute = apiAllowed && AIRoute.canRun(job: "tips", config: c)
        writeTranslateConfig(allowed: translateRoute)
        // 0.8.8 (rules/decisions.yaml > snapshot): the project whose active decisions are refreshed (on the main thread)
        let slug0 = (request["slug"] as? String) ?? ""
        let project = ProjectRegistry.load(from: AppPaths.projects).projects.first { $0.slug == slug0 }
        let root = appRoot
        let control = (root as NSString).appendingPathComponent("control")
        let logs = (root as NSString).appendingPathComponent("logs")
        try? FileManager.default.createDirectory(atPath: control, withIntermediateDirectories: true)
        try? FileManager.default.createDirectory(atPath: logs, withIntermediateDirectories: true)
        try? FileManager.default.removeItem(atPath: (root as NSString).appendingPathComponent("state/status.json"))
        let tipFrequency = TipFrequency.clean(c.tipFrequency)     // PB-121: read once per call
        var req = resume?.startRequest() ?? request       // PB-130 (AC17): the stored part 1 request plus resume_file
        req = WorkspaceService.startRequest(req, project: project, flagOn: SX3Flag.on(c), support: AppPaths.support.path)   // PB-122 app-T3: M2 and M3 record into the workspace
        if WorkspaceService.applies(project, flagOn: SX3Flag.on(c)), let d = req["project_dir"] as? String {
            try? FileManager.default.createDirectory(atPath: d, withIntermediateDirectories: true)
        }
        req["prompter"] = false            // Live Tips shows its own window
        req["stem_suffix"] = ".app"        // own files (<stem>.app.*): the skill can record the same call
        if tipFrequency == "off" { req["tip_frequency"] = "off" }   // PB-121: the call starts with the Tips switch off
        req["ui_lang"] = c.uiLanguage == "uk" ? "uk" : "en"   // service lines in the transcript follow the window language
        guard let d = try? JSONSerialization.data(withJSONObject: req, options: [.prettyPrinted, .sortedKeys]) else { return .refused(L("eng.badRequest")) }
        try? d.write(to: URL(fileURLWithPath: (control as NSString).appendingPathComponent("start.json")), options: .atomic)

        let p = Process()
        p.executableURL = URL(fileURLWithPath: c.engine.python)
        p.arguments = [(root as NSString).appendingPathComponent("src/transcriber.py"), "--from-control"]
        p.currentDirectoryURL = URL(fileURLWithPath: root)
        // the permission is set on every launch: a call that may not use the AI gets no key or route setting at all
        let translateOn = TranslateRoute.enabled(allowed: translateRoute, python: c.engine.sidecarPython, dir: c.engine.sidecarDir)
        var recEnv = TranslateRoute.recorderEnv(allowed: translateOn, base: ProcessInfo.processInfo.environment,
                                                route: translateOn ? AIRoute.env(job: "tips", config: c) : [:])   // "translate" follows the tips way
        if translateOn { recEnv["PYTHONDONTWRITEBYTECODE"] = "1" }
        p.environment = recEnv
        // 0.24.1 (F7): every run starts with a header (versions, Python and packages, macOS, time zone)
        AppLog.header("recorder.log", "call start", extra: AppLog.runtimeExtra + [("ready", startReady ? "yes" : "no")])
        let log = FileHandle.forAppending(path: (logs as NSString).appendingPathComponent("recorder.log"))
        p.standardOutput = log
        p.standardError = log
        // PB-52 G2 (S5): call-active.json, no indexing request while it exists. Written here, before the recorder runs,
        // so the end of the call (which removes it on the main thread) always comes after it
        EvidenceService.callStarted()
        return .ready(StartFiles(process: p, project: project, tipFrequency: tipFrequency, sheet: CallBriefSignal.sheet(request),
                                 projectDir: req["project_dir"] as? String))
    }

    /// PB-164 (fix round 8): the start's last step on the main thread: the engine's state, the recorder's run and the
    /// status poll. The file steps are done (`prepareStart`); what is left here touches no file on this thread.
    func beginCommit(_ files: StartFiles, request: [String: Any], apiAllowed: Bool, resume: ResumableCall?, onReady: @escaping (EngineStatus) -> Void) -> String? {
        if isRunning { return "A call is already running" }
        // PB-118: a Company playbook sync in flight stops now (no network for it during a call)
        if Thread.isMainThread { MainActor.assumeIsolated { CompanyPlaybookSync.shared.stop() } }
        else { DispatchQueue.main.async { CompanyPlaybookSync.shared.stop() } }
        // PB-132: the AIs of the tips and the notes checked for credit as the call starts (at most once per 30 min), in
        // the background: the call does not wait for it, so it cannot change the AI the call starts on. It marks an AI
        // with no credit out for the notes after the call and the warnings; during the call the engine's own switch
        // on the first failed request moves the job
        DispatchQueue.main.async { MainActor.assumeIsolated { AIRoute.checkCredit("call start") } }
        Task { @MainActor in SiteResearchSession.stopAll() }                    // PB-37: nothing of "Research this website" runs during a call
        MainActor.assumeIsolated { OutputLanguageModel.stopForCall() }     // PB-32: a call never overlaps Regenerate (its model requests and notes run)
        if judgeRunning?.isRunning == true { judgeRunning?.interrupt() }    // PB-92: never during a call; back to the queue once
        let c = config
        callContext = (request["context"] as? String) ?? ""
        callRequest = request
        callTipFrequency = files.tipFrequency                 // PB-121: read once per call
        callAgreementCheck = config.agreementCheck            // PB-149: read once per call
        lateBrief = false
        let tipsRoute = c.ai.tips, from = startFrom, sheet = files.sheet
        if resume == nil {
            AnalyticsTracker.onMain { AnalyticsTracker.shared.callStarted(request: request, tipsRoute: tipsRoute, from: from, sheet: sheet) }     // 0.19.0 (S4): v2 call_started
        }
        sidecarRestarts = 0
        projectRoot = resume?.projectRoot ?? files.projectDir ?? (request["project_dir"] as? String) ?? ""   // PB-122 app-T3: the recorder's folder
        projectConfig = resume?.projectConfig ?? (request["project_config"] as? String) ?? ""
        // 0.8.8 (rules/decisions.yaml > snapshot): refresh the active decisions; the engine reads the file, never Notion
        let project = files.project
        MainActor.assumeIsolated { NotionAutoAdd.snapshotOffMain(project) }
        AppLog.app("call: start (ready=\(startReady))")
        stopAt = nil; loadingSince = nil; sawLoading = false; sawRecording = false; lastLines = 0
        lastAsrRtf = nil; lastQueuePeak = nil                                // PB-271
        lastLoadMode = nil; lastLoadReason = nil; lastAsrModel = nil         // PB-465
        let p = files.process
        NotificationCenter.default.post(name: CallEngine.callStarting, object: nil)       // the player of a past call stops
        MainActor.assumeIsolated { if PNThemeModel.shared.style == .daybook { RecordingPlayerWindow.pauseAll() } }
        liveRetrieveSlug = project?.slug      // PB-280: read by the tips engine's launch (the workspace folder is not the project's root)
        do { try p.run() } catch {
            BackgroundIO.saveQueue.async { EvidenceService.callEnded() }      // the file step wrote call-active.json
            return L("eng.cantStart", ["err": error.localizedDescription])
        }
        recorder = p
        CallEnergy.shared.begin(pids: [getpid(), p.processIdentifier], percent: { PowerWatch.percent })   // PB-274, PB-465: call_ended's load
        // PB-344: logs/perf.jsonl every 5 s; 0.36.2: with what was on in this call (code words and yes or no only)
        PerfSampler.shared.start(file: { (AppLog.logs as NSString).appendingPathComponent(PerfSampler.fileName) },
                                 features: ["type": Analytics.callType(request["call_type"] as? String), "tips": Analytics.provider(route: tipsRoute),
                                            "sales": ((request["sales"] as? [String: Any])?["enabled"] as? Bool) ?? false,
                                            "brief": CallBriefSignal.chosen(request), "auto_record": c.recording.auto,
                                            "resumed": resume != nil, "ready": startReady])
        if resume == nil { MainActor.assumeIsolated { self.offerEndsOffMain(.otherStart) } }     // PB-130 (R1): any other start ends the offer
        IndexService.shared.pause()        // the indexer waits while Whisper and the tips engine run
        LocalAIService.shared.holdForCall(true)   // 0.26.3: the embedding engine does not fall asleep during the call
        self.onReady = onReady
        liveSpent = 0; liveTips = 0; renamed = resume?.renamed     // PB-130: a continued call keeps its new title
        continuing = resume; callPart = nil; partStarted = Date(); endReason = "end_call"
        consentGiven = false; consentRecGiven = false; consentWaits = false
        poll?.invalidate()
        // PB-164 (fix round 8): the status file is read off the main thread every second; its answer is handled on the
        // main thread in the order read (one read at a time, a tick that comes while one runs is skipped)
        let state = CallPoll(resume: resume, apiAllowed: apiAllowed)
        let path = statusPath
        poll = Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] t in let span = ActionTrail.span(UITimerPolicy.tickName("call_status")); defer { span.end() }
            guard self != nil else { t.invalidate(); return }
            guard !state.reading else { return }
            state.reading = true
            let lastKnownFile = self?.lastFile
            Self.statusQueue.async {
                let exited = !p.isRunning
                CallEnergy.shared.sample()          // PB-274: the recorder's last reading counts once it is gone
                var st = EngineStatus.load(path: path)
                // PB-262: the recorder saved the call and transcribes its tail in the background: the call ends now
                let ended = exited || (st.state == "stopped" && st.finishing)
                // PB-172: a recorder that died in the model load left its status live; close it at once (the load it
                // died in still counts for the NothingRecorded reason and rec_model_load ok=false)
                var diedLoading = false
                if exited, DeadCall.closeIfDead(statusPath: path, engineRunning: false) {
                    diedLoading = st.state == "loading_model"; st.state = "stopped"
                }
                // A last known file is captured on main before the status read starts.
                let saved = ended && (st.file ?? lastKnownFile).map { FileManager.default.fileExists(atPath: $0) } == true
                DispatchQueue.main.async {
                    state.reading = false
                    guard let self, t.isValid, self.poll === t else { return }
                    if diedLoading {
                        self.sawLoading = true
                        if self.loadingSince == nil { self.loadingSince = self.usageStart ?? Date() }
                    }
                    self.pollTick(t, st, state, ended: ended, saved: saved)
                }
            }
        }
        return nil
    }

    /// PB-164 (fix round 8): one tick of the call's status poll, on the main thread, with the status read off it. Runs
    /// after the start, once a second while the recorder runs; the end of the call (its notes, quality and Notion steps)
    /// is handled here when the recorder has ended.
    func pollTick(_ t: Timer, _ st: EngineStatus, _ p: CallPoll, ended: Bool, saved: Bool) {
            if let f = st.file { self.lastFile = f }
            if let r = p.resume, p.accepted == nil, let n = st.resumedN, st.file != nil {
                p.accepted = n
                self.callPart = n + 1; self.continueStarting = nil
                let gap = Int(Date().timeIntervalSince(r.endedAt) / 60), why = r.endReason
                UsageLog.log("call_resumed", ["n": n])
                AnalyticsTracker.onMain { AnalyticsTracker.shared.callResumed(n: n, gapMin: gap, reason: why) }
                AppLog.app("call: continued (part \(n + 1)) call=\(AppLog.stem(r.file))")
            }
            // 0.24.1 (F7): how long the speech model took to load at the start (the first outside user: 2 min 29 s)
            if st.state == "loading_model" {
                if self.loadingSince == nil { self.loadingSince = Date(); self.sawLoading = true; AppLog.app("call: loading the speech model") }
            } else if ["recording", "standby"].contains(st.state), let since = self.loadingSince {
                let secs = Int(Date().timeIntervalSince(since).rounded())
                self.loadingSince = nil
                AppLog.app("call: speech model loaded in \(secs) s")
                AnalyticsTracker.onMain { AnalyticsTracker.shared.track("rec_model_load", ["seconds": secs, "ok": true]) }
            }
            if st.state == "recording" { self.sawRecording = true }
            if st.lines > 0 { self.lastLines = st.lines }
            if let r = st.asrRtf { self.lastAsrRtf = r }                  // PB-271: for call_ended
            if let q = st.queuePeak { self.lastQueuePeak = max(self.lastQueuePeak ?? 0, q) }
            // PB-465: the reason and the speech model come with the load mode; read again when the mode changes
            if let m = st.loadMode, m != self.lastLoadMode || self.lastAsrModel == nil {
                let w = Analytics.statusLoadWords(path: self.statusPath)
                if w.read { self.lastLoadMode = m; self.lastLoadReason = w.reason; self.lastAsrModel = w.model ?? self.lastAsrModel }
            }
            if st.callSpentUSD > self.liveSpent { self.liveSpent = st.callSpentUSD }
            if st.tips > self.liveTips { self.liveTips = st.tips }
            // PB-164 (fix round 11, review finding 5): the steps that run once per call (the first recording: prep check,
            // tips engine, consent) or after a crash of the tips engine (at most 5 times) are their own function, so the
            // once-a-second part above stays a clean root of the call graph guard; each call here is behind its flag.
            // PB-462: this call's load mode is known and differs from the engine's hold (Light lets the engine go)
            let embedDue = LightEmbed.changes(LightEmbed.light(loadMode: st.loadMode, state: st.state, file: st.file), releasing: p.embedLight)
                && (p.resume == nil || p.accepted != nil)
            let firstReady = !p.sidecarStarted && st.file != nil && ["recording", "loading_model", "standby"].contains(st.state)
                && (p.resume == nil || p.accepted != nil)
            let consentDue = !p.consentDone && !p.adopting && st.state == "recording"
            let restartDue = p.sidecarStarted && !p.adopting && p.apiAllowed && st.state == "recording" && st.file != nil
                && self.sidecar.map { !$0.isRunning } == true && self.sidecarRestarts < 5
            if firstReady || consentDue || restartDue || embedDue { pollStartSteps(st, p) }
            if ended { pollEnded(t, st, p, saved: saved) }
    }

    /// PB-164 (fix round 11): the first recording's steps and a tips engine restart, from `pollTick` behind its flags
    /// (`sidecarStarted`, `consentDone`, `sidecarRestarts`), so they run once per call (a restart at most 5 times).
    func pollStartSteps(_ st: EngineStatus, _ p: CallPoll) {
            if !p.sidecarStarted, let file = st.file, ["recording", "loading_model", "standby"].contains(st.state),
               p.resume == nil || p.accepted != nil {
                p.sidecarStarted = true
                // PB-388: the calendar event the call started from stays with the call from now on (the first kept wins)
                let req = callRequest
                MainActor.assumeIsolated { CallSyncService.shared.keepEvent(request: req, transcript: file) }    // the poll runs on main
                if let r = p.resume, let n = p.accepted {
                    // PB-130 (R4): the first engine of a continued part reads the earlier parts as context only
                    self.onReady?(st)
                    if p.apiAllowed { self.startSidecar(file: file, status: st, fromStart: false, contextMarker: n, priorSeconds: r.recordedSeconds) }
                } else {
                    // PB-99: the prep check (a Python run) waits off the main thread; the tips window, the tips engine and
                    // the consent come after it, in the same order as before, and only while this call still records
                    let rec = self.recorder
                    p.adopting = true
                    self.adoptPrep(file: file) { [weak self] in
                        p.adopting = false
                        guard let self, self.recorder === rec, rec?.isRunning == true else { return }
                        self.onReady?(st)
                        if p.apiAllowed { self.startSidecar(file: file, status: st) }
                    }
                }
            }
            // PB-122 app-T3: the call's first files are pending from the start of the recording. PB-335: not during the
            // model load or standby, so a call stopped before it recorded anything is never registered in the workspace
            if !p.workspaceRegistered, let file = st.file, DeadCall.registersAtStart(state: st.state),
               p.resume == nil || p.accepted != nil {
                p.workspaceRegistered = true
                self.workspaceRegister(file: file)
            }
            if !p.consentDone, !p.adopting, st.state == "recording" {
                p.consentDone = true
                self.startCallRecording(file: st.file ?? self.lastFile)     // 0.9.5: before the consent, so it names the recording
                self.consent()
            }
            // The tips engine must live as long as the recording: restart it if it ended (it reads on from now).
            if p.sidecarStarted, !p.adopting, p.apiAllowed, st.state == "recording", let file = st.file,
               let sc = self.sidecar, !sc.isRunning, self.sidecarRestarts < 5 {
                self.sidecarRestarts += 1
                self.startSidecar(file: file, status: st, fromStart: false)
                // PB-190: the engine keeps dying (a missing module, a broken install): say so once instead of silence
                if self.sidecarRestarts == 5 {
                    AppLog.app("tips engine: stopped 5 times, tips are off for this call (see tips-engine.log)")
                    self.notifyFromLogTail("tips-engine.log", key: "preflight.tipsDown")
                }
            }
            // PB-462: a Light call releases the embedding engine (no line embedding); Full holds it again
            if let light = LightEmbed.light(loadMode: st.loadMode, state: st.state, file: st.file),
               LightEmbed.changes(light, releasing: p.embedLight), p.resume == nil || p.accepted != nil {
                p.embedLight = light; LocalAIService.shared.lightForCall(light)
            }
    }

    /// PB-164 (fix round 11): the recorder ended. Runs once per call part (the poll's timer is invalidated first).
    func pollEnded(_ t: Timer, _ st: EngineStatus, _ p: CallPoll, saved: Bool) {
            t.invalidate()
            // PB-262: a recorder still running here saved the call and transcribes its tail in the background
            let tail = self.recorder.flatMap { $0.isRunning ? $0 : nil }
            self.recorder = nil
            self.meetingLock?.release(); self.meetingLock = nil      // PB-145: the meeting is free for another app
            // PB-130: a Continue the recorder refused (or that never got going) recorded no part: no call_ended, no rebuild
            let refused = p.resume != nil && p.accepted == nil
            let prior = refused ? 0 : (p.resume?.lines ?? 0)
            if refused { self.stopAt = nil; PerfSampler.shared.cancel() } else {      // no call: the performance log is back outside a call
                self.recorderEnded(file: st.file ?? self.lastFile, priorLines: prior, resumed: p.accepted ?? 0,
                                   priorSeconds: p.resume?.recordedSeconds)
            }
            CallRecorder.shared.callEnded()       // 0.9.5: the recording ends with the call (and goes to Drive if set)
            if let r = p.resume, refused {
                IndexService.shared.resume()
                LocalAIService.shared.holdForCall(false)
                // no callEnded for a part never recorded: what that observer would end is ended here (PB-52 S5:
                // call-active.json, or project memory indexing waits until the next call or app restart)
                EvidenceService.callEnded()
                MainActor.assumeIsolated { EvidenceService.shared.drain() }
                MainActor.assumeIsolated { self.continueFailed(r, why: st.errors.first ?? "") }
                return
            }
            let f = DateFormatter(); f.dateFormat = "HH:mm"
            let lines = prior + self.lastLines         // PB-130: a continued call counts every part
            self.lastCall = ["tips_usd": (p.resume?.tipsUSD ?? 0) + self.liveSpent, "tips": (p.resume?.tips ?? 0) + self.liveTips,
                             "lines": lines, "at": ISO8601DateFormatter().string(from: Date())]
            self.lastCallSummary = saved
                ? "✓ Call ended \(f.string(from: Date())) · transcript saved (\(lines) lines)"
                : "⚠ Call ended \(f.string(from: Date())) · no transcript file found"
            // PB-130: the call can be continued for 60 minutes; written before callEnded (one writer, 2.7)
            let ended = MainActor.assumeIsolated { self.partEnded(file: saved ? (st.file ?? self.lastFile) : nil, resume: p.resume,
                                                                   accepted: p.accepted, apiAllowed: p.apiAllowed) }
            var info: [String: Any] = ["summary": self.lastCallSummary, "saved": saved,
                                       "file": (st.file ?? self.lastFile) ?? "", "lines": lines,
                                       "part_tips_usd": self.liveSpent,       // PB-130: spend of this part only
                                       // 0.12.0 (B8b): kept for the server copy of the call
                                       "call_type": (self.callRequest["call_type"] as? String) ?? "",
                                       "audience": (self.callRequest["audience"] as? String) ?? "",
                                       "language": (self.callRequest["me_lang"] as? String) ?? "",
                                       // PB-388: the calendar event the call was started from (uid and start, local only)
                                       "event_uid": (self.callRequest["event_uid"] as? String) ?? "",
                                       "event_start": (self.callRequest["event_start"] as? String) ?? ""]
            if let h = ResumableCall.historyAtPartEnd(ended, continued: p.resume != nil) {
                info["recorded_seconds"] = h.recordedSeconds; info["resumed"] = h.resumed
            }
            info["finishing"] = tail != nil
            // PB-377: the notes are owed from this moment (before the tail and every after-call step), so a quit or a
            // crash before they are written leaves the mark; a continued part counts its own lines
            if saved, let f = st.file ?? self.lastFile,
               self.notesDue(saved: true, apiAllowed: p.apiAllowed, lines: self.lastLines, tailRunning: tail != nil) {
                self.oweNotes(file: f, continued: p.resume != nil)
            }
            // PB-262: the tips window and the menu end the call now (callSaved); what reads the whole transcript (the
            // notes, the server copy, quality, the tips engine's wrap-up) runs once the recorder has exited (callEnded)
            NotificationCenter.default.post(name: CallEngine.callSaved, object: nil, userInfo: info)
            let snap = AfterTail(file: st.file ?? self.lastFile, prior: prior, partLines: self.lastLines, info: info, poll: p,
                                 sidecar: self.sidecar, quality: self.qualityArgs, ctx: self.liveContext,
                                 request: self.callRequest, tips: self.appTipsFile,
                                 judgeFacts: self.judgeFacts, judgeFactsFile: self.judgeFactsFile)
            guard let tail else { afterTail(snap); return }
            AppLog.app("call: saved, the transcript is finished in the background")
            if let f = snap.file { Self.tailsRunning.insert(f) }
            let root = appRoot
            DispatchQueue.global(qos: .utility).async {
                while tail.isRunning { Thread.sleep(forTimeInterval: 1) }
                let rec = snap.file.flatMap { CallTail.record(appRoot: root, file: $0) }
                DispatchQueue.main.async {
                    var s = snap
                    if let r = rec, r.lines > s.partLines { s.partLines = r.lines }
                    AppLog.app("call: the transcript is finished (\(s.prior + s.partLines) lines)")
                    if let f = s.file { Self.tailsRunning.remove(f) }
                    self.afterTail(s)
                }
            }
    }

    /// PB-262: the transcripts whose tail this app's recorder still writes (Continue waits for them; memory only).
    static let tailsRunning = LockedSet()

    /// PB-262: what the end of a call holds for its notes, taken at the saved moment (an Up next start replaces the
    /// live fields while the tail runs).
    struct AfterTail {
        let file: String?
        let prior: Int
        var partLines: Int
        let info: [String: Any]
        let poll: CallPoll
        let sidecar: Process?
        let quality: [String]
        let ctx: CallContext
        let request: [String: Any]
        let tips: String?
        let judgeFacts: [String]
        let judgeFactsFile: String?
    }

    /// PB-262: the second half of the end of a call, once its transcript is complete (at once when there was no tail).
    func afterTail(_ s: AfterTail) {
            let p = s.poll, lines = s.prior + s.partLines
            if let f = s.file { self.workspaceAfterCall(file: f) }   // PB-122 app-T3: pending, wiped only when confirmed
            // The tips engine ends by itself a few seconds after the recorder and writes the call summary
            // card; it is stopped only if it hangs (P2 26.10).
            let sc = s.sidecar
            DispatchQueue.main.asyncAfter(deadline: .now() + 25) { if sc?.isRunning == true { sc?.terminate() } }
            if let file = s.file { self.writeQuality(file: file, after: sc, facts: s.quality, light: p.embedLight) }      // PB-91
            if !self.isRunning {           // PB-262: a next call started meanwhile keeps them paused until it ends
                IndexService.shared.resume()
                LocalAIService.shared.holdForCall(false)   // 0.26.3: from now on it quits after its idle minutes
            }
            var info = s.info
            info["lines"] = lines
            info["finishing"] = false
            NotificationCenter.default.post(name: CallEngine.callEnded, object: nil, userInfo: info)
            if let file = s.file {
                if DeadCall.skipsNotes(lines: lines) {
                    // PB-172: nothing was recorded (the recorder ended in the model load): no notes, no Notion page, no judge.
                    // The call page shows why (NothingRecorded).
                    AppLog.app("call: no lines, the notes after the call are skipped")
                    self.settleOwedNotes(file: file, notDue: true)       // PB-377: nothing to write notes from
                    // PB-335: one line for a call that left no trace (a call with audio keeps the call page's own reason)
                    DispatchQueue.global(qos: .utility).async {
                        guard DeadCall.leavesNoTrace(transcript: file) else { return }
                        DispatchQueue.main.async { self.notify(L("eng.nothingRecorded")) }
                    }
                } else if p.resume != nil {
                    // PB-130 (R2): the entry written by partEnded drives it (rebuild, or only the held add; nothing
                    // for a project without the AI permission); today's three calls never run for a continued part
                    MainActor.assumeIsolated { self.runRebuild(file: file) }
                } else if p.apiAllowed {
                    self.writeToNotion(file: file, lines: s.partLines, ctx: s.ctx, done: {})
                    self.judgeFacts = s.judgeFacts; self.judgeFactsFile = s.judgeFactsFile
                    self.runJudge(file: file, request: s.request, tips: s.tips)   // background, optional: never blocks the UI or the call
                    self.notionTasksAfterCall(file: file)
                } else {
                    self.judgeFacts = s.judgeFacts; self.judgeFactsFile = s.judgeFactsFile
                    self.runJudge(file: file, why: "no_route", request: s.request, tips: s.tips)     // PB-92: AI off, only the skip is written
                }
                // PB-15 A7: the person's call analysis joins its queue at the notes' moment and runs after them, never
                // blocking them; a project with the AI off gets the local-only state there with no request (A6)
                // (a continued part is analyzed as a whole call when its rebuild ends, CallEngineContinue.runSteps)
                if p.resume == nil { MainActor.assumeIsolated { CallAnalysisService.shared.afterCall(file: file, apiAllowed: p.apiAllowed) } }
            }
    }

    /// Picks up a prep made ahead in Cowork (prep-<time>-<title>.brief.md, cards.json, facts.json).
    /// 2026-10-27 (owner): the call started before the preparation was done. Its files replace what the
    /// call had (an older automatic pick or nothing); the recorder and the tips engine reload them by
    /// themselves within seconds, show the speech and a "Preparation ready" notice.
    func adoptLatePrep(base: String, file: String) {
        let stem = file.hasSuffix(".md") ? String(file.dropLast(3)) : file
        let fm = FileManager.default
        // 0.9.0 (rules/live_prep.yaml): the brief in use is kept as the one previous version before it is replaced
        if fm.fileExists(atPath: CallLayout.sidecar(stem, ".brief.md")), fm.fileExists(atPath: CallLayout.sidecar(base, ".brief.md")) {
            try? fm.removeItem(atPath: CallLayout.sidecar(stem, ".brief.prev.md")); try? fm.copyItem(atPath: CallLayout.sidecar(stem, ".brief.md"), toPath: CallLayout.sidecar(stem, ".brief.prev.md"))
        }
        // PB-170: the replaced preparation's numbers never stay with the call (the late one may have none)
        if !fm.fileExists(atPath: CallLayout.sidecar(base, CallUsageEvents.prepSuffix)) { try? fm.removeItem(atPath: CallLayout.sidecar(stem, CallUsageEvents.prepSuffix)) }
        // 0.10.0 (Meeting Sheet, phase 7): + .sheet.json, live takes the sheet as its base
        for ext in [".brief.md", ".cards.json", ".facts.json", ".outline.json", ".slides.json", ".deck.json", ".sheet.json", PromptAdditions.stampSuffix,
                    CallUsageEvents.prepSuffix] where fm.fileExists(atPath: CallLayout.sidecar(base, ext)) {
            let dst = CallLayout.sidecar(stem, ext)
            let tmp = dst + ".tmp"
            try? fm.removeItem(atPath: tmp)
            if (try? fm.copyItem(atPath: CallLayout.sidecar(base, ext), toPath: tmp)) != nil {
                _ = try? fm.replaceItemAt(URL(fileURLWithPath: dst), withItemAt: URL(fileURLWithPath: tmp))
                if fm.fileExists(atPath: tmp) { try? fm.moveItem(atPath: tmp, toPath: dst) }
            }
        }
        // H2: the HubSpot link from Refresh, when the call has none. Fix round 6: only one saved for this call's calendar
        // occurrence; a late preparation also joins by title and day, which never proves whose call it is.
        CRMLinkCarry.carry(from: base, to: stem, occurrence: callRequest["crm_event"] as? String ?? "", chosen: false)
        lateBrief = true                     // PB-89: call_ended.brief = late
        notify(L("eng.prepLoaded"))
        // the tips engine reloads now instead of at its next fifth line
        if let inbox = EngineStatus.load(path: statusPath).inboxFile, let h = FileHandle(forWritingAtPath: inbox) {
            let f = DateFormatter(); f.dateFormat = "HH:mm:ss"
            h.seekToEndOfFile(); h.write(Data(("{\"t\": \"" + f.string(from: Date()) + "\", \"text\": \"refresh context\"}\n").utf8)); try? h.close()
        }
    }

    /// PB-99: `done` runs on the main thread once the prep check has ended (or at once when there is none to run).
    func adoptPrep(file: String, done: @escaping () -> Void = {}) {
        // H2 (PB-58, fix round 5): the HubSpot link Refresh saved with the preparation this Start call window showed. A call
        // started without it (no crm_base) stays unlinked: lt never adopts a link. Fix round 6: only when it is verified for
        // this call (the prep chosen by hand, or a link saved for this calendar occurrence), never by title and time.
        if let crm = callRequest["crm_base"] as? String, !crm.isEmpty {
            CRMLinkCarry.carry(from: crm, to: file.hasSuffix(".md") ? String(file.dropLast(3)) : file,
                               occurrence: callRequest["crm_event"] as? String ?? "", chosen: callRequest["crm_chosen"] as? Bool ?? false)
        }
        let c = config
        let lt = (appRoot as NSString).appendingPathComponent("bin/lt")
        guard FileManager.default.fileExists(atPath: lt) else { done(); return }
        // A preparation still being written: wait for it (adoptLatePrep) instead of picking an older one.
        let chosenNow = (callRequest["prep_file"] as? String).map { !$0.isEmpty } ?? false
        if !chosenNow, MainActor.assumeIsolated({ PrepRunner.shared.running && PrepRunner.shared.joinsCurrentCall }) { done(); return }
        // A prep chosen by hand in the Start call window: copy its files next to this call's transcript,
        // and do not let the automatic pick add files of another prep (QA 26.10).
        var auto = true
        // 0.10.0 (Meeting Sheet, phase 7): the chosen preparation may be a sheet (<base>.sheet.json); its files and the
        // sheet itself go next to the transcript, the recorder reads <stem>.sheet.json directly.
        if let chosen = callRequest["prep_file"] as? String, !chosen.isEmpty, chosen.hasSuffix(".brief.md") || chosen.hasSuffix(".sheet.json") {
            auto = false
            let base = String(chosen.dropLast(chosen.hasSuffix(".sheet.json") ? ".sheet.json".count : ".brief.md".count))
            let stem = file.hasSuffix(".md") ? String(file.dropLast(3)) : file
            for ext in [".brief.md", ".cards.json", ".facts.json", ".outline.json", ".slides.json", ".deck.json", ".sheet.json", PromptAdditions.stampSuffix,
                        CallUsageEvents.prepSuffix] {      // PB-170: the preparation's numbers for call_usage
                let dst = CallLayout.sidecar(stem, ext)
                if FileManager.default.fileExists(atPath: CallLayout.sidecar(base, ext)), !FileManager.default.fileExists(atPath: dst) {
                    try? FileManager.default.copyItem(atPath: CallLayout.sidecar(base, ext), toPath: dst)
                }
            }
        }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: c.engine.python)
        p.arguments = [lt, "prep-check", file] + (auto ? ["--adopt-prep"] : [])
        AppLog.header("prep.log", "prep", extra: [("call", AppLog.stem(lastFile))] + AppLog.runtimeExtra)     // 0.24.1 (F7): date, versions, call id
        let log = FileHandle.forAppending(path: (appRoot as NSString).appendingPathComponent("logs/prep.log"))
        p.standardOutput = log
        p.standardError = log
        // PB-99: before, the main thread waited for it. `done` runs once, on the main thread: when the check ends, or
        // after 20 s if it hangs (the call then goes on with its tips window and consent, and app.log says why)
        let once = PrepDoneOnce(done)
        p.terminationHandler = { _ in DispatchQueue.main.async { once.fire() } }
        if (try? p.run()) == nil { p.terminationHandler = nil; once.fire(); return }
        DispatchQueue.main.asyncAfter(deadline: .now() + 20) {
            if !once.fired { AppLog.app("prep: prep-check still running after 20 s, the call goes on without it"); once.fire() }
        }
    }

    /// 0.10.0 (Meeting Sheet, phase 7): the preset of the call's Meeting Sheet (the chosen preparation's <base>.sheet.json,
    /// or "sheet_preset" in the request), "" when the call has no sheet. Never throws.
    nonisolated static func sheetPreset(_ req: [String: Any]) -> String {
        if let p = req["sheet_preset"] as? String, !p.isEmpty { return p }
        guard let chosen = req["prep_file"] as? String, !chosen.isEmpty else { return "" }
        let base = chosen.hasSuffix(".sheet.json") ? String(chosen.dropLast(".sheet.json".count))
            : chosen.hasSuffix(".brief.md") ? String(chosen.dropLast(".brief.md".count)) : chosen
        guard let data = FileManager.default.contents(atPath: CallLayout.sidecar(base, ".sheet.json")),
              let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return "" }
        return (obj["preset"] as? String) ?? ""
    }

    /// 0.8.5 (rules/meeting.yaml > tips_language): tips and cards in the meeting's main language, not the window's.
    /// PB-32 (D56): with no language chosen in Start call the resolver decides; the interface language (`ui`, kept so
    /// callers do not change) is never an input.
    /// PB-381 (owner 24.12): any language of the list (CallLanguage.tipsLanguage), not only uk or en.
    nonisolated static func tipsLang(_ req: [String: Any], ui: String) -> String {
        CallLanguage.tipsLanguage(meLang: req["me_lang"] as? String, langs: (req["langs"] as? [String]) ?? [])
    }

    /// PB-266: the tips engine's call languages (its prompt says "Languages: ..." and keeps a one-language call in that
    /// language) are this call's, not config.json's: with no "langs" there every call was told English only.
    nonisolated static func sidecarLangs(_ req: [String: Any], core: [String: Any]) -> [String] {
        if let l = req["langs"] as? [String], !l.isEmpty { return l }
        if let l = core["langs"] as? [String], !l.isEmpty { return l }
        return ["en"]
    }

    /// PB-32 S5 (D56, owner answer 3A): the languages the tips window may switch between. Only a call with two or three
    /// languages has a switch (PB-381: any of the list, not only uk/en); a one-language call has none.
    nonisolated static func tipsLangs(_ req: [String: Any]) -> [String] {
        CallLanguage.tipsLanguages((req["langs"] as? [String]) ?? [])
    }

    /// PB-130: `contextMarker` > 0 only for the first engine of a continued part: the rows before that resume marker are
    /// context (never tipped), the earlier parts' cards and Sales state are seeded from the tips file.
    func startSidecar(file: String, status: EngineStatus, fromStart: Bool = true, contextMarker: Int = 0, priorSeconds: Double = 0) {
        let c = config
        guard !c.engine.sidecarPython.isEmpty, !c.engine.sidecarDir.isEmpty else { return }
        // 0.8.2: the tips go the way set in Settings > AI (the key, or Claude Code on the PM's account).
        guard AIRoute.canRun(job: "tips", config: c) else { return }
        let state = (appRoot as NSString).appendingPathComponent("state")
        let cfgPath = (state as NSString).appendingPathComponent("sidecar-config.json")
        let core = (try? JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: (appRoot as NSString).appendingPathComponent("config.json"))))) as? [String: Any] ?? [:]
        var sc: [String: Any] = [
            "variant": "app", "provider": "anthropic", "api_key_env": "CLAUDE_API",
            "models": ["classify": c.models.classify, "tip": c.models.tip], "cache_ttl": "1h", "direct_route": true,
            "periodic_classify_s": 20, "max_parallel_calls": 4, "max_tokens": ["classify": 60, "tip": 900],
            "request_extra": ["classify": ["thinking": ["type": "disabled"]], "tip": ["thinking": ["type": "between_tools"]]],
            "me_label": core["me_label"] ?? "Me", "them_label": core["them_label"] ?? "Other",
            "name_aliases": c.nameAliases, "langs": Self.sidecarLangs(callRequest, core: core), "tips_lang": Self.tipsLang(callRequest, ui: c.uiLanguage),      // 0.8.5 (owner): the meeting's language
            "budget": ["ledger": SpendLedger.defaultPath, "call_soft_usd": c.budget.callSoftUSD,
                       "call_hard_usd": c.budget.callHardUSD, "monthly_hard_usd": c.budget.monthlyHardUSD]]
        // Call context: the PM's note, the project's current state and local files found for it (lt search).
        sc["call_context"] = callContext
        // The meeting concept of this call (Start call): type, audience, interview role, tip model.
        // PB-250: call_kind too (a type kept for the series, or "auto": the engine sets the mode from the calendar)
        for k in ["call_type", "audience", "hiring_role", "call_kind"] { if let v = callRequest[k] as? String, !v.isEmpty { sc[k] = v } }
        sc["ai"] = AIRoute.sidecarBlock(config: c)      // 0.8.2: models live in Settings > AI only, not per call
        // 0.9.6 (owner): monthly limits per provider, and the call agent behind its flag (economy: a file, live)
        sc["provider_caps"] = ProviderLimits.caps(c.providerBudgets)
        sc["agent"] = ["enabled": c.callAgent.enabled, "tools": c.callAgent.tools, "model": c.callAgent.model,
                       "max_usd_per_call": c.callAgent.maxUSDPerCall,
                       "proactive": c.callAgent.proactive, "proactive_usd_per_call": c.callAgent.proactiveUSDPerCall,
                       "economy_file": Economy.path(stateDir: (AIRoute.statePath as NSString).deletingLastPathComponent)] as [String: Any]
        sc["hedge"] = ["enabled": c.hedgeEnabled]
        sc["answer_any"] = c.answerAny
        sc["agreement_check"] = callAgreementCheck   // PB-149 (owner 29.11): Agreement check of this call, also after a restart
        sc["tip_frequency"] = callTipFrequency     // PB-121 (SX12): the level of this call, also after a restart
        // 2026-10-26: the running call picture needs who the PM is on this call.
        for k in ["participants", "pm_projects"] { if let v = callRequest[k] as? [String], !v.isEmpty { sc[k] = v } }
        sc["situation"] = true
        // 0.8.7 (H): Sales mode and what the tracker needs (the planned length for the qualify and next step tips)
        if let s = callRequest["sales"] as? [String: Any], (s["enabled"] as? Bool) == true { sc["sales"] = s }
        // 0.10.0 (Meeting Sheet, phase 7): a stand-up sheet: no qualification (BANT) and no slides, whatever was switched
        if Self.sheetPreset(callRequest) == "standup" { sc.removeValue(forKey: "sales"); sc["standup"] = true }
        if let p = callRequest["project_dir"] as? String { sc["project_dir"] = p }
        sc["proactive"] = ((UserDefaults.standard.dictionary(forKey: "prompterPrefs") ?? [:])["proactive"] as? String) == "1"   // remembered in the tips window
        sc["project_root"] = projectRoot
        // PB-54 G4: project memory for HELP NOW and typed questions, only with the flag evidence_store on
        if let ev = EvidenceLive.sidecarBlock(flagOn: EvidenceFlag.on(c), registry: ProjectRegistry.load(from: AppPaths.projects),
                                              root: projectRoot) {
            for (k, v) in ev { sc[k] = v }
        }
        sc["edits_log"] = EditLog.url.path     // 0.9.4 (rules/learning.yaml > tip_rating): recurring tip ratings for the tips
        // lt search: by meaning with Local AI on, plain text search otherwise (2026-10-26: "Search the project" works either way).
        sc["lt_cmd"] = [c.engine.python, (appRoot as NSString).appendingPathComponent("bin/lt")]
        sc["local_ai"] = c.localAI.enabled
        // 2026-10-27 (owner): a question with no ready answer starts a search of the project folder and the added folders.
        // 2026-11-06 (owner): on every AI way: Claude Code reads the folders when the preparation runs on Claude, otherwise
        // the engine searches them and the preparation's model answers (rules/ai.yaml > deep_lookup).
        sc["deep_lookup"] = true
        if let cl = PrepRunner.claudePath { sc["claude_cli"] = cl }
        let ws: [String] = (callRequest["workspace_root"] as? String).flatMap { $0.isEmpty ? nil : [$0] } ?? []
        let added: [String] = (callRequest["folders"] as? [String]) ?? []
        // A single added file: its folder is searched (2026-10-28, files next to folders).
        let dirs: [String] = added.map { (p: String) -> String in StartCallModel.isDir(p) ? p : (p as NSString).deletingLastPathComponent }
        // PB-118 (SX9): the copy on this Mac of the Company playbook of the call's organization (D36: where the project's
        // calls go; offline or before the account is refreshed, the project's own organization, else the last known
        // default), synced from the server before the call and searched on this Mac by HELP NOW, typed questions and
        // tips; no copy or an empty one, nothing changes
        let me: PacenoteServer.Me? = Thread.isMainThread ? MainActor.assumeIsolated { PacenoteAccount.shared.me } : nil
        let pdir = (callRequest["project_dir"] as? String) ?? ""
        let home = pdir.isEmpty ? "" : (ProjectRegistry.load(from: AppPaths.projects).projects.first { $0.root == pdir }?.homeOrg ?? "")
        let pb = CompanyPlaybook.sidecarBlock(support: AppPaths.support.path,
                                              org: CompanyPlaybook.org(me: me, homeOrg: home, lastDefault: CompanyPlaybookSync.lastDefault),
                                              searchable: CompanyPlaybook.hasFiles)
        let pbDir = (pb?["dir"] as? String) ?? ""
        var extra: [String] = []
        // the playbook folder (or a folder inside it) added to the call is never searched as a project folder
        for d in ws + dirs where !extra.contains(d) && !CompanyPlaybook.inside(d, pbDir) { extra.append(d) }
        if !extra.isEmpty { sc["extra_dirs"] = extra }
        threadRoots = ([projectRoot] + extra).filter { !$0.isEmpty }     // ask threads: where a clicked source may open
        if let pb { sc["company_playbook"] = pb }
        if let d = try? JSONSerialization.data(withJSONObject: sc, options: [.prettyPrinted]) {
            try? d.write(to: URL(fileURLWithPath: cfgPath), options: .atomic)
        }
        let stem = ((file as NSString).lastPathComponent as NSString).deletingPathExtension
        if tipsEngineBlocked {
            sidecar = nil       // no finished process of an earlier call to be "restarted" as a crash
            AppLog.app("tips engine not started: its modules are missing (Settings > Components)")
            return
        }
        let tipsOut = status.tipsFile ?? CallLayout.sidecar(file, ".tips.jsonl")
        appTipsFile = tipsOut
        let p = Process()
        p.executableURL = URL(fileURLWithPath: c.engine.sidecarPython)
        p.arguments = ["-m", "livetips_m0.live", "--config", cfgPath, "--md", file] + (fromStart ? ["--from-start"] : []) + [
                       "--out", (appRoot as NSString).appendingPathComponent("runs/" + stem),
                       "--status", statusPath, "--idle-min", "0", "--state-dir", state,
                       "--tips-out", tipsOut,
                       "--inbox", status.inboxFile ?? ""]
            + (contextMarker > 0 ? ["--context-prior", "--context-until-marker", "\(contextMarker)",
                                    "--prior-seconds", String(Int(priorSeconds.rounded()))] : [])
        p.currentDirectoryURL = URL(fileURLWithPath: c.engine.sidecarDir)
        var env = AIRoute.env(job: "tips", config: c)
        // PB-54/PB-155: the live tips engine finds project memory under AppPaths.support, never a hardcoded folder
        EvidenceLive.env(&env, sidecarConfig: sc, support: AppPaths.support.path)
        env["LT_AI_STAGE"] = "live"              // spend-ledger.jsonl: what each stage costs
        env["LT_PM_NAMES"] = c.nameAliases.joined(separator: ",")   // lt digest: questions addressed to the PM
        env["PYTHONDONTWRITEBYTECODE"] = "1"     // the engine may live inside the signed app bundle; the key goes to the child only, never written or logged
        if c.usageLog { env["LT_USAGE_DIR"] = FeatureRegistry.usageDir.path }     // 0.8.7 (M): event names only
        // PB-280: the server address, project and token of the live fallback (spec 5.3), by environment to this child only;
        // nothing when the flag is off, the project is M1, nobody is signed in or no fresh snapshot exists (local material)
        env = LiveRetrieveEnv.scrub(env)
        for (k, v) in LiveRetrieveSnapshot.shared.env(slug: liveRetrieveSlug) { env[k] = v }
        p.environment = env
        AppLog.header("tips-engine.log", "tips-engine", extra: [("call", AppLog.stem(lastFile))] + AppLog.runtimeExtra)     // 0.24.1 (F7): date, versions, call id
        let log = FileHandle.forAppending(path: (appRoot as NSString).appendingPathComponent("logs/tips-engine.log"))
        p.standardOutput = log
        p.standardError = log
        try? p.run()
        sidecar = p
        if p.isRunning { CallEnergy.shared.add(pid: p.processIdentifier) }      // PB-274: the tips engine's energy too
    }

    /// After the call: the Meetings DB page in Notion from the call's notes, no model request (PB-127) (existing page of
    /// this meeting first, a new one otherwise), with the transcript as a sub-page. Same result as the skill's
    /// wrap-up Step 5. Needs the Notion token (Settings > Keys) and a project with a config.
    /// 0.8.5 (owner): Send last call to Notion works after an app restart too (an update, a failed page):
    /// the call's file, project config, title and time are kept in state/last-notion-call.json.
    var notionCallPath: String { (appRoot as NSString).appendingPathComponent("state/last-notion-call.json") }
    func rememberLastCall(file: String, ctx: CallContext? = nil) {
        let ctx = ctx ?? liveContext
        var d: [String: Any] = ["file": file, "config": ctx.projectConfig]
        if let v = ctx.projectDir { d["project_dir"] = v }
        if let v = ctx.scheduledAt { d["scheduled_at"] = v }
        if let v = ctx.renamed { d["title"] = v }
        if let data = try? JSONSerialization.data(withJSONObject: d) { try? data.write(to: URL(fileURLWithPath: notionCallPath)) }
    }
    /// Applies a background-loaded last Notion call without touching the file system on the main thread.
    @MainActor func applyRestoredLastCall(_ r: LiveStatusStore.RestoredNotionCall) {
        guard lastFile == nil, !isRunning else { return }
        lastFile = r.file
        projectConfig = r.config
        if let v = r.projectDir { callRequest["project_dir"] = v }
        if let v = r.scheduledAt { callRequest["scheduled_at"] = v }
        renamed = r.title
    }

    @MainActor var canSendNotionCached: Bool {
        lastFile != nil || (!isRunning && LiveStatusStore.shared.restoredNotionCall != nil)
    }

    /// Restores the last call for Send last call to Notion when nothing is in memory (not during a call).
    @discardableResult func restoreLastCall() -> Bool {
        if lastFile != nil { return true }
        if Thread.isMainThread, let r = MainActor.assumeIsolated({ LiveStatusStore.shared.restoredNotionCall }) {
            MainActor.assumeIsolated { applyRestoredLastCall(r) }
            return lastFile != nil
        }
        guard !isRunning, let data = FileManager.default.contents(atPath: notionCallPath),
              let d = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              let f = d["file"] as? String, FileManager.default.fileExists(atPath: f) else { return false }
        lastFile = f
        projectConfig = (d["config"] as? String) ?? ""
        if let v = d["project_dir"] as? String { callRequest["project_dir"] = v }
        if let v = d["scheduled_at"] as? String { callRequest["scheduled_at"] = v }
        renamed = d["title"] as? String
        return true
    }

    /// rules/notes.yaml: full notes of the call (<stem>.notes.md) after every call, with or without Notion, once per call; later
    /// preparations read them instead of the older transcripts. On the "After the call" way; Sonnet on Claude.
    /// 0.9.5.2: true when the notes are being written (the meeting page then waits for their Meeting notes).
    /// PB-377: `done` (on the main thread) gets whether the notes file was written, when this run started them; `busy`
    /// is called instead when a run from before an app restart still writes them (NotesOwed.busyExit).
    @discardableResult func writeCallNotes(file: String, config c: AppConfig, hasConfig: Bool, projectConfig pc: String? = nil,
                                           done: (@MainActor (Bool) -> Void)? = nil, busy: (@MainActor () -> Void)? = nil) -> Bool {
        let projectConfig = pc ?? self.projectConfig        // PB-130: a rebuild passes its snapshot's
        let notes = CallLayout.sidecar((file.hasSuffix(".md") ? String(file.dropLast(3)) : file), ".notes.md")
        // 0.26.0 (review 2): Try again on a Notion notice must not start the same notes twice; the page waits for them.
        if Self.notesInWork.contains(notes) {
            AppLog.app("notes: already in work call=\(AppLog.stem(file))")
            if let done { DispatchQueue.main.async { MainActor.assumeIsolated { done(true) } } }
            return true
        }
        guard !FileManager.default.fileExists(atPath: notes), AIRoute.canRun(job: "after", config: c),
              !c.engine.sidecarPython.isEmpty, !c.engine.sidecarDir.isEmpty else { return false }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: c.engine.sidecarPython)
        p.arguments = ["-m", "livetips_m0.callnotes", "--md", file, "--model", "claude-sonnet-5-5",
                       "--lang", "auto", "--aliases", c.nameAliases.joined(separator: ",")]
            + (hasConfig ? ["--project-config", projectConfig] : []) + Self.evidenceArgs(file: file, config: c) + Self.agreementArgs(config: c)
        p.currentDirectoryURL = URL(fileURLWithPath: c.engine.sidecarDir)
        var env = AIRoute.env(job: "after", config: c)
        // PB-55 G5: the project memory store lives under Application Support, never under the app root LT_AI_STATE names
        EvidencePrep.env(&env, on: p.arguments?.contains("--evidence") == true, support: AppPaths.support.path)
        env["LT_AI_STAGE"] = "after_notes"
        env["LT_CALL"] = CallTag.of(file)        // PB-127: the call's tag in the spend ledger (a hash, never the name)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        p.environment = env
        AppLog.header("notes.log", "notes", extra: [("call", AppLog.stem(lastFile))] + AppLog.runtimeExtra)     // 0.24.1 (F7): date, versions, call id
        let log = FileHandle.forAppending(path: (appRoot as NSString).appendingPathComponent("logs/notes.log"))
        p.standardOutput = log
        p.standardError = log
        // S5: perf notes_after, the end of the call to its notes on disk; error ai with the exit status as a code
        let t0 = Date(), prov = Analytics.provider(route: c.ai.after)
        let ran = AIRoute.effective(c).ai.after       // PB-145 stage 2: the route env(job: "after") starts the notes on
        p.terminationHandler = { proc in
            Self.notesInWork.remove(notes)
            if proc.terminationReason == .exit, proc.terminationStatus == NotesOwed.busyExit {      // PB-377: not a failure
                AppLog.app("notes: another run writes them call=\(AppLog.stem(file))")
                DispatchQueue.main.async { MainActor.assumeIsolated { if let busy { busy() } else { CallEngine.shared.owedAfterOtherRun(file: file) } } }
                return
            }
            EvidenceService.notesWritten(file: file)          // PB-52 G2 (S5): a project memory pass after the notes
            let ok = proc.terminationStatus == 0 && FileManager.default.fileExists(atPath: notes)
            if ok { CallEngine.shared.settleOwedNotes(file: file) }      // PB-377: the mark goes only now, with the file on disk
            if let done { DispatchQueue.main.async { MainActor.assumeIsolated { done(ok) } } }
            let ms = Int(Date().timeIntervalSince(t0) * 1000), code = proc.terminationReason == .uncaughtSignal ? "crashed" : "other"
            // 0.24.1 (F7): the AI that really wrote the notes (after a switch), the chosen one as fallback_to's origin
            let switched = AIRoute.switchedTo(job: "after_notes", since: t0)
            let actual = switched.map { Analytics.provider(route: $0) }
            // PB-145 stage 2: which route wrote the notes, as the calls package's route report (route names only)
            AppLog.app("AI route: " + AIRouteAdapter.report(job: "after_notes", chosen: ran, switchedTo: switched, ok: ok).line)
            // PB-190: notes that did not come say so (the log has the reason), instead of writing nothing
            if !ok {
                AppLog.app("notes: failed call=\(AppLog.stem(file)) exit=\(proc.terminationStatus) (see notes.log)")
                CallEngine.shared.notifyNotesFailed(key: "preflight.notesFailed")      // PB-430: no AI signed in says so
            }
            AnalyticsTracker.onMain {
                AnalyticsTracker.shared.perf("notes_after", ms: ms, provider: actual ?? prov, ok: ok)
                if !ok { AnalyticsTracker.shared.error("ai", code, provider: prov, fallbackTo: actual) }
            }
            // PB-127: the call's Notion page (when it is already there) gets the notes, or the line that they failed
            // and the decisions auto-add that waited for the notes' Area, Door and Context runs now
            DispatchQueue.main.async {
                MainActor.assumeIsolated { CallEngine.shared.fillNotionNotes(file: file); NotionAutoAdd.notesDone(file: file) }
            }
        }
        Self.notesInWork.insert(notes)
        do { try p.run() } catch { Self.notesInWork.remove(notes); return false }
        return true
    }

    /// PB-127: the action item lines the call page shows for this call (its commitments register, as CallPageSync writes
    /// them to Notion), so the meeting page says the same words; none when the register has no item of the call yet.
    /// Review 3: a call whose register items were all dropped shows no task on the call page, so it passes an empty list
    /// (the page then has none too) rather than nothing (the notes' tasks would come back).
    @MainActor static func actionsArg(_ file: String) -> [String] {
        let a = CallPageEdit.actionLines(file: file)          // PB-164: the same lines, without the call outcome read
        let hasItems = !a.isEmpty || Register.shared.items(in: CallLayout.liveFolder(of: file))
            .contains { CommitmentRegister.callKey($0.call) == CommitmentRegister.callKey(file) }
        guard hasItems, let d = try? JSONSerialization.data(withJSONObject: a), let s = String(data: d, encoding: .utf8) else { return [] }
        return ["--actions", s]
    }

    /// PB-127: notion fills running now, by call file (main thread only), so two never write the same page at once.
    @MainActor static var notionFills = Set<String>()
    /// PB-127 (review 3): a fill asked for while one runs for the same call runs again after it, never dropped.
    @MainActor private static var notionFillsAgain = Set<String>()

    /// PB-127 (review 3): the calls whose page still waits for the notes fill, kept across an app quit or update.
    var notionFillQueue: NotionFillQueue { NotionFillQueue(path: (appRoot as NSString).appendingPathComponent("state/notion-fills.json")) }

    /// PB-127 (review 3): at launch, the pages left at "being written" (the app quit, updated or Notion refused the fill)
    /// get their notes now, or the line that they failed; a call or page that is gone is forgotten.
    @MainActor func retryNotionFills() {
        let q = notionFillQueue
        let d = NotionFillQueue.due(q.all(), exists: { FileManager.default.fileExists(atPath: $0) },
                                    hasPage: { f in !(CallHistory.shared.records.first(where: { $0.file == f })?.notionURL ?? "").isEmpty },
                                    inWork: { Self.notesInWork.contains(CallNotes.path($0)) })
        d.drop.forEach(q.remove)
        for f in d.fill {
            AppLog.app("notion: notes fill tried again at launch call=\(AppLog.stem(f))")
            // PB-130: a continued call (its transcript has a resume marker) is retried in the resumed mode
            fillNotionNotes(file: f, resumed: ResumableCall.isContinued(transcript: f))
        }
    }

    /// PB-127 (owner 25.11): the call's Notion page was written before its notes were ready; now that they are (or failed),
    /// its generated section is replaced in place by the notes, plain Notion API, no model request (wrapup_notion --page
    /// --fill). Nothing when the call has no page yet: the page write itself then fills in what is there.
    /// PB-130: `page` (the recorded page id when CallHistory has no URL), `resumed` (a continued call: the transcript
    /// sub-page is replaced too; a gone page answers page_gone) and `done` (the second end's next step) are its additions.
    /// PB-6 T4a: `pass` comes only from NotionWriteGate; without it the fill asks the gate first and runs again with it.
    @MainActor func fillNotionNotes(file: String, page: String? = nil, resumed: Bool? = nil, pass: NotionGatePass? = nil,
                                    done: (@MainActor ([String: Any]) -> Void)? = nil) {
        let c = config
        guard let url = page ?? CallHistory.shared.records.first(where: { $0.file == file })?.notionURL, !url.isEmpty,
              !c.engine.python.isEmpty else { done?([:]); return }
        guard let pass, pass.covers(file) else {
            NotionWriteGate.auto(file: file, what: "notes fill") { [weak self] p, d in
                guard let self else { done?([:]); return }
                if let p { self.fillNotionNotes(file: file, page: page, resumed: resumed, pass: p, done: done); return }
                // a page deleted for good, or a deleted call, is never filled: it leaves the launch queue (a pending or
                // unreadable answer keeps it, so a cancelled deletion still gets its notes)
                if d == .callDeleted { self.notionFillQueue.remove(file) }
                if case .deleted = d { self.notionFillQueue.remove(file) }
                done?(["ok": false, "code": "deleted"])
            }
            return
        }
        if Self.notionFills.contains(file) {
            if let done {       // PB-130: the second end waits for the running fill, then runs its own
                DispatchQueue.main.asyncAfter(deadline: .now() + 2) {
                    MainActor.assumeIsolated { self.fillNotionNotes(file: file, page: page, resumed: resumed, done: done) }
                }
                return
            }
            Self.notionFillsAgain.insert(file); return
        }
        let resumed = resumed ?? false
        let (proj, ws) = PyTool.project(of: file)
        var args = ["--md", file, "--page", url, "--fill", "--notes", "failed",
                    "--lt", c.engine.python, (appRoot as NSString).appendingPathComponent("bin/lt")]
        args += proj != nil ? NotionTargets.projectArgs(c, proj) : NotionTargets.workspaceArgs(c, ws, kind: "meetings")
        if !c.notionMeetingsDB.isEmpty { args += ["--meetings-db", c.notionMeetingsDB] }
        let title = CallPageView.title(file)
        if !title.isEmpty { args += ["--title", title] }
        args += Self.actionsArg(file)
        if resumed { args += ["--resumed"]; notionFillQueue.add(file) }     // PB-130: kept until it lands, across a relaunch
        Self.notionFills.insert(file)
        PyTool.run("wrapup_notion", args, notion: true, needsAI: false) { [weak self] r in
            Self.notionFills.remove(file)
            let ok = (r["ok"] as? Bool) == true
            // a failed fill stays queued: tried again at the next launch (PB-130: a gone page is not tried again)
            if ok || (r["code"] as? String) == "page_gone" { self?.notionFillQueue.remove(file) }
            // PB-13: the fill is a Notion answer too (no notify: it runs in the background)
            // PB-130: a page the PM deleted (page_gone) is no Notion problem: the rebuild writes the page again
            if ok { IntegrationIssues.shared.clear(.notion) }
            else if (r["code"] as? String) != "page_gone" { Self.notionWriterFailed((r["error"] as? String) ?? "") }
            AppLog.app("notion: notes \(ok ? "filled in (" + ((r["notes"] as? String) ?? "") + ")" : "not filled in") call=\(AppLog.stem(file))"
                       + Self.aiCallsNote(r))
            if Self.notionFillsAgain.remove(file) != nil { self?.fillNotionNotes(file: file) }
            done?(r)
        }
    }

    /// PB-127: " ai_calls=N (stage n, ...)" for the app log: the call's after-call model requests the page step read from
    /// the spend ledger once the notes were ready; empty when it did not report them.
    nonisolated static func aiCallsNote(_ r: [String: Any]) -> String {
        guard let a = r["ai_calls"] as? [String: Any], let n = a["calls"] as? Int else { return "" }
        let by = (a["by_stage"] as? [String: Int] ?? [:]).sorted { $0.key < $1.key }.map { "\($0.key) \($0.value)" }
        return " ai_calls=\(n)" + (by.isEmpty ? "" : " (" + by.joined(separator: ", ") + ")")
    }

    /// PB-153: with Settings > AI > Tips > Agreement check on, the after-call notes also record each action item's
    /// terms (kind, condition, due date, quote) into the commitments register; off: nothing of the check is written.
    nonisolated static func agreementArgs(config c: AppConfig) -> [String] {
        c.agreementCheck ? ["--agreements"] : []
    }

    /// PB-55 G5: the project memory block for callnotes, only with the flag evidence_store on and the call's project
    /// known with its uid; [] otherwise.
    nonisolated static func evidenceArgs(file: String, config c: AppConfig) -> [String] {
        guard EvidenceFlag.on(c) else { return [] }
        let dir = (CallLayout.liveFolder(of: file) as NSString).deletingLastPathComponent      // as PyTool.project(of:)
        let registry = ProjectRegistry.load(from: AppPaths.projects)
        // PB-122-int-C: a workspace call (M2, M3) reads the memory of the project the workspace folder belongs to
        let root = WorkspaceService.project(ofDir: dir, projects: registry.projects, support: AppPaths.support.path).flatMap { $0.root.isEmpty ? nil : $0.root } ?? dir
        return EvidenceLive.notesArgs(flagOn: true, registry: registry, root: root)
    }

    /// 0.26.0 (review 2): the .notes.md files being written now (the termination handler runs off the main thread).
    static let notesInWork = LockedSet()
    /// PB-122-int-H (BUG L): the transcripts a follow-up draft is being written from; the upload pass wipes none of them meanwhile.
    static let followUpInWork = LockedSet()

    /// 0.9.5.2 (rules/notes.yaml, schema 2): Make meeting notes on an older call's page: only the ## Meeting notes
    /// section when the notes exist (one request), else the full notes with it. On the "After the call" way.
    @MainActor func makeMeetingNotes(file: String, done: @escaping @MainActor (String?) -> Void) {
        let c = config
        guard AIRoute.canRun(job: "after", config: c), !c.engine.sidecarPython.isEmpty, !c.engine.sidecarDir.isEmpty else {
            done(L("page.mn.noRoute")); return
        }
        let notes = CallNotes.path(file)          // PB-377: never beside the notes after the call or a rewrite
        guard !Self.notesInWork.contains(notes) else { done(L("transcript.spk.rewriteBusy")); return }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: c.engine.sidecarPython)
        var args = ["-m", "livetips_m0.callnotes", "--md", file, "--model", "claude-sonnet-5-5", "--lang", "auto", "--meeting",
                    "--aliases", c.nameAliases.joined(separator: ",")]
        if let cfg = PyTool.project(of: file).project?.config, !cfg.isEmpty, FileManager.default.fileExists(atPath: cfg) {
            args += ["--project-config", cfg]
        }
        p.arguments = args + Self.evidenceArgs(file: file, config: c) + Self.agreementArgs(config: c)
        p.currentDirectoryURL = URL(fileURLWithPath: c.engine.sidecarDir)
        var env = AIRoute.env(job: "after", config: c)
        // PB-55 G5: the project memory store lives under Application Support, never under the app root LT_AI_STATE names
        EvidencePrep.env(&env, on: p.arguments?.contains("--evidence") == true, support: AppPaths.support.path)
        env["LT_AI_STAGE"] = "after_notes"
        env["LT_CALL"] = CallTag.of(file)        // PB-127: the call's tag in the spend ledger
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        p.environment = env
        let out = Pipe()
        p.standardOutput = out
        p.standardError = FileHandle.forAppending(path: (appRoot as NSString).appendingPathComponent("logs/notes.log"))
        p.terminationHandler = { proc in
            Self.notesInWork.remove(notes)
            let otherRun = proc.terminationReason == .exit && proc.terminationStatus == NotesOwed.busyExit
            let data = out.fileHandleForReading.readDataToEndOfFile()
            let line = String(data: data, encoding: .utf8)?.split(separator: "\n").last.map(String.init) ?? ""
            let d = (try? JSONSerialization.jsonObject(with: Data(line.utf8))) as? [String: Any] ?? [:]
            DispatchQueue.main.async {
                if let usd = d["cost_usd"] as? Double, usd > 0 {
                    SpendDays.add(usd)
                    MainActor.assumeIsolated { CallHistory.shared.addCost(file: file, usd) }
                }
                let err: String? = (d["ok"] as? Bool) == true ? nil
                    : otherRun ? L("transcript.spk.rewriteBusy")
                    : NoAIGate.isNoAI(d) ? AIGate.sentence      // PB-430 (part 2): never the engine's raw text
                    : ((d["error"] as? String) ?? L("page.mn.failed"))
                if err == nil { CallEngine.shared.settleOwedNotes(file: file) }      // PB-377: Make wrote the owed notes
                MainActor.assumeIsolated {
                    if err == nil { CallEngine.shared.fillNotionNotes(file: file) }     // PB-127: the Notion page gets the new notes
                    NotionAutoAdd.notesDone(file: file)          // decisions whose auto-add waited while Make held the notes
                    done(err)
                }
            }
        }
        Self.notesInWork.insert(notes)
        do { try p.run() } catch { Self.notesInWork.remove(notes); done(error.localizedDescription) }
    }

    /// 0.26.2 (speakers on the call page, B3): Rewrite notes after the PM fixed the speakers. The full notes are written
    /// again from <stem>.named.md over the old ones (callnotes --rewrite, which also moves this call's untouched register
    /// items to the new names). The PM's edits on the call page live in the tips file and still win (CallLists). Then the
    /// call's Notion page gets its Decisions, Action items, Open questions and Risks again (CallPageSync), and the server
    /// copy the changed notes. `done` gets the error (nil when the notes are written) and the steps that failed (a meeting-notes failure keeps the notes). On the "After the call" way; the cost goes to SpendDays and the call's history.
    /// PB-377: `busy` is called instead of `done` when a run from before an app restart still writes these notes.
    @MainActor func rewriteCallNotes(file: String, syncNotion: Bool = true, done: @escaping @MainActor (String?, [String]) -> Void,
                                     busy: (@MainActor () -> Void)? = nil) {
        let c = config
        guard AIRoute.canRun(job: "after", config: c), !c.engine.sidecarPython.isEmpty, !c.engine.sidecarDir.isEmpty else {
            done(L("page.mn.noRoute"), []); return
        }
        let notes = CallNotes.path(file)
        guard !Self.notesInWork.contains(notes) else { done(L("transcript.spk.rewriteBusy"), []); return }
        let cfg = PyTool.project(of: file).project?.config
        let p = Process()
        p.executableURL = URL(fileURLWithPath: c.engine.sidecarPython)
        p.arguments = CallSpeakers.rewriteArgs(md: file, model: "claude-sonnet-5-5", aliases: c.nameAliases,
                                               config: cfg.flatMap { FileManager.default.fileExists(atPath: $0) ? $0 : nil })
            + Self.evidenceArgs(file: file, config: c) + Self.agreementArgs(config: c)
        p.currentDirectoryURL = URL(fileURLWithPath: c.engine.sidecarDir)
        var env = AIRoute.env(job: "after", config: c)
        // PB-55 G5: the project memory store lives under Application Support, never under the app root LT_AI_STATE names
        EvidencePrep.env(&env, on: p.arguments?.contains("--evidence") == true, support: AppPaths.support.path)
        env["LT_AI_STAGE"] = "after_notes"
        env["LT_CALL"] = CallTag.of(file)        // PB-127: the call's tag in the spend ledger
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        p.environment = RegenerateRequests.ownGroup(env)     // PB-64: a call start ends it with the AI command it runs
        AppLog.header("notes.log", "notes rewrite", extra: [("call", AppLog.stem(file))] + AppLog.runtimeExtra)
        let out = Pipe()
        p.standardOutput = out
        p.standardError = FileHandle.forAppending(path: (appRoot as NSString).appendingPathComponent("logs/notes.log"))
        let t0 = Date(), prov = Analytics.provider(route: c.ai.after)
        p.terminationHandler = { proc in
            Self.notesInWork.remove(notes)
            let data = out.fileHandleForReading.readDataToEndOfFile()
            let line = String(data: data, encoding: .utf8)?.split(separator: "\n").last.map(String.init) ?? ""
            let d = (try? JSONSerialization.jsonObject(with: Data(line.utf8))) as? [String: Any] ?? [:]
            let ok = proc.terminationStatus == 0 && (d["ok"] as? Bool) == true
            let ms = Int(Date().timeIntervalSince(t0) * 1000)
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    Self.notesRewriteProcs[file] = nil
                    // PB-127 (review): decisions whose auto-add waited while this rewrite held the notes go now
                    NotionAutoAdd.notesDone(file: file)
                    if proc.terminationReason == .exit, proc.terminationStatus == NotesOwed.busyExit {      // PB-377: not a failure
                        AppLog.app("notes: rewrite waits, another run writes them call=\(AppLog.stem(file))")
                        if let busy { busy() } else { done(L("transcript.spk.rewriteBusy"), []) }
                        return
                    }
                    if let usd = d["cost_usd"] as? Double, usd > 0 {
                        SpendDays.add(usd)
                        CallHistory.shared.addCost(file: file, usd)
                    }
                    AnalyticsTracker.shared.perf("notes_after", ms: ms, provider: prov, ok: ok)
                    guard ok else {
                        AnalyticsTracker.shared.error("ai", proc.terminationReason == .uncaughtSignal ? "crashed" : "other", provider: prov, fallbackTo: nil)
                        AppLog.app("notes: rewrite failed call=\(AppLog.stem(file))")
                        // PB-430 (part 2): no AI signed in is the shared sentence, never the engine's raw text
                        if NoAIGate.isNoAI(d) { done(AIGate.sentence, []); return }
                        done((d["error"] as? String).map { L("transcript.spk.rewriteFailed", ["error": String($0.prefix(200))]) } ?? L("page.mn.failed"), [])
                        return
                    }
                    AppLog.app("notes: rewritten call=\(AppLog.stem(file))")
                    self.settleOwedNotes(file: file)          // PB-377: a continued call's whole notes are written
                    if syncNotion {      // Regenerate writes the page itself: this heading-based sync would archive the PM's own blocks under Decisions
                        let sync = CallPageSync.of(file)
                        for s in ["decisions", "open", "risks", "actions"] { sync.changed(s) }   // no Notion page: nothing happens
                    }
                    let failedSteps = d["failed_steps"] as? [String] ?? []
                    Task { @MainActor in      // PB-323: the notes the phone added come back into the rewritten file first
                        await CallSyncService.shared.restorePhoneNotes(file)
                        CallSyncService.shared.sync(file)
                        done(nil, failedSteps)
                    }
                }
            }
        }
        Self.notesInWork.insert(notes)
        CallSyncService.shared.snapshotPhoneNotes(file)      // PB-323: which phone notes are in the file now
        do { try p.run(); Self.notesRewriteProcs[file] = p } catch { Self.notesInWork.remove(notes); done(error.localizedDescription, []) }
    }

    /// PB-32: the notes rewrites running now, by call file (main thread only), so a call start can stop Regenerate's.
    @MainActor private static var notesRewriteProcs: [String: Process] = [:]

    /// The notes rewrite of this call while it runs (PB-64: a call start ends it and waits for it; its `done` gets a failure).
    @MainActor func notesRewriteProcess(file: String) -> Process? {
        Self.notesRewriteProcs[file].flatMap { $0.isRunning ? $0 : nil }
    }

    /// `lines`: the real transcript lines when known (the call just ended); a call under NotionGate.minLines gets no page.
    /// INT S3: the OAuth token is checked (and refreshed on a 401) before wrapup_notion gets it.
    func writeToNotion(file: String, lines: Int? = nil) {
        let ctx = liveContext
        NotionAuth.ensureFresh { [weak self] _ in self?.writeToNotionNow(file: file, lines: lines, ctx: ctx) }
    }

    /// PB-130: the settings of the live call (a normal end reads them as before).
    var liveContext: CallContext {
        CallContext(request: callRequest, renamed: renamed, projectConfig: projectConfig, projectRoot: projectRoot, apiAllowed: true)
    }

    /// PB-130: the page write of a call's snapshot (the second end of a continued call): nothing read from the live
    /// fields, which an Up next start replaces. `done` runs once on the main thread when the write returned or did not start.
    func writeToNotion(file: String, lines: Int?, ctx: CallContext, done: @escaping () -> Void) {
        NotionAuth.ensureFresh { [weak self] _ in
            guard let self else { done(); return }
            self.writeToNotionNow(file: file, lines: lines, ctx: ctx, done: done)
        }
    }

    /// PB-130: the page writes running now, by call file (step 0 of a second end waits for part 1's).
    static let notionWrites = LockedSet()

    private func writeToNotionNow(file: String, lines: Int?, ctx: CallContext, done: (() -> Void)? = nil) {
        let c = config
        let projectConfig = ctx.projectConfig, callRequest = ctx.request, renamed = ctx.renamed
        func skip() { if let d = done { DispatchQueue.main.async(execute: d) } }
        // 0.8.5: the call notes do not depend on Notion; they are written even when no meeting page is (once per call).
        let notesComing = writeCallNotes(file: file, config: c,
                                         hasConfig: !projectConfig.isEmpty && FileManager.default.fileExists(atPath: projectConfig),
                                         projectConfig: projectConfig)
        guard c.notionWriteSummary else { AppLog.app("notion: not written (meeting pages are off) call=\(AppLog.stem(file))"); skip(); return }
        // 0.26.0 (owner 19.11): a call this short is not a failure: an info line, Notion is not started
        if NotionGate.tooShort(lines: lines) {
            AppLog.app("notion: not written (\(lines ?? 0) lines) call=\(AppLog.stem(file))")
            notionResult = L("notion.tooShort"); notify(notionResult); skip(); return
        }
        let store = SecretStore(service: BuildVariant.appBundleID)
        // PB-127 (review): the page makes no model request, so it needs the Notion token only, not an AI for After the call
        guard let notionToken = NotionAuth.token() else {
            AppLog.app("notion: not written (no token) call=\(AppLog.stem(file))")
            notionResult = L("notion.err.noToken")
            notify(notionResult, level: .error, settingsTab: "notion"); skip(); return
        }
        let hasConfig = !projectConfig.isEmpty && FileManager.default.fileExists(atPath: projectConfig)
        // 0.8.6 (C): a project without a config may send its pages to its own database (Settings > Notion)
        let slug = (callRequest["slug"] as? String) ?? ""
        let proj = ProjectRegistry.load(from: AppPaths.projects).projects.first { $0.slug == slug }
        let meetingsDB = c.notionMeetingsDB      // 0.8.7 (F3): one Meetings database; the project is a property
        guard hasConfig || !meetingsDB.isEmpty else {
            AppLog.app("notion: not written (no meetings database) call=\(AppLog.stem(file))")
            notionResult = L("notion.err.noDatabase"); notify(notionResult, level: .error, settingsTab: "notion"); skip(); return
        }
        guard !c.engine.sidecarPython.isEmpty, !c.engine.sidecarDir.isEmpty else { skip(); return }
        // PB-6 T4a: a call deleted from Notion (or whose deletion runs or failed, or whose files were deleted) gets no
        // page; the notes above are local and still written
        NotionWriteGate.auto(file: file, what: "page write") { [weak self] pass, _ in
            guard let self, pass != nil else { skip(); return }
            rememberLastCall(file: file, ctx: ctx)
            let p = Process()
            p.executableURL = URL(fileURLWithPath: c.engine.sidecarPython)
            let projectName = ((callRequest["project_dir"] as? String).map { ($0 as NSString).lastPathComponent }) ?? ""
            var args: [String] = ["-m", "livetips_m0.wrapup_notion", "--md", file,
                                  "--lt", c.engine.python, (appRoot as NSString).appendingPathComponent("bin/lt"),
                                  "--model", c.models.analysis]   // 0.8.2: the "After the call" model
            if proj != nil {
                args += NotionTargets.projectArgs(c, proj)
            } else {
                args += ["--project-name", projectName]
                if hasConfig { args += ["--project-config", projectConfig] }
                // 0.8.8: a workspace call: its Workspace value (the workspace whose call folder holds the transcript)
                let wsDir = (CallLayout.liveFolder(of: file) as NSString).deletingLastPathComponent
                args += NotionTargets.workspaceArgs(c, ProjectRegistry.load(from: AppPaths.projects).workspaces.first { $0.root == wsDir }, kind: "meetings")
            }
            if !meetingsDB.isEmpty { args += ["--meetings-db", meetingsDB] }
            if let r = renamed { args += ["--title", r] }
            if let w = callRequest["scheduled_at"] as? String { args += ["--when", w] }   // the date and time set in Start call
            // PB-127: the page is written at once, with no model request; notes still being written show a line that the
            // notes fill in when they are ready (fillNotionNotes)
            if notesComing { args += ["--notes", "pending"] }
            if Thread.isMainThread { args += MainActor.assumeIsolated { Self.actionsArg(file) } }   // the call page's own task lines
            p.arguments = args
            p.currentDirectoryURL = URL(fileURLWithPath: c.engine.sidecarDir)
            // PB-127 (review): no model request in this child, so it gets no AI keys, only the Notion token
            var env = ProcessInfo.processInfo.environment
            for k in ["CLAUDE_API", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "CLAUDE_WORKSPACE"] { env.removeValue(forKey: k) }
            env["LT_AI_STAGE"] = "after_notion"
            env["LT_CALL"] = CallTag.of(file)        // PB-127: the page reports the call's after-call model requests (ai_calls)
            env["LT_AI_STATE"] = AIRoute.statePath   // the ledger it reads sits next to this file
            env["NOTION_TOKEN"] = notionToken          // passed to the child only, never written or logged
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            p.environment = env
            let out = Pipe()
            p.standardOutput = out
            let log = FileHandle.forAppending(path: (appRoot as NSString).appendingPathComponent("logs/notion.log"))
            p.standardError = log
            notionResult = L("notion.writing")
            p.terminationHandler = { [weak self] proc in
                Self.notionWrites.remove(file)
                self?.workspaceRegister(file: file)      // PB-122 app-T3: the notes the run wrote are pending too
                let data = out.fileHandleForReading.readDataToEndOfFile()
                log?.write(data)
                let line = String(data: data, encoding: .utf8)?.split(separator: "\n").last.map(String.init) ?? ""
                let d = (try? JSONSerialization.jsonObject(with: Data(line.utf8))) as? [String: Any] ?? [:]
                DispatchQueue.main.async {
                    guard let self = self else { done?(); return }
                    if let c = d["cost_usd"] as? Double, c > 0 {
                        var lc = self.lastCall; lc["notes_usd"] = c; self.lastCall = lc
                        SpendDays.add(c)
                        MainActor.assumeIsolated { CallHistory.shared.addCost(file: file, c) }
                    }
                    if let page = CallDelete.notionCapture(d) {     // PB-6 T3: url, page id and created
                        let url = page.url
                        self.notionResult = url; UsageLog.log("notion_page_written")
                        IntegrationIssues.shared.clear(.notion)      // PB-13: a written page is a good answer
                        let ai = Self.aiCallsNote(d)
                        if !ai.isEmpty { AppLog.app("notion: page written call=\(AppLog.stem(file))" + ai) }
                        MainActor.assumeIsolated {
                            CallHistory.shared.setNotion(file: file, capture: page)
                            if (d["notes"] as? String) == "pending" {
                                self.notionFillQueue.add(file)      // PB-127 (review 3): kept until a fill lands, across a relaunch
                                // PB-127: the notes ended while the page was being written: fill them in now
                                if !Self.notesInWork.contains(CallNotes.path(file)) { self.fillNotionNotes(file: file) }
                            }
                        }
                        // 2026-11-10 (owner): no modal on success; it stole focus after every call. The link is on the call page.
                    } else {
                        self.notionFailed((d["error"] as? String) ?? "", file: file)
                        let code = Analytics.errorCode(message: (d["error"] as? String) ?? "")      // S5: the code, never the text
                        AnalyticsTracker.onMain { AnalyticsTracker.shared.error("notion", code, provider: "notion") }
                    }
                    done?()
                }
            }
            Self.notionWrites.insert(file)
            do { try p.run() } catch {
                Self.notionWrites.remove(file)
                notionResult = L("notion.err.start", ["why": error.localizedDescription])
                notify(notionResult, level: .error, retry: { [weak self] in self?.retryNotionPage(file: file) })
                skip()
            }
        }
    }

    /// 0.26.0: the writer's raw error ("RuntimeError: POST ... -> 401: ...") as a cause in words with the one action that helps.
    /// The raw text stays in logs/notion.log and app.log.
    func notionFailed(_ raw: String, file: String) {
        let k = NotionFailure.classify(raw)
        Self.notionWriterFailed(raw)
        AppLog.app("notion: failed (\(k.rawValue)) call=\(AppLog.stem(file)) \(raw.prefix(300))")
        notionResult = L(k == .tooShort ? "notion.tooShort" : "notion.err." + k.rawValue)
        switch k.fix {
        case .settings: notify(notionResult, level: k.level, settingsTab: "notion")
        case .retry: notify(notionResult, level: k.level, retry: { [weak self] in self?.retryNotionPage(file: file) })
        case .none: notify(notionResult, level: k.level)
        }
    }

    /// PB-6 T4a: Retry on a failed page write is the PM's click: a page deleted from Notion since asks "Send it again?".
    func retryNotionPage(file: String) {
        DispatchQueue.main.async {
            MainActor.assumeIsolated {
                NotionWriteGate.manual(file: file, origin: .window) { [weak self] in self?.writeToNotion(file: file) }
            }
        }
    }

    /// PB-13: what a failed meeting page step (the write after a call or the PB-127 notes fill) says to the integrations
    /// icon. A writer 401 may be a stale token (ensureFresh's window, a renewal the server could not do): one
    /// GET /users/me through NotionAPI.call renews it and records the answer; "expired" only when that fails too.
    nonisolated static func notionWriterFailed(_ raw: String) {
        switch IntegrationProblem.afterWriter(raw: raw) {
        case .report(let p): IntegrationIssues.shared.report(.notion, p)
        case .recheck:
            Task.detached(priority: .utility) {
                guard let tok = NotionAuth.token() else { return }      // Keychain off the main thread
                _ = try? await NotionAPI.call(tok, "GET", "/users/me")
            }
        case .none: break
        }
    }

    /// 0.8.6 (rules/notion-tasks.yaml > after_call): the PM's open commitments of this call go to his Notion tasks when
    /// he turned that on. The tips engine writes the register when it stops, so this waits for it.
    func notionTasksAfterCall(file: String) {
        // PB-130: kept, so a Continue within the 40 s can hold it (it then runs once after the whole call's rebuild)
        let work = DispatchWorkItem { [weak self] in
            if self?.autoAddWork?.file == file { self?.autoAddWork = nil }
            // 0.8.8 (rules/decisions.yaml > auto_add): tasks, risks and decisions, each by its own switch
            MainActor.assumeIsolated { NotionAutoAdd.afterCall(file: file) }
        }
        autoAddWork = (file, work)
        DispatchQueue.main.asyncAfter(deadline: .now() + 40, execute: work)
    }

    /// PB-92 (CQ3, rules/quality.yaml): after the call the judge v2 may score up to 20 tips of a prepared call on the
    /// user's own After the call AI (Settings > General > Privacy > Rate tips on some calls). The call joins the queue
    /// now; the judge starts after the after-call jobs and when no call is running, and decides by itself whether the
    /// call is judged (the skip reason goes into <stem>.quality.json). Any failure only leaves a line in logs/judge.log.
    /// PB-130: the whole-call rebuild of a continued call passes its snapshot's request and tips file.
    func runJudge(file: String, why: String = "", request: [String: Any]? = nil, tips: String? = nil) {
        // PB-262 (review r1): a snapshot caller (request given) takes its tips as given, nil included: the live tips file
        // may be a next call's by then
        let callRequest = request ?? self.callRequest, appTipsFile = request != nil ? tips : (tips ?? self.appTipsFile)
        let ct = ((callRequest["call_type"] as? String) ?? "").lowercased()
        var facts = judgeFacts.isEmpty || judgeFactsFile != file
            ? ["--brief", CallBriefSignal.atEnd(transcript: file, chosen: false, late: false)]     // an orphan call: no call_ended
            : judgeFacts
        judgeFacts = []; judgeFactsFile = nil
        facts += ["--call-type", ct.contains("present") ? "presentation" : (ct.contains("interview") || ct.contains("hiring")) ? "interview" : "auto"]
        if let r = callRequest["hiring_role"] as? String, !r.isEmpty { facts += ["--role", r] }
        if let t = appTipsFile { facts += ["--app-tips", t] }
        judgeQueue.removeAll { $0.file == file }
        judgeQueue.append(QualityJudge.Pending(file: file, ended: Date(), facts: facts, why: why))
        DispatchQueue.main.asyncAfter(deadline: .now() + QualityJudge.delayAfterCall) { [weak self] in self?.pumpJudge() }
    }

    /// PB-92: at launch, the calls a quit app left without a final quality state (the queue lives in memory) go back
    /// to the queue with their real end time; the judge closes the ones older than expire_hours as expired and ends a
    /// run the quit cut off as failed. Projects and workspaces as the CQ4 sweep reads them. Background, never blocks.
    func queueJudgeLeftovers() {
        let c = AppConfig.load(from: AppPaths.config)
        guard !c.engine.sidecarPython.isEmpty, !c.engine.sidecarDir.isEmpty else { return }
        let reg = ProjectRegistry.load(from: AppPaths.projects)
        let roots = Set(reg.projects.filter { $0.status != "archived" }.map(\.root) + reg.workspaces.map(\.root)).filter { !$0.isEmpty }
        guard !roots.isEmpty else { return }
        let aiOff = reg.projects.filter { !$0.apiAllowed }.map(\.root)      // their calls only get the skip, no keys
        let stateDir = (AIRoute.statePath as NSString).deletingLastPathComponent
        let p = Process()
        p.executableURL = URL(fileURLWithPath: c.engine.sidecarPython)
        p.arguments = ["-m", "livetips_m0.quality_judge", "--state-dir", stateDir, "--leftover"]
            + roots.sorted().map { ($0 as NSString).appendingPathComponent("live") }
        p.currentDirectoryURL = URL(fileURLWithPath: c.engine.sidecarDir)
        p.qualityOfService = .background
        var env = ProcessInfo.processInfo.environment
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        p.environment = env
        let out = Pipe()
        let log = FileHandle.forAppending(path: (appRoot as NSString).appendingPathComponent("logs/judge.log"))
        p.standardOutput = out
        p.standardError = log
        do { try p.run() } catch {
            try? log?.close()
            AppLog.app("judge: leftovers not read (" + error.localizedDescription + ")")
            return
        }
        DispatchQueue.global(qos: .background).async { [weak self] in
            let data = out.fileHandleForReading.readDataToEndOfFile()     // read while it runs: a long list never blocks it
            p.waitUntilExit()
            try? log?.close()
            let found = QualityJudge.leftovers(data, aiOffRoots: aiOff)
            DispatchQueue.main.async {
                guard let self = self, !found.isEmpty else { return }
                for var l in found where !self.judgeQueue.contains(where: { $0.file == l.file }) {
                    if !l.facts.contains("--brief") {
                        l.facts += ["--brief", CallBriefSignal.atEnd(transcript: l.file, chosen: false, late: false)]
                    }
                    self.judgeQueue.append(l)
                }
                AppLog.app("judge: \(found.count) calls from before the launch queued again")
                self.pumpJudge()
            }
        }
    }

    /// PB-257: on the owner's Mac (QualityJudge.ownerKey) the calls a day or week cap sent to the night are read again
    /// at 01:05 local time (queueJudgeLeftovers lists them only inside the night window, or when over 72 h old to close
    /// them as expired) and judged one by one while no call is on. A wall-clock deadline: a Mac asleep at 01:05 does it
    /// on a wake before 06:00, otherwise the next night. Started once at launch.
    func scheduleNightJudge() {
        guard UserDefaults.standard.bool(forKey: QualityJudge.ownerKey) else { return }
        let wait = max(60, QualityJudge.nextNight(after: Date()).timeIntervalSinceNow)
        DispatchQueue.main.asyncAfter(wallDeadline: .now() + wait) { [weak self] in
            self?.queueJudgeLeftovers()
            self?.scheduleNightJudge()
        }
    }

    /// Starts the judge for the first waiting call, unless one runs or a call is on.
    func pumpJudge() {
        guard judgeRunning?.isRunning != true, !isRunning, !judgeQueue.isEmpty else { return }
        let c = AppConfig.load(from: AppPaths.config)        // the saved routes, never AIRoute.effective (spec section 7)
        guard !c.engine.sidecarPython.isEmpty, !c.engine.sidecarDir.isEmpty else { judgeQueue.removeAll(); return }
        let job = judgeQueue.removeFirst()
        let file = job.file
        let stateDir = (AIRoute.statePath as NSString).deletingLastPathComponent
        let route = MainActor.assumeIsolated { AIRoute.judgeRoute(config: c) }
        let why = QualityJudge.jobWhy(QualityJudge.appWhy(shareQuality: c.shareQuality, analytics: QualityJudge.analyticsOn(shareUsage: c.shareUsage, usageLog: c.usageLog),
                                                          route: route, economy: Economy.isOn(stateDir: stateDir)), job)
        let core = (try? JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: (appRoot as NSString).appendingPathComponent("config.json"))))) as? [String: Any] ?? [:]
        let p = Process()
        p.executableURL = URL(fileURLWithPath: c.engine.sidecarPython)
        p.arguments = QualityJudge.args(job, appWhy: why, meLabel: (core["me_label"] as? String) ?? "Me", stateDir: stateDir,
                                        owner: UserDefaults.standard.bool(forKey: QualityJudge.ownerKey))     // PB-257
        p.currentDirectoryURL = URL(fileURLWithPath: c.engine.sidecarDir)
        p.qualityOfService = .background
        // the keys go to the child only when the judge may send a request; a skip only writes the reason
        var env = why.isEmpty ? AIRoute.judgeEnv(config: c) : ProcessInfo.processInfo.environment
        env["LT_AI_STAGE"] = "judge"
        env["LT_CALL"] = CallTag.of(file)        // PB-127: the call's tag in the spend ledger
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        p.environment = env
        let log = FileHandle.forAppending(path: (appRoot as NSString).appendingPathComponent("logs/judge.log"))
        p.standardOutput = log
        p.standardError = log
        p.terminationHandler = { [weak self] proc in
            try? log?.close()
            let status = proc.terminationStatus
            DispatchQueue.main.async {
                guard let self = self else { return }
                self.judgeRunning = nil
                if let w = self.judgeStopWhy {
                    self.judgeStopWhy = nil
                    self.markJudge(file: file, why: w, config: c)
                } else if let again = QualityJudge.requeue(job, status: status) {
                    self.judgeQueue.append(again)
                }
                self.pumpJudge()
            }
        }
        do { try p.run(); judgeRunning = p } catch {
            try? log?.close()
            AppLog.app("judge: not started (" + error.localizedDescription + ")")
        }
    }

    /// PB-92: a Privacy switch was turned off ("off" or "analytics_off"): a running judge stops at once, sends no further
    /// request and its scores are marked not to be sent. A call still waiting is skipped with that reason at its turn.
    func stopJudge(why: String) {
        guard let p = judgeRunning, p.isRunning else { return }
        judgeStopWhy = why
        p.terminate()
    }

    private func markJudge(file: String, why: String, config c: AppConfig) {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: c.engine.sidecarPython)
        p.arguments = ["-m", "livetips_m0.quality_judge", "--md", file, "--mark", why,
                       "--state-dir", (AIRoute.statePath as NSString).deletingLastPathComponent]
        p.currentDirectoryURL = URL(fileURLWithPath: c.engine.sidecarDir)
        var env = ProcessInfo.processInfo.environment
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        p.environment = env
        p.standardOutput = FileHandle.nullDevice
        p.standardError = FileHandle.nullDevice
        try? p.run()
    }

    /// PB-91 (CQ2, rules/quality.yaml > local): the call's quality numbers (tip lag, repeated topics, ratings, pins and
    /// hides, questions to the PM) into <stem>.quality.json, from the call's own files: no AI, every call; PB-257: the
    /// said check only talks to the built-in embedding server on 127.0.0.1, nothing leaves the Mac.
    /// Starts once the tips engine has ended (it writes its last cards then, 25 s at most), in the background; the notes
    /// and Notion never wait for it. Any failure only leaves a line in logs/quality.log.
    func writeQuality(file: String, after engine: Process?, facts: [String], light: Bool = false) {
        let c = config
        guard !c.engine.sidecarPython.isEmpty, !c.engine.sidecarDir.isEmpty else { return }
        let core = (try? JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: (appRoot as NSString).appendingPathComponent("config.json"))))) as? [String: Any] ?? [:]
        let version = Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? ""
        // PB-257: --said asks the built-in bge-m3 server on 127.0.0.1 which tips the PM said (nothing leaves the Mac)
        var args = ["-m", "livetips_m0.quality", "--md", file, "--write", "--said", "--me-label", (core["me_label"] as? String) ?? "Me"] + facts
        if !version.isEmpty { args += ["--app-version", version] }
        let python = c.engine.sidecarPython, dir = c.engine.sidecarDir
        let logPath = (appRoot as NSString).appendingPathComponent("logs/quality.log")
        DispatchQueue.global(qos: .background).async {
            var waited = 0
            while engine?.isRunning == true, waited < 60 { Thread.sleep(forTimeInterval: 0.5); waited += 1 }
            guard FileManager.default.fileExists(atPath: file) else { return }
            // PB-272 (fix r1): the engine quits about 40 s after the call now; --said never wakes it (it reports the
            // check as unavailable), so start it here if it is gone, as the project memory pass does (no-op when Local
            // AI does not use the built-in engine; this queue is not startQueue, so the sync wait cannot deadlock)
            LocalAIService.startQueue.sync { LocalAIService.shared.ensure() }
            if LocalAIService.shared.embedded, LocalAIService.shared.modelInstalled { _ = LocalAIService.shared.waitReady(timeout: 8) }
            let p = Process()
            p.executableURL = URL(fileURLWithPath: python)
            p.arguments = args
            p.currentDirectoryURL = URL(fileURLWithPath: dir)
            p.qualityOfService = .background
            // not AIRoute.env, and the AI route keys taken out (as the recorder with no AI): nothing to send with
            var env = TranslateRoute.recorderEnv(allowed: false, base: ProcessInfo.processInfo.environment, route: [:])
            for k in ["ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_CUSTOM_HEADERS", "CODEX_API_KEY"] { env.removeValue(forKey: k) }
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            p.environment = env
            let log = FileHandle.forAppending(path: logPath)
            p.standardOutput = FileHandle.nullDevice           // the numbers are in quality.json; the log keeps errors only
            p.standardError = log
            // one log handle per call, closed when the run ends. PB-462: after a Light call the engine this check woke
            // is released as the recorder releases it after a Full call (it quits 40 s after its last use)
            let release = LocalAIService.builtinURL + LightEmbed.afterCallReleasePath
            p.terminationHandler = { _ in try? log?.close(); if light { _ = LocalAIService.get(release) } }
            do { try p.run() } catch { try? log?.close(); AppLog.app("quality: not started (\(error.localizedDescription))") }
        }
    }

    /// 0.26.0 (block 1): a notice of the app (NoticeCenter), never a modal alert: a line in the tips window during a call,
    /// a banner in an open Pacenote window, otherwise a dot on the menu bar icon. One action at most: the link, a
    /// Settings tab or Try again.
    func notify(_ text: String, level: NoticeLevel = .info, url: String? = nil, urlTitle: String? = nil,
                settingsTab: String? = nil, retry: (() -> Void)? = nil) {
        let action: Notice.Action? = url.map { .url($0, title: urlTitle ?? L("common.openInNotion")) }
            ?? settingsTab.map { .settings($0) } ?? (retry != nil ? .retry : nil)
        NoticeCenter.post(text, level: level, action: action, retry: retry)
    }

    /// 2026-10-26: the app was restarted during a call (an update), so it no longer owns the recorder.
    /// After End call, wait for the recorder to stop, then do what a normal end does: the Notion page
    /// (project config looked up by the call's slug) and the tips rating.
    func finishOrphan(onDone: @escaping (String, Bool, Int) -> Void) {
        let deadline = ProcessInfo.processInfo.systemUptime + 60
        var reading = false
        let path = statusPath
        let root = ((path as NSString).deletingLastPathComponent as NSString).deletingLastPathComponent  // <app>/state/status.json
        Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] t in let span = ActionTrail.span(UITimerPolicy.tickName("call_orphan_wait")); defer { span.end() }
            guard let self else { t.invalidate(); return }
            guard !reading else { return }
            reading = true
            let timedOut = ProcessInfo.processInfo.systemUptime > deadline
            let lastKnownFile = self.lastFile
            Self.statusQueue.async {
                let st = EngineStatus.load(path: path)
                guard st.state == "stopped" || timedOut else {
                    DispatchQueue.main.async { reading = false }
                    return
                }
                // PB-262 (review r1): the call is saved (stopped + finishing) and its recorder transcribes the tail. The
                // call ends now; the notes wait for this call's own tail record (state/tails/<key>.json), never for
                // status.json again: a next call started meanwhile owns that file.
                if CallTail.savedWithTail(state: st.state, finishing: st.finishing), let file = st.file ?? lastKnownFile, !file.isEmpty {
                    let saved = FileManager.default.fileExists(atPath: file)
                    let written = (try? FileManager.default.attributesOfItem(atPath: path))?[.modificationDate] as? Date
                    let project = ProjectRegistry.load(from: AppPaths.projects).projects.first { $0.slug == st.slug }
                    DispatchQueue.main.async {
                        t.invalidate()
                        // what the notes read, taken now: onDone may start the next call, which replaces the live fields
                        let cfg = self.projectConfig.isEmpty ? (project?.config ?? "") : self.projectConfig
                        let api = project?.apiAllowed ?? true
                        let snap = OrphanSnap(ctx: CallContext(request: self.callRequest, renamed: self.renamed, projectConfig: cfg,
                                                               projectRoot: self.projectRoot, apiAllowed: api),
                                              tips: self.appTipsFile)
                        // PB-377: a call that lost its recorder owes its notes from its saved moment (a quit while its
                        // tail runs would otherwise leave no trace of them)
                        if self.notesDue(saved: saved, apiAllowed: api, lines: st.lines, tailRunning: true) {
                            self.oweNotes(file: file, continued: st.resumedN != nil)
                        }
                        onDone(file, saved, st.lines)
                        DispatchQueue.global(qos: .utility).async {
                            var rec = CallTail.record(appRoot: root, file: file)
                            while CallTail.orphanNotes(rec) == .wait {
                                Thread.sleep(forTimeInterval: 2)
                                rec = CallTail.record(appRoot: root, file: file)
                            }
                            guard CallTail.orphanNotes(rec) == .publish else {
                                AppLog.app("call: the orphan's tail stopped before the end, the next launch finishes it")
                                return
                            }
                            var whole = st
                            if let r = rec, r.lines > whole.lines { whole.lines = r.lines }
                            DispatchQueue.main.async { self.publishOrphanEnd(whole, file: file, saved: saved, written: written, snap: snap) }
                        }
                    }
                    return
                }
                // PB-130: the recorder's own last write, before a dead recorder is marked stopped below (the part's end)
                let written = (try? FileManager.default.attributesOfItem(atPath: path))?[.modificationDate] as? Date
                if st.state != "stopped" {
                    // QA 26.10: the recorder died without writing "stopped": mark it, or the menu shows a call forever.
                    if let d = FileManager.default.contents(atPath: path),
                       var o = try? JSONSerialization.jsonObject(with: d) as? [String: Any] {
                        let pid = (o["pid"] as? Int) ?? 0
                        if pid <= 0 || kill(pid_t(pid), 0) != 0 {
                            o["state"] = "stopped"
                            if let out = try? JSONSerialization.data(withJSONObject: o, options: [.prettyPrinted]) {
                                try? out.write(to: URL(fileURLWithPath: path), options: .atomic)
                            }
                        }
                    }
                }
                let file = st.file ?? lastKnownFile ?? ""
                let saved = !file.isEmpty && FileManager.default.fileExists(atPath: file)
                DispatchQueue.main.async {
                    t.invalidate()
                    self.publishOrphanEnd(st, file: file, saved: saved, written: written)
                    onDone(file, saved, st.lines)
                }
            }
        }
    }

    /// PB-262 (review r1): what an orphan call's notes read, taken at its saved moment (its tail may finish during a next
    /// call, whose start replaces the live fields).
    struct OrphanSnap {
        let ctx: CallContext
        let tips: String?
    }

    private func publishOrphanEnd(_ st: EngineStatus, file: String, saved: Bool, written: Date?, snap: OrphanSnap? = nil) {
        if snap == nil, self.projectConfig.isEmpty, let slug = st.slug {
            let reg = ProjectRegistry.load(from: AppPaths.projects)
            self.projectConfig = reg.projects.first { $0.slug == slug }?.config ?? ""
        }
        let api = snap?.ctx.apiAllowed
            ?? ProjectRegistry.load(from: AppPaths.projects).projects.first { $0.slug == st.slug }?.apiAllowed ?? true
        if saved { self.writeQuality(file: file, after: nil, facts: []) }     // PB-91: the call facts died with the old app
        // PB-377: a call that lost its recorder owes its notes like any other (kept if the saved moment wrote it)
        if notesDue(saved: saved, apiAllowed: api, lines: st.lines, tailRunning: false) {
            oweNotes(file: file, continued: st.resumedN != nil)
            workspaceHoldNotes(file: file)          // no afterTail runs for an orphan: its M2 call is held here
        }
        if saved, st.resumedN != nil {      // PB-130: an orphaned continued part runs the second end, never the normal chain
            MainActor.assumeIsolated { self.orphanPartEnded(file: file, status: st, apiAllowed: api, statusWritten: written,
                                                            projectConfig: snap?.ctx.projectConfig) }
        } else if saved && api {
            if let s = snap {
                self.writeToNotion(file: file, lines: st.lines > 0 ? st.lines : nil, ctx: s.ctx, done: {})
                self.runJudge(file: file, request: s.ctx.request, tips: s.tips)
            } else {
                self.writeToNotion(file: file, lines: st.lines > 0 ? st.lines : nil)
                self.runJudge(file: file)
            }
            self.notionTasksAfterCall(file: file)
            MainActor.assumeIsolated { CallAnalysisService.shared.afterCall(file: file, apiAllowed: true) }      // PB-15 A7
        } else if saved {
            self.runJudge(file: file, why: "no_route", request: snap?.ctx.request, tips: snap?.tips)     // PB-92: AI off for the project, only the skip is written
            MainActor.assumeIsolated { CallAnalysisService.shared.afterCall(file: file, apiAllowed: false) }     // PB-15 A7: local only
        }
    }

    /// 0.9.5: the call recording chosen in Start call (or by Settings > Call recording > Record every call).
    func startCallRecording(file: String?) {
        // 2026-11-05: the choice made in the tips window's ready state wins (Start call / Settings otherwise)
        let arm = CallRecorder.shared.takeArm()
        guard arm.kind == "audio" || arm.kind == "video", let f = file else { return }
        CallRecorder.shared.begin(transcript: f, kind: arm.kind, title: (callRequest["title"] as? String) ?? "", project: projectName, source: arm.source)
    }

    /// The project's (or workspace's) name of the live call, for the Drive folder.
    var projectName: String {
        let slug = (callRequest["slug"] as? String) ?? ""
        let reg = ProjectRegistry.load(from: AppPaths.projects)
        return reg.projects.first { $0.slug == slug }?.name ?? ((callRequest["workspace"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? slug)
    }

    var consentGiven = false, consentRecGiven = false, consentWaits = false

    /// Consent when the recording starts (Settings > General > Recording consent; both off by default).
    /// 0.9.5: when the call is also recorded, the message says so (consentRecText). While the recording is still
    /// starting (or its window is being chosen) the message waits for it: "records" only once it really records.
    func consent() {
        consentGiven = true
        let st = CallRecorder.shared.state
        if st == "choosing" || st == "starting" { consentWaits = true; return }
        sayConsent(recorded: st == "recording" || st == "paused")
    }

    /// 0.9.5: the recording started (at the start of the call or later): the "records" message once, if consent is on.
    func recordingConsent() {
        guard consentGiven, !consentRecGiven else { return }
        consentWaits = false
        sayConsent(recorded: true)
    }

    /// 0.9.5: the recording was cancelled or did not start: the waiting message goes out without "records".
    func recordingNotStarted() {
        guard consentWaits else { return }
        consentWaits = false
        sayConsent(recorded: false)
    }

    /// 0.13.0 (B8 part 2): where the consent lines go: the app's tips file of the live call.
    private var consentPath: String? {
        if let t = appTipsFile, !t.isEmpty { return t }
        if let t = EngineStatus.load(path: statusPath).tipsFile, !t.isEmpty { return t }
        return lastFile.map { CallPageEdit.tipsFile($0) }
    }

    /// 0.13.0 (B8 part 2): one consent event in the call's tips file (mode and time only, never the text).
    private func recordConsent(_ mode: CallConsent.Mode, recorded: Bool, at: Date = Date()) {
        guard let path = consentPath else { return }
        CallConsent.record(path: path, mode: mode, at: at, recorded: recorded)
    }

    private func sayConsent(recorded: Bool) {
        let c = config
        let uk = ((callRequest["me_lang"] as? String) ?? "uk") == "uk"
        let text = recorded ? (uk ? c.consentRecTextUK : c.consentRecTextEN) : (uk ? c.consentTextUK : c.consentTextEN)
        guard c.consentSay || c.consentChat, !text.trimmingCharacters(in: .whitespaces).isEmpty else {
            recordConsent(.none, recorded: recorded)        // 0.13.0: consent was off for this call
            return
        }
        if recorded { consentRecGiven = true }
        // 0.13.0: the voice starts first, so it is not held back by the alert below; "said" is written once macOS
        // has spoken the message, with the time it started.
        if c.consentSay {
            let started = Date()
            DispatchQueue.global().async { [weak self] in
                func say(_ args: [String]) -> Int32 {
                    let p = Process(); p.executableURL = URL(fileURLWithPath: "/usr/bin/say"); p.arguments = args
                    p.standardError = FileHandle.nullDevice
                    do { try p.run(); p.waitUntilExit(); return p.terminationStatus } catch { return -1 }
                }
                let ok = (uk && say(["-v", "Lesya", text]) == 0) || say([text]) == 0
                if ok { DispatchQueue.main.async { self?.recordConsent(.said, recorded: recorded, at: started) } }
            }
        }
        if c.consentChat {
            NSPasteboard.general.clearContents()
            NSPasteboard.general.setString(text, forType: .string)
            recordConsent(.posted, recorded: recorded)     // 0.13.0 (owner 15.11): copied counts as posted
            notify(L("eng.consentCopied"))
        }
    }

    /// 0.10.1 (A2): the live call now belongs to another project. The recorder and the tips engine go on writing
    /// where they are (the files move after the call); the Notion page, Home and the history use the new project.
    func retarget(root: String, slug: String, workspace: String, config: String) {
        callRequest["project_dir"] = root
        callRequest["slug"] = slug
        callRequest["workspace"] = workspace
        callRequest["project_config"] = config
        projectConfig = config
        projectRoot = root
        if !isRunning, lastFile != nil { rememberLastCall(file: lastFile!) }
    }

    /// 0.10.1 (A2): a call's files moved; the last call (Send last call to Notion) follows them.
    func callMoved(from old: String, to new: String, root: String, config: String) {
        continueMoved(from: old, to: new, root: root, config: config)       // PB-130: the offer follows the moved call
        owedNotesMoved(from: old, to: new)          // PB-377: owed notes follow the moved call
        if lastFile == old {
            lastFile = new
            callRequest["project_dir"] = root
            projectConfig = config
            rememberLastCall(file: new)
        } else if let d = FileManager.default.contents(atPath: notionCallPath),
                  var o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any], (o["file"] as? String) == old {
            o["file"] = new; o["project_dir"] = root; o["config"] = config
            if let out = try? JSONSerialization.data(withJSONObject: o) { try? out.write(to: URL(fileURLWithPath: notionCallPath)) }
        }
    }

    /// PB-172: orphan cleanup at launch: a status still live after a recorder that died (force quit, a crash in the model
    /// load) is closed off the main thread, so Home shows no running call; `then` runs on the main thread afterwards (a
    /// continued part left open takes its finish there).
    func closeDeadCallAtLaunch(then: @escaping @MainActor () -> Void) {
        let status = statusPath
        let root = appRoot, python = config.engine.python
        Self.statusQueue.async {
            let dead = EngineStatus.load(path: status)
            if DeadCall.closeIfDead(statusPath: status, engineRunning: false) {
                AppLog.app("launch: closed the status of a dead call")
                self.oweNotesOfDeadStatus(dead)         // PB-377: the app and its recorder ended during the call
            }
            Self.finishLeftTails(root: root, python: python)
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    then()
                    self.writeOwedNotesAtLaunch()       // PB-377: once per app run, after the dead status and the left tails
                }
            }
        }
    }

    /// PB-262: a quit during a call's background tail left its audio in state/tails; the recorder finishes it now, in
    /// the background, one speech model at a time and after any live call (`transcriber.py --finish-tails`).
    nonisolated static func finishLeftTails(root: String, python: String) {
        // Continue waits for every tail still written at launch (an earlier app's recorder, or the finisher below)
        let busy = CallTail.records(appRoot: root).filter { $0.running || $0.leftover }.map(\.file)
        if !busy.isEmpty {
            busy.forEach { tailsRunning.insert($0) }
            DispatchQueue.global(qos: .utility).async {
                var waited = 0           // at most an hour: a finisher that never ran does not hold Continue for good
                while waited < 720, busy.contains(where: { CallTail.finishing(appRoot: root, file: $0) }) {
                    Thread.sleep(forTimeInterval: 5); waited += 1
                }
                busy.forEach { tailsRunning.remove($0) }
            }
        }
        guard !python.isEmpty, CallTail.leftAtLaunch(appRoot: root) else { return }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: python)
        p.arguments = [(root as NSString).appendingPathComponent("src/transcriber.py"), "--finish-tails"]
        p.currentDirectoryURL = URL(fileURLWithPath: root)
        p.qualityOfService = .utility
        p.environment = TranslateRoute.recorderEnv(allowed: false, base: ProcessInfo.processInfo.environment, route: [:])
        let log = FileHandle.forAppending(path: (root as NSString).appendingPathComponent("logs/recorder.log"))
        p.standardOutput = log
        p.standardError = log
        p.terminationHandler = { _ in try? log?.close() }
        do { try p.run(); AppLog.app("launch: finishing the transcript a quit left") }
        catch { try? log?.close(); AppLog.app("launch: tail finisher not started (\(error.localizedDescription))") }
    }

    /// `quitting`: the app ends right after `done`, so no poll sees the recorder save the call: the notes are owed from here.
    func stop(quitting: Bool = false, done: (@MainActor () -> Void)? = nil) {
        stopAt = Date()
        lastCallSummary = ""
        let status = statusPath
        let stopFile = (appRoot as NSString).appendingPathComponent("control/stop")
        let process = recorder
        Self.statusQueue.async {
            defer { if let done { DispatchQueue.main.async { done() } } }
            let state = EngineStatus.load(path: status).state
            AppLog.app("call: End call pressed (state \(state))")
            // PB-172: End call always closes: a recorder that is gone leaves a live status behind, which is closed now
            // (Home, the menu and the tips window stop showing a running call at once)
            let alive = process?.isRunning == true
            let dead = EngineStatus.load(path: status)
            if DeadCall.closeIfDead(statusPath: status, engineRunning: alive) {
                self.oweNotesOfDeadStatus(dead)         // PB-377: the call ended with its recorder gone
                AppLog.app("call: End call closed a call whose recorder was gone (state \(state))")
                return
            }
            if quitting { self.oweNotesAtQuit(dead) }          // PB-377
            if let process, !process.isRunning { return }
            // PB-262: the call is saved and its tail runs in the background: a second End call stops nothing (a stop file
            // written now would end the next call)
            if CallTail.secondStopIgnored(state: state) {
                AppLog.app("call: End call again while the transcript finishes, nothing to stop")
                return
            }
            FileManager.default.createFile(atPath: stopFile, contents: Data())
            // The recorder does not read its stop file until the speech model is loaded.
            if state == "loading_model" {
                if let process, process.isRunning {
                    AppLog.app("call: stopped during the model load")
                    process.terminate()
                } else if process == nil {
                    // an orphan recorder of an earlier app run: no poll watches it, so End call closes its status itself
                    let closed = DeadCall.stopOrphan(statusPath: status)
                    AppLog.app("call: stopped an orphan recorder during the model load (status closed: \(closed))")
                }
            }
        }
    }

    /// 0.24.1 (F6, F7): the recorder ended. call_ended with the lines and the time from End call; with no line the
    /// reason goes next to the transcript (the call page shows "Nothing was recorded" with it).
    /// PB-130: `priorLines` = the earlier parts' lines of a continued call (nothing recorded means the whole call), and
    /// `resumed` = its continue count for call_ended (minutes stay this part's).
    private func recorderEnded(file: String?, priorLines: Int = 0, resumed: Int = 0, priorSeconds: Double? = nil) {
        qualityArgs = []
        let stopMs = stopAt.map { Int(Date().timeIntervalSince($0) * 1000) }
        if let since = loadingSince {
            let secs = Int(Date().timeIntervalSince(since).rounded())
            AnalyticsTracker.onMain { AnalyticsTracker.shared.track("rec_model_load", ["seconds": secs, "ok": false]) }
            loadingSince = nil
        }
        let lines = lastLines
        if let s = usageStart {
            let mins = Int(Date().timeIntervalSince(s) / 60)
            var ended: [String: Any] = ["minutes": mins]
            // PB-271: how fast this Mac transcribed the call and its longest queue, as buckets (rules/usage.yaml)
            if let b = SpeechModel.rtfBucket(lastAsrRtf) { ended["asr_rtf"] = b }
            if let b = SpeechModel.queueBucket(lastQueuePeak) { ended["queue_peak"] = b }
            UsageLog.log("call_ended", ended); usageStart = nil
            // PB-89: read now, before the hop to the main thread (an Up next switch may start the next call meanwhile)
            let brief = CallBriefSignal.atEnd(transcript: file, chosen: CallBriefSignal.chosen(callRequest), late: lateBrief)
            let power = CallEnergy.shared.end()       // PB-274: on_battery and energy_mw of this call, before a next start
            // PB-465: the call's load for call_ended, taken now (a next start resets these)
            let load = Analytics.callLoadFacts(minutes: mins, power: power, asrRtf: lastAsrRtf, queuePeak: lastQueuePeak,
                                               loadMode: lastLoadMode, loadReason: lastLoadReason, asrModel: lastAsrModel)
            // PB-344; 0.36.2: the call's one line in logs/perf-calls.jsonl, with how the speech model kept up
            var perfEnd: [String: Any] = ["lines": lines, "on_battery": power?.onBattery ?? false]
            if let r = lastAsrRtf { perfEnd["asr_rtf"] = r }
            if let q = lastQueuePeak { perfEnd["queue_peak"] = q }
            if let mw = power?.milliwatts { perfEnd["energy_mw"] = mw }
            PerfSampler.shared.stop(summary: perfEnd)
            if let power { AppLog.app(PerfSampler.energyLine(power)) }      // PB-344: the same energy in app.log
            // PB-130: the quality facts and the judge of a continued part read the whole call's minutes (call_ended: this part's)
            let callMins = resumed > 0 ? ResumableCall.wholeCallMinutes(partSeconds: Date().timeIntervalSince(s), priorSeconds: priorSeconds)
                                       : min(max(mins, 0), 1440)
            judgeFacts = ["--minutes", String(callMins), "--brief", brief,                     // PB-92
                          "--type", Analytics.callType(callRequest["call_type"] as? String)]
            judgeFactsFile = file
            AnalyticsTracker.onMain { AnalyticsTracker.shared.callEnded(minutes: mins, recorded: CallRecorder.shared.state != "off", lines: lines, stopMs: stopMs, brief: brief, resumed: resumed, tipsFile: file.map { CallLayout.sidecar(of: $0, ".tips.jsonl") }, load: load) }   // PB-177: the file quality.py reads
            qualityArgs = ["--minutes", "\(callMins)", "--brief", brief]   // PB-91: the same values for quality.json
        }
        qualityArgs += ["--type", Analytics.callType(callRequest["call_type"] as? String), "--sheet", CallBriefSignal.sheet(callRequest)]
        AppLog.app("call: ended, \(lines) lines" + (stopMs.map { ", \($0) ms after End call" } ?? ""))
        if lines == 0, priorLines == 0, let f = file {
            let why = NothingRecorded.reason(sawLoading: sawLoading, sawRecording: sawRecording)
            let d = try? JSONSerialization.data(withJSONObject: ["reason": why, "at": ISO8601DateFormatter().string(from: Date())])
            try? d?.write(to: URL(fileURLWithPath: NothingRecorded.path(transcript: f)))
            AppLog.app("call: nothing was recorded (\(why))")
        }
        stopAt = nil
    }
}

extension FileHandle {
    static func forAppending(path: String) -> FileHandle? {
        if !FileManager.default.fileExists(atPath: path) { FileManager.default.createFile(atPath: path, contents: nil) }
        let h = FileHandle(forWritingAtPath: path)
        _ = try? h?.seekToEnd()
        return h
    }
}

/// PB-122 (SX3) app-T3: the workspace hooks of a call (spec 4.2, 4.3). Each one is a short run of the Python core off the
/// main thread; none waits on the server, and none runs for an M1 project or with the flag `sx3` off (the call's file is
/// then not inside the workspace, or the workspace does not exist).
extension CallEngine {
    static let workspaceQueue = DispatchQueue(label: "pacenote.sx3.workspace", qos: .utility)
    /// What waits for the server and the banner it gives (spec 4.3); the view that shows it reads this.
    static var workspaceWaiting = WorkspaceService.Waiting()

    func workspaceBridge(_ c: AppConfig) -> WorkspaceService.Bridge {
        WorkspaceService.Bridge(python: c.engine.sidecarPython, coreDir: c.engine.sidecarDir)
    }

    func workspaceNote(_ what: String, _ r: WorkspaceService.Report) {
        if let e = r.error { AppLog.app("workspace: \(what) failed (\(e)), nothing wiped") }
        else if !r.wiped.isEmpty || !r.blocked.isEmpty || !r.added.isEmpty || !r.reclaimed.isEmpty {
            AppLog.app("workspace: \(what) added=\(r.added.count) again=\(r.reclaimed.count) wiped=\(r.wiped.count) kept=\(r.blocked.count)")
        }
        let w = WorkspaceService.waiting(r.entries), entries = r.entries
        if r.error == nil {
            DispatchQueue.main.async {
                CallEngine.workspaceWaiting = w
                MainActor.assumeIsolated { WorkspacePending.shared.update(entries) }    // PB-122-int-C: the banner and Settings follow it
            }
        }
    }

    func workspaceRegister(file: String) {
        let c = config
        guard SX3Flag.on(c) else { return }
        let root = WorkspaceService.root(support: AppPaths.support.path)
        guard let call = WorkspaceService.callKey(transcript: file, root: root) else { return }
        let bridge = workspaceBridge(c)
        Self.workspaceQueue.async {
            if DeadCall.leavesNoTrace(transcript: file) { AppLog.app("workspace: register skipped, nothing was recorded"); return }   // PB-335
            self.workspaceNote("register", WorkspaceService.register(files: WorkspaceService.callFiles(transcript: file), call: call, root: root, bridge: bridge))
        }
        workspaceKick("register", after: 20)       // PB-122-int-C: the notes or the page written; the pass waits until all is done
    }

    func workspaceAfterCall(file: String) {
        let c = config
        guard SX3Flag.on(c) else { return }
        let root = WorkspaceService.root(support: AppPaths.support.path)
        guard let key = WorkspaceService.callKey(transcript: file, root: root) else { return }
        let bridge = workspaceBridge(c)
        let ended = Date().timeIntervalSince1970
        Self.workspaceQueue.async {
            // PB-335: a call stopped before it recorded anything (model load) is never registered, so no pass sends it
            if DeadCall.leavesNoTrace(transcript: file) { AppLog.app("workspace: after call register skipped, nothing was recorded"); return }
            DispatchQueue.main.async { MainActor.assumeIsolated { WorkspacePending.shared.ended(key, at: ended) } }    // D7 counts from here
            // PB-377: a call whose notes are owed is held, never wiped, until they are written
            BackgroundIO.flushSaves()           // PB-377: the mark is written on the save queue, before this read
            let owed = NotesOwed.load(path: self.notesOwedPath).calls[file] != nil
            guard let r = WorkspaceService.afterCall(transcript: file, root: root, bridge: bridge, notesOwed: owed) else { return }
            self.workspaceNote("after call register", r.registered)
            self.workspaceNote("after call wipe", r.wipe)
        }
        workspaceKick("after call", after: 30)
    }

    func workspaceAppStart() {
        let c = rawConfig
        guard SX3Flag.on(c) else { return }
        let root = WorkspaceService.root(support: AppPaths.support.path)
        let bridge = workspaceBridge(c)
        Self.workspaceQueue.async {
            // PB-377: the calls whose notes are owed (a quit during the tail may have left no hold yet) are held first
            // and kept by the app-start wipe
            BackgroundIO.flushSaves()           // PB-377: the mark is written on the save queue, before this read
            let owed = NotesOwed.load(path: self.notesOwedPath)
            for f in owed.calls.keys.sorted() where WorkspaceService.callKey(transcript: f, root: root) != nil && FileManager.default.fileExists(atPath: f) {
                self.workspaceNote("notes hold", WorkspaceService.holdForNotes(transcript: f, root: root, bridge: bridge))
            }
            self.workspaceNote("app start", WorkspaceService.appStart(root: root, bridge: bridge, held: NotesOwed.heldCalls(owed, root: root)))
        }
        workspaceWatchNetwork()
        workspaceKick("app start", after: 20)
    }

    // MARK: PB-122-int-C: the per-call upload (D6)

    /// A call records or finishes, or its tail, notes or Notion page are being written: no pass now. The worker wipes a
    /// call once every file of it is confirmed, so a pass in this time could remove files the after-call work still reads.
    func workspaceAfterCallWork() -> Bool {
        isRunning || isFinalizing || !Self.tailsRunning.isEmpty || !Self.notesInWork.isEmpty || !Self.notionWrites.isEmpty || !Self.followUpInWork.isEmpty
    }

    /// The calls still recording or finishing (the banner waits for them while the server answers).
    private var workspaceActiveCalls: Set<String> {
        guard isRunning || isFinalizing, let f = lastFile,
              let k = WorkspaceService.callKey(transcript: f, root: WorkspaceService.root(support: AppPaths.support.path)) else { return [] }
        return [k]
    }

    /// One pass `after` seconds from now; a newer ask replaces an older one (one pass for a burst of events).
    func workspaceKick(_ why: String, after: TimeInterval) {
        DispatchQueue.main.async {
            MainActor.assumeIsolated {
                let u = WorkspaceUploads.shared
                u.generation += 1
                let gen = u.generation
                DispatchQueue.main.asyncAfter(deadline: .now() + after) {
                    MainActor.assumeIsolated {
                        guard gen == WorkspaceUploads.shared.generation else { return }
                        Task { @MainActor in await self.workspaceUploadPass(why) }
                    }
                }
            }
        }
    }


    /// Errors that say nothing about the server: the worker could not start or ended, signed out, an answer that is
    /// not `offline` (a refusal of this Mac's state). A timeout and a failed project registration count as unreachable.
    private static func workspaceNotNetwork(_ e: Error) -> Bool {
        if e is SX3Worker.StartError || e is PacenoteAccountError { return true }
        if let f = e as? SX3Hub.Failure {
            switch f {
            case .refused(let code, _): return code != "offline"
            case .timeout: return false
            default: return true
            }
        }
        return false
    }

    /// D6: refresh (a rewritten confirmed file is pending again), `upload_pending` for every project with a pending file,
    /// then `wipe_call` for the calls fully confirmed. One pass at a time; again every 5 minutes while anything waits.
    @MainActor func workspaceUploadPass(_ why: String) async {
        let c = config, u = WorkspaceUploads.shared, state = WorkspacePending.shared
        state.active = workspaceActiveCalls
        guard SX3Flag.on(c) else { return }
        guard PacenoteAccount.shared.signedIn else { workspaceKick("signed out", after: WorkspaceService.uploadEvery); return }
        if u.running { u.again = true; return }
        if workspaceAfterCallWork() { workspaceKick(why, after: 30); return }
        u.running = true
        let support = AppPaths.support.path, root = WorkspaceService.root(support: support), bridge = workspaceBridge(c)
        // PB-332: only the folders of projects kept on the server count as waiting (a local project's or another
        // account's folder is never asked for, so it would repeat the pass without end)
        WorkspaceService.serverFolders = Set(ProjectRegistryStore.shared.registry.projects.filter { $0.storageMode.onServer }.map(WorkspaceService.projectID))
        // PB-122-int-F: files a call wrote after its last register (notes, Notion links, .work files) are registered
        // first, off the main thread, so the pass never confirms and wipes a call on a partial list. A failed sweep skips the pass.
        let active = state.active
        let swept = await withCheckedContinuation { k in Self.workspaceQueue.async { k.resume(returning: WorkspaceService.registerKnownCalls(root: root, bridge: bridge, active: active)) } }
        workspaceNote("register known calls", swept)
        // PB-122-int-H (BUG K): a call page restores its call's files as `downloaded` copies (key open/<session>/...). They are
        // never uploaded (only `pending` files go). A copy whose page is gone (a crash, a close that did not run) is wiped here,
        // on the queue every open and close use; copies of a page that is still open stay until it closes.
        let openRunner = RemoteOpen.Runner(python: c.engine.sidecarPython, coreDir: c.engine.sidecarDir)
        let restored = await withCheckedContinuation { k in
            RemoteOpen.queue.async { k.resume(returning: RemoteOpen.sweepSync(root: root, runner: openRunner, keep: RemoteOpen.activeSessions())) }
        }
        workspaceNote("wipe restored copies", restored)
        var known = swept
        if swept.error == nil {
            known = await withCheckedContinuation { k in Self.workspaceQueue.async { k.resume(returning: WorkspaceService.refresh(root: root, bridge: bridge)) } }
            workspaceNote("refresh", known)
        }
        var reachable = u.pathUp, stoppedEarly = false, pausedPass = false
        var fresh: [String: WorkspaceService.Entry]?
        if known.error == nil {
            let projects = ProjectRegistryStore.shared.registry.projects
            for folder in WorkspaceService.pendingFolders(known.entries) {
                guard let p = projects.first(where: { $0.storageMode.onServer && WorkspaceService.projectID($0) == folder }) else { continue }
                if workspaceAfterCallWork() { stoppedEarly = true; break }       // a call started meanwhile
                do {
                    let svc = SX3Service.shared
                    let sid = try await svc.serverProjectID(for: p)
                    await svc.configureGraph(for: p, serverID: sid)        // PB-285: the call's graph follows its files in the worker
                    let ev = try await svc.request(.uploadPending(id: svc.newID(), project: sid, workspace: WorkspaceService.projectDir(p, support: support)),
                                                   timeout: WorkspaceUploads.passTimeout)
                    if case let .pending(r) = ev {
                        // PB-332: the project's server id and, per waiting or not synced file, its kind, call id and reason
                        // code (from the manifest the pass just wrote); never a file name, a title or content
                        let now = await withCheckedContinuation { k in Self.workspaceQueue.async { k.resume(returning: WorkspaceService.entries(root: root, bridge: bridge)) } }
                        let ok = now.error == nil
                        let held = ok ? WorkspaceService.notSyncedEntries(now.entries).keys.filter { $0.hasPrefix(folder + "/") }.count : 0
                        let waits = ok ? WorkspaceService.waitingEntries(now.entries).keys.filter { $0.hasPrefix(folder + "/") }.count : r.files
                        let items = ok ? WorkspaceService.waitingItems(now.entries, folder: folder, now: Date().timeIntervalSince1970) : ""
                        AppLog.app("workspace: upload pass (\(why)) project=\(sid) confirmed=\(r.confirmed) waiting=\(waits) not_synced=\(held)"
                                   + (r.paused.map { " paused=\($0)" } ?? "") + (items.isEmpty ? "" : " items=\(items)"))
                        // PB-279: a pause (call, battery under 20%, metered network): nothing more starts. SX3Service asks for a
                        // new pass when it ends; the 5 minute pass below is the fallback
                        if r.paused != nil { pausedPass = true; break }
                    }
                } catch {
                    // only the kind of error goes to the log: a message could carry a server answer
                    AppLog.app("workspace: upload pass (\(why)) stopped (\(type(of: error)))")
                    if !Self.workspaceNotNetwork(error) { reachable = false }
                    break
                }
            }
            if !stoppedEarly && !pausedPass && !workspaceAfterCallWork() {      // a paused pass wipes nothing: the next one does
                let after = await withCheckedContinuation { k in Self.workspaceQueue.async { k.resume(returning: WorkspaceService.entries(root: root, bridge: bridge)) } }
                if after.error == nil {
                    let held = await withCheckedContinuation { k in Self.workspaceQueue.async { k.resume(returning: self.workspaceHeldCalls(root: root)) } }
                    for call in WorkspaceService.confirmedCalls(after.entries) where !held.contains(call) {      // PB-377: never a call that owes its notes
                        workspaceNote("wipe after upload", await withCheckedContinuation { k in Self.workspaceQueue.async { k.resume(returning: WorkspaceService.wipeCall(call, root: root, bridge: bridge)) } })
                    }
                    let last = await withCheckedContinuation { k in Self.workspaceQueue.async { k.resume(returning: WorkspaceService.entries(root: root, bridge: bridge)) } }
                    workspaceNote("after upload", last)
                    if last.error == nil { fresh = last.entries }
                }
            }
        }
        state.reachable = reachable
        u.running = false
        // PB-332: the counts of the manifest this pass ended with (the published state follows a moment later)
        let ended = fresh ?? state.entries, waitingNow = fresh.map { WorkspaceService.waiting($0).files } ?? state.waiting.files
        if u.again { u.again = false; workspaceKick("again", after: 5) }
        else if stoppedEarly { workspaceKick(why, after: 30) }
        else if waitingNow > 0 || known.error != nil { workspaceKick("every 5 minutes", after: WorkspaceService.uploadEvery) }
        else if let at = WorkspaceService.nextRetry(ended) {
            // nothing waits; a file that keeps failing is tried again when its backoff ends (5 minutes up to an hour).
            // Never sooner than the 5 minute pass: a retry left due by an offline or paused pass does not spin
            workspaceKick("retry", after: min(3600, max(WorkspaceService.uploadEvery, at - Date().timeIntervalSince1970)))
        }
    }

    /// D6: a pass when the network comes back (NWPathMonitor); the path state also feeds the banner (D7).
    func workspaceWatchNetwork() {
        DispatchQueue.main.async {
            MainActor.assumeIsolated {
                let u = WorkspaceUploads.shared
                guard u.monitor == nil else { return }
                let m = NWPathMonitor()
                m.pathUpdateHandler = { path in
                    let up = path.status == .satisfied
                    let metered = path.isExpensive || path.isConstrained
                    DispatchQueue.main.async {
                        MainActor.assumeIsolated {
                            SX3Service.shared.setMetered(metered)          // PB-279: a metered network pauses the uploads
                            let u = WorkspaceUploads.shared, was = u.pathUp
                            u.pathUp = up
                            if !up { WorkspacePending.shared.reachable = false }
                            if up && !was { CallEngine.shared.workspaceKick("network back", after: 5) }
                        }
                    }
                }
                m.start(queue: DispatchQueue(label: "pacenote.sx3.network", qos: .utility))
                u.monitor = m
            }
        }
    }
}

/// PB-122-int-C: the state of the upload passes (main thread only).
@MainActor
final class WorkspaceUploads {
    static let shared = WorkspaceUploads()
    /// A pass may upload a long recording; a worker that never answers still frees the pass after this.
    static let passTimeout: Double = 7200
    var running = false
    var again = false
    var generation = 0
    var pathUp = true
    var monitor: NWPathMonitor?
}

/// PB-122-int-C (D7): what waits for the server, for the Home banner, Settings > Storage and the call page line.
@MainActor
final class WorkspacePending: ObservableObject {
    static let shared = WorkspacePending()
    @Published private(set) var entries: [String: WorkspaceService.Entry] = [:]
    @Published private(set) var waiting = WorkspaceService.Waiting()
    /// False after a pass could not reach the server or while the Mac has no network.
    @Published var reachable = true
    /// When each call ended in this app run (call key -> seconds since 1970).
    @Published private(set) var endedAt: [String: Double] = [:]
    /// The calls still recording or finishing.
    @Published var active: Set<String> = [] { didSet { if active != oldValue { schedule() } } }
    /// Bumped when the banner rule turns true by time alone (a call's 2 minutes ran out).
    @Published private(set) var tick = 0
    private var timer: Timer?

    func update(_ e: [String: WorkspaceService.Entry]) {
        entries = e
        waiting = WorkspaceService.waiting(e)
        schedule()
    }

    func ended(_ call: String, at t: Double) {
        endedAt[call] = t
        active.remove(call)
        schedule()
    }

    var banner: (key: String, args: [String: String])? {
        _ = tick
        return WorkspaceService.pendingBanner(entries, endedAt: endedAt, active: active, serverReachable: reachable, now: ShotDemo.now)
    }

    private func schedule() {
        timer?.invalidate(); timer = nil
        let now = ShotDemo.now
        guard let at = WorkspaceService.nextBannerCheck(entries, endedAt: endedAt, active: active, now: now) else { return }
        timer = Timer.scheduledTimer(withTimeInterval: max(1, at.timeIntervalSince(now)), repeats: false) { [weak self] _ in
            MainActor.assumeIsolated { self?.tick += 1; self?.schedule() }
        }
    }
}

/// 0.26.0 (review 2): a small thread-safe set of strings.
final class LockedSet: @unchecked Sendable {
    private var items = Set<String>()
    private let lock = NSLock()
    func contains(_ s: String) -> Bool { lock.lock(); defer { lock.unlock() }; return items.contains(s) }
    func insert(_ s: String) { lock.lock(); items.insert(s); lock.unlock() }
    func remove(_ s: String) { lock.lock(); items.remove(s); lock.unlock() }
    var isEmpty: Bool { lock.lock(); defer { lock.unlock() }; return items.isEmpty }
}

/// PB-164 (fix round 8): what one call's status poll remembers between its ticks (main thread only).
final class CallPoll {
    let resume: ResumableCall?
    let apiAllowed: Bool
    var sidecarStarted = false
    var workspaceRegistered = false   // PB-335: the start register waits for the first `recording`
    var adopting = false         // PB-99: the prep check runs; the consent and a sidecar restart wait for it
    var consentDone = false
    var accepted: Int?            // PB-130: the continue count the recorder accepted (its status resumed_n)
    var reading = false           // the status file is being read off the main thread
    var embedLight = false        // PB-462: this part let the embedding engine go (a Light call); each part starts holding
    init(resume: ResumableCall?, apiAllowed: Bool) { self.resume = resume; self.apiAllowed = apiAllowed }
}

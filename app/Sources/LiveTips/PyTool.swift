import AppKit
import LiveTipsCore

/// Pacenote 0.8 (F6): one run of a tips-engine module outside a call (follow-up email, call memory, rehearsal,
/// risk register). The Claude key and the Notion token go to the child process only, never written or logged; the
/// module prints one JSON object.
@MainActor
enum PyTool {
    /// PB-64: `launcher` starts the process instead of `run()` (main thread, at the real launch, after the Notion token
    /// check); false: not started, `done` gets ok false and stopped true.
    /// With no `launcher` given, the one of `RegenerateLaunch.$scoped` (Regenerate's Notion page write), taken here, before the token check.
    typealias Launcher = RegenerateLaunch.Launcher

    static func run(_ module: String, _ args: [String], notion: Bool = false, needsAI: Bool = true, launcher: Launcher? = nil,
                    done: @escaping ([String: Any]) -> Void) {
        let launcher = RegenerateLaunch.resolve(launcher)
        guard notion else { launch(module, args, notionToken: nil, needsAI: needsAI, launcher: launcher, done: done); return }
        // INT S3: the OAuth token is checked (and refreshed on a 401) before the child gets it
        NotionAuth.ensureFresh { tok in
            MainActor.assumeIsolated { launch(module, args, notionToken: tok ?? "", needsAI: needsAI, launcher: launcher, done: done) }
        }
    }

    private static func launch(_ module: String, _ args: [String], notionToken: String?, needsAI: Bool, launcher: Launcher? = nil,
                               done: @escaping ([String: Any]) -> Void) {
        let notion = notionToken != nil
        let c = AppConfigStore.shared.config
        // PB-430: no program path at all is the same as no components (the file itself is checked off the main thread below)
        guard !c.engine.sidecarPython.isEmpty, !c.engine.sidecarDir.isEmpty else { done(EngineGate.output); return }
        let store = SecretStore(service: BuildVariant.appBundleID)
        let p = Process()
        p.executableURL = URL(fileURLWithPath: c.engine.sidecarPython)
        // PB-127 (review 3): every Notion page run (fill, Regenerate, a move) has the call page's own task lines
        let full = NotionPageRun.withActions(module: module, args: args) {
            guard let i = args.firstIndex(of: "--md"), i + 1 < args.count else { return [] }
            return CallEngine.actionsArg(args[i + 1])
        }
        p.arguments = ["-m", "livetips_m0." + module] + full
        p.currentDirectoryURL = URL(fileURLWithPath: c.engine.sidecarDir)
        var env = AIRoute.env(job: "after", config: c)
        if notion && !needsAI { env = NotionPageRun.withoutAI(env) }   // PB-127: no model request there, so no AI keys
        if let t = notionToken { env["NOTION_TOKEN"] = t }
        env["LT_LEDGER"] = SpendLedger.defaultPath
        env["LT_AI_STAGE"] = "after_" + module
        if let t = CallTag.of(args: args) { env["LT_CALL"] = t }     // PB-127: the call's tag in the spend ledger
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        p.environment = env
        let out = Pipe()
        p.standardOutput = out
        let appRoot = c.effectiveAppRoot(appSupport: AppPaths.support.path)
        let logPath = (appRoot as NSString).appendingPathComponent("logs/after-call.log")
        p.terminationHandler = { _ in
            let data = out.fileHandleForReading.readDataToEndOfFile()
            let text = String(data: data, encoding: .utf8) ?? ""
            let line = text.split(separator: "\n").last(where: { $0.hasPrefix("{") }).map(String.init) ?? ""
            let obj = (try? JSONSerialization.jsonObject(with: Data(line.utf8))) as? [String: Any]
                ?? ["ok": false, "error": L("py.failed")]
            DispatchQueue.main.async { MainActor.assumeIsolated { done(obj) } }
        }
        // PB-164 (fix round 8): the log is opened off the main thread (the app folder may wait on a synced disk); the
        // tool then starts on the main thread, as before
        // PB-430: the shared components check runs here too (file access), before the AI check: without the components
        // the window says so and offers their install, never the system's "The file python doesn't exist."
        let engine = c.engine
        BackgroundIO.workQueue.async {
            let installed = EngineGate.installed(engine)
            let log = installed ? FileHandle.forAppending(path: logPath) : nil
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    guard installed else { done(EngineGate.output); return }
                    // 0.8.2: the "After the call" way from Settings > AI (the key or Claude Code, with auto-switch).
                    if needsAI && !notion && !AIRoute.canRun(job: "after", config: c) {
                        done(["ok": false, "error": L("prep.err.noKey"), ComponentsGate.readableKey: true]); return
                    }
                    p.standardError = log
                    do {
                        if let launcher {
                            guard try launcher(p) else { done(["ok": false, "error": "", "stopped": true]); return }
                        } else { try p.run() }
                    } catch {
                        // the raw launch error goes to the log (domain and number), the window gets a sentence
                        let text = EngineGate.launchFailed("tool " + module, error, fallback: L("py.failed"))
                        done(EngineGate.isSentence(text) ? EngineGate.output : ["ok": false, "error": text])
                    }
                }
            }
        }
    }

    private nonisolated(unsafe) static var cachedMeLabel: String?

    /// The core settings the recorder uses (me_label: how the PM's lines are labelled in the transcripts).
    nonisolated static var meLabel: String {
        if let v = cachedMeLabel { return v }
        if Thread.isMainThread {
            let root = MainActor.assumeIsolated { AppConfigStore.shared.config.effectiveAppRoot(appSupport: AppPaths.support.path) }
            BackgroundIO.pollQueue.async {
                let core = (try? JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: (root as NSString).appendingPathComponent("config.json"))))) as? [String: Any]
                cachedMeLabel = (core?["me_label"] as? String) ?? "Me"
            }
            return "Me"
        }
        let c = AppConfig.load(from: AppPaths.config)
        let root = c.effectiveAppRoot(appSupport: AppPaths.support.path)
        let core = (try? JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: (root as NSString).appendingPathComponent("config.json"))))) as? [String: Any]
        let label = (core?["me_label"] as? String) ?? "Me"
        cachedMeLabel = label
        return label
    }

    /// The registered project or workspace whose folder holds this transcript. PB-122-int-C: a call of an M2 or M3
    /// project lives in `<support>/workspace/<projectID>/live/...`; that folder belongs to its project too (string
    /// compares only, the call page asks from its body).
    static func project(of file: String) -> (project: Project?, workspace: Workspace?) {
        let reg = ProjectRegistryStore.shared.registry
        let dir = (CallLayout.liveFolder(of: file) as NSString).deletingLastPathComponent
        return (WorkspaceService.project(ofDir: dir, projects: reg.projects, support: AppPaths.support.path), reg.workspaces.first { $0.root == dir })
    }
}

/// One transcript line: "[10:00:24] Other [S2] (en): text".
struct TranscriptLine: Identifiable, Hashable {
    var id: Int
    var t: String
    var who: String
    var text: String
    var me: Bool

    static func read(_ file: String, me: String) -> [TranscriptLine] {
        guard let s = try? String(contentsOfFile: file, encoding: .utf8) else { return [] }
        let rx = try! NSRegularExpression(pattern: "^\\[(\\d\\d:\\d\\d:\\d\\d)\\]\\s+(.+?)(?:\\s+\\[(S\\d+)\\])?\\s+\\((yue|haw|\\w{2})\\):\\s?(.*)$")
        var out: [TranscriptLine] = []
        for ln in s.split(separator: "\n", omittingEmptySubsequences: true) {
            let l = String(ln)
            guard let m = rx.firstMatch(in: l, range: NSRange(l.startIndex..., in: l)) else { continue }
            func g(_ i: Int) -> String { Range(m.range(at: i), in: l).map { String(l[$0]) } ?? "" }
            let label = g(2).trimmingCharacters(in: .whitespaces)
            out.append(TranscriptLine(id: out.count, t: g(1), who: label + (g(3).isEmpty ? "" : " " + g(3)), text: g(5), me: label == me))
        }
        return out
    }
}

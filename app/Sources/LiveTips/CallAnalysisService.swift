import Foundation
import LiveTipsCore

/// PB-15 A7 (spec docs/specs/PB-15-call-analysis-presets.md, 5.1, 5.4, Decision 6 (a)): the call analysis job of the
/// app. The call joins the queue at the moment the after-call notes start (CallEngine, call end); the run starts after
/// the after-call jobs had their turn and never while a call is on, so it never blocks or delays the notes. All the
/// rules are in LiveTipsCore CallAnalysisJob (CoreChecks callAnalysisJobPB15): this file only gathers what the job
/// needs (the transcript, the preset resolved by A5, the route plan of A6, the month's spend) and sends each request
/// on one pinned route through livetips_m0.call_analysis --ask. The call page (A8) reads the runs file and `last`.
@MainActor
final class CallAnalysisService: ObservableObject {
    static let shared = CallAnalysisService()
    /// The after-call jobs (notes, follow-up, Notion tasks at 40 s) go first, as for the tip judge.
    static let delayAfterCall = 60.0
    /// A call is on: try again later.
    static let delayWhileCall = 120.0
    /// Posted with the call file as object when a run ended (written or not).
    static let finished = Notification.Name("pacenote.callAnalysisFinished")

    private struct Job: Equatable {
        var file: String, trigger: CallAnalysisRoute.Trigger, preset: String?
        /// The call's own AI permission as the call end knew it (nil: not known there).
        var apiAllowed: Bool?
        /// The whole of a continued call, after its rebuild (PB-130).
        var wholeCall = false
    }
    private var queue: [Job] = []
    private var running = false
    /// The call whose run is in progress (A8: "Analyzing the call on your AI..." on its page).
    @Published private(set) var runningFile: String?
    /// The last outcome per call file in this session (a failed run writes no file; A8 shows it).
    @Published private(set) var last: [String: CallAnalysisJob.Result] = [:]
    /// A9: the calls with a run queued or in progress; their page's menu and delete wait (a second click would be a
    /// second paid request, a delete mid-run would see its file written again).
    @Published private(set) var pending: Set<String> = []
    /// A9: the calls whose last outcome in `last` came from "Analyse again with..." (its skips are not silent).
    @Published private(set) var lastRerun: Set<String> = []

    func busy(_ file: String) -> Bool { pending.contains(file) || runningFile == file }

    /// After the call (automatic run): `analysis.auto` and the other rules are checked by the job itself. `apiAllowed`:
    /// the call's own project permission as the call end knew it; false there or in the registry keeps the call local.
    /// `wholeCall`: the whole of a continued call after its rebuild, analyzed again although its first part has a run.
    func afterCall(file: String, apiAllowed: Bool?, wholeCall: Bool = false) {
        enqueue(Job(file: file, trigger: .auto, preset: nil, apiAllowed: apiAllowed, wholeCall: wholeCall), delay: Self.delayAfterCall)
    }

    /// "Analyse again with..." (A9): the same rules, a run is always added.
    func again(file: String, preset: String) {
        enqueue(Job(file: file, trigger: .rerun, preset: preset, apiAllowed: nil), delay: 0)
    }

    /// A9: the call's preset and the person's team presets for the page's "Analyse again with...", by the same helper and
    /// the same inputs as `runJob`, so the menu's "For me only" is what the run stores.
    func resolution(_ file: String) -> (resolved: CallAnalysisRuns.Resolved, teamPresets: [String]) {
        let st = CallSyncService.shared.cachedState(for: file) ?? CallSync.State()
        return CallAnalysisTeamType.forCall(project: PyTool.project(of: file).project, me: PacenoteAccount.shared.analysisMe,
                                            stored: st.orgID, onServer: !st.callID.isEmpty, rules: callAnalysisRules)
    }

    /// A9 (7.3): delete the call's analysis on this Mac (every run; the server copy is A15). Not while a run of this
    /// call is queued or in progress. The page reloads through `finished`.
    func delete(file: String) {
        guard !busy(file) else { return }
        pending.insert(file)
        BackgroundIO.saveQueue.async {
            let r = Result { try CallAnalysisRuns.delete(transcript: file) }
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    self.pending.remove(file)
                    self.last[file] = nil
                    if case .failure(let e) = r { AppLog.app("call analysis: delete failed \(e) call=\(AppLog.stem(file))") }
                    else { AppLog.app("call analysis: deleted call=\(AppLog.stem(file))") }
                    NotificationCenter.default.post(name: Self.finished, object: file)
                }
            }
        }
    }

    private func enqueue(_ job: Job, delay: Double) {
        guard !job.file.isEmpty, !queue.contains(job) else { return }
        queue.append(job)
        pending.insert(job.file)
        DispatchQueue.main.asyncAfter(deadline: .now() + delay) { [weak self] in self?.pump() }
    }

    func pump() {
        guard !running, !queue.isEmpty else { return }
        if CallEngine.shared.isRunning {
            DispatchQueue.main.asyncAfter(deadline: .now() + Self.delayWhileCall) { [weak self] in self?.pump() }
            return
        }
        let job = queue.removeFirst()
        running = true
        runningFile = job.file
        // in-memory values only on the main thread; files are read off it
        let c = AppConfigStore.shared.config
        let me = PacenoteAccount.shared.analysisMe      // A13: offline, the last /v1/me
        let st = CallSyncService.shared.cachedState(for: job.file) ?? CallSync.State()
        let project = PyTool.project(of: job.file).project
        let connected = AIRoute.connected()
        DispatchQueue.global(qos: .utility).async {
            let (r, facts) = Self.runJob(job.file, trigger: job.trigger, preset: job.preset, config: c, me: me, stored: st.orgID,
                                onServer: !st.callID.isEmpty, project: project, connected: connected,
                                apiAllowed: CallAnalysisJob.apiAllowed(call: job.apiAllowed, project: project?.apiAllowed), wholeCall: job.wholeCall)
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    self.last[job.file] = r
                    if job.trigger == .rerun { self.lastRerun.insert(job.file) } else { self.lastRerun.remove(job.file) }
                    self.running = false
                    self.runningFile = nil
                    if !self.queue.contains(where: { $0.file == job.file }) { self.pending.remove(job.file) }
                    AppLog.app("call analysis: \(job.trigger.rawValue) \(r.code) \(facts) call=\(AppLog.stem(job.file))")
                    NotificationCenter.default.post(name: Self.finished, object: job.file)
                    self.pump()
                }
            }
        }
    }

    // MARK: off the main thread

    nonisolated static func runJob(_ file: String, trigger: CallAnalysisRoute.Trigger, preset chosen: String?, config c: AppConfig,
                                   me: PacenoteServer.Me?, stored: String, onServer: Bool, project: Project?,
                                   connected: Set<String>, apiAllowed: Bool?, wholeCall: Bool) -> (CallAnalysisJob.Result, String) {
        guard let md = try? String(contentsOfFile: file, encoding: .utf8) else { return (.failed(code: "no_transcript", why: ""), "") }
        let rules = CallAnalysisPresets.parse(rulesText())
        let speakers = FileManager.default.contents(atPath: CallLayout.sidecar(of: file, ".speakers.json"))
            .flatMap { (try? JSONSerialization.jsonObject(with: $0)) as? [String: Any] }
        let tr = CallAnalysisJob.Transcript.parse(md: md, me: PyTool.meLabel, speakers: speakers)
        let facts = tr.logFacts       // PB-336: the measured minutes and own lines with the limits, in every log line
        let (resolved, teamPresets) = CallAnalysisTeamType.forCall(project: project, me: me, stored: stored, onServer: onServer, rules: rules)
        guard let preset = rules.preset(chosen ?? resolved.preset) else { return (.failed(code: "no_preset", why: chosen ?? resolved.preset), facts) }
        // A6: the project's AI permission first, a rejected key is not an AI to use
        let usable = AIKeyRejected.usable(connected, rejected: AIRoute.rejected())
        let plan = CallAnalysisRoute.plan(trigger: trigger, after: c.ai.route("after"), chain: c.ai.chain, connected: usable,
                                          auto: c.ai.autoSwitch, apiAllowed: apiAllowed)
        let method = preset.methodCriteria ? methodCriteria(file: file, preset: preset, lang: tr.lang, config: c) : (key: "", criteria: [])
        let spendPath = (stateDir as NSString).appendingPathComponent(CallAnalysisJob.Spend.file)
        let spend = CallAnalysisJob.Spend(json: FileManager.default.contents(atPath: spendPath))
        let input = CallAnalysisJob.Input(
            trigger: trigger, autoOn: CallAnalysisJob.autoOn(setting: c.analysisAuto, me: me),
            transcriptPath: file, transcript: tr, preset: preset, resolved: resolved, teamPresets: teamPresets,
            methodKey: method.key, method: method.criteria, wholeCall: wholeCall,
            plan: plan, roles: roles(file: file, lang: tr.lang), spend: spend)
        let result = CallAnalysisJob.run(input, ask: { route, prompt in ask(route: route, prompt: prompt, file: file, config: c) },
                                         spent: { s in try? s.json.write(to: URL(fileURLWithPath: spendPath), options: .atomic) })
        return (result, facts)
    }

    nonisolated static var stateDir: String { (AIRoute.statePath as NSString).deletingLastPathComponent }

    /// rules/call-analysis.yaml inside the app (engine/rules), else the repository's copy when run from the build folder.
    nonisolated static func rulesText() -> String {
        let bundled = ((Bundle.main.resourcePath ?? "") as NSString).appendingPathComponent("engine/rules/call-analysis.yaml")
        let repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().appendingPathComponent("rules/call-analysis.yaml").path
        for p in [bundled, repo] { if let t = try? String(contentsOfFile: p, encoding: .utf8) { return t } }
        return ""
    }

    /// The other people of the call by name -> a role in the call's language (A3: a name in `better` that the transcript
    /// does not contain is replaced by it).
    nonisolated static func roles(file: String, lang: String) -> [String: String] {
        let role = lang == "uk" ? "співрозмовник" : "the other person"
        return Dictionary(AfterCall.peopleOffMain(file).map { ($0, role) }, uniquingKeysWith: { a, _ in a })
    }

    /// The Sales method's criteria (rules/sales.yaml through the engine, as the method picker reads them): the call's
    /// method from <stem>.sales.json, else the preset's method_default. Empty when the engine does not answer: the job
    /// then makes no Sales run (no_method_criteria).
    nonisolated static func methodCriteria(file: String, preset: CallAnalysisPresets.Preset, lang: String,
                                           config c: AppConfig) -> (key: String, criteria: [CallAnalysisJob.MethodCriterion]) {
        let sales = FileManager.default.contents(atPath: CallLayout.sidecar(of: file, ".sales.json"))
            .flatMap { (try? JSONSerialization.jsonObject(with: $0)) as? [String: Any] }
        let key = ((sales?["method"] as? String) ?? "").isEmpty ? preset.methodDefault : (sales?["method"] as? String ?? "")
        guard let o = python(["-m", "livetips_m0.sales", "--methods", "--lang", lang == "uk" ? "uk" : "en"], env: nil, config: c),
              let ms = o["methods"] as? [[String: Any]], let m = ms.first(where: { ($0["key"] as? String) == key }) else { return (key, []) }
        return (key, ((m["criteria"] as? [[String: Any]]) ?? []).map {
            CallAnalysisJob.MethodCriterion(key: ($0["key"] as? String) ?? "", name: ($0["name"] as? String) ?? "", explain: ($0["explain"] as? String) ?? "")
        })
    }

    /// One request on `route` only: the After the call environment pinned to that route (no switch of the engine's own,
    /// no fallback), so the route plan of A6 is the only switching.
    nonisolated static func ask(route: String, prompt: CallAnalysisJob.Prompt, file: String, config c: AppConfig) -> CallAnalysisJob.Answer {
        let tmp = (NSTemporaryDirectory() as NSString).appendingPathComponent("pacenote-analysis-\(UUID().uuidString).json")
        guard let d = try? JSONSerialization.data(withJSONObject: ["system": prompt.system, "user": prompt.user]),
              FileManager.default.createFile(atPath: tmp, contents: d, attributes: [.posixPermissions: 0o600]) else {
            return .failed("prompt not written")
        }
        defer { try? FileManager.default.removeItem(atPath: tmp) }
        var env = QualityJudge.pinEnv(AIRoute.env(job: "after", config: c), route: route, openaiModel: c.ai.openaiAfter, geminiModel: c.ai.geminiAfter)
        env["LT_AI_STAGE"] = CallAnalysisRoute.job
        env["LT_CALL"] = CallTag.of(file)        // the call's tag in the spend ledger (a hash, never the name)
        let o = python(["-m", "livetips_m0.call_analysis", "--ask", "--prompt", tmp, "--model", CallAnalysisJob.model,
                        "--max-tokens", String(CallAnalysisJob.maxOutputTokens)], env: env, config: c)
        guard let o else { return .failed("no answer from the engine") }
        return .classify(route: route, ok: (o["ok"] as? Bool) == true, text: (o["text"] as? String) ?? "",
                         model: (o["model"] as? String) ?? "", usd: (o["usd"] as? NSNumber)?.doubleValue, error: (o["error"] as? String) ?? "")
    }

    /// Runs the engine's Python and returns the last JSON line it printed (nil when it did not run or printed none).
    nonisolated static func python(_ args: [String], env: [String: String]?, config c: AppConfig) -> [String: Any]? {
        guard !c.engine.sidecarPython.isEmpty, !c.engine.sidecarDir.isEmpty else { return nil }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: c.engine.sidecarPython)
        p.arguments = args
        p.currentDirectoryURL = URL(fileURLWithPath: c.engine.sidecarDir)
        p.qualityOfService = .utility
        var e = env ?? ProcessInfo.processInfo.environment
        e["PYTHONDONTWRITEBYTECODE"] = "1"
        p.environment = e
        let out = Pipe()
        p.standardOutput = out
        p.standardError = FileHandle.nullDevice
        do { try p.run() } catch { return nil }
        let data = out.fileHandleForReading.readDataToEndOfFile()      // read while it runs: a long answer never blocks it
        p.waitUntilExit()
        let line = (String(data: data, encoding: .utf8) ?? "").split(separator: "\n").last { $0.hasPrefix("{") }.map(String.init) ?? ""
        return (try? JSONSerialization.jsonObject(with: Data(line.utf8))) as? [String: Any]
    }
}

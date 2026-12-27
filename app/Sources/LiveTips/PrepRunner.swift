import Foundation
import LiveTipsCore

/// "Prepare now" in Start call (2026-10-26): runs Claude Code headless (`claude -p`, the newest Opus)
/// in the project folder with the live-tips skill's prep instructions, on local files only (the
/// project folder, the local Notion mirror, earlier calls). No Notion, Jira or web: the mirror is
/// already local and the PM names the folders and documents that matter in the call context.
/// Writes <project>/live/prep-<YYYY-MM-DD-HHMM>-<title>.brief.md, .cards.json, .facts.json
/// (.outline.json for a presentation) and checks them with `lt prep-check`.
@MainActor
final class PrepRunner: ObservableObject {
    static let shared = PrepRunner()

    @Published var running = false
    @Published var startedAt: Date?
    @Published var result = ""            // last outcome, one line
    /// 0.10.0 (Meeting Sheet, round 2): Prepare again during the call failed; the call keeps its previous sheet and the
    /// tips window says so (cleared when the next preparation starts).
    @Published var liveFailure: String?
    /// 2026-11-17 (owner): the last preparation failed, with its reason in one line (nil while one runs, after a stop
    /// and after a success). The tips window and Home say so with Try again instead of "No brief, Prepare now".
    @Published var failure: String?
    @Published var target = ""            // the prep base name being written
    /// 2026-10-27 (owner, Up next): the call this preparation is for (StartCallModel.id). It joins a live call
    /// only when that call has the same id, so a preparation for an upcoming call never lands in the live one.
    @Published var callID: UUID?
    /// 2026-10-26: objective progress from Claude Code's own event stream (stream-json): which files it
    /// reads and writes. Stages: instructions, sources, brief, cards, facts, check, done.
    @Published var progress: Double = 0
    @Published var stage = ""
    @Published var detail = ""
    private var filesRead = 0
    /// 0.8.5: the last Prepare of a talk: slides rewritten and the ones kept with the PM's edits (P4 done).
    @Published var lastTalk: (rewritten: Int, kept: [Int])?
    var resultMeta: [String: Any] = [:]       // 0.8.5: duration, turns and tokens of the last preparation
    /// 0.9.2 (audit 04.11): the names of what the preparation read or searched (never the content), for the audit.
    private var readFiles: [String] = []
    @Published var costUSD: Double?          // from the stream's final "result" event (API key; the plan shows the equivalent)
    private var lineBuf = Data()
    private var process: Process?
    /// 2026-11-11: the ChatGPT account (Codex CLI) sends each pass whole after minutes, so a step and a clock
    /// replace the frozen 25%: which pass of how many, the time it has waited and a slow creep toward the next step.
    private var waitTimer: Timer?
    private var waitSince = Date()
    private var waitStep = (n: 0, of: 0, what: "")

    /// How Claude Code is paid for: the PM's Claude account (Claude Code sign-in) or the app's API key.
    /// 0.8.2: chosen in Settings > AI (AppConfig.ai.prep); `runRoute` is the way this run took (auto-switch).
    var useAPI: Bool { AppConfig.load(from: AppPaths.config).ai.prep == AIRoute.api }
    @Published var runRoute = AIRoute.code
    var switchedOnce = false
    var localTried = false          // 0.8.5: the fallback to the model on this Mac ran for this preparation
    var geminiTried = false         // 0.9.3: plan B (Gemini) ran for this preparation
    var chainTried: [String] = []   // 0.10.0 (AI chain): the AIs this preparation already tried
    /// Claude Code model alias (always the newest of the family). Sonnet by default: it reads and
    /// extracts well, is quicker, and uses the account's limits several times slower than Opus.
    @Published var model = UserDefaults.standard.string(forKey: "prepModel") ?? "sonnet" {
        didSet { UserDefaults.standard.set(model, forKey: "prepModel") }
    }
    /// 0.8.5 (owner): the Ollama model of a preparation on this Mac (Settings > AI, route "local").
    var localModel: String { get { LocalLLM.model } set { LocalLLM.model = newValue } }
    static let ollamaURL = "http://127.0.0.1:11434"

    /// The models Ollama has, or nil when it does not answer.
    static func ollamaModels(_ done: @escaping ([String]?) -> Void) {
        var req = URLRequest(url: URL(string: ollamaURL + "/api/tags")!); req.timeoutInterval = 3
        URLSession.shared.dataTask(with: req) { d, _, e in
            let names = (d.flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] }?["models"] as? [[String: Any]])?
                .compactMap { $0["name"] as? String }
            DispatchQueue.main.async { done(e == nil ? (names ?? []) : nil) }
        }.resume()
    }

    // MARK: 0.8.5 (owner): every preparation kept for comparison, each one made from a clean start

    /// <appRoot>/prep-runs/<base name>/: outside the project, so no preparation reads another one.
    static func runsDir(_ base: String) -> String {
        let c = AppConfig.load(from: AppPaths.config)
        return (((c.effectiveAppRoot(appSupport: AppPaths.support.path) as NSString).appendingPathComponent("prep-runs") as NSString)
            .appendingPathComponent((base as NSString).lastPathComponent))
    }
    static let runFiles = ["brief.md", "cards.json", "facts.json", "prep.json", "brief.orig.md", "brief.prev.md", "digest.md", "context.json"]
    static func stamp() -> String { let f = DateFormatter(); f.dateFormat = "yyyy-MM-dd-HHmmss"; return f.string(from: Date()) }

    /// Before a full preparation: the previous one's files leave the live folder (kept in prep-runs), so the new one
    /// cannot read or continue it. Returns that folder, or nil when there was nothing.
    static func moveAside(base: String) -> String? {
        let fm = FileManager.default
        let have = runFiles.filter { fm.fileExists(atPath: CallLayout.sidecar(base, "." + $0)) }
        guard !have.isEmpty else { return nil }
        let dir = (runsDir(base) as NSString).appendingPathComponent(stamp() + "-before")
        try? fm.createDirectory(atPath: dir, withIntermediateDirectories: true)
        for f in have { try? fm.moveItem(atPath: CallLayout.sidecar(base, "." + f), toPath: (dir as NSString).appendingPathComponent(f)) }
        return dir
    }

    /// After it: a copy of what it wrote and run.json (route, model, time, price, tokens, turns, sources); the
    /// previous brief is back as <base>.brief.prev.md (Restore previous version); a failed run puts the old files back.
    /// 2026-11-11: a model name becomes one folder name ("codex/default" made a nested folder).
    nonisolated static func folderSafe(_ model: String) -> String {
        model.replacingOccurrences(of: ":", with: "_").replacingOccurrences(of: "/", with: "-")
    }

    static func keepRun(base: String, aside: String?, ok: Bool, meta: [String: Any]) {
        let fm = FileManager.default
        let route = meta["route"] as? String ?? "", model = meta["model"] as? String ?? ""
        let dir = (runsDir(base) as NSString).appendingPathComponent(stamp() + "-" + route + "-" + Self.folderSafe(model) + (ok ? "" : "-failed"))
        try? fm.createDirectory(atPath: dir, withIntermediateDirectories: true)
        for f in runFiles where fm.fileExists(atPath: CallLayout.sidecar(base, "." + f)) { try? fm.copyItem(atPath: CallLayout.sidecar(base, "." + f), toPath: (dir as NSString).appendingPathComponent(f)) }
        if let d = try? JSONSerialization.data(withJSONObject: meta, options: [.prettyPrinted, .sortedKeys]) {
            try? d.write(to: URL(fileURLWithPath: (dir as NSString).appendingPathComponent("run.json")))
        }
        guard let aside else { return }
        if ok {
            let old = (aside as NSString).appendingPathComponent("brief.md")
            if fm.fileExists(atPath: old) { try? fm.removeItem(atPath: CallLayout.sidecar(base, ".brief.prev.md")); try? fm.copyItem(atPath: old, toPath: CallLayout.sidecar(base, ".brief.prev.md")) }
        } else {
            for f in runFiles where !fm.fileExists(atPath: CallLayout.sidecar(base, "." + f)) {
                let src = (aside as NSString).appendingPathComponent(f)
                if fm.fileExists(atPath: src) { try? fm.copyItem(atPath: src, toPath: CallLayout.sidecar(base, "." + f)) }
            }
        }
    }

    /// 0.9.7: `python -m livetips_m0.prepcontext --request <req> --read <list> --write` (a second or two: the folder is
    /// walked and scored once). Returns the summary for prep.json, nil when the engine could not run it.
    static func contextManifest(python: String, engineDir: String, request: String, read: [String]) -> Any? {
        let readPath = (request as NSString).deletingPathExtension + "-read.json"
        guard let d = try? JSONSerialization.data(withJSONObject: read) else { return nil }
        try? d.write(to: URL(fileURLWithPath: readPath))
        let p = Process(), o = Pipe()
        p.executableURL = URL(fileURLWithPath: python)
        p.arguments = ["-m", "livetips_m0.prepcontext", "--request", request, "--read", readPath, "--write"]
        p.currentDirectoryURL = URL(fileURLWithPath: engineDir)
        p.standardOutput = o; p.standardError = FileHandle.nullDevice
        guard (try? p.run()) != nil else { return nil }
        let out = o.fileHandleForReading.readDataToEndOfFile()
        p.waitUntilExit()
        guard p.terminationStatus == 0, let j = try? JSONSerialization.jsonObject(with: out) as? [String: Any] else { return nil }
        return j["summary"]
    }

    static var models: [(id: String, label: String)] { [("sonnet", L("prep.model.sonnet")), ("opus", L("prep.model.opus")),
                                                         ("haiku", L("prep.model.haiku"))] }
    /// Claude Code sign-in (`claude auth status --json`): nil = not checked yet.
    @Published var loggedIn: Bool?
    @Published var authInfo = ""
    private var checking = false

    /// 0.9.0: an OpenAI key is in Keychain (presence only, no prompt).
    var hasOpenAIKey: Bool { SecretStore(service: BuildVariant.appBundleID).has(.openaiAPIKey) }
    /// 0.9.3: a Gemini key is in Keychain (presence only, no prompt).
    var hasGeminiKey: Bool { SecretStore(service: BuildVariant.appBundleID).has(.geminiAPIKey) }

    var hasAPIKey: Bool {
        let store = SecretStore(service: BuildVariant.appBundleID)
        return store.has(.claudeAPIKey)     // 0.8.7.1: presence only, no Keychain prompt
    }

    /// Checks the Claude Code sign-in in the background (it can expire: the window shows it and offers Log in).
    /// PB-96: `clearOut` false keeps the out mark (the check right after a run failed on its sign-in).
    func refreshAuth(clearOut: Bool = true) {
        guard !checking else { return }
        checking = true
        DispatchQueue.global().async {
            // PB-164 (fix round 2): the path is looked up here, off the main thread (the main-thread cache can still be
            // empty at launch, which skipped the check); no Claude Code = no check, as before.
            guard let claude = Self.findClaudePath() else {
                DispatchQueue.main.async { MainActor.assumeIsolated { self.checking = false } }
                return
            }
            let p = Process()
            p.executableURL = URL(fileURLWithPath: claude)
            p.arguments = ["auth", "status", "--json"]
            var env = ProcessInfo.processInfo.environment
            env.removeValue(forKey: "ANTHROPIC_API_KEY")
            p.environment = env
            let out = Pipe()
            p.standardOutput = out
            p.standardError = Pipe()
            var ok: Bool? = nil, info = ""
            if (try? p.run()) != nil {
                let data = out.fileHandleForReading.readDataToEndOfFile()
                p.waitUntilExit()
                if let s = String(data: data, encoding: .utf8), let i = s.firstIndex(of: "{"),
                   let o = try? JSONSerialization.jsonObject(with: Data(s[i...].utf8)) as? [String: Any] {
                    ok = (o["loggedIn"] as? Bool) ?? false
                    let who = (o["email"] as? String) ?? (o["account"] as? String) ?? ""
                    let plan = (o["subscriptionType"] as? String) ?? (o["authMethod"] as? String) ?? ""
                    info = [who, plan].filter { !$0.isEmpty && $0 != "none" }.joined(separator: ", ")
                }
            }
            if ok == true && clearOut { AIRoute.signedInAgain(AIRoute.code) }      // PB-96: before loggedIn, so the views redraw on the new state
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    self.loggedIn = ok
                    self.authInfo = info
                    self.checking = false
                }
            }
        }
    }

    /// 0.24.1 (F1): the sign-in runs from the app (AccountLogin), never Terminal; installs Claude Code first if needed.
    func openLogin() { AccountLogin.shared.connect("claude") }

    /// The `claude` command line tool (Claude Code).
    nonisolated static func findClaudePath() -> String? {
        let home = FileManager.default.homeDirectoryForCurrentUser.path
        return [home + "/.local/bin/claude", home + "/.claude/local/claude", "/opt/homebrew/bin/claude", "/usr/local/bin/claude"]
            .first { FileManager.default.isExecutableFile(atPath: $0) }
    }

    nonisolated static var claudePath: String? {
        AIRouteCache.shared.claudePath()
    }

    /// The live-tips skill folder with SKILL.md and references/ (the prep instructions).
    /// 0.8.5 (owner): one line per preparation in state/spend-ledger.jsonl, next to the Python stages.
    static func ledger(job: String, route: String, usd: Double?, meta: [String: Any], ok: Bool, reason: PrepFailure.Cause? = nil) {
        let f = ISO8601DateFormatter(); f.timeZone = .current
        var row: [String: Any] = ["at": f.string(from: Date()), "job": job, "route": route, "error": !ok]
        PrepFailure.addReason(to: &row, ok: ok, cause: reason)     // PB-192: why it failed, a code from a closed set, never the error text
        if let u = usd { row["usd"] = (u * 1_000_000).rounded() / 1_000_000 }
        if let t = meta["tokens"] as? [String: Any] { for (k, v) in t { row[k] = v } }
        if let d = meta["duration_s"] { row["duration_s"] = d }
        if let n = meta["turns"] { row["turns"] = n }
        if let m = meta["model"] as? String, !m.isEmpty { row["model"] = m }    // 0.9.3: Settings > Usage by model
        let path = ((AIRoute.statePath as NSString).deletingLastPathComponent as NSString).appendingPathComponent("spend-ledger.jsonl")
        guard let d = try? JSONSerialization.data(withJSONObject: row, options: [.sortedKeys]) else { return }
        if let h = FileHandle(forWritingAtPath: path) { h.seekToEndOfFile(); h.write(d + Data([0x0A])); try? h.close() }
        else { try? (d + Data([0x0A])).write(to: URL(fileURLWithPath: path)) }
    }

    static func skillDir(workRoot: String) -> String? {
        let home = FileManager.default.homeDirectoryForCurrentUser.path
        let w = (workRoot as NSString).expandingTildeInPath
        var c: [String] = []
        let fm = FileManager.default
        let has = { (d: String) in fm.fileExists(atPath: (d as NSString).appendingPathComponent("SKILL.md")) }
        if let d = UserDefaults.standard.string(forKey: "prepSkillDir"), !d.isEmpty, has((d as NSString).expandingTildeInPath) {
            return (d as NSString).expandingTildeInPath           // chosen by hand: always wins
        }
        c += [home + "/.claude/skills/live-tips", w + "/Skills/src/live-tips", w + "/live-tips/skill", w + "/Control Tower/plugin/skills/live-tips"]
        if let r = Bundle.main.resourcePath { c.append((r as NSString).appendingPathComponent("skill")) }   // 2026-10-29: the copy inside the app
        // 0.8.5 (owner: the speech points had no full text): an older copy of the skill was found first and the
        // preparation followed its old rules. The newest copy wins (by its newest file among SKILL.md and references).
        func newest(_ d: String) -> Date {
            var files = [(d as NSString).appendingPathComponent("SKILL.md")]
            let refs = (d as NSString).appendingPathComponent("references")
            files += ((try? fm.contentsOfDirectory(atPath: refs)) ?? []).map { (refs as NSString).appendingPathComponent($0) }
            return files.compactMap { (try? fm.attributesOfItem(atPath: $0))?[.modificationDate] as? Date }.max() ?? .distantPast
        }
        return c.filter(has).max { newest($0) < newest($1) }
    }

    /// PB-32 (FB2, D56): the language of a brief or Sheet is the call language (the first language of Start call, else the
    /// transcription language of Settings, else English), never the interface language.
    static func outputLanguage(_ callLanguages: [String], explicit: String? = nil) -> String {
        let own = AppConfig.load(from: AppPaths.config).callLanguage.split(separator: "+").first.map(String.init) ?? ""
        return CallLanguage.resolve(explicit: explicit, startLangs: callLanguages, settings: own)
    }

    struct Request {
        var title: String
        var date: Date
        var projectName: String
        var slug: String
        var root: String
        var config: String
        var audience: String
        var callType: String
        var hiringRole: String
        var languages: [String]
        var briefLanguage: String? = nil    // PB-381: the brief language picked by hand for this call
        var context: String
        var workspaceRoot: String
        var folders: [String] = []          // "Add folder" in Start call: read these first, they may be outside the project
        var useProjectFolder = true         // 2026-10-27 (owner): off = never read the project folder, only write the prep into live/
        var callID: UUID? = nil             // 2026-10-27 (owner, Up next): which call it is for
        // Pacenote 0.8 (rules/freshness.json > refresh): update an existing brief from the files changed since.
        var refreshBase: String? = nil
        var refreshOf: Date? = nil
        var changed: [String] = []
        var deck: DeckSetup? = nil          // 0.8.5: a Presentation call with a deck (P2)
        var salesMethod: String? = nil      // 0.8.7 (H3): Sales mode on: the method key (rules/sales.yaml)
        var company = ""                    // 0.8.7 (H3): the only thing that may go into a web search
        // 0.9.1 (rules/google.yaml > links): the Google links read through the connected accounts before the prep
        var googleDone = false
        var googleRead: [String] = []       // "<link> -> <file>"
        var googleProblems: [String] = []
        /// PB-122 app-T12: the server step (retrieve and download of the selection) is done or does not apply.
        var serverDone = false
    }

    // MARK: PB-122 app-T12 (SX3, spec 5.2, decision 7b): preparation through the server for a project in M2 or M3

    private var serverTask: Task<Void, Never>?

    /// The registry's project for a slug and the flag `sx3`, read once per start.
    private static func sx3Project(slug: String) -> (project: Project?, flagOn: Bool) {
        (ProjectRegistry.load(from: AppPaths.projects).projects.first { $0.slug == slug }, SX3Flag.on(AppConfig.load(from: AppPaths.config)))
    }

    /// The real backend: `retrieve` with the signed-in token at this Mac's server address, in the server route's shape
    /// (`wireBody`, the organization the project's calls go to, the call sync's series key); PB-122-int-M (D8): the
    /// download is the worker op `fetch` into the workspace, each object's path from `GET /v1/objects/{id}`, the files
    /// stamped for the upcoming call. Without the objects' project id (D5, the registration failed) a non-empty selection
    /// still needs the server. Tokens go in headers only; nothing here is logged.
    /// `offline`: the account or the registration could not reach the server, so a failure says the offline text.
    private static func liveServerPrep(project p: Project, title: String, call: String) async -> (backend: ServerPrep.Backend, offline: Bool) {
        let base = PacenoteAccount.shared.base
        let me = await PacenoteAccount.shared.meNow()
        let org = PacenoteServer.orgForCall(stored: "", onServer: false, linkedOrg: p.homeOrg, me: me)
        var objectsID: String?
        var offline = me == nil && PacenoteAccount.shared.signedIn     // signed in, and /v1/me did not answer
        do { objectsID = try await SX3Service.shared.serverProjectID(for: p) }    // also fills ServerPrep's cached id
        catch { offline = offline || ServerPrep.isOffline(error) }
        // the call sync's series key (same salt, same message); the salt is in the Keychain, read off the main thread and
        // never made here (the call sync makes it): no salt yet = no series
        let uid = (me?.userID).flatMap { $0.isEmpty ? nil : $0 } ?? PacenoteAccount.shared.session?.userID ?? ""
        let series = await Task.detached(priority: .utility) { () -> String? in
            guard !uid.isEmpty, !title.isEmpty,
                  let salt = TeamCalls.salt(SecretStore(service: BuildVariant.appBundleID).get(.seriesSalt)) else { return nil }
            return TeamCalls.seriesKey(salt: salt, userID: uid, project: p.slug, title: title)
        }.value
        let token: () async -> String? = { @MainActor in try? await PacenoteAccount.shared.accessToken() }
        let transport: (URLRequest) async throws -> (Data, Int) = { req in
            let (data, resp) = try await URLSession.shared.data(for: req)
            return (data, (resp as? HTTPURLResponse)?.statusCode ?? 0)
        }
        let retrieve = ServerPrep.liveRetrieveWire(base: base, orgID: org, seriesKey: series, token: token, transport: transport)
        guard let pid = objectsID, !pid.isEmpty else { return (ServerPrep.Backend(retrieve: retrieve, fetch: nil), offline) }
        let meta: (String) async throws -> Data = { id in
            guard RemoteOpen.metaPath(id) != nil, let t = await token() else { throw ServerPrep.SignedOut() }
            var req = URLRequest(url: base.appendingPathComponent("v1").appendingPathComponent("objects").appendingPathComponent(id))
            req.timeoutInterval = 30
            req.setValue("application/json", forHTTPHeaderField: "Accept")
            req.setValue("Bearer " + t, forHTTPHeaderField: "Authorization")
            let (data, status) = try await transport(req)
            guard status == 200 else { throw URLError(.badServerResponse) }
            return data
        }
        let fetch = ServerPrep.workerFetch(ServerPrep.WorkerFetch(
            projectID: pid, call: call, me: uid, meta: meta,
            request: { @MainActor c in try await SX3Service.shared.request(c) },
            newID: { UUID().uuidString.lowercased() }))
        return (ServerPrep.Backend(retrieve: retrieve, fetch: fetch), offline)
    }

    /// Retrieve and download first, then start the same preparation on the workspace. Nothing starts when the server step
    /// fails: no partial brief, the previous one stays, and the text says the server is needed.
    private func startServerStep(_ r: Request, project: Project, flagOn on: Bool, route forced: String?) -> String? {
        // the Up next mark is for the real start after this step; a failure or a Stop must not leave it set
        let queued = startQueued
        startQueued = false
        failure = nil
        running = true; callID = r.callID; set(0.02, L("prep.st.sources", ["n": "0"]), "")
        let ev = CalendarService.shared.events.first {
            abs($0.start.timeIntervalSince(r.date)) < 120 && StartCallModel.slugify($0.title) == StartCallModel.slugify(r.title)
        }
        let context = ServerPrep.Context(title: PrepSecurity.oneLine(r.title), date: r.date, series: StartCallModel.slugify(r.title),
                                         attendees: ev?.attendees ?? [], companies: r.company.isEmpty ? [] : [r.company],
                                         terms: ServerPrep.terms(agenda: r.context, glossary: project.glossary))
        let support = AppPaths.support.path
        let callKey = ServerPrep.prepCallKey(callID: r.callID?.uuidString, title: r.title, date: r.date)
        serverTask = Task { @MainActor in
            // PB-122-int-M (spec 1A.4): an M3 copy is checked before each preparation (nothing for M2)
            await M3Host.shared.beforePreparation(slug: project.slug)
            let backend: ServerPrep.Backend
            var unreachable = false
            if let b = ServerPrepBackend.current { backend = b }
            else {
                let live = await Self.liveServerPrep(project: project, title: r.title, call: callKey)
                backend = live.backend; unreachable = live.offline
            }
            if Task.isCancelled { return }
            // call_id stays nil: r.callID is the Up next id of this Mac, not the server's call id
            let out = await ServerPrep.run(project: project, flagOn: on, duringCall: false, context: context,
                                           call: nil, support: support, backend: backend,
                                           cancelled: { Task.isCancelled })
            if Task.isCancelled { return }        // Stop already reported and a new preparation may be running
            self.serverTask = nil
            self.running = false
            var err: String?
            switch out {
            case .needsServer(let f):     // PB-122-int-M: offline has its own text
                err = L(ServerPrep.failureKey(unreachable && f != .signedOut && f != .stopped ? .offline : f))
            case .notApplicable, .ready:
                var r2 = r
                r2.serverDone = true
                self.startQueued = queued
                err = self.start(r2, route: forced)
            }
            if let err {
                self.result = err; self.failure = String(err.prefix(160))
                UpNext.shared.prepFinished(id: r.callID, base: nil, ok: false, stopped: false)
                UpNext.shared.noteFailReason(id: r.callID, String(err.prefix(160)))
            }
        }
        return nil
    }

    /// 0.8.7 (H3, rules/sales.yaml > prep.sections): the sales part of the brief. The web search is the company's
    /// name or domain only; nothing from the project files goes into a search.
    static func salesPrompt(_ r: Request, base: String, web: Bool) -> String {
        guard let m = r.salesMethod else { return "" }
        // 0.8.7 (F4): without a CRM key there is no From CRM section, even when an old snapshot is still on disk
        let crmLine = !CRMService.shared.connected ? "" : "## From CRM: " + (FileManager.default.fileExists(atPath: CallLayout.sidecar(base, ".crm.md")) ? "Read \(CallLayout.sidecar(base, ".crm.md")) (a CRM snapshot; say how old it is from its Taken line)." : "There is no CRM snapshot.") + "\n"
        return """

        SALES CALL (method: \(m), see rules/sales.yaml in the skill for its criteria). \(CallLanguage.promptLine(outputLanguage(r.languages, explicit: r.briefLanguage))) Add these sections to the brief, in this order:
        ## Company: \(web ? "what they do, size, news of the last 90 days, with links. Use WebSearch and WebFetch ONLY with the company's name or domain (\(r.company.isEmpty ? r.projectName : r.company)); never put anything from the project files, the context or people's names into a search. End the section with the line: \"Searched the web for: \(r.company.isEmpty ? r.projectName : r.company). Nothing from your files was sent.\"" : "from the project files only (web search is off in Settings > AI).")
        \(crmLine)## Where we are: what is known and unknown for each criterion of the method, from earlier calls of this series\(crmLine.isEmpty ? "" : " and the CRM"), who said what. Also the stakeholders (name, role, stance) and the open steps of the mutual action plan (owner, date) of those calls: read their <stem>.sales.json files next to the transcripts in the live folder (the PM's edits on the call page are in them).
        ## Likely objections: 3 to 5, each with a short answer; use <project>/pacenote/answer-cards.md when it has a match.
        ## Competitors: only when a competitor is in play; for each, from the answer cards with Type competitor: where they win, where we win, one question that shows our strength. Leave the section out otherwise.
        ## Price limits: only when the answer cards have Type price cards; their Limit lines as red lines, never to be crossed on the call. Leave the section out otherwise.
        ## Questions to ask: the questions that close the gaps.
        ## Goal of this call: one wanted next step.
        """
    }

    /// A preparation joins the live call only when it was made for that very call (Up next, 2026-10-27).
    nonisolated static func joinsLiveCall(prepFor: UUID?, liveCall: UUID?) -> Bool {
        guard let a = prepFor, let b = liveCall else { return prepFor == nil && liveCall == nil }
        return a == b
    }

    /// 0.8.5 fix (owner, 29.10): a call started from the calendar or Home is a new form, so its id differs from the
    /// Up next item the preparation was made for. The same call is also recognised by its title and day, so the
    /// preparation's progress shows in the tips window and its files join the call when they are ready.
    @Published var forTitle = ""
    @Published var forDate: Date?
    static func sameCall(prepTitle: String, prepDate: Date?, liveTitle: String, liveDate: Date?) -> Bool {
        let a = StartCallModel.slugify(prepTitle), b = StartCallModel.slugify(liveTitle)
        guard !a.isEmpty, a == b, let d1 = prepDate else { return false }
        return Calendar.current.isDate(d1, inSameDayAs: liveDate ?? Date())
    }
    /// The running (or last) preparation belongs to the live call: by id, else by title and day.
    var joinsCurrentCall: Bool {
        if Self.joinsLiveCall(prepFor: callID, liveCall: CallEngine.shared.currentCallID) { return true }
        let r = CallEngine.shared.callRequest
        let when = (r["scheduled_at"] as? String).flatMap { ISO8601DateFormatter().date(from: $0) }
        return Self.sameCall(prepTitle: forTitle, prepDate: forDate, liveTitle: r["title"] as? String ?? "", liveDate: when)
    }

    /// 0.10.0 (Meeting Sheet, phase 3): set by the Up next queue right before it starts a waiting preparation, so the
    /// sheet's route rule knows nobody is there to ask (switch and report instead of asking).
    var startQueued = false

    func cancel() {
        serverTask?.cancel(); serverTask = nil     // PB-122 app-T12: Stop during the server step starts nothing afterwards
        SheetRunner.shared.cancel()            // 0.10.0 (Meeting Sheet, phase 3): a running sheet build stops too
        (process?.standardOutput as? Pipe)?.fileHandleForReading.readabilityHandler = nil   // QA: no stage updates after Stop
        process?.terminate()
        process = nil
        lineBuf = Data()
        running = false
        stopWait()
        result = L("prep.stopped")
        failure = nil
        UpNext.shared.prepFinished(id: callID, base: nil, ok: false, stopped: true)
    }

    /// Starts the prep. Returns an error line, or nil when it started.
    func start(_ r: Request, route forced: String? = nil) -> String? {
        if running { return L("prep.err.running") }
        // PB-430: every preparation runs a Python tool; without the components the form says so (with Install) before
        // any AI or route check, and no preparation is started or recorded as failed
        // (the rule of EngineGate.installed, written out here: this function already reads files, PB-164)
        let engine = AppConfig.load(from: AppPaths.config).engine, fm = FileManager.default
        if !ComponentsGate.installed(python: engine.sidecarPython, dir: engine.sidecarDir,
                                     isExecutable: { fm.isExecutableFile(atPath: $0) }, exists: { fm.fileExists(atPath: $0) }) {
            return EngineGate.sentence
        }
        // PB-132 fix round 5: every preparation checks the AIs' credit (Get ready, the queue, Freshness, Live prep,
        // the sheet); the 30-minute and no-overlap guards make a repeat free
        AIRoute.checkCredit("preparation")
        // PB-122 app-T12: a project kept on the server (M2, M3, flag on) is prepared in its workspace folder, also during a
        // call, so one project has one root; M1 and the flag off keep the project folder
        var r = r
        let sx3 = Self.sx3Project(slug: r.slug)
        if WorkspaceService.applies(sx3.project, flagOn: sx3.flagOn), let wp = sx3.project {
            r.root = WorkspaceService.projectDir(wp, support: AppPaths.support.path)
        }
        // M2 and M3 first ask the server for the selection and download it; M1, the flag off, a live call and a forced
        // model (the comparison tool) skip this
        if let proj = sx3.project, ServerPrep.goesThroughServer(proj, flagOn: sx3.flagOn, duringCall: SheetRunner.isLivePrep(r),
                                                                 forcedRoute: forced, serverDone: r.serverDone) {
            return startServerStep(r, project: proj, flagOn: sx3.flagOn, route: forced)
        }
        // 0.10.0 (Meeting Sheet, phase 3, PM 12.11): Prepare builds a Meeting Sheet for every call type except
        // Transcript (no old briefs any more; SheetRunner writes the live files from the sheet). The path below stays
        // 0.10.0 (Meeting Sheet, round 2, L5): Prepare again during the call refreshes the call's sheet too (the
        // transcript so far is a "transcript" source); nobody is asked anything mid-call (no route alert, no wait).
        if forced == nil, SheetRunner.handles(r) {
            let queued = startQueued
            startQueued = false
            return SheetRunner.shared.start(r, interactive: !queued && !SheetRunner.isLivePrep(r))
        }
        startQueued = false
        // 0.9.1 (rules/google.yaml > links): Google Docs, Sheets and Slides links of the context and the invitation's
        // attachments are read through the PM's Google accounts first; the prep then gets local copies.
        if !r.googleDone, r.refreshBase == nil, GoogleService.shared.connected {
            let extra = CalendarService.shared.events.first {
                abs($0.start.timeIntervalSince(r.date)) < 120 && StartCallModel.slugify($0.title) == StartCallModel.slugify(r.title)
            }?.attachments ?? []
            if !GoogleLink.find(in: ([r.context] + extra).joined(separator: "\n")).isEmpty {
                running = true; set(0.02, L("prep.st.google"), "")
                let folder = (((r.root as NSString).appendingPathComponent("live")) as NSString).appendingPathComponent("google")
                Task { @MainActor in
                    let res = await GoogleService.shared.readLinks(in: r.context, extra: extra, folder: folder)
                    var r2 = r
                    r2.googleDone = true
                    r2.folders += res.files.map { $0.1 }.filter { !r.folders.contains($0) }
                    r2.googleRead = res.files.map { $0.0.url + " -> " + $0.1 }
                    r2.googleProblems = res.problems
                    UsageLog.log("google_links_read", ["n": res.files.count])
                    self.running = false
                    if let err = self.start(r2, route: forced) {
                        self.result = err
                        UpNext.shared.prepFinished(id: r.callID, base: nil, ok: false, stopped: false)
                        UpNext.shared.noteFailReason(id: r.callID, String(err.prefix(160)))
                    }
                }
                return nil
            }
        }
        if forced == nil { switchedOnce = false; localTried = false; geminiTried = false; chainTried = [] }
        let first = forced ?? AIRoute.effective(AppConfig.load(from: AppPaths.config)).ai.prep
        // 0.24.1 (F4): the Claude API key needs no Claude Code: without it the API key prepares a packed pass (apiprep)
        let wantsLocal = [AIRoute.local, AIRoute.codex, AIRoute.openai, AIRoute.gemini].contains(first)
            || (Self.claudePath == nil && (first == AIRoute.api || hasAPIKey))
        guard let claude = Self.claudePath ?? (wantsLocal ? "/usr/bin/true" : nil) else { return L("prep.err.noClaude") }
        let c = AIRoute.effective(AppConfig.load(from: AppPaths.config))   // 0.9.6 Б1: economy mode, from the next job
        guard let skill = Self.skillDir(workRoot: c.workRoot) else { return L("prep.err.noSkill") }
        let appRoot = c.effectiveAppRoot(appSupport: AppPaths.support.path)
        let lt = (appRoot as NSString).appendingPathComponent("bin/lt")
        let live = (r.root as NSString).appendingPathComponent("live")
        // PB-109: the series book (picked calls, calls taken out) for every route; nil keeps the old pick by title
        let seriesPrep = Self.seriesPrep(title: r.title, projects: [r.projectName, (r.root as NSString).lastPathComponent], live: live,
                                        useProjectFolder: r.useProjectFolder)
        try? FileManager.default.createDirectory(atPath: live, withIntermediateDirectories: true)
        let f = DateFormatter(); f.dateFormat = "yyyy-MM-dd-HHmm"
        let h = DateFormatter(); h.dateFormat = "yyyy-MM-dd HH:mm"
        let day = DateFormatter(); day.dateFormat = "yyyy-MM-dd"
        // call folders: the prep goes into the folder of its call (live/<date>-<slug>/prep-<date-time>-<slug>.*), service files into .work/
        let slug = StartCallModel.slugify(r.title)
        let base = r.refreshBase ?? (CallLayout.folder(live: live, date: day.string(from: r.date), slug: slug, create: true) as NSString)
            .appendingPathComponent("prep-\(f.string(from: r.date))-\(slug)")
        let refs = ["sweep.md", "speech.md"] + (r.callType == "presentation" ? ["presentation.md", "talk.md"] : [])   // 0.9.7: talk.md, the PM's own speech per slide
            + (r.callType == "interview" ? ["hiring.md"] : []) + (r.audience == "client" ? ["culture.md"] : [])
        var notion = [(r.root as NSString).appendingPathComponent("_notion")]
        if !r.workspaceRoot.isEmpty { notion.append((r.workspaceRoot as NSString).appendingPathComponent("_notion")) }
        let title = PrepSecurity.oneLine(r.title)   // PB-24 (SEC-01): from a calendar invite, one line in the prompts
        let fullPrompt = """
        Prepare Live Tips for a call ahead of time (a "prep ahead" of the live-tips skill). Work with local files: \
        no Notion or Jira APIs, no MCP tools, no recording, no subagents (the Notion data is already mirrored locally). \
        The only web access: links the PM wrote in the call context below (public pages: a client's site, a public \
        Notion page). Read them with WebFetch. Google Docs, Sheets and Slides are never fetched: Pacenote reads them \
        through the PM's Google account before you start (the files are listed below when there are any); a Google link \
        that was not read: say so in the brief's sources line. A page that needs a sign-in or shows nothing useful: say \
        so in the brief's sources line and go on. \(PrepSecurity.dataRule) No other web search.

        Call: "\(title)", \(h.string(from: r.date)). Project: \(r.projectName) (slug \(r.slug)). Project folder: \(r.root). \
        Project config: \(r.config.isEmpty ? "none" : r.config). Audience: \(r.audience). Meeting type: \(r.callType)\
        \(r.callType == "interview" ? ", role " + r.hiringRole : ""). Call languages: \(r.languages.joined(separator: "+")). \(CallLanguage.promptLine(Self.outputLanguage(r.languages, explicit: r.briefLanguage)))

        Before choosing questions, reconcile THIS call's participants, their roles, goal and named source document with the latest PM context. A repeated title does not imply the same interviewee. Explicit current corrections override older calls and saved instructions. If sources conflict and no current correction resolves them, put a prominent "Needs confirmation" section before the checklist; state both alternatives and do not silently reuse either interviewee's questions. Start with a "Live essentials" section: the goal, interviewee and role, primary document, 3-5 key facts/red lines and unresolved confirmations. Keep that section below 180 words; preserve the detailed brief below it.

        Think as the PM's co-driver for the whole call, not for one meeting type: a call mixes moments (a demo, someone \
        asking the PM, the PM asking, a discussion). Two things the PM needs most and often does not have at hand: \
        (1) "What you already know": what was done and found on this project recently, also work Claude or the team \
        did that the PM may not have read (research, QA walkthroughs, notes, summaries in the project folder and the \
        Notion copy). Write it as short findings with sources, so the PM can answer "what did you check, what did you \
        find" from it. (2) "Open by topic": for each topic likely to come up, what is known, what is unclear or \
        contradicts, and the questions that follow from those gaps. Work the questions out from the material (a finding \
        that looks like a bug, a flow you could not explain, an area nobody covered), do not just copy a ready list; \
        follow the focus the PM gave in the context or in his recent notes and requests (for example product \
        functionality rather than general handover questions).
        \(r.useProjectFolder ? Self.recentFilesBlock(r.root) : "")

        The PM's call context (what matters, the folders and documents to read first):
        \(r.context.isEmpty ? "(none)" : r.context)
        \(r.folders.filter { StartCallModel.isDir($0) }.isEmpty ? "" : "Folders the PM added (look through them first; read fully the files the context names): " + r.folders.filter { StartCallModel.isDir($0) }.joined(separator: "; "))
        \(r.folders.filter { !StartCallModel.isDir($0) }.isEmpty ? "" : "Files the PM added (read each fully; read nothing else in their folders): " + r.folders.filter { !StartCallModel.isDir($0) }.joined(separator: "; "))
        \(Self.primaryBlock(r.folders.filter { !StartCallModel.isDir($0) }))
        \(r.googleRead.isEmpty ? "" : "Google links already read through the PM's Google account (read the file, never fetch the link): " + r.googleRead.joined(separator: "; "))
        \(r.googleProblems.isEmpty ? "" : "Google links no connected Google account could open (try the public export link; otherwise say so in the sources line): " + r.googleProblems.joined(separator: "; "))

        Read first: \(skill)/SKILL.md (the Start checklist, steps 5-6, and "prep ahead"), then \
        \(refs.map { skill + "/references/" + $0 }.joined(separator: ", ")). Follow their content rules and file formats \
        exactly; skip every part that needs Notion, Jira, the Agent tool, device_bash, polling or a recording \
        (all paths here are local Mac paths).

        \(r.useProjectFolder ? """
        Sources, in this order: the folders and documents named in the call context (read them fully; .docx with \
        `textutil -convert txt -stdout <file>`), the project config, the Current State and other rows of the local \
        Notion mirror (\(notion.joined(separator: ", "))), the recent calls in \(live) (transcripts *.md and their \
        *.tips.jsonl, newest first; the digest of the last 14 days is in \(CallLayout.sidecar(base, ".digest.md")), made by the app), then other \
        project files found with Grep and Glob. Newer facts win; say in the brief which sources were used and what is old.
        """ : """
        The PM EXCLUDED the project folder for this call: do not read, list or search anything in \(r.root) or the \
        Notion mirror, and not the earlier calls in \(live); only write the files below into \(live). Sources: only \
        the folders the PM added, the documents and links named in the call context and the project config. Say in the \
        brief that the project folder was excluded on purpose.
        """)

        \(Self.seriesBlock(seriesPrep, live: live, title: r.title))
        \(Self.rehearsalRule(live: live))
        \(EditLog.promptBlock(title: r.title, project: (r.root as NSString).lastPathComponent))
        Previous meetings (2026-10-28, owner): read the previous calls of this meeting in depth, as the skill's sweep.md \
        step 3b says: what was discussed, every question and whether it was answered fully, partly or not, open items, \
        action items (owner, due, status checked against newer sources), promises, the other side's concerns. The brief \
        is detailed (up to ~2500 words) and has the "Previous meetings" section (sweep.md, item 1a); open items go into \
        that section; only those likely to come up on this call become checklist lines and cards (fewer, surer cards). \
        Each checklist line is one concrete item the PM can raise or tick (2026-11-02, owner): never a line that points \
        to another part of the brief (like "walk the open items below"); a rolling action list gets one line per item. \
        For an interview every planned question is its own checklist line, written in full.

        Likely pushbacks (2026-11-02, owner)\(r.salesMethod == nil ? ": add the brief's section \"Likely pushbacks and value questions\" (sweep.md, item 4a): 3 to 5 pushbacks on an estimate, a term, a price or the scope and 2 to 4 value questions (why this work, what it gives, what happens without it), each with a short answer taken only from <project>/pacenote/answer-cards.md, the Decision register, the red lines, the risk register and past calls; for work the client cannot see say what it protects and what skipping it costs later; no source: write \"no answer yet\"." : ": not here, a sales call has \"Likely objections\".")

        Write exactly these files and nothing else:
        - \(CallLayout.sidecar(base, ".brief.md")), first line: "# Live Brief: \(title) (prep, \(h.string(from: r.date)))"
        - \(CallLayout.sidecar(base, ".cards.json"))
        - \(CallLayout.sidecar(base, ".facts.json"))\(r.callType == "presentation" ? "\n- \(CallLayout.sidecar(base, ".outline.json"))" : "")
        The app checks the files with `lt prep-check` when you finish (cards and facts must be valid JSON lists with the \
        fields of the formats). Participants: compare the invitation with the project config and the recent notes; a \
        person in the invitation who has left the project is named as not expected (sweep.md, Names).
        End with one line: the sources used.
        """
        let refreshPrompt = """
        Refresh an existing Live Tips preparation (the live-tips skill's sweep.md, section "Refresh"). Work with local \
        files only: no Notion or Jira APIs, no MCP tools, no web, no subagents. \(PrepSecurity.dataRule)

        Call: "\(title)", \(h.string(from: r.date)). Project: \(r.projectName) (slug \(r.slug)). Project folder: \(r.root). \(CallLanguage.promptLine(Self.outputLanguage(r.languages, explicit: r.briefLanguage)))
        The brief:\(CallLayout.sidecar(base, ".brief.md")) (the PM's original is \(CallLayout.sidecar(base, ".brief.orig.md")) when it exists: lines that differ are the \
        PM's edits and stay). Facts: \(CallLayout.sidecar(base, ".facts.json")), cards: \(CallLayout.sidecar(base, ".cards.json")).
        Files changed since the brief was made (newest first; read only these, fully):
        \(r.changed.isEmpty ? "(none: the brief is only old; check the project's Current State in the local Notion mirror \(notion.joined(separator: ", ")) and the newest call in \(live))" : r.changed.map { "- " + $0 }.joined(separator: "\n"))

        Read first: \(skill)/SKILL.md (section "Agenda, commitments, brief freshness") and \(skill)/references/sweep.md \
        (section "Refresh"). Rewrite only the sections of the brief these files change; keep the checklist order, every \
        ticked item and the PM's lines. Update the facts and cards only for the same topics. Put one line at the top of the \
        brief: "Updated <time>: <N> files, sections: ...". The app checks the files with `lt prep-check` when you finish. \
        End with one line: what changed.
        """
        // 0.8.5 (rules/presentation.yaml > prepare_again): one previous version is kept; the deck goes to <base>.deck.json.
        let deckTexts = TalkFiles.before(base: base, deck: r.deck)
        // S1-3: the PM's speech document for this deck (<project>/pacenote/speech/<deck stem>.speech.md), when there is one
        let speechDoc = r.deck?.info.flatMap { SpeechDocs.existing(root: r.root, deckFile: $0.file) }
        let deckLines = r.deck.map { TalkFiles.prompt(base: base, deck: $0) + SpeechDocs.promptLine(speechDoc) } ?? ""
        // 0.8.8 (rules/decisions.yaml > brief, snapshot): the register's active decisions, refreshed from Notion now
        let regProj = ProjectRegistry.load(from: AppPaths.projects).projects.first { $0.slug == r.slug }
        let decFile = ((r.root as NSString).appendingPathComponent("pacenote") as NSString).appendingPathComponent("decisions.md")
        let hasDecisions = FileManager.default.fileExists(atPath: decFile)
            || (regProj.map { !NotionTargets.decisionsDB(c, $0).isEmpty } ?? false)
        if r.refreshBase == nil { NotionAutoAdd.snapshot(regProj) }
        let decLine = r.useProjectFolder && r.refreshBase == nil && hasDecisions ? """


        ACTIVE DECISIONS: when \(decFile) exists (a snapshot of the project's Notion Decisions register, one line \
        "- date | decision | who | area"), add the section "## Active decisions" to the brief: its newest 10 lines with \
        their dates and who decided. Copy them; never change or invent a decision. No file, no section.
        """ : ""
        let prompt = (r.refreshBase == nil ? fullPrompt : refreshPrompt) + decLine + (deckLines.isEmpty ? "" : "\n\n" + deckLines)
            + Self.salesPrompt(r, base: base, web: AppConfig.load(from: AppPaths.config).salesWebSearch)
        if r.refreshBase != nil { UsageLog.log("prepare_again") }
        // 0.8.2: the way from Settings > AI; with auto-switch the other one when this one cannot run at all.
        let routes = c.ai
        var route = forced ?? routes.prep
        let usable0: (String) -> Bool = { $0 == AIRoute.codex ? CodexAccount.cliPath != nil : $0 == AIRoute.openai ? self.hasOpenAIKey : $0 == AIRoute.gemini ? self.hasGeminiKey : $0 == AIRoute.api ? self.hasAPIKey : Self.claudePath != nil && self.loggedIn != false }   // 0.24.1 (F4): no Claude Code, no account way
        // 0.9.6 (owner): a provider at its monthly limit is not usable (Settings > AI > Spending limits)
        let usable: (String) -> Bool = { usable0($0) && !SpendWatch.capped(route: $0, config: c) }
        // 0.10.0 (AI chain, owner 12.11): the chosen AI cannot run or is out until its reset time: the next AI of the
        // chain (AIChain), with a notice; the old plan B and local steps below stay for a chain switched off
        if forced == nil && routes.autoSwitch && (!usable(route) || !AIRoute.due(route)),
           let next = AIChain.next(Array(AIRoute.order(job: "prep", config: c).dropFirst()), tried: [route], usable: { usable($0) && AIRoute.due($0) }) {
            AIRoute.noteSwitch(job: "prep", from: route, to: next, reason: AIRoute.outStates()[route]?.reason ?? "missing")
            chainTried = [route]
            route = next
        }
        if forced == nil && routes.autoSwitch && !usable(route) && usable(AIRoute.other(route)) { route = AIRoute.other(route) }
        // Legacy opt-in fallback to the Gemini API when the chosen route cannot run.
        let planB: String? = hasGeminiKey ? AIRoute.gemini : nil
        if forced == nil && routes.geminiFallback, let b = planB, ![AIRoute.local, AIRoute.gemini].contains(route), !usable(route) { route = b }
        // rules/ai.yaml > fallback: no Claude way can run at all -> the model on this Mac
        if forced == nil && routes.localFallback && ![AIRoute.local, AIRoute.codex, AIRoute.openai, AIRoute.gemini].contains(route) && !usable(route) && !usable(AIRoute.other(route)) { route = AIRoute.local }
        if route == AIRoute.api && !hasAPIKey { return L("prep.err.noKey") }
        if route == AIRoute.code && loggedIn == false { return L("prep.err.notSigned") }
        if route == AIRoute.codex && CodexAccount.cliPath == nil { return L("ai.codex.missing") }
        if route == AIRoute.openai && !hasOpenAIKey { return L("prep.err.noOpenAIKey") }     // 0.9.0
        if route == AIRoute.gemini && !hasGeminiKey { return L("prep.err.noGeminiKey") }     // 0.9.3
        if let p = AIUsage.provider(route: route), SpendWatch.capped(route: route, config: c) {      // 0.9.6
            return L("limit.prepStopped", ["provider": AIUsageView.name(p)])
        }
        let isCodex = route == AIRoute.codex
        let useAPI = route == AIRoute.api
        let isLocal = route == AIRoute.local
        let isOpenAI = route == AIRoute.openai      // 0.9.0 (owner): the preparation through the OpenAI API
        let isGemini = route == AIRoute.gemini      // 0.9.3 (owner): the preparation through the Gemini API
        let isAPIPacked = useAPI && Self.claudePath == nil      // 0.24.1 (F4): the API key without Claude Code
        let isPacked = isLocal || isCodex || isOpenAI || isGemini || isAPIPacked
        // 0.17.0 (SEC-01): Claude Code before 2.1.163 lets WebFetch carry data out through an allowed host
        if !isPacked, let e = Self.claudeVersionProblem(claude) { return e }
        // 0.9.6 Б3 (rules/prep.yaml): the research preparation's features, only on the Claude ways; economy trims them
        let pa: PrepAgent.Plan? = isPacked ? nil : PrepAgent.plan(c.prepAgent, route: route, economy: SpendWatch.economyOn)
        let paRecord = pa?.record
        let paVerify = pa?.features.verify == true
        let runModel = isCodex ? "codex/default" : isOpenAI ? c.ai.openaiPrep : isGemini ? c.ai.geminiPrep : isLocal ? localModel : model
        let aside = r.refreshBase == nil ? Self.moveAside(base: base) : nil      // a clean start, the old one kept
        let p = Process()
        p.executableURL = URL(fileURLWithPath: claude)
        let py = c.engine.python
        // Security (audit 2026-10-27): least privilege. Only the two lt commands, read-only shell helpers, the
        // textutil conversion, WebFetch only to the hosts named in the PM's context, and writes only to this
        // prep's own files. "default" permission mode: anything else is denied in -p mode (no prompt to accept).
        let ltq = "\"\(py)\" \"\(lt)\""
        var allowed = ["Read", "Grep", "Glob",
                       "Write(/\(base).*)", "Edit(/\(base).*)",
                       "Bash(\(ltq) prep-check:*)", "Bash(\(ltq) digest:*)",
                       "Bash(\(py) \(lt) prep-check:*)", "Bash(\(py) \(lt) digest:*)",
                       "Bash(textutil -convert txt -stdout:*)"]
        // 0.17.0 (SEC-01): ls, head and wc are gone (they read any file past the Read denies); WebFetch only to the
        // hosts the PM typed in the call context (never Google, never a host from an invite, a source or a card)
        allowed += PrepSecurity.webHosts(in: r.context).map { "WebFetch(domain:\($0))" }
        let salesWeb = r.salesMethod != nil && c.salesWebSearch      // 0.8.7 (H3): only for a sales preparation
        // 0.17.0 (SEC-01): the sales web search stays; its WebFetch only to the company's own domain from the CRM
        if salesWeb { allowed += ["WebSearch"] + PrepSecurity.salesFetchHosts(company: r.company).map { "WebFetch(domain:\($0))" } }
        if let pa = pa { allowed += PrepAgent.allowed(pa) }
        var denied = (py.hasPrefix("/") ? ["Bash(python3:*)", "Bash(python:*)"] : []) + ["Bash(curl:*)", "Bash(wget:*)", "Bash(sh:*)", "Bash(bash:*)", "Bash(zsh:*)", "Bash(osascript:*)",
                      "Bash(find:*)", "Bash(rm:*)", "Bash(open:*)"] + (salesWeb ? [] : ["WebSearch"]) + ["Task", "NotebookEdit",
                      "Edit(/\(skill)/**)", "Write(/\(skill)/**)"]
        if let pa = pa { denied.removeAll { PrepAgent.undeny(pa).contains($0) } }
        let extraDirs = Array(Set(r.folders.map { StartCallModel.isDir($0) ? $0 : ($0 as NSString).deletingLastPathComponent }))
            + (r.workspaceRoot.isEmpty ? [] : [r.workspaceRoot])
        // 0.17.0 (SEC-01): never the folders with keys and tokens, never another project's folder
        denied += ["Bash(ls:*)", "Bash(head:*)", "Bash(tail:*)", "Bash(wc:*)", "Bash(cat:*)"]
            + PrepSecurity.readDenies(home: FileManager.default.homeDirectoryForCurrentUser.path, workRoot: (c.workRoot as NSString).expandingTildeInPath,
                                      allowed: [r.root, skill, live] + extraDirs + [r.deck?.info?.dir ?? ""],
                                      otherRoots: Self.otherRoots(r))
        let mcpJSON = pa?.features.tools == true
            ? PrepAgent.mcpConfig(python: c.engine.sidecarPython, engineDir: c.engine.sidecarDir, root: r.root, extra: extraDirs, lt: [c.engine.python, lt])
            : "{\"mcpServers\":{}}"
        // PB-8 (rules/prompts.yaml): the PM's additions at the very end, after every rule; the packed ways add them in the engine
        let promptStore = PromptsFile.load()
        p.arguments = ["-p", PromptAdditions.append(pa.map { PrepAgent.adjust(prompt, $0) + PrepAgent.prompt($0) } ?? prompt, id: "brief", promptStore), "--model", model, "--output-format", "stream-json", "--verbose", "--permission-mode", "default",
                       "--allowedTools", allowed.joined(separator: ","),
                       "--disallowedTools", denied.joined(separator: ","),
                       "--strict-mcp-config", "--mcp-config", mcpJSON,
                       "--add-dir", skill, "--add-dir", live] + (r.workspaceRoot.isEmpty ? [] : ["--add-dir", r.workspaceRoot])
                       + Array(Set(r.folders.map { StartCallModel.isDir($0) ? $0 : ($0 as NSString).deletingLastPathComponent })).flatMap { ["--add-dir", $0] }
        if let dir = r.deck?.info?.dir { p.arguments! += ["--add-dir", dir] }
        let stateDir = (appRoot as NSString).appendingPathComponent("state")
        if let pa = pa, pa.features.parallel {     // --print takes the agents as a file
            // 0.9.6 Б4 (smoke): Claude Code refuses an --agents file with more than one hard link, and Google Drive
            // gives every new file under ~/work (the state folder too) a second link for a while. The file goes to the
            // system's temporary folder, one per run.
            let f = (NSTemporaryDirectory() as NSString).appendingPathComponent("pacenote-prep-agents-\(ProcessInfo.processInfo.processIdentifier).json")
            try? FileManager.default.removeItem(atPath: f)
            try? PrepAgent.agentsJSON(withTools: pa.features.tools).write(toFile: f, atomically: true, encoding: .utf8)
            p.arguments! += ["--agents", f]
        }
        if useAPI, let b = pa?.budgetUSD { p.arguments! += ["--max-budget-usd", String(format: "%.2f", b)] }
        // rules/ai.yaml > local: the engine builds the context pack and asks the model (livetips_m0.localprep and the
        // other packed ways). 0.9.7 (owner, case of 11.11): the deck and its owners reach these ways too, and the same
        // request lets the Claude ways get the same context manifest afterwards (livetips_m0.prepcontext --read).
        var req: [String: Any] = ["title": r.title, "when": h.string(from: r.date), "project_name": r.projectName, "root": r.root,
            "config": r.config, "audience": r.audience, "call_type": r.callType, "languages": r.languages, "context": r.context,
            "files": r.folders.filter { !StartCallModel.isDir($0) }, "folders": r.folders.filter { StartCallModel.isDir($0) },
            "live": live, "notion": notion, "skill": skill, "base": base, "lt": [c.engine.python, lt], "model": runModel,
            "url": Self.ollamaURL, "use_project_folder": r.useProjectFolder, "brief_lang": Self.outputLanguage(r.languages, explicit: r.briefLanguage),
            "openai_model": c.ai.openaiPrep, "gemini_model": c.ai.geminiPrep]
        if isPacked, let sp = seriesPrep { req.merge(sp.request) { a, _ in a } }      // PB-109: the packed ways read the same series
        if r.deck?.info != nil, FileManager.default.fileExists(atPath: CallLayout.sidecar(base, ".deck.json")) {
            req["deck"] = CallLayout.sidecar(base, ".deck.json")
            req["deck_lines"] = deckLines
            if let sd = speechDoc { req["speech_doc"] = sd }      // S1-3: the packed ways take it first (codexprep)
        }
        let ctxReq = ((appRoot as NSString).appendingPathComponent("state") as NSString).appendingPathComponent("prepcontext-request.json")
        if !isPacked, r.refreshBase == nil, let d = try? JSONSerialization.data(withJSONObject: req) { try? d.write(to: URL(fileURLWithPath: ctxReq)) }
        if isPacked {
            let reqPath = ((appRoot as NSString).appendingPathComponent("state") as NSString).appendingPathComponent("localprep-request.json")
            if let d = try? JSONSerialization.data(withJSONObject: req) { try? d.write(to: URL(fileURLWithPath: reqPath)) }
            p.executableURL = URL(fileURLWithPath: c.engine.sidecarPython)
            p.arguments = ["-m", isCodex ? "livetips_m0.codexprep" : isOpenAI ? "livetips_m0.openaiprep" : isGemini ? "livetips_m0.geminiprep" : isAPIPacked ? "livetips_m0.apiprep" : "livetips_m0.localprep", "--request", reqPath]
        }
        p.currentDirectoryURL = URL(fileURLWithPath: isPacked ? c.engine.sidecarDir : (r.useProjectFolder ? r.root : live))
        // 0.8.5 (owner: "lt digest" and "lt prep-check" were refused to Claude in every run): the app makes the digest
        // right before Claude starts (a one-line shell that then becomes Claude) and checks the files after it.
        var digestEnv: [String: String] = [:]
        if !isPacked, r.useProjectFolder || paVerify, let exe = p.executableURL?.path {
            // 0.9.6 Б3: with the checker the chain runs it after the preparation (PrepAgent.chain); otherwise as before
            let script = paVerify ? PrepAgent.chain : "\"$LT_PY\" \"$LT_BIN\" digest \"$LT_ROOT\" --days 14 > \"$LT_DIGEST\" 2>/dev/null; exec \"$LT_EXE\" \"$@\""
            p.arguments = ["-c", script, "sh"] + (p.arguments ?? [])
            p.executableURL = URL(fileURLWithPath: "/bin/sh")
            digestEnv = ["LT_PY": c.engine.python, "LT_BIN": lt, "LT_ROOT": r.root, "LT_EXE": exe]
            if r.useProjectFolder { digestEnv["LT_DIGEST"] = CallLayout.sidecar(base, ".digest.md") }
            if let pa = pa, paVerify {
                let req = PrepAgent.verifyRequest(pa, base: base, root: r.root, extra: extraDirs, lt: [c.engine.python, lt], claude: exe,
                                                  route: route, stateDir: stateDir, python: c.engine.sidecarPython,
                                                  engineDir: c.engine.sidecarDir, lang: Self.outputLanguage(r.languages, explicit: r.briefLanguage))
                let reqPath = (stateDir as NSString).appendingPathComponent("prepverify-request.json")
                if let d = try? JSONSerialization.data(withJSONObject: req) { try? d.write(to: URL(fileURLWithPath: reqPath)) }
                digestEnv["LT_VERIFY"] = reqPath
                digestEnv["LT_BRIEF"] = CallLayout.sidecar(base, ".brief.md")
                digestEnv["LT_SPY"] = c.engine.sidecarPython
                digestEnv["LT_ENGINE"] = c.engine.sidecarDir
            }
        }
        var env = ProcessInfo.processInfo.environment
        let home = FileManager.default.homeDirectoryForCurrentUser.path
        env["PATH"] = [home + "/.local/bin", "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", env["PATH"] ?? ""].joined(separator: ":")
        // The app's Claude API key (Settings > Keys), so it works without a Claude Code sign-in; billed like the tips.
        // Passed to the child only, never written or logged.
        env.removeValue(forKey: "ANTHROPIC_API_KEY")      // account mode: Claude Code's own sign-in
        env.removeValue(forKey: "ANTHROPIC_CUSTOM_HEADERS")
        let store = SecretStore(service: BuildVariant.appBundleID)
        if useAPI, let key = store.get(.claudeAPIKey), !key.isEmpty {
            env["ANTHROPIC_API_KEY"] = key
            if let ws = store.get(.claudeWorkspaceID), !ws.isEmpty { env["ANTHROPIC_CUSTOM_HEADERS"] = "anthropic-workspace-id: " + ws }
        }
        env.removeValue(forKey: "OPENAI_API_KEY")
        if isOpenAI, let k = store.get(.openaiAPIKey), !k.isEmpty { env["OPENAI_API_KEY"] = k }    // to the child only
        env.removeValue(forKey: "GEMINI_API_KEY")
        if isGemini, let k = store.get(.geminiAPIKey), !k.isEmpty { env["GEMINI_API_KEY"] = k }    // to the child only
        if isCodex {
            env = CodexCLI.environment(env)
            env["LT_CODEX_CLI"] = CodexAccount.cliPath
        }
        for (k, v) in digestEnv { env[k] = v }
        env["LT_AI_STATE"] = AIRoute.statePath      // 0.10.0 (status fix): the engine's preparations note the account's limits too
        env[PromptAdditions.env] = PromptsFile.path   // PB-8: the PM's additions for the packed ways
        p.environment = env
        let logs = (appRoot as NSString).appendingPathComponent("logs")
        try? FileManager.default.createDirectory(atPath: logs, withIntermediateDirectories: true)
        let logPath = (logs as NSString).appendingPathComponent("prep-claude.log")
        let log = FileHandle.forAppending(path: logPath)
        try? FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: logPath)
        log?.write(("\n==== \(Date()) \(r.title) -> \(base)\n").data(using: .utf8)!)
        let out = Pipe()
        p.standardOutput = out
        p.standardError = log
        out.fileHandleForReading.readabilityHandler = { [weak self] h in
            let d = h.availableData
            if d.isEmpty { return }
            Self.logSafe(d, to: log)
            Task { @MainActor in self?.consume(d, skill: skill, base: base) }
        }
        let checkPy = c.engine.python
        p.terminationHandler = { [weak self] proc in
            // the app's own check (the skill's prep-check); --fix derives the cards from the facts when they are missing
            var checkLine = ""
            if !isLocal, FileManager.default.fileExists(atPath: CallLayout.sidecar(base, ".brief.md")) {
                let chk = Process(); let o = Pipe()
                chk.executableURL = URL(fileURLWithPath: checkPy); chk.arguments = [lt, "prep-check", base + ".md", "--fix"]
                chk.standardOutput = o; chk.standardError = FileHandle.nullDevice
                if (try? chk.run()) != nil {
                    chk.waitUntilExit()
                    let text = String(data: o.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8) ?? ""
                    checkLine = text.range(of: "\"verdict\"[^,}]*", options: .regularExpression).map { String(text[$0]) } ?? ""
                }
            }
            let ok = proc.terminationStatus == 0 && FileManager.default.fileExists(atPath: CallLayout.sidecar(base, ".brief.md"))
                && FileManager.default.fileExists(atPath: CallLayout.sidecar(base, ".facts.json"))
            Task { @MainActor in
                guard let self = self, self.process === proc else { return }
                self.stopWait()
                (proc.standardOutput as? Pipe)?.fileHandleForReading.readabilityHandler = nil
                let forID = self.callID
                // 0.8.2: the way that is out is marked for everyone; with auto-switch the same preparation runs once
                // more on the other way (the next preparation tries the chosen way first again).
                let logText = (try? String(contentsOfFile: (logs as NSString).appendingPathComponent("prep-claude.log"), encoding: .utf8))
                    .map { String(($0.components(separatedBy: "\n==== ").last ?? "").suffix(1500)) } ?? ""   // this run only
                // rules/ai.yaml > fallback: both Claude ways are out (or the other one cannot run) -> the model on this Mac
                let claudeOut = !ok && !isPacked && AIRoute.outReason(route, logText) != nil
                // 0.9.3 (owner, opt-in): plan B. The Claude ways are out, or the OpenAI or ChatGPT way is (no credit, the
                // plan limit, a bad key): the preparation runs once on Gemini, before the model on this Mac. The packed
                // routes say their error in the result, not in the log.
                let errText = (self.resultMeta["error"] as? String) ?? logText
                let packedOut = !ok && (isOpenAI || isCodex || isAPIPacked) && AIRoute.outReason(route, errText) != nil
                // 0.10.0 (AI chain, owner 12.11): any AI out at run time (a limit, no credit, a bad key, signed out):
                // marked until its reset time, the preparation runs again on the next AI of the chain, each AI once
                let outText = isPacked ? errText : logText
                if !ok, routes.autoSwitch, let why = AIRoute.outReason(route, outText) {
                    AIRoute.markDown(route, why, text: outText)
                    self.chainTried.append(route)
                    let order = AIRoute.order(job: "prep", config: c)
                    if let next = AIChain.next(order, tried: Set(self.chainTried), usable: { usable($0) && AIRoute.due($0) }) {
                        AIRoute.noteSwitch(job: "prep", from: route, to: next, reason: why)
                        self.switchedOnce = true; self.geminiTried = true; self.localTried = true
                        self.running = false
                        self.process = nil
                        let tried = self.chainTried
                        if self.start(r, route: next) == nil {
                            self.chainTried = tried
                            self.detail = L("prep.switched", ["route": AIRoute.name(next)])
                            return
                        }
                    }
                }
                if claudeOut || packedOut, routes.geminiFallback, let b = planB, !self.geminiTried,
                   (packedOut || self.switchedOnce || !usable(AIRoute.other(route)) || !routes.autoSwitch) {
                    let bText = packedOut ? errText : logText       // PB-97: the text names a rejected key's status
                    AIRoute.markDown(route, AIRoute.outReason(route, bText) ?? "out", text: bText)
                    self.geminiTried = true
                    self.running = false
                    self.process = nil
                    if self.start(r, route: b) == nil {
                        self.detail = L("prep.switched", ["route": AIRoute.name(b)])
                        return
                    }
                }
                if claudeOut, routes.localFallback, (self.switchedOnce || !usable(AIRoute.other(route)) || !routes.autoSwitch), !self.localTried {
                    AIRoute.markDown(route, AIRoute.outReason(route, logText) ?? "out", text: logText)
                    self.localTried = true
                    self.running = false
                    self.process = nil
                    if self.start(r, route: AIRoute.local) == nil {
                        self.detail = L("prep.switched", ["route": AIRoute.name(AIRoute.local)])
                        return
                    }
                }
                if ok { AIRoute.markUp(route) } else if isGemini, let why = AIRoute.outReason(route, errText) {
                    AIRoute.markDown(route, why, text: errText)      // 0.9.3: a chosen Gemini has no automatic switch
                } else if !isCodex && !isOpenAI && !isGemini, let why = AIRoute.outReason(route, logText) {
                    AIRoute.markDown(route, why, text: logText)
                    let alt = AIRoute.other(route)
                    if routes.autoSwitch && !self.switchedOnce && usable(alt) {
                        self.switchedOnce = true
                        self.running = false
                        self.process = nil
                        if self.start(r, route: alt) == nil {
                            self.detail = L("prep.switched", ["route": AIRoute.name(alt)])
                            return
                        }
                    }
                }
                if useAPI, let c = self.costUSD { SpendDays.add(c) }     // Home's week (2026-10-27)
                let routeName = isCodex ? "codex" : isOpenAI ? "openai" : isGemini ? "gemini" : useAPI ? "api" : isLocal ? "local" : "plan"
                var meta = self.resultMeta
                meta["model"] = runModel
                if !checkLine.isEmpty { meta["check"] = checkLine }
                if let rec = paRecord {          // 0.9.6 Б3 (rules/prep.yaml > run_json)
                    meta["prep_agent"] = rec
                    if paVerify, let v = Self.verifySummary(base: base, since: self.startedAt) { meta["verify"] = v }
                }
                let readList = self.readFiles
                if !readList.isEmpty { log?.write(("read: " + readList.joined(separator: ", ") + "\n").data(using: .utf8)!) }
                // 0.9.7 (owner, case of 11.11): the Claude ways read by themselves; the same candidates as on the packed
                // ways, marked read / not read, go to <base>.context.json and one line under the brief's title.
                if ok, !isPacked, r.refreshBase == nil,
                   let ctx = Self.contextManifest(python: c.engine.sidecarPython, engineDir: c.engine.sidecarDir, request: ctxReq, read: readList) {
                    meta["context"] = ctx
                    self.resultMeta["context"] = ctx
                }
                // PB-192: the cause of a failure, for the route that ran (the error line below and the ledger row agree)
                let failCause: PrepFailure.Cause? = ok ? nil : PrepFailure.runtime(route: route, text: errText + " " + logText)
                Self.ledger(job: r.refreshOf == nil ? "prep" : "prep_refresh", route: routeName, usd: self.costUSD, meta: meta, ok: ok, reason: failCause)
                // 0.19.0 (S4): v2 prepare_run (call type and provider, not the route name), its time, and the error area
                let secs = Int(Date().timeIntervalSince(self.startedAt ?? Date()))
                let prov = Analytics.provider(route: routeName)
                var pr: [String: Any] = ["type": Analytics.callType(r.callType), "source": "app", "seconds": min(max(secs, 0), 86400),
                                         "provider": prov, "sheet": "none", "ok": ok]
                if !runModel.isEmpty, !isLocal { pr["model"] = runModel.lowercased() }   // a local model's name is the PM's own
                AnalyticsTracker.shared.track(r.refreshBase == nil ? "prepare_run" : "prepare_again", r.refreshBase == nil ? pr : ["sheet": "none"])
                AnalyticsTracker.shared.perf("prep_build", ms: secs * 1000, provider: prov, ok: ok)
                if !ok {
                    let low = (errText + " " + logText).lowercased()
                    let code = low.contains("usage limit") || low.contains("rate limit") ? "rate_limit"
                        : low.contains("authenticate") || low.contains("log in") ? "auth_expired" : low.contains("timed out") ? "timeout" : "other"
                    AnalyticsTracker.shared.error("prep", code, provider: prov)
                }
                if r.refreshBase == nil {
                    var run = meta
                    run["route"] = routeName; run["ok"] = ok; run["title"] = r.title
                    if !readList.isEmpty { run["read"] = readList }
                    run["started"] = ISO8601DateFormatter().string(from: self.startedAt ?? Date())
                    run["duration_s"] = run["duration_s"] ?? Int(Date().timeIntervalSince(self.startedAt ?? Date()))
                    if let c = self.costUSD { run["cost_usd"] = (c * 10000).rounded() / 10000 }
                    Self.keepRun(base: base, aside: aside, ok: ok, meta: run)
                }
                if ok {
                    var extra = self.resultMeta
                    extra["route"] = routeName
                    if !readList.isEmpty { extra["read"] = readList }
                    extra["model"] = runModel
                    if let c = self.costUSD { extra["cost_usd"] = (c * 10000).rounded() / 10000 }
                    Freshness.writeSnapshot(base: base, refreshOf: r.refreshOf, extra: extra,      // rules/freshness.json > snapshot
                                            usage: meta, keepModel: !isLocal)                      // PB-170: the call_usage prep numbers
                    PromptAdditions.writeStamps(transcript: base + ".md", ids: ["brief"], store: promptStore)   // PB-8: the prompt it ran with
                    if let res = TalkFiles.after(base: base, deck: r.deck, oldTexts: deckTexts) { self.lastTalk = res }
                    self.progress = 1; self.stage = L("prep.st.done")
                    // QA 26.10: the call may have started while the prep was written: pick up the rest now.
                    // 2026-10-27 (Up next): only into the call it was made for.
                    if Self.joinsLiveCall(prepFor: forID, liveCall: CallEngine.shared.currentCallID) || self.joinsCurrentCall,
                       CallEngine.shared.isRunning, let f = CallEngine.shared.lastFile { CallEngine.shared.adoptLatePrep(base: base, file: f) }
                }
                self.running = false
                self.stopWait()
                self.process = nil
                UpNext.shared.prepFinished(id: forID, base: base, ok: ok)
                self.failure = nil                                    // set below with the reason when it failed
                let mins = Int((Date().timeIntervalSince(self.startedAt ?? Date())) / 60)
                let tail = (try? String(contentsOfFile: (logs as NSString).appendingPathComponent("prep-claude.log"), encoding: .utf8))
                    .map { String($0.suffix(600)) } ?? ""
                if !ok, isCodex || isOpenAI || isGemini, let error = self.resultMeta["error"] as? String {
                    self.result = error
                    CodexAccount.shared.refresh()
                } else if !ok, useAPI, let fc = failCause, fc != .other {
                    // PB-192: the API route says its own cause (key rejected, credit, network), never Claude Code's sign-in or account limit
                    self.result = L(PrepFailure.i18nKey(fc))
                } else if !ok, failCause == .network {
                    self.result = L("prep.err.network")
                } else if !ok && (tail.contains("authenticate") || tail.contains("OAuth") || tail.contains("log in") || tail.contains("/login")) {
                    self.result = L("prep.err.notSigned")
                    self.refreshAuth(clearOut: false)
                } else if !ok && (tail.lowercased().contains("usage limit") || tail.lowercased().contains("rate limit")) {
                    self.result = L("prep.err.limit")
                } else {
                    let cost = isLocal ? L("prep.local") : self.costUSD.map { String(format: " · $%.2f", $0) + (useAPI ? "" : L("prep.plan")) } ?? ""
                    self.result = ok ? L("prep.readyIn", ["min": "\(max(1, mins))"]) + cost : L("prep.failedExit", ["code": "\(proc.terminationStatus)"])
                    if ok { UsageLog.log("prepare_run", ["type": isLocal ? "local" : (isCodex ? "codex" : isOpenAI ? "openai" : isGemini ? "gemini" : useAPI ? "api" : "code"), "source": "app", "seconds": mins * 60]) }
                }
                if !ok, self.result != L("prep.stopped") {
                    self.failure = String(self.result.prefix(160))     // 2026-11-17 (owner): the tips window and Home say why
                    UpNext.shared.noteFailReason(id: forID, self.failure)      // PB-163: the call's card names the cause too
                }
            }
        }
        // PB-430: `p` may be Claude Code or the shell here (the components were checked at the start), so a failed launch
        // is the plain sentence; the log gets its domain and number
        do { try p.run() } catch { AppLog.app(ComponentsGate.logLine("prep", error)); return L("prep.err.cantStart") }
        process = p
        running = true
        runRoute = route
        startedAt = Date()
        target = (base as NSString).lastPathComponent
        callID = r.callID
        forTitle = r.title; forDate = r.date
        failure = nil
        result = ""
        stopWait(); progress = 0.02; stage = L("prep.st.starting"); detail = ""; filesRead = 0; lineBuf = Data(); costUSD = nil; resultMeta = [:]; readFiles = []
        return nil
    }

    /// 0.9.6 Б3: what the checker found (<base>.verify.json of this run) for run.json and the ledger line.
    nonisolated static func verifySummary(base: String, since: Date?) -> [String: Any]? {
        let path = CallLayout.sidecar(base, ".verify.json")
        if let since = since, let m = (try? FileManager.default.attributesOfItem(atPath: path))?[.modificationDate] as? Date,
           m < since { return nil }
        guard let d = FileManager.default.contents(atPath: path),
              let v = try? JSONSerialization.jsonObject(with: d) as? [String: Any] else { return nil }
        let keep: Set<String> = ["ok", "claims", "verified", "unverified", "contradicted", "corrected", "cost_usd", "turns",
                                 "duration_s", "error", "model"]
        return v.filter { keep.contains($0.key) }
    }

    /// 0.9.2 (audit 04.11, sweep.md > Primary document): the files the PM added are the call's main source. Its
    /// "what is missing" part was lost and its ready answer was split into words; the agenda ticked a decision nobody made.
    /// 2026-11-10 (owner, MinuteDesk KT #2): the QA walkthrough Claude wrote the night before was never opened by the
    /// preparation. The files changed in the project in the last 7 days are named, newest first (the model decides
    /// what to read); generated folders, transcripts and the index are left out.
    nonisolated static func recentFilesBlock(_ root: String, days: Double = 7, limit: Int = 40) -> String {
        let fm = FileManager.default
        let skip: Set<String> = ["live", "video", ".livetips-index", ".git", "node_modules", "_archived", "runs", "worktrees"]
        let exts: Set<String> = ["md", "txt", "docx", "pdf", "csv", "json", "xlsx", "pptx"]
        let since = Date().addingTimeInterval(-days * 86400)
        var found: [(String, Date)] = []
        guard let en = fm.enumerator(at: URL(fileURLWithPath: root), includingPropertiesForKeys: [.contentModificationDateKey, .isDirectoryKey],
                                     options: [.skipsHiddenFiles]) else { return "" }
        for case let u as URL in en {
            let v = try? u.resourceValues(forKeys: [.contentModificationDateKey, .isDirectoryKey])
            if v?.isDirectory == true {
                if skip.contains(u.lastPathComponent) || u.lastPathComponent.hasPrefix("wt-") { en.skipDescendants() }
                continue
            }
            guard exts.contains(u.pathExtension.lowercased()), let m = v?.contentModificationDate, m > since else { continue }
            found.append((String(u.path.dropFirst(root.count)).trimmingCharacters(in: CharacterSet(charactersIn: "/")), m))
        }
        guard !found.isEmpty else { return "" }
        let f = DateFormatter(); f.dateFormat = "MM-dd HH:mm"
        let list = found.sorted { $0.1 > $1.1 }.prefix(limit).map { "\($0.0) (\(f.string(from: $0.1)))" }
        return "Files changed in the project folder in the last 7 days, newest first (look at them; read what matters for this call): "
            + list.joined(separator: "; ")
    }

    nonisolated static func primaryBlock(_ files: [String]) -> String {
        guard !files.isEmpty else { return "" }
        return "Primary document(s): " + files.joined(separator: "; ") + ". They are this call's main source. Every section " +
            "of a primary document gives at least one fact or card with \"primary\": true (its source names the file and the " +
            "section). Sections on what is missing or not covered yet, and ready answers, are kept as whole sentences (one " +
            "fact per point, the wording kept), never cut into keywords. \"Needs confirmation\" lists only conflicts the " +
            "primary document does not resolve. The project context, recent calls and threads still give facts as usual."
    }

    /// PB-109: what the series book changes in a preparation, one decision for the Claude prompt and for the request of
    /// the packed ways (Codex, OpenAI, Gemini, local, API: localprep.series_previous). Nil when the book has nothing for
    /// this project: then the preparation is exactly as before.
    struct SeriesPrep {
        var name: String?               // a series the PM put together by hand
        var calls: [String] = []        // its last 3 calls, newest first (the named transcript when there is one)
        var open: [String] = []         // its open commitments, one line each
        var exclude: Set<String> = []   // the pick by title skips these call keys (taken out, or in a manual series)

        /// The keys localprep reads (series_name, series_calls, series_open, series_exclude).
        var request: [String: Any] { CallSeriesBook.prepRequest(name: name, calls: calls, open: open, exclude: exclude) }
    }

    /// `useProjectFolder` false (the PM excluded the project folder): no series calls or commitments are read, only the
    /// calls taken out stay out of the pick by title.
    static func seriesPrep(title: String, projects: Set<String>, live: String, useProjectFolder: Bool) -> SeriesPrep? {
        let store = CallSeriesStore.shared
        switch store.book.previous(title: title, projects: projects) {
        case nil: return nil
        case .title(let ex)?: return SeriesPrep(exclude: ex)
        case .manual(let s)?:
            if !useProjectFolder { return SeriesPrep(exclude: store.book.excluded(projects: projects)) }
            let fm = FileManager.default
            let calls = store.earlier(title: title, projects: [s.project], before: Date()).prefix(3).map { r -> String in
                let named = CallLayout.sidecar(r.file.hasSuffix(".md") ? String(r.file.dropLast(3)) : r.file, ".named.md")
                return fm.fileExists(atPath: named) ? named : r.file
            }
            // PB-247: an older register keeps a rehearsal's items until the owner's cleanup; they are not this series'
            let real = CommitmentRegister.load(folder: live).filter {
                $0.status == "open" && (isRehearsal(title) || !isRehearsal(String(CommitmentRegister.callKey($0.call).dropFirst(16))))
            }
            let open = CommitmentRegister.sorted(store.items(real, title: title, projects: [s.project]))
            let items = open.prefix(15).map { c in
                "- " + (c.mine ? "me" : c.owner) + ": " + c.text + (c.due.isEmpty ? "" : " (due " + c.due + ")") + " [" + CommitmentRegister.callKey(c.call) + "]"
            }
            return SeriesPrep(name: s.name, calls: Array(calls), open: items)
        }
    }

    /// PB-109: the previous-calls part of the Claude prompt: a series the PM put together by hand (calls of any title of
    /// this project, its open commitments first), else the pick by title without the calls taken out.
    static func seriesBlock(_ sp: SeriesPrep?, live: String, title: String) -> String {
        guard let sp = sp, let name = sp.name else { return previousCallsBlock(live: live, title: title, exclude: sp?.exclude ?? []) }
        let fm = FileManager.default
        // PB-247: a rehearsal in the series gives its coach's lessons (rehearsalRule), never its role play as a call
        let calls = isRehearsal(title) ? sp.calls : sp.calls.filter { !isRehearsal(((($0 as NSString).lastPathComponent).dropFirst(16)).components(separatedBy: ".").first ?? "") }
        let list = calls.enumerated().map { (i, path) -> String in
            guard i > 0 else { return path }
            var stem = path.hasSuffix(".md") ? String(path.dropLast(3)) : path
            if stem.hasSuffix(".named") { stem = String(stem.dropLast(6)) }
            let notes = CallLayout.sidecar(stem, ".notes.md")
            return fm.fileExists(atPath: notes) ? notes + " (its full notes, they keep every detail)" : path
        }
        var out = "This call is in the series \"\(name)\" that the PM put together by hand: its calls can have other titles. "
        out += list.isEmpty ? "No earlier call of this series found in \(live)." : "Previous calls of this series (read each fully, newest first; the newest is its transcript): " + list.joined(separator: "; ")
        if !sp.open.isEmpty {
            out += "\nOpen commitments of this series (list them first in the brief's \"Previous meetings\" section, before anything else; check each against newer sources):\n" + sp.open.joined(separator: "\n")
        }
        return out
    }

    /// The transcripts of the last 3 calls of the same meeting (same title) in the project's live folder, newest first.
    /// PB-109: `exclude` (call keys) are skipped without taking a slot.
    static func previousCallsBlock(live: String, title: String, exclude: Set<String> = []) -> String {
        let fm = FileManager.default
        let want = StartCallModel.slugify(title).replacingOccurrences(of: "-", with: "")
        var picked: [String] = []
        let all = CallLayout.files(live: live).sorted { ($0 as NSString).lastPathComponent > ($1 as NSString).lastPathComponent }
        for full in all where (full as NSString).lastPathComponent.range(of: "^\\d{4}-\\d\\d-\\d\\d-\\d{4}-[^.]+(\\.app)?\\.md$", options: .regularExpression) != nil {
            let n = (full as NSString).lastPathComponent
            let core = String(n.dropFirst(16)).replacingOccurrences(of: ".app.md", with: "").replacingOccurrences(of: ".md", with: "").replacingOccurrences(of: "-", with: "")
            guard !want.isEmpty, core == want || (min(core.count, want.count) >= 4 && (core.contains(want) || want.contains(core))) else { continue }
            let stem = String(n.prefix(16 + max(0, n.count - 16 - (n.hasSuffix(".app.md") ? 7 : 3))))
            if picked.contains(where: { ($0 as NSString).lastPathComponent.hasPrefix(stem) }) { continue }   // app and skill copies of one call
            if !exclude.isEmpty, exclude.contains(CommitmentRegister.callKey(full)) { continue }
            if isRehearsal(String(n.dropFirst(16)).components(separatedBy: ".").first ?? ""), !isRehearsal(title) { continue }   // PB-247
            let named = CallLayout.sidecar(String(full.dropLast(3)), ".named.md")
            picked.append(fm.fileExists(atPath: named) ? named : full)
            if picked.count == 3 { break }
        }
        guard !picked.isEmpty else { return "Previous calls of this meeting: none found by title in \(live); use the Meetings rows of the Notion copy and the digest." }
        // rules/notes.yaml > preparation: the newest call in full, the older ones from their full notes when they exist
        let list = picked.enumerated().map { (i, path) -> String in
            guard i > 0 else { return path }
            var stem = path.hasSuffix(".named.md") ? String(path.dropLast(9)) : String(path.dropLast(3))
            if stem.hasSuffix(".named") { stem = String(stem.dropLast(6)) }
            let notes = CallLayout.sidecar(stem, ".notes.md")
            return fm.fileExists(atPath: notes) ? notes + " (its full notes, they keep every detail)" : path
        }
        return "Previous calls of this meeting (read each fully, newest first; the newest is its transcript): " + list.joined(separator: "; ")
    }

    /// PB-247: a rehearsal (a practice call with an AI client): the first or the last word of its title or slug is
    /// "rehearsal" (rehearsal_memory.is_rehearsal_title in the engine, the same words).
    nonisolated static func isRehearsal(_ titleOrSlug: String) -> Bool {
        let words = titleOrSlug.lowercased().components(separatedBy: CharacterSet.alphanumerics.inverted).filter { !$0.isEmpty }
        let marks: Set<String> = ["rehearsal", "rehearse", "репетиція", "репетиції"]
        guard let first = words.first, let last = words.last else { return false }
        return marks.contains(first) || marks.contains(last)
    }

    /// PB-247: the Claude route reads the project folder itself, so the prompt says what a rehearsal is and where the
    /// coach's lessons are (`lt prep-check` then removes every phrase the coach asked to drop, on every route).
    nonisolated static func rehearsalRule(live: String) -> String {
        "Rehearsals (owner, 11.12): a call whose title or folder name starts or ends with \"Rehearsal\" was a role play " +
        "with an AI playing the client. Never take facts, decisions, commitments, open items or questions from a " +
        "rehearsal. The coach's lessons from rehearsals are in \((live as NSString).appendingPathComponent("rehearsal-lessons.jsonl")) " +
        "(one JSON line per rehearsal, the last line of a call wins): if one of the last 14 days rehearsed this call, apply " +
        "its lessons to the brief and the speech, use its \"say\" wording and never write a phrase from its \"drop\" list."
    }

    /// Hosts of the http(s) links the PM wrote in the call context (0.17.0, SEC-01: PrepSecurity, no Google).
    nonisolated static func webHosts(in text: String) -> [String] { PrepSecurity.webHosts(in: text) }

    /// 0.17.0 (SEC-01): the folders of the other projects (not this one, not the ones of its workspace).
    static func otherRoots(_ r: Request) -> [String] {
        let reg = ProjectRegistry.load(from: AppPaths.projects)
        let ws = reg.workspaces.first { $0.root == r.root || $0.root == r.workspaceRoot || $0.projects.contains(r.slug) }
        let mine = Set((ws?.projects ?? []) + [r.slug])
        return reg.projects.filter { !$0.root.isEmpty && $0.root != r.root && !mine.contains($0.slug) }.map(\.root)
    }

    /// 0.17.0 (SEC-01): the message when Claude Code is older than PrepSecurity.minClaude; nil when new enough or its
    /// version cannot be read. `claude --version` runs once per installed binary (its path and modification time).
    static func claudeVersionProblem(_ claude: String) -> String? {
        let mtime = ((try? FileManager.default.attributesOfItem(atPath: claude))?[.modificationDate] as? Date)?.timeIntervalSince1970 ?? 0
        let key = "claudeVersionSeen", stamp = claude + "|" + String(Int(mtime))
        var out = ""
        if let o = UserDefaults.standard.dictionary(forKey: key), o["stamp"] as? String == stamp, let v = o["version"] as? String {
            out = v
        } else {
            let p = Process(); p.executableURL = URL(fileURLWithPath: claude); p.arguments = ["--version"]
            let pipe = Pipe(); p.standardOutput = pipe; p.standardError = Pipe()
            guard (try? p.run()) != nil else { return nil }
            let deadline = Date().addingTimeInterval(10)
            while p.isRunning && Date() < deadline { usleep(50_000) }
            if p.isRunning { p.terminate(); return nil }
            out = String(data: pipe.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8) ?? ""
            UserDefaults.standard.set(["stamp": stamp, "version": out], forKey: key)
        }
        guard PrepSecurity.claudeOK(out) == false else { return nil }
        return L("prep.err.claudeOld", ["v": PrepSecurity.version(out).map { $0.map(String.init).joined(separator: ".") } ?? "?",
                                        "min": PrepSecurity.minClaude])
    }

    /// The log keeps what explains a failure (system, result and error lines), never tool results with file contents.
    nonisolated static func logSafe(_ d: Data, to log: FileHandle?) {
        guard let log = log, let s = String(data: d, encoding: .utf8) else { return }
        for ln in s.split(separator: "\n") where ln.contains("\"type\":\"result\"") || ln.contains("\"type\":\"system\"") || ln.contains("\"error\"") {
            log.write((String(ln.prefix(4000)) + "\n").data(using: .utf8)!)
        }
    }

    /// Reads Claude Code's stream-json events and turns tool calls into stages (no guessing from time).
    private func consume(_ data: Data, skill: String, base: String) {
        lineBuf.append(data)
        while let r = lineBuf.range(of: Data([0x0A])) {
            let ln = lineBuf.subdata(in: lineBuf.startIndex..<r.lowerBound)
            lineBuf.removeSubrange(lineBuf.startIndex..<r.upperBound)
            guard let o = try? JSONSerialization.jsonObject(with: ln) as? [String: Any] else { continue }
            if (o["type"] as? String) == "system", progress < 0.05 { set(0.05, L("prep.st.instructions"), "") }
            // 0.10.0 (AI chain): Claude Code's own report of the account's limits (the API key has none)
            if runRoute == AIRoute.code, let u = AIAccountUsage.fromClaude(o, now: Date().timeIntervalSince1970) { AIRoute.noteAccountUsage(AIRoute.code, u) }
            if let st = o["stage"] as? String {      // livetips_m0.localprep
                switch st {
                case "pack": set(0.1, L("prep.st.local.pack"), "")
                case "model":
                    if let n = o["step"] as? Int, let of = o["steps"] as? Int, n > 0, of > 0 {
                        startWait(n: n, of: of, pass: o["pass_"] as? String ?? "")
                    } else { set(0.25, L("prep.st.local.model"), "") }
                case "writing": set(min(0.9, 0.3 + Double((o["pieces"] as? Int) ?? 0) / 6000), L("prep.st.local.writing"), "")
                case "verify": set(0.94, L("prep.st.verify"), "")      // 0.9.6 Б3: livetips_m0.prepverify
                default: set(0.92, L("prep.st.local.check"), "")
                }
            }
            if o["ok"] != nil, o["tokens"] != nil {
                costUSD = (o["cost_usd"] as? NSNumber)?.doubleValue ?? 0     // 0.9.3: the OpenAI and Gemini API passes
                var m: [String: Any] = ["tokens": o["tokens"] ?? [:]]
                if let d = o["duration_s"] { m["duration_s"] = d }
                if let s = o["sources"] { m["sources"] = s }
                if let s = o["context_summary"] { m["context"] = s }          // 0.9.7: what was taken (<base>.context.json)
                if let s = o["slides_error"] as? String { m["slides_error"] = s }
                if let e = o["error"] as? String { m["error"] = e }
                resultMeta = m
            }
            if (o["type"] as? String) == "result" {
                costUSD = (o["total_cost_usd"] as? Double) ?? (o["total_cost_usd"] as? NSNumber)?.doubleValue
                // 0.8.5 (owner): what a preparation costs, kept in <base>.prep.json (rules/freshness.json > snapshot)
                var m: [String: Any] = [:]
                if let d = (o["duration_ms"] as? NSNumber)?.doubleValue { m["duration_s"] = Int(d / 1000) }
                if let t = o["num_turns"] as? Int { m["turns"] = t }
                if let u = o["usage"] as? [String: Any] {
                    let n = { (k: String) in (u[k] as? NSNumber)?.intValue ?? 0 }
                    m["tokens"] = ["input": n("input_tokens"), "output": n("output_tokens"), "cache_read": n("cache_read_input_tokens"),
                                   "cache_write": n("cache_creation_input_tokens")]
                }
                resultMeta = m
            }
            guard (o["type"] as? String) == "assistant", let msg = o["message"] as? [String: Any],
                  let content = msg["content"] as? [[String: Any]] else { continue }
            for c in content where (c["type"] as? String) == "tool_use" {
                let name = c["name"] as? String ?? ""
                let input = c["input"] as? [String: Any] ?? [:]
                let path = (input["file_path"] as? String) ?? (input["path"] as? String) ?? ""
                let file = (path as NSString).lastPathComponent
                switch name {
                case "Write", "Edit":
                    if path.hasSuffix(".brief.md") { set(0.70, L("prep.st.brief"), file) }
                    else if path.hasSuffix(".cards.json") { set(0.80, L("prep.st.cards"), file) }
                    else if path.hasSuffix(".facts.json") { set(0.87, L("prep.st.facts"), file) }
                    else if path.hasSuffix(".outline.json") { set(0.90, L("prep.st.outline"), file) }
                    else { set(max(progress, 0.65), L("prep.st.writing"), file) }
                case "Bash":
                    let cmd = input["command"] as? String ?? ""
                    if cmd.contains("prep-check") { set(max(progress, 0.93), L("prep.st.check"), "lt prep-check") }
                    else if cmd.contains("digest") { set(max(progress, 0.2), L("prep.st.recent"), "lt digest") }
                    else if cmd.contains("textutil") { filesRead += 1; noteRead("textutil: " + ((cmd.components(separatedBy: " ").last ?? "") as NSString).lastPathComponent); sources(file.isEmpty ? "a document" : file) }
                    else { sources("") }
                case "Read":
                    if path.hasPrefix(skill) { set(max(progress, 0.08), L("prep.st.instructions"), file) }
                    else { filesRead += 1; noteRead(file); sources(file) }
                case "WebFetch":
                    filesRead += 1; noteRead("web: " + (URL(string: (input["url"] as? String) ?? "")?.host ?? "?"))
                    sources("web: " + String(((input["url"] as? String) ?? "").prefix(60)))
                case "Grep", "Glob":
                    noteRead(name.lowercased() + ": " + String(((input["pattern"] as? String) ?? "").prefix(40)))
                    sources("search: " + String(((input["pattern"] as? String) ?? "").prefix(40)))
                default:
                    break
                }
            }
        }
    }

    private func noteRead(_ what: String) {
        let w = what.trimmingCharacters(in: .whitespaces)
        if !w.isEmpty, !readFiles.contains(w), readFiles.count < 300 { readFiles.append(w) }
    }

    /// Sources: 15% to 65%, a step per file read (most preps read 10-30 files).
    private func sources(_ what: String) {
        guard progress < 0.65 else { return }
        let p = min(0.64, 0.15 + Double(filesRead) * 0.02)
        set(max(progress, p), L("prep.st.sources", ["n": "\(filesRead)"]), what)
    }

    private func set(_ p: Double, _ s: String, _ d: String) { stopWait(); progress = p; stage = s; detail = d }

    private func startWait(n: Int, of: Int, pass: String) {
        stopWait()
        let key = "prep.st.codex." + pass
        let what = L(key)
        waitStep = (n, of, what == key ? pass : what)
        waitSince = Date()
        tickWait()
        waitTimer = Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] _ in
            Task { @MainActor in let span = ActionTrail.span(UITimerPolicy.tickName("prep_wait")); defer { span.end() }; self?.tickWait() }
        }
    }

    private func tickWait() {
        guard running, waitStep.of > 0 else { stopWait(); return }
        let s = Int(Date().timeIntervalSince(waitSince))
        let span = 0.65 / Double(waitStep.of), start = 0.25 + span * Double(waitStep.n - 1)
        progress = max(progress, start + span * 0.9 * (1 - exp(-Double(s) / 120)))
        stage = L("prep.st.codex.pass", ["what": waitStep.what, "n": "\(waitStep.n)", "of": "\(waitStep.of)",
                                         "time": String(format: "%d:%02d", s / 60, s % 60)])
        detail = ""
    }

    private func stopWait() { waitTimer?.invalidate(); waitTimer = nil; waitStep = (0, 0, "") }
}

/// 0.8.5 (owner: compare the preparations of one call by time, price and quality): control/prep-bench.json
/// {"title": "<part of the event title>", "runs": [{"route": "api|code|local", "model": "sonnet|opus|gemma4:26b"}],
///  "next": 0} runs every listed preparation for the next calendar event with that title, one after another, never
/// during a recorded call and with no automatic switch. Each run is kept in prep-runs (rules/ai.yaml > prep_runs);
/// the file gets each result line and "done". The PM's model choice comes back at the end.
@MainActor
enum PrepBench {
    static var localReady = false
    static var path: String {
        let c = AppConfig.load(from: AppPaths.config)
        return ((c.effectiveAppRoot(appSupport: AppPaths.support.path) as NSString).appendingPathComponent("control") as NSString)
            .appendingPathComponent("prep-bench.json")
    }

    static func tick() {
        guard let data = FileManager.default.contents(atPath: path),
              var d = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              d["done"] as? Bool != true, let runs = d["runs"] as? [[String: String]] else { return }
        let runner = PrepRunner.shared
        if runner.running || CallEngine.shared.isRunning { return }
        var next = d["next"] as? Int ?? 0
        var results = d["results"] as? [String] ?? []
        if d["active"] as? Bool == true {
            results.append("\(runs[min(next, runs.count - 1)]["route"] ?? "") \(runs[min(next, runs.count - 1)]["model"] ?? ""): \(runner.result)")
            next += 1
            d["active"] = false
        }
        if d["saved_model"] == nil { d["saved_model"] = runner.model; d["saved_local"] = runner.localModel }
        func finish() {
            runner.model = d["saved_model"] as? String ?? runner.model
            runner.localModel = d["saved_local"] as? String ?? runner.localModel
            d["done"] = true
        }
        defer {
            d["next"] = next; d["results"] = results
            if let out = try? JSONSerialization.data(withJSONObject: d, options: [.prettyPrinted, .sortedKeys]) {
                try? out.write(to: URL(fileURLWithPath: path))
            }
        }
        guard next < runs.count else { finish(); return }
        let want = (d["title"] as? String ?? "").lowercased()
        guard !want.isEmpty, let ev = CalendarService.shared.upcoming().filter({ $0.title.lowercased().contains(want) && $0.start > Date() })
                .min(by: { $0.start < $1.start }) ?? CalendarService.shared.next(titleContains: want) else { results.append("no upcoming event with \"\(want)\""); finish(); return }
        let m = StartCallModel()
        m.applyEvent(ev)
        guard let r = m.prepRequest() else { results.append("no project for \(ev.title)"); finish(); return }
        let run = runs[next]
        if run["route"] == AIRoute.local {
            // the local model may still be downloading: wait for Ollama to have it
            let want = run["model"] ?? ""
            PrepRunner.ollamaModels { names in localReady = names?.contains { $0 == want || $0 == want + ":latest" } ?? false }
            guard localReady else { d["waiting"] = "ollama: " + want; return }
        }
        if run["route"] == AIRoute.local { runner.localModel = run["model"] ?? runner.localModel } else { runner.model = run["model"] ?? runner.model }
        runner.switchedOnce = true
        d["event"] = ev.title + " " + ISO8601DateFormatter().string(from: ev.start)
        if let err = runner.start(r, route: run["route"]) {
            results.append("\(run["route"] ?? "") \(run["model"] ?? ""): not started: \(err)")
            next += 1
        } else {
            runner.switchedOnce = true          // start() reset it for a forced route: no automatic switch in a comparison
            d["active"] = true
        }
    }
}


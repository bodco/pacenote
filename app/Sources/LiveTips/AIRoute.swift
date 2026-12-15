import Foundation
import LiveTipsCore

/// 0.8.2 (owner): the ways to Claude per job (Settings > AI) and the shared state of the automatic switch.
/// The tips engine and the one-off jobs (livetips_m0.routing) read and write the same file, state/ai-routes.json:
/// {"api": {"down": true, "reason": "credit", "since": <unix time>, "checked": <unix time>}, "code": {...}}.
enum AIRoute {
    static let api = "api", code = "code", openai = "openai", codex = "codex", gemini = "gemini"
    /// 0.8.5 (owner): a preparation on this Mac (Ollama), chosen by hand; never an automatic switch target yet.
    static let local = "local"

    static func other(_ r: String) -> String { [openai, codex, gemini].contains(r) ? r : r == api ? code : api }

    static var statePath: String {
        let c = Thread.isMainThread
            ? (AppConfig.cached(from: AppPaths.config) ?? AppConfig.load(from: AppPaths.config))
            : AppConfig.load(from: AppPaths.config)
        return ((c.effectiveAppRoot(appSupport: AppPaths.support.path) as NSString).appendingPathComponent("state") as NSString)
            .appendingPathComponent("ai-routes.json")
    }

    static func readFromDisk(statePath path: String) -> [String: Any] {
        guard let d = FileManager.default.contents(atPath: path),
              let o = try? JSONSerialization.jsonObject(with: d) as? [String: Any] else { return [:] }
        return o
    }

    static func read() -> [String: Any] {
        if Thread.isMainThread { return AIRouteCache.shared.routes() }
        let o = readFromDisk(statePath: statePath)
        AIRouteCache.shared.updateRoutes(o)
        return o
    }

    private static func write(_ o: [String: Any]) {
        AIRouteCache.shared.updateRoutes(o)
        let path = statePath
        try? FileManager.default.createDirectory(atPath: (path as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
        if let d = try? JSONSerialization.data(withJSONObject: o, options: [.prettyPrinted]) {
            try? d.write(to: URL(fileURLWithPath: path), options: .atomic)
        }
    }

    static func isDown(_ r: String) -> Bool { ((read()[r] as? [String: Any])?["down"] as? Bool) ?? false }

    /// 0.10.0 (AI chain): `text` is the error; when it names a reset time ("try again at 12:48 PM") the AI is out
    /// until then, otherwise it is checked again in 15 minutes (AIOut).
    static func markDown(_ r: String, _ reason: String, text: String = "") {
        var o = read()
        let cur = o[r] as? [String: Any] ?? [:]
        let now = Date().timeIntervalSince1970
        var d: [String: Any] = ["down": true, "reason": reason, "since": (cur["down"] as? Bool) == true ? (cur["since"] ?? now) : now, "checked": now]
        if let u = AIOut.resetTime(text, now: Date())?.timeIntervalSince1970, u > now { d["until"] = u }
        if let s = AIKeyRejected.mark(route: r, reason: reason, text: text, previous: cur["rejected"]) { d["rejected"] = s }   // PB-97
        o[r] = d
        write(o)
    }

    // MARK: PB-97 (owner 25.11): a rejected API key

    /// The key routes whose key was rejected (401 or 403) and the status (0: unknown).
    static func rejected() -> [String: Int] { AIKeyRejected.parse(read()) }

    /// The result of a key check in Settings: a 401 or 403 marks the route rejected, a pass clears the mark. Any other
    /// failure (offline, a timeout, 429) changes nothing. Then the status, the alerts and the AI choice follow.
    @MainActor static func noteKeyCheck(_ r: String, ok: Bool, status: Int) {
        if ok {
            var o = read()
            guard let d = AIKeyRejected.cleared(o[r] as? [String: Any], now: Date().timeIntervalSince1970) else { return }
            o[r] = d
            write(o)
        } else if status == 401 || status == 403 {
            markDown(r, "auth", text: "HTTP \(status)")
        } else { return }
        AIStatusModel.shared.refresh(force: true)
    }

    /// A removed key leaves no mark behind.
    @MainActor static func forgetRejected(_ r: String) { noteKeyCheck(r, ok: true, status: 0) }

    /// " · key rejected (401)" after an AI's name in a picker, "" when its key is not rejected.
    static func rejectedNote(_ r: String, _ rej: [String: Int]) -> String { rejectedState(r, rej).map { " · " + $0 } ?? "" }

    /// "key rejected (401)", "key rejected" when the status is not known; nil when the key is not rejected.
    static func rejectedState(_ r: String, _ rej: [String: Int]) -> String? {
        guard let s = rej[r] else { return nil }
        return s > 0 ? L("ai.key.rejectedCode", ["code": "\(s)"]) : L("ai.key.rejected")
    }

    /// The Settings > AI anchor of a key route's key.
    static func keyAnchor(_ r: String) -> String { r == openai ? "ai.openai" : r == gemini ? "ai.gemini" : "ai.claude" }

    // MARK: 0.10.0 (AI chain, owner 12.11)

    /// The AIs that can be tried at all now: installed and signed in (as far as the app knows), or a key is set.
    @MainActor static func connected() -> Set<String> {
        var out = Set<String>()
        let p = PrepRunner.shared
        if PrepRunner.claudePath != nil && p.loggedIn != false { out.insert(code) }
        if CodexAccount.cliPath != nil && CodexAccount.shared.signedIn != false { out.insert(codex) }
        if p.hasAPIKey { out.insert(api) }
        if p.hasOpenAIKey { out.insert(openai) }
        if p.hasGeminiKey { out.insert(gemini) }
        if !AIRouteCache.shared.downloadedLocalModels().isEmpty { out.insert(local) }       // a model on this Mac is downloaded
        return out
    }

    /// 0.24.1 (F3): what is surely connected: an account once its sign-in was checked and is on, a key that is saved,
    /// a downloaded model on this Mac. The routes follow this set (AIDefaults), so an unchecked account never wins.
    /// PB-97: never a key that was rejected (401 or 403), so autoAssign and the pickers skip it.
    @MainActor static func confirmed() -> Set<String> {
        AIKeyRejected.usable(confirmedRaw(), rejected: rejected())
    }

    @MainActor private static func confirmedRaw() -> Set<String> {
        var out = Set<String>()
        let p = PrepRunner.shared
        if PrepRunner.claudePath != nil && p.loggedIn == true { out.insert(code) }
        if CodexAccount.cliPath != nil && CodexAccount.shared.signedIn == true { out.insert(codex) }
        if p.hasAPIKey { out.insert(api) }
        if p.hasOpenAIKey { out.insert(openai) }
        if p.hasGeminiKey { out.insert(gemini) }
        if !AIRouteCache.shared.downloadedLocalModels().isEmpty { out.insert(local) }
        return out
    }

    /// 0.24.1 (F3, owner 18.11): the AI of every job follows what is connected (AIDefaults.apply) and is saved, so
    /// Settings > AI shows the AI that really runs. Called at launch, when an account's sign-in changes and when a
    /// key is saved or removed.
    /// PB-96: the accounts whose sign-in check has not answered yet (installed, state unknown, as at launch).
    @MainActor static func unchecked() -> Set<String> {
        var out = Set<String>()
        if PrepRunner.claudePath != nil && PrepRunner.shared.loggedIn == nil { out.insert(code) }
        if CodexAccount.cliPath != nil && CodexAccount.shared.signedIn == nil { out.insert(codex) }
        return out
    }

    @MainActor static func autoAssign() {
        // PB-164 (fix round 2): the lookups below are cached; before their first read they are empty and would
        // move every job off Claude Code, Codex and the local model. Wait for that read instead.
        guard AIRouteCache.shared.primed else { AIRouteCache.shared.whenPrimed { autoAssign() }; return }
        let conn = confirmed(), wait = unchecked()
        if let m = SettingsModel.live {
            var n = AIDefaults.apply(m.config.ai, connected: conn, unchecked: wait)
            // PB-52 G2 (S5, spec 8.6): indexing stays on the AI it used when after moves to another AI
            if EvidenceFlag.on(m.config) { n = n.keepingIndexing(from: m.config.ai) }
            if n != m.config.ai { logSwitch(m.config.ai, n); m.config.ai = n }        // the model saves the file
            return
        }
        let c = AppConfigStore.shared.config
        var n = AIDefaults.apply(c.ai, connected: conn, unchecked: wait)
        if EvidenceFlag.on(c) { n = n.keepingIndexing(from: c.ai) }
        guard n != c.ai else { return }
        // PB-164 (fix round 7): written off the main thread (the tips window's tick can get here). The file is read
        // again on the save queue and only the AI routes change, so a setting saved meanwhile is kept; one save at a
        // time. The save updates the config cache and AppConfigStore first, then the switch is logged.
        guard pendingAI != n else { return }
        pendingAI = n
        let old = c.ai
        BackgroundIO.saveQueue.async {
            var cur = AppConfig.load(from: AppPaths.config)
            let changed = cur.ai != n
            if changed { cur.ai = n; try? cur.save(to: AppPaths.config) }
            DispatchQueue.main.async { MainActor.assumeIsolated { pendingAI = nil; if changed { logSwitch(old, n) } } }
        }
    }

    @MainActor private static var pendingAI: AppConfig.AIRoutes?

    /// 0.24.1 (F7): an AI switch in logs/app.log and a fresh settings_snapshot.
    @MainActor static func logSwitch(_ a: AppConfig.AIRoutes, _ b: AppConfig.AIRoutes) {
        let jobs = [("prep", a.prep, b.prep), ("tips", a.tips, b.tips), ("after", a.after, b.after)].filter { $0.1 != $0.2 }
        AppLog.app("AI switched: " + jobs.map { "\($0.0) \($0.1) -> \($0.2)" }.joined(separator: ", "))
        DispatchQueue.main.async { MainActor.assumeIsolated { AnalyticsTracker.shared.snapshotIfDue(force: true) } }
    }

    /// The enabled AIs for the engine, the model on this Mac only when one is downloaded (the engine treats every AI
    /// it has a key or a tool for as connected).
    static func chainForEngine(_ c: AppConfig) -> [String] {
        let localModels = Thread.isMainThread ? AIRouteCache.shared.downloadedLocalModels() : LocalLLM.downloaded()
        return AIChain.enabled(c.ai.chain).filter { $0 != local || !localModels.isEmpty }
    }

    /// The order a job tries its AIs (AIChain.order over the connected ones).
    @MainActor static func order(job: String, config c: AppConfig) -> [String] {
        c.ai.order(job, connected: connected())
    }

    /// The out state of every AI (AIOut).
    static func outStates() -> [String: AIOut.State] { AIOut.parse(read()) }

    /// An AI worth trying now: not out, or its next check is due (its reset time passed).
    static func due(_ r: String) -> Bool { AIOut.due(outStates()[r], now: Date().timeIntervalSince1970) }

    /// PB-96: the out line of `r` (shown or not) no longer matches its state, so the view redraws (AIOut.lineChanged).
    static func outLineChanged(_ r: String, shown: Bool) -> Bool {
        AIOut.lineChanged(shown: shown, outStates()[r], now: Date().timeIntervalSince1970)
    }

    static var accountsPath: String { ((statePath as NSString).deletingLastPathComponent as NSString).appendingPathComponent("ai-accounts.json") }
    /// 0.24.1 (F7): the AI a job really ended on: the last switch of `job` (LT_AI_STAGE) written since `since`, else nil.
    static func switchedTo(job: String, since: Date) -> String? {
        guard let t = try? String(contentsOfFile: switchesPath, encoding: .utf8) else { return nil }
        for line in t.split(separator: "\n").suffix(50).reversed() {
            guard let o = (try? JSONSerialization.jsonObject(with: Data(line.utf8))) as? [String: Any],
                  (o["job"] as? String) == job, let at = o["at"] as? Double, at >= since.timeIntervalSince1970 else { continue }
            return o["to"] as? String
        }
        return nil
    }

    static var switchesPath: String { ((statePath as NSString).deletingLastPathComponent as NSString).appendingPathComponent("ai-switches.jsonl") }

    /// The latest limits an account reported (Claude Code's rate_limit_event, Codex's rate_limits), per account.
    static func noteAccountUsage(_ r: String, _ u: AIAccountUsage.Usage) {
        var o: [String: Any] = [:]
        if let d = FileManager.default.contents(atPath: accountsPath), let x = try? JSONSerialization.jsonObject(with: d) as? [String: Any] { o = x }
        o[r] = AIAccountUsage.encode(u)
        if let d = try? JSONSerialization.data(withJSONObject: o) { try? d.write(to: URL(fileURLWithPath: accountsPath), options: .atomic) }
    }

    /// Never silent: one line per switch (the engine writes the same file, livetips_m0.routing.note_switch).
    static func noteSwitch(job: String, from: String, to: String, reason: String) {
        // S5: error {area ai, code, provider, fallback_to}; the reason is read for its code and never sent
        let code = Analytics.errorCode(message: reason), pf = Analytics.provider(route: from), pt = Analytics.provider(route: to)
        AnalyticsTracker.onMain { AnalyticsTracker.shared.error("ai", code, provider: pf, fallbackTo: pt) }
        let row: [String: Any] = ["at": Date().timeIntervalSince1970, "job": job, "from": from, "to": to, "reason": reason]
        guard let d = try? JSONSerialization.data(withJSONObject: row), var line = String(data: d, encoding: .utf8) else { return }
        line += "\n"
        if let h = FileHandle(forWritingAtPath: switchesPath) {
            h.seekToEndOfFile(); h.write(Data(line.utf8)); try? h.close()
        } else {
            try? line.write(toFile: switchesPath, atomically: true, encoding: .utf8)
        }
    }

    static func markUp(_ r: String) {
        var o = read()
        guard ((o[r] as? [String: Any])?["down"] as? Bool) == true else { return }
        o[r] = ["down": false, "back_at": Date().timeIntervalSince1970]
        write(o)
    }

    /// PB-96: the sign-in check says the account is on: an out for a sign-in problem ends now (a limit stays).
    static func signedInAgain(_ r: String) {
        if AIOut.clearedBySignIn(outStates()[r]) { markUp(r) }
    }

    /// Why a way is out (worth switching), from an error text; nil for a passing error. Same rules as
    /// livetips_m0.routing.out_reason.
    static func outReason(_ r: String, _ text: String) -> String? { AICredit.outReason(r, text) }    // PB-132 fix round 2

    static var hasKey: Bool {
        SecretStore(service: BuildVariant.appBundleID).has(.claudeAPIKey)     // 0.8.7.1: presence only
    }

    /// The way can be tried at all: a key for the API, the Claude Code tool for the account.
    static func available(_ r: String) -> Bool {
        if r == codex { return CodexAccount.cliPath != nil }
        if r == openai { return SecretStore(service: BuildVariant.appBundleID).has(.openaiAPIKey) }
        if r == gemini { return SecretStore(service: BuildVariant.appBundleID).has(.geminiAPIKey) }
        return r == api ? hasKey : r == local ? true : PrepRunner.claudePath != nil
    }

    /// A job on this way can run: the way itself, or with auto-switch the other one.
    static func canRun(job: String, config c: AppConfig) -> Bool {
        let r = c.ai.route(job)
        // 0.10.0 (AI chain, owner 12.11): the chosen AI, or any AI of the chain this job may use
        let avail = Set(([api, code, codex, openai, gemini] as [String]).filter { available($0) } + [local])
        return available(r) || AIChain.order(job: job, chosen: r, chain: c.ai.chain, connected: avail, auto: c.ai.autoSwitch).count > 1
    }

    /// The environment of an engine child process for one job: the way, the switch, the shared state, the key
    /// (to the child only, never written or logged) and the Claude Code tool.
    /// 0.9.6 Б1: the settings the jobs run with (economy mode on: EconomyPlan; an account counts when its tool is
    /// installed, a signed-out account falls to the other way through auto-switch as before).
    static func effective(_ c0: AppConfig) -> AppConfig {
        // 0.24.1 (F3): a job never starts on an AI that is not there: the chosen one when it can run, else the first
        // that can (AIDefaults.pick over the AIs with a key or a tool), the same rule Settings saves.
        var c = c0
        let localModels = Thread.isMainThread ? AIRouteCache.shared.downloadedLocalModels() : LocalLLM.downloaded()
        // PB-97: a rejected key is not there either
        let avail = AIKeyRejected.usable(Set(([api, code, codex, openai, gemini] as [String]).filter { available($0) }
                        + (localModels.isEmpty ? [] : [local])), rejected: rejected())
        // PB-52 G2 (S5, spec 8.6): with the flag on, indexing stays on its AI when `after` is replaced (AIDefaults.runtime)
        c.ai = AIDefaults.runtime(c0.ai, connected: avail, holdIndexing: EvidenceFlag.on(c0))
        let econ = Thread.isMainThread
            ? AIRouteCache.shared.isEconomyOn()
            : Economy.isOn(stateDir: (statePath as NSString).deletingLastPathComponent)
        return EconomyPlan.apply(c, on: econ,
                          accounts: EconomyPlan.Accounts(claude: PrepRunner.claudePath != nil, chatgpt: CodexAccount.cliPath != nil))
    }

    static func env(job: String, config c0: AppConfig, base: [String: String] = ProcessInfo.processInfo.environment) -> [String: String] {
        let c = effective(c0)
        var env = base
        let store = SecretStore(service: BuildVariant.appBundleID)
        if let k = store.get(.claudeAPIKey), !k.isEmpty { env["CLAUDE_API"] = k } else { env.removeValue(forKey: "CLAUDE_API") }
        if let k = store.get(.openaiAPIKey), !k.isEmpty { env["OPENAI_API_KEY"] = k } else { env.removeValue(forKey: "OPENAI_API_KEY") }
        if let k = store.get(.geminiAPIKey), !k.isEmpty { env["GEMINI_API_KEY"] = k } else { env.removeValue(forKey: "GEMINI_API_KEY") }
        if let ws = store.get(.claudeWorkspaceID), !ws.isEmpty { env["CLAUDE_WORKSPACE"] = ws }
        env["LT_AI_JOB"] = job
        env["LT_AI_ROUTE"] = c.ai.route(job)
        env["LT_OPENAI_MODEL"] = c.ai.openaiModel(job)       // 0.9.0: the job's OpenAI model (Settings > AI)
        env["LT_GEMINI_MODEL"] = c.ai.geminiModel(job)       // 0.9.3: the job's Gemini model (Settings > AI)
        env["LT_GEMINI_FALLBACK"] = c.ai.geminiFallback ? "1" : "0"   // 0.9.3: plan B, opt-in (rules/ai.yaml > gemini)
        env["LT_LOCAL_MODEL"] = UserDefaults.standard.string(forKey: "prepLocalModel") ?? "gemma4:26b"   // rules/ai.yaml > local
        env["LT_LOCAL_FALLBACK"] = (job != "tips" && c.ai.localFallback) ? "1" : "0"                      // rules/ai.yaml > fallback
        env["LT_AI_AUTO"] = c.ai.autoSwitch ? "1" : "0"
        // 0.10.0 (AI chain): the enabled AIs in the PM's order; the engine applies the same job rules (AIChain)
        if let d = try? JSONSerialization.data(withJSONObject: chainForEngine(c)), let s = String(data: d, encoding: .utf8) {
            env["LT_AI_CHAIN"] = s
        }
        env["LT_AI_STATE"] = statePath
        env[PromptAdditions.env] = PromptsFile.path      // PB-8 (rules/prompts.yaml): the PM's additions, read by every prompt
        // 0.9.6 (owner): the monthly limits per provider (livetips_m0.cost.ProviderCaps); none set, none sent
        let caps = ProviderLimits.caps(c.providerBudgets)
        if !caps.isEmpty, let d = try? JSONSerialization.data(withJSONObject: caps), let s = String(data: d, encoding: .utf8) {
            env["LT_PROVIDER_CAPS"] = s
        } else { env.removeValue(forKey: "LT_PROVIDER_CAPS") }
        if let cl = PrepRunner.claudePath { env["LT_CLAUDE_CLI"] = cl }
        if let cli = CodexAccount.cliPath { env["LT_CODEX_CLI"] = cli }
        env.removeValue(forKey: "ANTHROPIC_API_KEY")
        return env
    }

    /// PB-92 (CQ3, spec section 7): the judge v2 runs on the After the call route as Settings saved it (never
    /// `effective` or `canRun`, which may move it to another AI), pinned to that one route (QualityJudge.pinEnv).
    static func judgeEnv(config c: AppConfig) -> [String: String] {
        QualityJudge.pinEnv(env(job: "after", config: c), route: c.ai.after, openaiModel: c.ai.openaiAfter, geminiModel: c.ai.geminiAfter)
    }

    /// PB-92: what the judge's rules 12, 13 and 15 need about the saved After the call route. A rejected key (PB-97) or
    /// an AI that is out counts as no route.
    @MainActor static func judgeRoute(config c: AppConfig) -> QualityJudge.Route {
        let r = c.ai.after
        let near = AIUsage.provider(route: r).map { SpendWatch.level($0, config: c) != .ok } ?? false
        return QualityJudge.Route(route: r, available: available(r), due: due(r), rejected: rejected()[r] != nil, nearLimit: near)
    }

    /// For sidecar-config.json (the tips engine and the judge).
    static func sidecarBlock(config c0: AppConfig) -> [String: Any] {
        let c = effective(c0)
        // 2026-11-06: "prep" too: typed questions and the deep folder lookup use the preparation's way and model.
        return ["routes": ["prep": c.ai.prep, "tips": c.ai.tips, "after": c.ai.after], "auto": c.ai.autoSwitch, "state": statePath,
         "chain": chainForEngine(c),        // 0.10.0 (AI chain)
         "openai_models": ["prep": c.ai.openaiPrep, "tips": c.ai.openaiTips, "after": c.ai.openaiAfter],
         "gemini_models": ["prep": c.ai.geminiPrep, "tips": c.ai.geminiTips, "after": c.ai.geminiAfter], "gemini_fallback": c.ai.geminiFallback,
         // ask threads (07.12): the Claude model of the preparation, for the search of a typed question
         "claude_models": ThreadModel.claudeModels(prepModel: UserDefaults.standard.string(forKey: "prepModel")),
         // ask threads B3 (07.12): the thread search may use the web (Settings > AI), off: folders only
         "thread_web": c.threadWeb,
         "claude_cli": PrepRunner.claudePath ?? ""]
    }

    static func name(_ r: String) -> String {
        r == codex ? L("ai.codex.account") : r == openai ? L("ai.route.openai") : r == gemini ? L("ai.route.gemini") : r == local ? L("ai.route.local.model", ["model": UserDefaults.standard.string(forKey: "prepLocalModel") ?? "gemma4:26b"])
            : L(r == api ? "ai.route.api" : "ai.route.code")
    }

    /// One line per way that is out, for Settings > AI; empty when both answer.
    static func statusLines() -> [String] {
        let o = read()
        let t = DateFormatter(); t.dateFormat = "HH:mm"
        return [code, api, openai, codex, gemini, local].compactMap { r in
            guard let s = o[r] as? [String: Any], (s["down"] as? Bool) == true else { return nil }
            let since = (s["since"] as? Double).map { t.string(from: Date(timeIntervalSince1970: $0)) } ?? ""
            let reason = L("ai.reason." + ((s["reason"] as? String) ?? "error"))
            if let u = (s["until"] as? NSNumber)?.doubleValue, u > Date().timeIntervalSince1970 {     // 0.10.0 (AI chain)
                return L("ai.status.outUntilLine", ["route": name(r), "reason": reason, "time": since, "until": t.string(from: Date(timeIntervalSince1970: u))])
            }
            return L("ai.status.out", ["route": name(r), "reason": reason, "time": since])
        }
    }

    /// Checks the ways that are out now (a one-word request each, through the engine) and calls back.
    @MainActor static func checkNow(done: @escaping () -> Void) {
        let c = AppConfigStore.shared.config
        let down = [code, api, openai, codex, gemini].filter { isDown($0) }
        guard !down.isEmpty, !c.engine.sidecarPython.isEmpty, !c.engine.sidecarDir.isEmpty else { done(); return }
        DispatchQueue.global().async {
            for r in down { runPing(r, config: c) }
            DispatchQueue.main.async { done() }
        }
    }

    /// PB-98: one tiny live request on `r` whether or not it is out (Settings > AI > Check on an account); the engine
    /// marks it up or out with the reason. Calls back with true when it answers, false when it is out, nil when the
    /// engine is not set up (no live check possible).
    @MainActor static func ping(_ r: String, done: @escaping (Bool?) -> Void) {
        let c = AppConfig.load(from: AppPaths.config)
        guard !c.engine.sidecarPython.isEmpty, !c.engine.sidecarDir.isEmpty else { done(nil); return }
        DispatchQueue.global().async {
            let ran = runPing(r, config: c)
            let ok: Bool? = ran ? !isDown(r) : nil
            DispatchQueue.main.async { done(ok) }
        }
    }

    // MARK: PB-132 (owner 26.11): no credit or quota

    /// When each route was last checked for credit (this app run; a relaunch checks again, still at most one request).
    @MainActor private static var creditCheckedAt: [String: Double] = [:]
    @MainActor private static var creditChecking = Set<String>()

    /// The cheap check of the AIs the jobs use: a one-word request each (the key check only reads a model list to confirm
    /// the key; no free endpoint that tells a key with no credit is cited yet, PB-132), at most once per 30 minutes per
    /// route (AICredit.checkDue); a check that got no answer or found the route out is not kept (AICredit.keepChecked), so
    /// the next trigger checks again. Only an outage with a reason is written (`--precheck`), so an offline launch moves nothing. Called at launch, when Get ready opens, when a preparation starts or is queued (fix round 5) and when a call starts. Logs and telemetry name only the route,
    /// the provider and the state.
    @MainActor static func checkCredit(_ why: String) {
        guard AIStatusModel.shot == nil, !SheetShots.active else { return }     // offscreen pictures: no requests
        let c = AppConfigStore.shared.config          // PB-164 (fix round 8): the decoded settings, no file read here
        guard !c.engine.sidecarPython.isEmpty, !c.engine.sidecarDir.isEmpty else { return }
        let e = effective(c), now = Date().timeIntervalSince1970
        let before = outStates()
        // fix round 6 (review, 50): each job's backups too (read here, on the main actor)
        let avail = connected()
        let orders = Dictionary(uniqueKeysWithValues: ["prep", "tips", "after"].map { ($0, e.ai.order($0, connected: avail)) })
        // fix round 7 (review, 55): an AI marked out by a real request after its last passed check is due now. Fix
        // round 8: a backup that is out is checked too, so its top-up is seen without Check now
        let outNow = Set(before.keys.filter { AICredit.isOut(before[$0], now: now) })
        let routes = AICredit.checkRoutes(chosen: ["prep": e.ai.prep, "tips": e.ai.tips, "after": e.ai.after],
                                          connected: confirmed(), rejected: Set(rejected().keys), orders: orders, outNow: outNow)
            .filter { AICredit.checkDue(last: creditCheckedAt[$0], now: now, out: outNow.contains($0))
                && !creditChecking.contains($0) }
        guard !routes.isEmpty else { return }
        for r in routes { creditCheckedAt[r] = now; creditChecking.insert(r) }
        DispatchQueue.global().async {
            // fix round 5: an OpenAI or Gemini key is asked on the model of each job that uses it (Settings > AI), so
            // a daily quota on the notes model is not cleared by a pass on a smaller one
            let chosen = ["prep": e.ai.prep, "tips": e.ai.tips, "after": e.ai.after]
            let status = Dictionary(uniqueKeysWithValues: routes.map { r in
                (r, pingStatus(r, config: c, precheck: true, jobs: AICredit.checkJobs(route: r, chosen: chosen, orders: orders).map {
                    "\($0)=" + (r == "gemini" ? c.ai.geminiModel($0) : r == "openai" ? c.ai.openaiModel($0) : "")
                }))
            })
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    let after = outStates()
                    for r in routes {
                        creditChecking.remove(r)
                        let out = AICredit.isOut(after[r])
                        // fix round 2: a check with no answer (offline at launch) is not kept; the next trigger checks
                        // again. Fix round 4: nor is one that found the AI out, so a top-up clears the warning sooner
                        creditCheckedAt[r] = AICredit.keepChecked(status: status[r] ?? nil, out: out, at: now)
                        if out != AICredit.isOut(before[r]) || out {
                            AppLog.app("AI credit check (\(why)): \(r) " + (out ? "no credit or quota" : "ok"))
                        }
                        if out && !AICredit.isOut(before[r]) {
                            AnalyticsTracker.shared.error("ai", "quota", provider: Analytics.provider(route: r))
                        }
                    }
                    AIStatusModel.shared.refresh(force: true)
                }
            }
        }
    }

    @discardableResult
    private static func runPing(_ r: String, config c: AppConfig) -> Bool { pingStatus(r, config: c, precheck: false, jobs: []) == 0 }

    /// The exit status of `routing ping`, nil when it could not start. With `precheck`, AICredit.precheckNoAnswer
    /// means the AI gave no answer; `jobs` ("after=<model>") the models the check asks on an OpenAI or Gemini key.
    private static func pingStatus(_ r: String, config c: AppConfig, precheck: Bool, jobs: [String]) -> Int32? {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: c.engine.sidecarPython)
        p.arguments = ["-m", "livetips_m0.routing", "ping", "--route", r]
            + (precheck ? ["--precheck"] + jobs.flatMap { ["--job", $0] } : [])
        p.currentDirectoryURL = URL(fileURLWithPath: c.engine.sidecarDir)
        var env = env(job: "after", config: c)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        p.environment = env
        p.standardOutput = Pipe(); p.standardError = Pipe()
        guard (try? p.run()) != nil else { return nil }
        p.waitUntilExit()
        return p.terminationStatus
    }
}

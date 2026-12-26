import Foundation

/// Non-secret settings (JSON in ~/Library/Application Support/LiveTips/config.json).
/// Secrets (API keys, tokens) never live here: see SecretStore (Keychain).
/// PB-121 (SX12): the levels of Settings > Tips > Tip frequency. The engine maps them to the gap between automatic tips
/// (rules/diet.yaml > tip_frequency); anything unknown reads as normal.
public enum TipFrequency {
    public static let levels = ["fewer", "normal", "more", "off"]
    public static func clean(_ v: String) -> String { levels.contains(v.lowercased()) ? v.lowercased() : "normal" }
}

public struct AppConfig: Codable, Equatable {
    public struct Models: Codable, Equatable {
        public var classify = "claude-haiku-5-5"
        public var tip = "claude-haiku-5-5"      // 0.8.7: Haiku for live tips (owner, 29.10: fast and cheap enough; Sonnet if tips run late)
        public var analysis = "claude-sonnet-5-5"   // PB-126: not used for any request (notes are fixed on Sonnet in CallEngine); kept so saved configs decode
        public init() {}
    }
    public struct Budget: Codable, Equatable {
        public var callSoftUSD = 2.0
        public var callHardUSD = 5.0
        public var monthlyHardUSD = 100.0
        public init() {}
    }
    /// 0.9.6 (owner, 2026-11-06): a monthly limit and an alert per AI provider with a key (Claude, OpenAI, Gemini
    /// apart). 0 = no limit. At `alertPercent` of the limit the app warns once a month (economy mode is one click
    /// away); at the limit the engine stops using that provider's key (livetips_m0.cost.ProviderCaps).
    public struct ProviderBudget: Codable, Equatable {
        public var monthlyUSD = 0.0
        public var alertPercent = 80.0
        public init() {}
        public init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            monthlyUSD = max(0, (try? c.decodeIfPresent(Double.self, forKey: .monthlyUSD)) ?? 0)
            alertPercent = min(100, max(1, (try? c.decodeIfPresent(Double.self, forKey: .alertPercent)) ?? 80))
        }
    }
    public struct ProviderBudgets: Codable, Equatable {
        public var claude = ProviderBudget()
        public var openai = ProviderBudget()
        public var gemini = ProviderBudget()
        public init() {}
        public init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            claude = (try? c.decodeIfPresent(ProviderBudget.self, forKey: .claude)) ?? ProviderBudget()
            openai = (try? c.decodeIfPresent(ProviderBudget.self, forKey: .openai)) ?? ProviderBudget()
            gemini = (try? c.decodeIfPresent(ProviderBudget.self, forKey: .gemini)) ?? ProviderBudget()
        }
        public subscript(_ provider: String) -> ProviderBudget {
            get { provider == "openai" ? openai : provider == "gemini" ? gemini : claude }
            set { if provider == "openai" { openai = newValue } else if provider == "gemini" { gemini = newValue } else { claude = newValue } }
        }
    }
    /// 0.9.6 (owner): the call agent (livetips_m0.agent, Claude Agent SDK): one session per call for questions the
    /// brief does not answer, with Pacenote's own tools. A feature flag, off by default; never in economy mode.
    public struct CallAgentSettings: Codable, Equatable {
        public var enabled = false
        public var tools = true
        public var model = "claude-sonnet-5-5"
        public var maxUSDPerCall = 1.0
        /// 0.9.6 point 2: background searches when the other side asks what the brief does not cover (off by default)
        public var proactive = false
        public var proactiveUSDPerCall = 0.25
        public init() {}
        public init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            let d = CallAgentSettings()
            enabled = (try? c.decodeIfPresent(Bool.self, forKey: .enabled)) ?? d.enabled
            tools = (try? c.decodeIfPresent(Bool.self, forKey: .tools)) ?? d.tools
            model = (try? c.decodeIfPresent(String.self, forKey: .model)) ?? d.model
            maxUSDPerCall = max(0.05, (try? c.decodeIfPresent(Double.self, forKey: .maxUSDPerCall)) ?? d.maxUSDPerCall)
            proactive = (try? c.decodeIfPresent(Bool.self, forKey: .proactive)) ?? d.proactive
            proactiveUSDPerCall = max(0.01, (try? c.decodeIfPresent(Double.self, forKey: .proactiveUSDPerCall)) ?? d.proactiveUSDPerCall)
        }
    }
    /// 0.9.6 Б3 (point 4, rules/prep.yaml): the research preparation, beta. Owner 2026-11-06 after the A/B (Б4): the
    /// tools on by default (cheaper, the same quality), the check and the parallel research off. Only the Claude ways of
    /// the Preparation job use them.
    public struct PrepAgentSettings: Codable, Equatable {
        public var tools = true          // Pacenote's shared tools (pn_mcp) before grep and Read (on by default, Б4)
        public var verify = false        // a checker with a clean context marks the claims it finds no source for
        public var parallel = false      // an orchestrator with 3-5 researcher subagents
        public var budgetUSD = 1.50      // the preparation's cap on the API way (--max-budget-usd)
        public init() {}
        public init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            let d = PrepAgentSettings()
            tools = (try? c.decodeIfPresent(Bool.self, forKey: .tools)) ?? d.tools
            verify = (try? c.decodeIfPresent(Bool.self, forKey: .verify)) ?? d.verify
            parallel = (try? c.decodeIfPresent(Bool.self, forKey: .parallel)) ?? d.parallel
            budgetUSD = max(0.10, (try? c.decodeIfPresent(Double.self, forKey: .budgetUSD)) ?? d.budgetUSD)
        }
    }
    public struct LocalAI: Codable, Equatable {
        /// Master switch for every local model (embeddings now, a local generative model later).
        public var enabled = true
        /// "embedded" (bge-m3 int8 via ONNX Runtime, default) or "ollama".
        public var engine = "embedded"
        public var ollamaURL = "http://127.0.0.1:11434"
        /// Embedding model name in Ollama (bge-m3 by default; other models need a reindex and new thresholds).
        public var ollamaModel = "bge-m3"
        public init() {}
        public init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            let d = LocalAI()
            enabled = (try? c.decodeIfPresent(Bool.self, forKey: .enabled)) ?? d.enabled
            engine = (try? c.decodeIfPresent(String.self, forKey: .engine)) ?? d.engine
            ollamaURL = (try? c.decodeIfPresent(String.self, forKey: .ollamaURL)) ?? d.ollamaURL
            ollamaModel = (try? c.decodeIfPresent(String.self, forKey: .ollamaModel)) ?? d.ollamaModel
        }
    }
    /// 0.8.2 (owner): which way each job reaches Claude. "code": the PM's Claude account through Claude Code
    /// (the plan's limits, no key); "api": the Claude API key (billed per token, the fastest). Auto-switch: when the
    /// chosen way is out (no credit, the plan limit, signed out), the job uses the other one and goes back once the
    /// chosen one answers again (state/ai-routes.json, shared with the engine).
    public struct AIRoutes: Codable, Equatable {
        public var prep = "code"
        public var tips = "api"
        public var after = "code"
        public var autoSwitch = true
        /// 0.8.5 (owner): when neither Claude way answers, the preparation and the after-the-call jobs use the model
        /// on this Mac (rules/ai.yaml > fallback); never the tips during a call.
        public var localFallback = true
        /// 0.9.0 (owner, 2026-11-04): the OpenAI model of each job when its way is the OpenAI API.
        /// Defaults follow the Claude choice per job: Haiku (tips) ~ gpt-6-luna, Sonnet (prep, after) ~ gpt-6.1-sol.
        public var openaiPrep = "gpt-6.1-sol"
        public var openaiTips = "gpt-6-luna"
        public var openaiAfter = "gpt-6.1-sol"
        /// 0.9.3 (owner, 2026-11-04): the Gemini model of each job when its way is the Gemini API (paid tier).
        /// Tips on Flash-Lite (fast), the preparation and after the call on Flash (balanced).
        public var geminiPrep = "gemini-3.8-flash"
        public var geminiTips = "gemini-3.5-flash-lite"
        public var geminiAfter = "gemini-3.8-flash"
        /// 0.9.3 (owner): plan B, off by default. When the chosen way is out (no credit, the plan limit, a bad key) the
        /// job goes to Gemini. The text of the call then reaches Google; that is why the PM turns it on.
        public var geminiFallback = false
        /// 0.10.0 (AI chain, owner 12.11): one fallback chain for every job (LiveTipsCore/AIChain.swift): the job's
        /// AI first, then the connected AIs in this order, each with its own checkbox. Connected AIs are in it by
        /// default (sending call text to another provider is fine, PM 12.11); `autoSwitch` turns the chain off.
        /// The model on this Mac follows `localFallback` when an older config has no chain.
        public var chain: [AIChain.Entry] = AIChain.defaults()
        /// 0.24.1 (F3, owner 18.11): the AIs that were connected the last time the routes followed them (AIDefaults);
        /// nil until the first look, so an update never takes over a choice.
        public var seen: [String]? = nil
        public var geminiAccountNoticePending = false
        /// PB-52 G2 (S5): the AI that indexes project memory (job `evidence`, only with the flag `evidence_store` on).
        /// nil = the same as after the call; written when the PM picks one, or set to the AI it followed when the
        /// after-call AI is switched by itself (keepingIndexing). It steps only to the model on this Mac.
        public var evidence: String? = nil
        public func order(_ job: String, connected: Set<String>) -> [String] {
            // PB-145 stage 2: through the calls package's route plan, with Pacenote's own order (no change)
            AIRouteAdapter.order(job: job, chosen: route(job), chain: chain, connected: connected, auto: autoSwitch)
        }
        public init() {}
        public init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            let d = AIRoutes()
            prep = (try? c.decodeIfPresent(String.self, forKey: .prep)) ?? d.prep
            tips = (try? c.decodeIfPresent(String.self, forKey: .tips)) ?? d.tips
            after = (try? c.decodeIfPresent(String.self, forKey: .after)) ?? d.after
            autoSwitch = (try? c.decodeIfPresent(Bool.self, forKey: .autoSwitch)) ?? d.autoSwitch
            localFallback = (try? c.decodeIfPresent(Bool.self, forKey: .localFallback)) ?? d.localFallback
            openaiPrep = (try? c.decodeIfPresent(String.self, forKey: .openaiPrep)) ?? d.openaiPrep
            openaiTips = (try? c.decodeIfPresent(String.self, forKey: .openaiTips)) ?? d.openaiTips
            openaiAfter = (try? c.decodeIfPresent(String.self, forKey: .openaiAfter)) ?? d.openaiAfter
            geminiPrep = (try? c.decodeIfPresent(String.self, forKey: .geminiPrep)) ?? d.geminiPrep
            geminiTips = (try? c.decodeIfPresent(String.self, forKey: .geminiTips)) ?? d.geminiTips
            geminiAfter = (try? c.decodeIfPresent(String.self, forKey: .geminiAfter)) ?? d.geminiAfter
            geminiFallback = (try? c.decodeIfPresent(Bool.self, forKey: .geminiFallback)) ?? d.geminiFallback
            // 0.10.0 (AI chain): an older config has no chain: the default order, the local step as it was
            chain = AIChain.normalized((try? c.decodeIfPresent([AIChain.Entry].self, forKey: .chain)) ?? AIChain.defaults(localOn: localFallback))
            seen = (try? c.decodeIfPresent([String].self, forKey: .seen))?.filter { $0 != "agy" }
            let usesGeminiAccount = [prep, tips, after].contains("agy")
            geminiAccountNoticePending = usesGeminiAccount ||
                ((try? c.decodeIfPresent(Bool.self, forKey: .geminiAccountNoticePending)) ?? false)
            evidence = (try? c.decodeIfPresent(String.self, forKey: .evidence)).map(Self.migratedRoute)
            prep = Self.migratedRoute(prep)
            tips = Self.migratedRoute(tips)
            after = Self.migratedRoute(after)
        }
        public static func migratedRoute(_ route: String) -> String { route == "agy" ? "gemini" : route }
        /// PB-52 G2 (S5, spec 8.6): the indexing AI before the after-call AI is changed (the model on this Mac removed or
        /// missing): indexing that follows a local after-call AI (nil) is pinned to the model on this Mac, so it never
        /// moves to a cloud AI the PM did not choose for it; any other value is kept.
        public static func pinnedEvidence(_ evidence: String?, after: String) -> String? {
            evidence ?? (after == "local" ? "local" : nil)
        }
        /// These routes after the after-call AI was changed from `old` (AIDefaults.apply at launch, a sign-in or a key
        /// change): indexing is saved on the AI it ran on before, chosen or followed (any AI, not only the model on this
        /// Mac, review round 4), so it never moves to another AI the PM did not choose for it.
        public func keepingIndexing(from old: AIRoutes) -> AIRoutes {
            guard old.after != after else { return self }
            var r = self; r.evidence = old.route("evidence"); return r
        }
        public func openaiModel(_ job: String) -> String { job == "prep" ? openaiPrep : job == "tips" ? openaiTips : openaiAfter }
        public func geminiModel(_ job: String) -> String { job == "prep" ? geminiPrep : job == "tips" ? geminiTips : geminiAfter }
        public func route(_ job: String) -> String {
            job == "prep" ? prep : job == "tips" ? tips : job == "evidence" ? (evidence ?? after) : after
        }
    }
    /// Engine processes (M1-M2: Python core). Not shown in the UI; set by the installer.
    public struct Engine: Codable, Equatable {
        public var python = ""            // python that runs <appRoot>/src/transcriber.py (MLX Whisper)
        public var sidecarPython = ""     // python with the model-tips engine (livetips_m0)
        public var sidecarDir = ""        // folder that contains livetips_m0/
        public init() {}

        /// 0.8.3: the engine follows the app. An empty or vanished path (the app was renamed or moved) points at what
        /// setup installed (`defaultPython`) and at the app's own engine (`bundleEngine`); a working path, the PM's own
        /// choice included, stays. nil when nothing changes.
        /// PB-156: a path inside another app copy (an older Pacenote.app left in another folder) is replaced too, even
        /// when it exists, so the running app runs its own engine; a path outside any app (a developer checkout, the
        /// PM's own Python) stays. Only when what replaces it exists (`bundleEngine`, `defaultPython`), so a working
        /// path is never swapped for a missing one. A Python counts as another app copy's only when that app has a
        /// Pacenote engine (Contents/Resources/engine), so a Python inside an unrelated app (Xcode.app) stays.
        public func resolved(defaultPython: String, bundleEngine: String, exists: (String) -> Bool) -> Engine? {
            let own = Self.appBundle(of: bundleEngine)
            func foreign(_ p: String, _ replacement: String, pacenoteOnly: Bool = false) -> Bool {
                guard let b = Self.appBundle(of: p), b != own else { return false }
                if pacenoteOnly && !exists((b as NSString).appendingPathComponent("Contents/Resources/engine")) { return false }
                return exists(replacement)
            }
            var e = self
            if e.python.isEmpty || !exists(e.python) || foreign(e.python, defaultPython, pacenoteOnly: true) { e.python = defaultPython }
            if e.sidecarPython.isEmpty || !exists(e.sidecarPython) || foreign(e.sidecarPython, defaultPython, pacenoteOnly: true) { e.sidecarPython = defaultPython }
            if e.sidecarDir.isEmpty || !exists(e.sidecarDir) || foreign(e.sidecarDir, bundleEngine) { e.sidecarDir = bundleEngine }
            return e == self ? nil : e
        }

        /// PB-156: the app bundle (".../Name.app") a path lies inside, nil outside any app. Standardized first, so
        /// "Pacenote.app.bak" or "Pacenote 2.app" is its own bundle, never the same as "Pacenote.app".
        public static func appBundle(of path: String) -> String? {
            let c = ((path as NSString).standardizingPath as NSString).pathComponents
            guard let i = c.indices.dropLast().first(where: { c[$0].hasSuffix(".app") && c[$0 + 1] == "Contents" }) else { return nil }
            return NSString.path(withComponents: Array(c[...i]))
        }

        /// PB-156: the engine's version file, written by bundle.sh at the engine's root
        /// (<app>/Contents/Resources/engine/VERSION, next to spikes/m0). nil outside an app.
        public static func versionFile(sidecarDir: String) -> String? {
            guard let b = appBundle(of: sidecarDir) else { return nil }
            return (b as NSString).appendingPathComponent("Contents/Resources/engine/VERSION")
        }

        /// PB-156: what the repair changed, for its app.log line ("engine folder", "python" or both). nil when nothing.
        public static func repairLabel(from old: Engine, to new: Engine) -> String? {
            let dir = old.sidecarDir != new.sidecarDir
            let py = old.python != new.python || old.sidecarPython != new.sidecarPython
            return dir && py ? "engine folder and python" : dir ? "engine folder" : py ? "python" : nil
        }

        /// PB-156: Settings > Components shows Version mismatch instead of Installed only on the engine row, only when
        /// all its steps are ok and the version check reported a mismatch.
        public static func showsVersionMismatch(groupID: String, allStepsOK: Bool, mismatch: String?) -> Bool {
            groupID == "engine" && allStepsOK && mismatch != nil
        }

        /// PB-156: what `versionMismatch` reports for an engine inside an app without a version file.
        public static let unknownVersion = "unknown"

        /// PB-156: the i18n key and arguments of the line explaining a mismatch, shared by Settings > Components and
        /// the setup checklist.
        public static func mismatchText(_ mismatch: String, appVersion: String) -> (key: String, args: [String: String]) {
            mismatch == unknownVersion
                ? ("cl.engine.mismatch.unknown", ["app": appVersion])
                : ("cl.engine.mismatch", ["engine": mismatch, "app": appVersion])
        }

        /// PB-156: the explanation line under a Components row, or nil. Shown exactly when the pill says Version
        /// mismatch (same gate as `showsVersionMismatch`), so Settings and the setup checklist never show it under
        /// Failed or Installing.
        public static func mismatchLine(groupID: String, allStepsOK: Bool, mismatch: String?,
                                        appVersion: String) -> (key: String, args: [String: String])? {
            guard let mismatch, showsVersionMismatch(groupID: groupID, allStepsOK: allStepsOK, mismatch: mismatch) else { return nil }
            return mismatchText(mismatch, appVersion: appVersion)
        }

        /// PB-156: the engine's version when it is not the app's (`appVersion` is "<version>-<build>", as in the
        /// VERSION file), "unknown" when an engine inside an app has no version file (built before PB-156). nil when
        /// they match, and when nothing can be compared: a developer checkout, a dev binary without a version, no engine.
        public static func versionMismatch(sidecarDir: String, appVersion: String, read: (String) -> String?) -> String? {
            guard !appVersion.isEmpty, let f = versionFile(sidecarDir: sidecarDir) else { return nil }
            let v = read(f)?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
            if v.isEmpty { return unknownVersion }
            return v == appVersion ? nil : v
        }

        /// 0.26.3: the app folder moved from `old` to `new`: the paths inside the old folder follow it; a path outside it
        /// (the PM's own Python, the app's bundled engine) stays. nil when nothing changes.
        public func rebased(from old: String, to new: String) -> Engine? {
            let o = (old as NSString).standardizingPath, n = (new as NSString).standardizingPath
            guard !o.isEmpty, !n.isEmpty, o != n else { return nil }
            func move(_ p: String) -> String {
                let s = (p as NSString).standardizingPath
                return s.hasPrefix(o + "/") ? n + s.dropFirst(o.count) : p
            }
            var e = self
            e.python = move(e.python); e.sidecarPython = move(e.sidecarPython); e.sidecarDir = move(e.sidecarDir)
            return e == self ? nil : e
        }

        /// 0.26.3: what a working engine Python must import. Checked with find_spec, so no package is loaded.
        public static let probeModules = ["anthropic", "yaml", "jsonschema"]
        public static var probeArgs: [String] {
            let mods = probeModules.map { "'\($0)'" }.joined(separator: ", ")
            return ["-c", "import importlib.util as u, sys; sys.exit(0 if all(u.find_spec(m) for m in (\(mods),)) else 1)"]
        }

        /// 0.26.3: a Python that exists but cannot import what the engine needs (another Python left in the config, so
        /// "No module named 'anthropic'" while Settings > Components says Installed) is replaced by setup's own
        /// (`defaultPython`), but only when that one works. A working path, the PM's own choice included, stays.
        /// `works` runs the interpreter: callers run this off the main thread. nil when nothing changes.
        public func healed(defaultPython: String, works: (String) -> Bool) -> Engine? {
            var cache: [String: Bool] = [:]
            func ok(_ py: String) -> Bool {
                if let v = cache[py] { return v }
                let v = !py.isEmpty && works(py); cache[py] = v; return v
            }
            var e = self
            if e.python != defaultPython, !ok(e.python), ok(defaultPython) { e.python = defaultPython }
            if e.sidecarPython != defaultPython, !ok(e.sidecarPython), ok(defaultPython) { e.sidecarPython = defaultPython }
            return e == self ? nil : e
        }
    }
    public var engine = Engine()
    /// How people address the PM on calls (any form); the "your turn" trigger.
    public var nameAliases: [String] = []
    /// 0.10.0 (owner 12.11, Settings > Transcription > Dictionary): the PM's own words for the transcript. The correct
    /// words go to Whisper's prompt first; the "heard as" variants are replaced in the transcript (recorder/src/transcriber.py).
    public var dictionary: [DictionaryEntry] = []
    public var models = Models()
    public var ai = AIRoutes()
    public var budget = Budget()
    public var providerBudgets = ProviderBudgets()     // 0.9.6
    public var callAgent = CallAgentSettings()         // 0.9.6
    public var prepAgent = PrepAgentSettings()         // 0.9.6 Б3
    public var localAI = LocalAI()
    public var uiLanguage = "en"           // en | uk
    public var stealthDefault = true
    public var showInDock = true
    public var appearance = "system"       // 0.9.6 (owner): system | light | dark, Settings > General (the mode)
    /// Redesign block 1 (2026-11-18): roadbook | broadsheet | volya (PB-74), Settings > General > Appearance.
    /// PB-152 (0.28.0): a fresh config, a config without a style and "classic" (theme pass, 19.11) read as the build's
    /// default (PNDefaultStyle in Info.plist, AppConfig.buildDefaultStyle).
    public var appearanceStyle = AppConfig.buildDefaultStyle
    /// PB-152 (0.28.0): the one-time move from Roadbook to the build default ran on this config (an older config has no key).
    public var appearanceStyleBuildPass = true
    /// 0.32.0 (owner 10.12): the one-time move of the Volya build from its old defaults (Roadbook, then Broadsheet) to the
    /// Volya style ran on this config. Only a build whose default is Volya moves anything.
    public var appearanceStyleVolyaPass = true
    /// Owner 24.12: the Dev build opens in Daybook. The one-time move of a build whose default is Daybook from its old
    /// default (Volya, or Roadbook and Broadsheet on a config that never ran the Volya pass) ran on this config.
    public var appearanceStyleDaybookPass = true
    /// PB-152: the styles a build may default to (bundle.sh PACENOTE_DEFAULT_STYLE).
    public static let buildStyles = ["roadbook", "broadsheet", "volya", "daybook"]
    /// PB-152: the Info.plist value read as a default style; missing or unknown (swift run, CoreChecks) is Broadsheet.
    public static func defaultStyle(plist value: Any?) -> String {
        if let s = value as? String, buildStyles.contains(s) { return s }
        return "broadsheet"
    }
    /// PB-152: this build's default style (Info.plist PNDefaultStyle, written by bundle.sh).
    public static let buildDefaultStyle = defaultStyle(plist: Bundle.main.object(forInfoDictionaryKey: "PNDefaultStyle"))
    /// PB-152: the style a decoded config ends on. nil (no key) and "classic" take the build default; once per config
    /// (passDone false) Roadbook moves to the build default when that is not Roadbook. Any other value is kept as is.
    public static func resolvedStyle(stored: String?, passDone: Bool, buildDefault: String, volyaPassDone: Bool = true,
                                     daybookPassDone: Bool = true) -> String {
        guard let s = stored, s != "classic" else { return buildDefault }
        if !passDone && s == "roadbook" { return buildDefault }
        // 0.32.0 (owner 10.12): the Volya build opens in the Volya style; once per config its old defaults move there
        if !volyaPassDone && buildDefault == "volya" && (s == "roadbook" || s == "broadsheet") { return buildDefault }
        // Owner 24.12: the Dev build opens in Daybook; once per config its old default (Volya, and the defaults before it on a
        // config that never ran the Volya pass) moves there. A style picked after that is kept; no other build moves anything.
        if !daybookPassDone && buildDefault == "daybook"
            && (s == "volya" || (!volyaPassDone && (s == "roadbook" || s == "broadsheet"))) { return buildDefault }
        return s
    }
    public var floatingCallControls = true
    /// Theme pass stage 4 (2026-11-19): how live tips show during a call. "window" is the tips window as before,
    /// "card" is the compact card under the camera (one tip at a time, Expand opens the window). Unknown reads as "window".
    public var tipsWindowMode = "window"
    public static let tipsWindowModes = ["window", "card"]
    /// 0.25 (R5): the languages new calls start with ("uk", "en", "uk+en"; the first is the main one). Empty is
    /// Ukrainian, as before; a project whose client speaks English still starts in English.
    public var callLanguage = ""
    public var notionWriteSummary = false
    /// 2026-10-26: where meeting pages go when the project has no Control Tower config (a data source id
    /// chosen or created in Settings or the welcome tour) and its name for the UI.
    public var notionMeetingsDB = ""
    public var notionMeetingsName = ""
    /// 0.8.6 (C): a project without a Control Tower config may write its meeting pages to another database
    /// (project slug -> data source id); empty = the default above.
    public var notionMeetingsDBByProject: [String: String] = [:]   // 0.8.7 (F3): read once for the migration, then empty
    /// 0.8.7 (F3): one Meetings database for all projects; the project is a property of the page. The property's name
    /// (select, multi_select, relation or text) and the risks database live here too; ids never go to git.
    public var notionMeetingsProp = ""
    public var notionRisksDB = ""
    public var notionRisksName = ""
    public var notionRisksProp = ""
    /// 0.8.8 (rules/decisions.yaml): the Decisions database, its Project property, and the Workspace property of each
    /// database (tasks keep theirs in notionTasks). "" = the property named Workspace, when there is one.
    public var notionDecisionsDB = ""
    public var notionDecisionsName = ""
    public var notionDecisionsProp = ""
    public var notionMeetingsWsProp = ""
    public var notionRisksWsProp = ""
    public var notionDecisionsWsProp = ""
    /// 0.8.8: "Add automatically after each call" for Risks and Decisions, off by default (Tasks: notionTasks.autoAdd).
    public var notionRisksAutoAdd = false
    public var notionDecisionsAutoAdd = false
    /// Shown once in Settings > Integrations > Notion after the migration; empty when there is nothing to say.
    public var notionMigrationNote = ""
    /// 0.8.7 (I, rules/crm.yaml): the CRM connection. The key itself is only in the Keychain.
    public var crm = CRMSettings()
    /// 0.8.7 (H, rules/sales.yaml > prep.sections.company): company web search during sales preparation.
    public var salesWebSearch = true
    /// Ask threads B3 (owner 07.12): a thread's search may look on the web (Settings > AI). Only a short query of
    /// the question goes out, never the call lines or the files.
    public var threadWeb = true
    /// 0.8.7 (M, rules/usage.yaml): the local log of which features are used (Settings > General > Privacy).
    public var usageLog = true
    /// 0.9.4 (owner, rules/usage.yaml > telemetry): send the usage log to the author once a week: only event names and
    /// small numbers of complete days since it was turned on (Settings > General > Privacy).
    /// 0.10.1 (A6, owner decision D15): on by default, for new installs and once for updates.
    public var shareUsage = true
    /// 0.10.1 (A6): the on-by-default was applied to this config (a config written before 0.10.1 has no such key).
    public var shareUsageDefaulted = true
    /// 0.10.1 (A6): an update switched sharing on; the app says so once at launch.
    public var shareUsageNote = false
    /// PB-93 (CQ4, spec PB-90 8.3 and 9): Rate tips on some calls. With Help improve Pacenote it lets the judge's scores
    /// go (tip_scored, the judge part of call_quality). On by default; the Settings row comes with the judge (CQ3).
    public var shareQuality = true
    /// 0.8.6 (D, rules/notion-tasks.yaml): the PM's Notion tasks in On you.
    public var notionTasks = NotionTasksSettings()
    /// Speaker identification on the other side's audio (local voice prints, as in the skill).
    public var speakersEnabled = true
    /// M2: a second request when Claude is slow to start answering (the first good answer wins).
    public var hedgeEnabled = true
    /// 2026-10-23: tips for a question to anyone on the call (not only to you) when the brief or the
    /// project state holds an answer you could give or add.
    public var answerAny = true
    /// PB-121 (SX12): how often automatic tips come: fewer | normal | more | off (Help Now always works).
    public var tipFrequency = "normal"
    /// PB-149 (owner 29.11): Settings > AI > Tips > Agreement check, a card when the other side contradicts an earlier
    /// agreement. On by default; when turned off, nothing of the check runs in a call.
    public var agreementCheck = true
    /// PB-15 A7 (spec 5.4, Decision 6 (a)): the person's own call analysis after each call (`analysis.auto`). nil until
    /// the person sets it: then the default of CallAnalysisJob.autoDefault (A13: on when an organization has set a
    /// standard, off in a personal space).
    public var analysisAuto: Bool? = nil
    /// PB-15 A9 (spec 5.4): the first-run note of call analysis (`analysis.first_run`) was shown; it shows once.
    public var analysisFirstRunSeen = false
    /// 2026-10-26 (owner): consent when a recording starts, both off by default. Say: macOS speaks the
    /// message through the speakers so the others hear it via the microphone. Chat: the message is copied
    /// for the meeting chat (paste it with Command-V).
    public var consentSay = false
    public var consentChat = false
    public var consentTextEN = "Hi all, a note-taking assistant on my computer transcribes this call for my notes. Tell me if you would rather I turn it off."
    public var consentTextUK = "Привіт усім, помічник на моєму комп'ютері транскрибує цей дзвінок для моїх нотаток. Скажіть, якщо краще його вимкнути."
    /// 0.9.5 (owner): the consent message when the call is also recorded (sound or screen), said or copied the same way.
    public var consentRecTextEN = "Hi all, an assistant on my computer transcribes and records this call for my notes. Tell me if you would rather I turn it off."
    public var consentRecTextUK = "Привіт усім, помічник на моєму комп'ютері транскрибує і записує цей дзвінок для моїх нотаток. Скажіть, якщо краще його вимкнути."
    /// 0.9.5 (owner): Settings > Call recording (the sound, or the sound and the screen, in <project>/video/).
    public var recording = RecordingSettings()
    /// The work folder connected to Cowork: project folders and the Notion mirror (_notion/) live here.
    public var workRoot = ""
    /// Advanced override; empty = <workRoot>/Tools/LiveTips (or Application Support without a work folder).
    public var appRoot = ""
    /// Model ids the API returned on the last successful key test (for the model pickers).
    public var knownModels: [String] = []
    /// PB-52 G2: feature flags, {"evidence_store": true}. nil = none set (and not written, so config.json does not change
    /// while every flag is off). The engine reads the same key from this file (`--config`, livetips_m0.evidence.enabled).
    public var features: [String: Bool]? = nil
    /// PB-52 G2 (S5): the settings of project memory (ceilings, topic summaries, AI reading, pause); nil until the PM
    /// changes one, so config.json does not change while the flag is off.
    public var evidencePrefs: EvidencePrefs? = nil
    public init() {}

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let d = AppConfig()
        engine = (try? c.decode(Engine.self, forKey: .engine)) ?? d.engine
        nameAliases = (try? c.decode([String].self, forKey: .nameAliases)) ?? d.nameAliases
        dictionary = (try? c.decode([DictionaryEntry].self, forKey: .dictionary)) ?? d.dictionary
        models = (try? c.decode(Models.self, forKey: .models)) ?? d.models
        if let a = try? c.decode(AIRoutes.self, forKey: .ai) { ai = a } else {
            // Before 0.8.2 the preparation's way was a separate switch; keep what the PM chose there.
            ai = d.ai
            if UserDefaults.standard.object(forKey: "prepUseAPI") != nil { ai.prep = UserDefaults.standard.bool(forKey: "prepUseAPI") ? "api" : "code" }
        }
        budget = (try? c.decode(Budget.self, forKey: .budget)) ?? d.budget
        providerBudgets = (try? c.decode(ProviderBudgets.self, forKey: .providerBudgets)) ?? d.providerBudgets
        callAgent = (try? c.decode(CallAgentSettings.self, forKey: .callAgent)) ?? d.callAgent
        prepAgent = (try? c.decode(PrepAgentSettings.self, forKey: .prepAgent)) ?? d.prepAgent
        localAI = (try? c.decode(LocalAI.self, forKey: .localAI)) ?? d.localAI
        uiLanguage = (try? c.decode(String.self, forKey: .uiLanguage)) ?? d.uiLanguage
        stealthDefault = (try? c.decode(Bool.self, forKey: .stealthDefault)) ?? d.stealthDefault
        showInDock = (try? c.decode(Bool.self, forKey: .showInDock)) ?? d.showInDock
        appearance = (try? c.decode(String.self, forKey: .appearance)) ?? d.appearance
        // Theme pass (19.11, owner): Classic left the style picker; whoever was on it moves to the default at the next start.
        // The Classic look itself stays in the code (PNStyle.classic) for the shot modes.
        // PB-152 (0.28.0): once per config, Roadbook moves to the build default (Broadsheet in the standard build); a style
        // picked after that is kept. The mode (appearance) is never touched.
        appearanceStyle = AppConfig.resolvedStyle(stored: try? c.decode(String.self, forKey: .appearanceStyle),
                                                  passDone: (try? c.decode(Bool.self, forKey: .appearanceStyleBuildPass)) == true,
                                                  buildDefault: d.appearanceStyle,
                                                  volyaPassDone: (try? c.decode(Bool.self, forKey: .appearanceStyleVolyaPass)) == true,
                                                  daybookPassDone: (try? c.decode(Bool.self, forKey: .appearanceStyleDaybookPass)) == true)
        appearanceStyleBuildPass = true
        appearanceStyleVolyaPass = true
        appearanceStyleDaybookPass = true
        floatingCallControls = (try? c.decode(Bool.self, forKey: .floatingCallControls)) ?? d.floatingCallControls
        tipsWindowMode = (try? c.decode(String.self, forKey: .tipsWindowMode)) ?? d.tipsWindowMode
        if !AppConfig.tipsWindowModes.contains(tipsWindowMode) { tipsWindowMode = d.tipsWindowMode }
        callLanguage = (try? c.decode(String.self, forKey: .callLanguage)) ?? d.callLanguage
        notionWriteSummary = (try? c.decode(Bool.self, forKey: .notionWriteSummary)) ?? d.notionWriteSummary
        notionMeetingsDB = (try? c.decode(String.self, forKey: .notionMeetingsDB)) ?? d.notionMeetingsDB
        notionMeetingsName = (try? c.decode(String.self, forKey: .notionMeetingsName)) ?? d.notionMeetingsName
        notionMeetingsDBByProject = (try? c.decode([String: String].self, forKey: .notionMeetingsDBByProject)) ?? d.notionMeetingsDBByProject
        notionMeetingsProp = (try? c.decode(String.self, forKey: .notionMeetingsProp)) ?? d.notionMeetingsProp
        notionRisksDB = (try? c.decode(String.self, forKey: .notionRisksDB)) ?? d.notionRisksDB
        notionRisksName = (try? c.decode(String.self, forKey: .notionRisksName)) ?? d.notionRisksName
        notionRisksProp = (try? c.decode(String.self, forKey: .notionRisksProp)) ?? d.notionRisksProp
        notionMigrationNote = (try? c.decode(String.self, forKey: .notionMigrationNote)) ?? d.notionMigrationNote
        notionDecisionsDB = (try? c.decode(String.self, forKey: .notionDecisionsDB)) ?? d.notionDecisionsDB
        notionDecisionsName = (try? c.decode(String.self, forKey: .notionDecisionsName)) ?? d.notionDecisionsName
        notionDecisionsProp = (try? c.decode(String.self, forKey: .notionDecisionsProp)) ?? d.notionDecisionsProp
        notionMeetingsWsProp = (try? c.decode(String.self, forKey: .notionMeetingsWsProp)) ?? d.notionMeetingsWsProp
        notionRisksWsProp = (try? c.decode(String.self, forKey: .notionRisksWsProp)) ?? d.notionRisksWsProp
        notionDecisionsWsProp = (try? c.decode(String.self, forKey: .notionDecisionsWsProp)) ?? d.notionDecisionsWsProp
        notionRisksAutoAdd = (try? c.decode(Bool.self, forKey: .notionRisksAutoAdd)) ?? d.notionRisksAutoAdd
        notionDecisionsAutoAdd = (try? c.decode(Bool.self, forKey: .notionDecisionsAutoAdd)) ?? d.notionDecisionsAutoAdd
        crm = (try? c.decode(CRMSettings.self, forKey: .crm)) ?? d.crm
        salesWebSearch = (try? c.decode(Bool.self, forKey: .salesWebSearch)) ?? d.salesWebSearch
        threadWeb = (try? c.decode(Bool.self, forKey: .threadWeb)) ?? d.threadWeb
        usageLog = (try? c.decode(Bool.self, forKey: .usageLog)) ?? d.usageLog
        shareUsage = (try? c.decode(Bool.self, forKey: .shareUsage)) ?? d.shareUsage
        shareUsageNote = (try? c.decode(Bool.self, forKey: .shareUsageNote)) ?? false
        if (try? c.decode(Bool.self, forKey: .shareUsageDefaulted)) != true {
            // 0.10.1 (A6, D15): an older config. Sharing goes on once, unless the local usage log itself is off (a clear
            // "keep it to myself"); the app tells the PM at the next launch, with the way to turn it off.
            if usageLog && !shareUsage { shareUsage = true; shareUsageNote = true }
        }
        shareUsageDefaulted = true
        shareQuality = (try? c.decode(Bool.self, forKey: .shareQuality)) ?? d.shareQuality
        migrateMeetingsDBs()
        notionTasks = (try? c.decode(NotionTasksSettings.self, forKey: .notionTasks)) ?? d.notionTasks
        speakersEnabled = (try? c.decode(Bool.self, forKey: .speakersEnabled)) ?? d.speakersEnabled
        hedgeEnabled = (try? c.decode(Bool.self, forKey: .hedgeEnabled)) ?? d.hedgeEnabled
        answerAny = (try? c.decode(Bool.self, forKey: .answerAny)) ?? d.answerAny
        tipFrequency = TipFrequency.clean((try? c.decode(String.self, forKey: .tipFrequency)) ?? d.tipFrequency)
        agreementCheck = (try? c.decode(Bool.self, forKey: .agreementCheck)) ?? d.agreementCheck
        analysisAuto = (try? c.decodeIfPresent(Bool.self, forKey: .analysisAuto)) ?? nil
        analysisFirstRunSeen = (try? c.decode(Bool.self, forKey: .analysisFirstRunSeen)) ?? d.analysisFirstRunSeen
        consentSay = (try? c.decode(Bool.self, forKey: .consentSay)) ?? d.consentSay
        consentChat = (try? c.decode(Bool.self, forKey: .consentChat)) ?? d.consentChat
        consentTextEN = (try? c.decode(String.self, forKey: .consentTextEN)) ?? d.consentTextEN
        consentTextUK = (try? c.decode(String.self, forKey: .consentTextUK)) ?? d.consentTextUK
        recording = (try? c.decode(RecordingSettings.self, forKey: .recording)) ?? d.recording
        consentRecTextEN = (try? c.decode(String.self, forKey: .consentRecTextEN)) ?? d.consentRecTextEN
        consentRecTextUK = (try? c.decode(String.self, forKey: .consentRecTextUK)) ?? d.consentRecTextUK
        workRoot = (try? c.decode(String.self, forKey: .workRoot)) ?? d.workRoot
        appRoot = (try? c.decode(String.self, forKey: .appRoot)) ?? d.appRoot
        knownModels = (try? c.decode([String].self, forKey: .knownModels)) ?? d.knownModels
        features = try? c.decodeIfPresent([String: Bool].self, forKey: .features)
        evidencePrefs = try? c.decodeIfPresent(EvidencePrefs.self, forKey: .evidencePrefs)
    }

    /// 0.8.7 (F3): per-project meeting databases become one. The most used database wins (the old default counts
    /// once, ties go to the default); a one-time note names the projects that wrote elsewhere. Returns the note.
    @discardableResult
    public mutating func migrateMeetingsDBs() -> String {
        let per = notionMeetingsDBByProject.filter { !$0.value.isEmpty }
        notionMeetingsDBByProject = [:]
        guard !per.isEmpty else { return "" }
        var count: [String: Int] = [:]
        if !notionMeetingsDB.isEmpty { count[notionMeetingsDB, default: 0] += 1 }
        for v in per.values { count[v, default: 0] += 1 }
        let best = count.max { a, b in a.value != b.value ? a.value < b.value : (b.key == notionMeetingsDB) } ?? (notionMeetingsDB, 0)
        if best.key != notionMeetingsDB { notionMeetingsDB = best.key; notionMeetingsName = "" }
        let moved = per.filter { $0.value != best.key }.keys.sorted()
        notionMigrationNote = moved.isEmpty ? "all" : moved.joined(separator: ", ")
        return notionMigrationNote
    }

    /// PB-278 (review round 1): the folder under <work folder>/Tools. "LiveTips" for Prod and the own build (as before);
    /// a variant with ownDataFolder (Dev) gets its own ("LiveTips-dev"), so Dev never writes into Prod's data.
    public static let defaultDataFolder = "LiveTips"
    public static var dataFolder: String {
        let d = BuildVariant.current.dataFolder
        return d.isEmpty ? defaultDataFolder : d
    }

    /// Where control/ and state/ live. Inside the work folder by default, so the Cowork skill sees the status.
    public func effectiveAppRoot(appSupport: String, dataFolder: String = AppConfig.dataFolder) -> String {
        if !appRoot.isEmpty { return (appRoot as NSString).expandingTildeInPath }
        if !workRoot.isEmpty { return ((workRoot as NSString).expandingTildeInPath as NSString).appendingPathComponent("Tools/" + dataFolder) }
        return appSupport
    }

    /// Default model choices when the API was not asked yet.
    public static let fallbackModels = ["claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5", "claude-sonnet-5", "claude-opus-5"]

    /// PB-164: thread-safe mtime/size/inode cache for config.json so AppConfig is decoded once and only re-read when
    /// the file changes on disk or Settings saves it.
    private final class ConfigCache: @unchecked Sendable {
        /// `fallback`: the defaults kept after a failed read with no good copy yet (review round 10). The main thread is
        /// served it (it never goes back to the disk on its own), but it is never a hit for a disk read, so the next
        /// refresh reads the file again.
        struct Entry { var stamp: FileStamp?; var config: AppConfig; var fallback = false }
        let lock = NSLock()
        /// PB-164 (fix round 5): one reader at a time decodes a file version; the next reader finds it in `entries`.
        let loadLock = NSLock()
        var entries: [String: Entry] = [:]
        /// Bumped by every save: a read that started before a save never replaces what the save stored.
        var generations: [String: Int] = [:]
        var decodes = 0
        var mainReads = 0
    }
    private static let cache = ConfigCache()
    /// Hook called on save (e.g. AppConfigStore in the app updates its @Published copy immediately).
    nonisolated(unsafe) public static var onSave: ((URL, AppConfig) -> Void)?

    public static var decodeCount: Int {
        cache.lock.lock(); defer { cache.lock.unlock() }; return cache.decodes
    }

    public static func resetCache() {
        cache.lock.lock(); defer { cache.lock.unlock() }
        cache.entries.removeAll()
        cache.generations.removeAll()
        cache.decodes = 0
        cache.mainReads = 0
    }

    /// PB-164 (fix round 5): how many saves `url` has had in this process. A background read takes it before reading
    /// and publishes its result only while it is unchanged (`isCurrent`), so a slow poll never undoes a Settings save.
    public static func generation(for url: URL) -> Int {
        let key = url.standardizedFileURL.path
        cache.lock.lock(); defer { cache.lock.unlock() }
        return cache.generations[key] ?? 0
    }

    public static func isCurrent(_ generation: Int, for url: URL) -> Bool { Self.generation(for: url) == generation }

    /// A read for publishing: the config and the save generation it is valid for.
    public static func loadVersioned(from url: URL) -> (config: AppConfig, generation: Int) {
        let gen = generation(for: url)
        return (load(from: url), gen)
    }

    /// Pure in-memory read of the last loaded/saved config for `url` (no file system access).
    public static func cached(from url: URL) -> AppConfig? {
        let key = url.standardizedFileURL.path
        cache.lock.lock(); defer { cache.lock.unlock() }
        return cache.entries[key]?.config
    }

    /// Review round 10: set by the app once its refresher (`ConfigRefresh`) keeps the cache current off the main thread
    /// (every 2 s and on every save). From then on a main-thread `load` is a memory read: no `stat`, no file, even on a
    /// cloud folder. Off in CoreChecks and the command line modes, which have no refresher.
    nonisolated(unsafe) public static var mainServesCache = false

    public static func load(from url: URL) -> AppConfig {
        if Thread.isMainThread {
            if mainServesCache, let c = cached(from: url) { return c }
            return mainRead(from: url)
        }
        return loadFromDisk(url)
    }

    /// The main thread's read when nothing is cached yet (the first one at launch) or no refresher runs (CoreChecks,
    /// the command line modes). The call graph guard does not follow it (MainThreadIOBaseline.coldReads); CoreChecks
    /// checks at run time that a warm cache never gets here.
    static func mainRead(from url: URL) -> AppConfig {
        cache.lock.lock(); cache.mainReads += 1; cache.lock.unlock()
        return loadFromDisk(url)
    }

    /// How many main-thread reads went to disk (`mainRead`), for CoreChecks.
    public static var mainReadCount: Int { cache.lock.lock(); defer { cache.lock.unlock() }; return cache.mainReads }

    /// A failed read (the caller holds `cache.lock`): the last good config, else the defaults kept as a fallback entry.
    private static func fallbackLocked(_ key: String) -> AppConfig {
        if let e = cache.entries[key] { return e.config }
        cache.entries[key] = ConfigCache.Entry(stamp: nil, config: AppConfig(), fallback: true)
        return AppConfig()
    }

    private static func loadFromDisk(_ url: URL) -> AppConfig {
        let key = url.standardizedFileURL.path
        var stamp: FileStamp?
        switch FileStamp.probe(path: key) {
        case .stamp(let s): stamp = s
        case .missing: stamp = nil
        case .failed:
            // PB-164 (fix round 4): the file's details could not be read now (not "no such file"): keep the last good
            // config and look again next time, instead of taking the defaults
            cache.lock.lock(); defer { cache.lock.unlock() }
            return fallbackLocked(key)
        }
        cache.lock.lock()
        if let entry = cache.entries[key], entry.stamp == stamp, !entry.fallback {
            cache.lock.unlock()
            return entry.config
        }
        cache.lock.unlock()
        // PB-164 (fix round 5): readers of the same version wait for the one decoding it instead of decoding it again
        cache.loadLock.lock(); defer { cache.loadLock.unlock() }
        // look again: the reader before this one may have stored a newer version while this one waited
        switch FileStamp.probe(path: key) {
        case .stamp(let s): stamp = s
        case .missing: stamp = nil
        case .failed: break
        }
        cache.lock.lock()
        let startGen = cache.generations[key] ?? 0
        if let entry = cache.entries[key], entry.stamp == stamp, !entry.fallback {
            cache.lock.unlock()
            return entry.config
        }
        cache.lock.unlock()
        let decoded: AppConfig
        if stamp != nil {
            // PB-164 (fix round 3): the file is there but could not be read now (Drive syncing it, a save in
            // progress): keep the last good config and read again next time, instead of remembering the defaults.
            guard let d = try? Data(contentsOf: url) else {
                cache.lock.lock(); defer { cache.lock.unlock() }
                return fallbackLocked(key)
            }
            // a half-synced file that does not decode keeps the last good config too. Review round 10: and nothing is
            // remembered under this file version, so the next load reads it again instead of keeping the fallback
            guard let c = try? JSONDecoder().decode(AppConfig.self, from: d) else {
                cache.lock.lock(); defer { cache.lock.unlock() }
                return fallbackLocked(key)
            }
            decoded = c
        } else {
            decoded = AppConfig()
        }
        cache.lock.lock(); defer { cache.lock.unlock() }
        if stamp != nil { cache.decodes += 1 }
        // a save landed while this read ran: the save's config is newer, keep it and return it
        if (cache.generations[key] ?? 0) != startGen, let saved = cache.entries[key] { return saved.config }
        cache.entries[key] = ConfigCache.Entry(stamp: stamp, config: decoded)
        return decoded
    }

    public func save(to url: URL) throws {
        try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        let enc = JSONEncoder()
        enc.outputFormatting = [.prettyPrinted, .sortedKeys]
        try enc.encode(self).write(to: url, options: .atomic)
        let key = url.standardizedFileURL.path
        let stamp = FileStamp.of(path: key)
        Self.cache.lock.lock()
        Self.cache.entries[key] = ConfigCache.Entry(stamp: stamp, config: self)
        Self.cache.generations[key, default: 0] += 1
        Self.cache.lock.unlock()
        Self.onSave?(url, self)
    }
}

/// 0.8.7 (I, rules/crm.yaml). No secret here: the service key is in the Keychain (SecretStore.Key.hubspotKey).
/// 0.10.0 (owner 12.11): one row of Settings > Transcription > Dictionary: the correct word and what Whisper hears
/// instead (optional, any number of variants).
public struct DictionaryEntry: Codable, Equatable, Identifiable {
    public var id: String
    public var word: String
    public var heard: [String]
    public init(id: String = UUID().uuidString, word: String = "", heard: [String] = []) { self.id = id; self.word = word; self.heard = heard }
    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = (try? c.decode(String.self, forKey: .id)) ?? UUID().uuidString
        word = (try? c.decode(String.self, forKey: .word)) ?? ""
        heard = (try? c.decode([String].self, forKey: .heard)) ?? []
    }

    /// "Lumen field, Lumin field" -> ["Lumen field", "Lumin field"].
    public static func split(_ text: String) -> [String] {
        text.split(separator: ",").map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
    }
    public var heardText: String { heard.joined(separator: ", ") }

    /// What the recorder reads (<app folder>/config.json "dictionary"): rows with a word, trimmed, the word once, a
    /// variant equal to the word dropped. The recorder cleans the same way again (transcriber.dictionary_entries).
    public static func core(_ entries: [DictionaryEntry]) -> [[String: Any]] {
        var out: [[String: Any]] = [], seen = Set<String>()
        for e in entries {
            let w = e.word.split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
            guard !w.isEmpty, seen.insert(w.lowercased()).inserted else { continue }
            var hs: [String] = [], hseen = Set<String>()
            for h in e.heard {
                let x = h.split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
                if !x.isEmpty && x.lowercased() != w.lowercased() && hseen.insert(x.lowercased()).inserted { hs.append(x) }
            }
            out.append(["word": w, "heard": hs])
        }
        return out
    }
}

public struct CRMSettings: Codable, Equatable {
    public var provider = "hubspot"
    public var account = ""            // the portal's name from the last good test, for the card
    public var lastTest = ""           // ISO 8601
    public var missingScopes: [String] = []
    public var transcriptInNote = false
    // 0.8.7 (I6.2-I6.5): matching, owner, write defaults, qualification fields (new keys with defaults)
    public var matchByDomain = true
    public var ownerAuto = true            // pick the owner by the user's email until the PM chooses one
    public var ownerId = ""
    public var ownerName = ""
    public var writeNote = true
    public var writeDeal = true
    public var writeTask = true
    public var writeCall = true            // H2: the Call engagement is ticked in Update HubSpot
    public var autoLogCall = false         // H2: log the call by itself after it ends; off until the PM turns it on
    public var callDirection = "OUTBOUND"  // H2: OUTBOUND or INBOUND
    public var proposeLeads = false        // H3: Update HubSpot also proposes a Lead (needs the leads scopes); off until the PM turns it on
    public var autoCreateContacts = false  // H3: create the call's missing contacts after it ends, without a click (per-object switch)
    public var autoCreateCompanies = false // H3: the same for the company
    public var autoCreateLeads = false     // H3: the same for a Lead; only with proposeLeads
    public var qualification: [String: [String: String]] = [:]   // method -> criterion -> deal property name ("" = don't write)
    public var tasks = CRMTasksSettings()  // PB-17 (rules/hubspot-tasks.yaml): the PM's HubSpot tasks, off by default
    public var sync = CRMSyncSettings()      // H6: Auto per object, field and owner mapping (CRMSync.swift)
    /// PB-212 (rules/hubspot-tasks.yaml > safe_mode): read only, every write waits for the person's Confirm. On for a
    /// new install; a settings file from before it that already tested a HubSpot key (so it writes there) keeps it off.
    public var safeMode = true
    public init() {}
    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        provider = (try? c.decode(String.self, forKey: .provider)) ?? "hubspot"
        account = (try? c.decode(String.self, forKey: .account)) ?? ""
        lastTest = (try? c.decode(String.self, forKey: .lastTest)) ?? ""
        missingScopes = (try? c.decode([String].self, forKey: .missingScopes)) ?? []
        transcriptInNote = (try? c.decode(Bool.self, forKey: .transcriptInNote)) ?? false
        matchByDomain = (try? c.decode(Bool.self, forKey: .matchByDomain)) ?? true
        ownerAuto = (try? c.decode(Bool.self, forKey: .ownerAuto)) ?? true
        ownerId = (try? c.decode(String.self, forKey: .ownerId)) ?? ""
        ownerName = (try? c.decode(String.self, forKey: .ownerName)) ?? ""
        writeNote = (try? c.decode(Bool.self, forKey: .writeNote)) ?? true
        writeDeal = (try? c.decode(Bool.self, forKey: .writeDeal)) ?? true
        writeTask = (try? c.decode(Bool.self, forKey: .writeTask)) ?? true
        writeCall = (try? c.decode(Bool.self, forKey: .writeCall)) ?? true
        autoLogCall = (try? c.decode(Bool.self, forKey: .autoLogCall)) ?? false
        callDirection = (try? c.decode(String.self, forKey: .callDirection)) ?? "OUTBOUND"
        proposeLeads = (try? c.decode(Bool.self, forKey: .proposeLeads)) ?? false
        autoCreateContacts = (try? c.decode(Bool.self, forKey: .autoCreateContacts)) ?? false
        autoCreateCompanies = (try? c.decode(Bool.self, forKey: .autoCreateCompanies)) ?? false
        autoCreateLeads = (try? c.decode(Bool.self, forKey: .autoCreateLeads)) ?? false
        qualification = (try? c.decode([String: [String: String]].self, forKey: .qualification)) ?? [:]
        tasks = (try? c.decode(CRMTasksSettings.self, forKey: .tasks)) ?? CRMTasksSettings()
        sync = (try? c.decode(CRMSyncSettings.self, forKey: .sync)) ?? CRMSyncSettings()
        safeMode = (try? c.decode(Bool.self, forKey: .safeMode)) ?? lastTest.isEmpty
    }
}

/// 0.8.6 (D, rules/notion-tasks.yaml > settings). Off by default; ids are Notion ids, never written to git.
public struct NotionTasksSettings: Codable, Equatable {
    public struct Condition: Codable, Equatable, Identifiable {
        public var id = UUID().uuidString
        public var property = ""
        public var type = ""                // status | select | multi_select | checkbox
        public var values: [String] = []    // option names (checkbox: "true" or "false")
        public init() {}
    }
    public var enabled = false
    public var database = ""                // data source id
    public var databaseName = ""
    public var personProperty = ""
    public var personId = ""
    public var personName = ""
    public var conditions: [Condition] = []
    public var tickProperty = ""
    public var tickType = ""                // status | select | checkbox
    public var tickValue = ""
    public var dueProperty = ""
    public var projectProperty = ""
    public var projectType = ""             // relation | select | multi_select
    /// Pacenote project slug or "workspace:<name>" -> the Notion values (option names or page ids)
    public var projectMap: [String: [String]] = [:]
    public var workspaceProperty = ""       // a Workspace relation, when the database has one
    public var workspaceType = ""           // 0.8.8: relation (also when empty) | select | multi_select | rich_text
    public var workspaceMap: [String: String] = [:]   // workspace name -> page id
    public var sourceProperty = ""          // rich text or url for "From the call ..."
    /// After each call (rules/notion-tasks.yaml > after_call). 0.8.8: off for a new install; a value saved by 0.8.6
    /// is decoded as it was and shown as Tasks > "Add automatically after each call" (rules/decisions.yaml > auto_add).
    public var autoAdd = false
    /// 0.8.6 (owner, 30.10): only tasks edited in the last N days ("all", "1", "7", "14", "30")
    public var periodDays = "all"
    public init() {}

    /// Complete enough to query and to add tasks.
    /// 0.8.6 (owner: "I use Notion alone, Assignee is always empty"): the person is optional; without it every task
    /// of the database (within the conditions) is shown.
    public var ready: Bool { enabled && !database.isEmpty }
    public var byPerson: Bool { !personProperty.isEmpty && !personId.isEmpty }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let d = NotionTasksSettings()
        enabled = (try? c.decode(Bool.self, forKey: .enabled)) ?? d.enabled
        database = (try? c.decode(String.self, forKey: .database)) ?? d.database
        databaseName = (try? c.decode(String.self, forKey: .databaseName)) ?? d.databaseName
        personProperty = (try? c.decode(String.self, forKey: .personProperty)) ?? d.personProperty
        personId = (try? c.decode(String.self, forKey: .personId)) ?? d.personId
        personName = (try? c.decode(String.self, forKey: .personName)) ?? d.personName
        conditions = (try? c.decode([Condition].self, forKey: .conditions)) ?? d.conditions
        tickProperty = (try? c.decode(String.self, forKey: .tickProperty)) ?? d.tickProperty
        tickType = (try? c.decode(String.self, forKey: .tickType)) ?? d.tickType
        tickValue = (try? c.decode(String.self, forKey: .tickValue)) ?? d.tickValue
        dueProperty = (try? c.decode(String.self, forKey: .dueProperty)) ?? d.dueProperty
        projectProperty = (try? c.decode(String.self, forKey: .projectProperty)) ?? d.projectProperty
        projectType = (try? c.decode(String.self, forKey: .projectType)) ?? d.projectType
        projectMap = (try? c.decode([String: [String]].self, forKey: .projectMap)) ?? d.projectMap
        workspaceProperty = (try? c.decode(String.self, forKey: .workspaceProperty)) ?? d.workspaceProperty
        workspaceMap = (try? c.decode([String: String].self, forKey: .workspaceMap)) ?? d.workspaceMap
        workspaceType = (try? c.decode(String.self, forKey: .workspaceType)) ?? d.workspaceType
        sourceProperty = (try? c.decode(String.self, forKey: .sourceProperty)) ?? d.sourceProperty
        autoAdd = (try? c.decode(Bool.self, forKey: .autoAdd)) ?? d.autoAdd
        periodDays = (try? c.decode(String.self, forKey: .periodDays)) ?? d.periodDays
    }

    /// What is still missing before tasks can be read (for the settings' hint), empty when ready.
    public var missing: [String] {
        guard enabled else { return [] }
        var m: [String] = []
        if database.isEmpty { m.append("database") }
        return m
    }
}

/// Shows only the last 4 characters of a secret.
public func maskedSecret(_ s: String?) -> String {
    guard let s = s, !s.isEmpty else { return "not set" }
    return s.count > 8 ? "..." + s.suffix(4) : "(set)"
}

/// Reads one variable from a dotenv-style secrets file (import into the Keychain); never logs it.
public func readSecretsFileValue(_ name: String, path: String) -> String? {
    guard let text = try? String(contentsOfFile: (path as NSString).expandingTildeInPath, encoding: .utf8) else { return nil }
    for raw in text.split(separator: "\n", omittingEmptySubsequences: true) {
        var line = raw.trimmingCharacters(in: .whitespaces)
        if line.hasPrefix("export ") { line = String(line.dropFirst(7)) }
        guard let eq = line.firstIndex(of: "="), line[..<eq].trimmingCharacters(in: .whitespaces) == name else { continue }
        var v = line[line.index(after: eq)...].trimmingCharacters(in: .whitespaces)
        if v.count >= 2, let f = v.first, let l = v.last, (f == "\"" && l == "\"") || (f == "'" && l == "'") {
            v = String(v.dropFirst().dropLast())
        }
        return v.isEmpty ? nil : v
    }
    return nil
}

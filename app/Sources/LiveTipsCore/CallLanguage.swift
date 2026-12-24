import Foundation

/// One output language (PB-32, FB2, owner decision D56): the language of everything a call writes is the call language.
/// Rules: rules/output_language.yaml. The same resolver in Python is spikes/m0/livetips_m0/call_language.py; both are
/// checked against Fixtures/output_language_cases.json. The interface language (L10n.lang) is never an input.
///
/// Order: explicit choice for this call > dominant language of the call > first language of Start call >
/// project client_language (a hint) > Settings > "en".
public enum CallLanguage {
    public static let defaultCode = "en"
    public static let spokenMinShare = 0.1
    public static let maxLanguages = 3
    public static let artifacts = ["notes", "meeting_notes", "followup", "notion", "sheet"]
    public static let suffix = ".outlang.json"

    /// PB-381: every language the speech model knows, with its English name (Languages.all in the app is this list; the
    /// same list is in call_language.NAMES and win/app/src/calllang.ts, tests/test_all_languages_pb381.py compares them).
    /// Content may be asked in any of them; the name is what a model is told.
    public static let all: [(code: String, name: String)] = [
        ("af", "Afrikaans"), ("sq", "Albanian"), ("am", "Amharic"), ("ar", "Arabic"), ("hy", "Armenian"), ("as", "Assamese"),
        ("az", "Azerbaijani"), ("ba", "Bashkir"), ("eu", "Basque"), ("be", "Belarusian"), ("bn", "Bengali"), ("bs", "Bosnian"),
        ("br", "Breton"), ("bg", "Bulgarian"), ("my", "Burmese"), ("yue", "Cantonese"), ("ca", "Catalan"), ("zh", "Chinese"),
        ("hr", "Croatian"), ("cs", "Czech"), ("da", "Danish"), ("nl", "Dutch"), ("en", "English"), ("et", "Estonian"),
        ("fo", "Faroese"), ("fi", "Finnish"), ("fr", "French"), ("gl", "Galician"), ("ka", "Georgian"), ("de", "German"),
        ("el", "Greek"), ("gu", "Gujarati"), ("ht", "Haitian Creole"), ("ha", "Hausa"), ("haw", "Hawaiian"), ("he", "Hebrew"),
        ("hi", "Hindi"), ("hu", "Hungarian"), ("is", "Icelandic"), ("id", "Indonesian"), ("it", "Italian"), ("ja", "Japanese"),
        ("jw", "Javanese"), ("kn", "Kannada"), ("kk", "Kazakh"), ("km", "Khmer"), ("ko", "Korean"), ("lo", "Lao"),
        ("la", "Latin"), ("lv", "Latvian"), ("ln", "Lingala"), ("lt", "Lithuanian"), ("lb", "Luxembourgish"), ("mk", "Macedonian"),
        ("mg", "Malagasy"), ("ms", "Malay"), ("ml", "Malayalam"), ("mt", "Maltese"), ("mi", "Maori"), ("mr", "Marathi"),
        ("mn", "Mongolian"), ("ne", "Nepali"), ("no", "Norwegian"), ("nn", "Norwegian Nynorsk"), ("oc", "Occitan"), ("ps", "Pashto"),
        ("fa", "Persian"), ("pl", "Polish"), ("pt", "Portuguese"), ("pa", "Punjabi"), ("ro", "Romanian"), ("ru", "Russian"),
        ("sa", "Sanskrit"), ("sr", "Serbian"), ("sn", "Shona"), ("sd", "Sindhi"), ("si", "Sinhala"), ("sk", "Slovak"),
        ("sl", "Slovenian"), ("so", "Somali"), ("es", "Spanish"), ("su", "Sundanese"), ("sw", "Swahili"), ("sv", "Swedish"),
        ("tl", "Tagalog"), ("tg", "Tajik"), ("ta", "Tamil"), ("tt", "Tatar"), ("te", "Telugu"), ("th", "Thai"),
        ("bo", "Tibetan"), ("tr", "Turkish"), ("tk", "Turkmen"), ("uk", "Ukrainian"), ("ur", "Urdu"), ("uz", "Uzbek"),
        ("vi", "Vietnamese"), ("cy", "Welsh"), ("yi", "Yiddish"), ("yo", "Yoruba"),
    ]
    public static let names: [String: String] = Dictionary(uniqueKeysWithValues: all.map { ($0.code, $0.name) })
    /// The list's codes of three letters ("yue", "haw"); "ukr" and "mix" stay no language.
    static let longCodes = Set(all.map(\.code).filter { $0.count == 3 })
    static let clientHints: [(String, String)] = [("ukrain", "uk"), ("україн", "uk"), ("english", "en"), ("англій", "en"),
        ("spanish", "es"), ("español", "es"), ("german", "de"), ("deutsch", "de"), ("french", "fr"), ("polish", "pl"), ("polsk", "pl")]

    /// "uk", "UK", "uk-UA", "uk_UA" -> "uk"; "yue" (a code of the list) -> "yue"; "", "auto", "ukr", "Ukrainian", nil -> nil.
    public static func normalize(_ code: String?) -> String? {
        guard let raw = code else { return nil }
        let c = raw.trimmingCharacters(in: .whitespacesAndNewlines).lowercased().replacingOccurrences(of: "_", with: "-")
            .split(separator: "-", omittingEmptySubsequences: false).first.map(String.init) ?? ""
        if longCodes.contains(c) { return c }
        return c.count == 2 && c.unicodeScalars.allSatisfy({ $0.value >= 97 && $0.value <= 122 }) ? c : nil
    }

    /// PB-381 (owner 24.12): the tips language of a call: the person's language, else the call's first language, else
    /// `settings` (the transcription language of Settings), else English; any language of the list, not only uk or en.
    public static func tipsLanguage(meLang: String?, langs: [String], settings: String? = nil) -> String {
        normalize(meLang) ?? codes(langs).first ?? normalize(settings) ?? defaultCode
    }

    /// PB-381: a new project's language: the first one of Settings > Transcription, else English; never the interface language.
    public static func projectDefault(settings: String) -> String { CallLanguageDefaults.codes(settings).first ?? defaultCode }

    /// PB-381: the call's languages the tips window puts next to "Tips in" as buttons (two or three; none for a one-language
    /// call). Its More button opens the whole list for every call.
    public static func tipsLanguages(_ langs: [String]) -> [String] {
        let out = Array(codes(langs).prefix(maxLanguages))
        return out.count >= 2 ? out : []
    }

    /// PB-381: the order of a one-language choice (the brief, the project and client language): the call's languages,
    /// then the person's recent ones, then every other language of the list; each once, codes outside the list dropped.
    public static func singleChoiceOrder(call: [String], recent: [String]) -> (top: [String], rest: [String]) {
        var top: [String] = []
        for c in codes(call) + codes(recent) where names[c] != nil && !top.contains(c) { top.append(c) }
        return (top, all.map(\.code).filter { !top.contains($0) })
    }

    /// The name given to a model ("Ukrainian"); a code without a name is written as the code.
    public static func name(_ code: String?) -> String {
        let c = normalize(code) ?? defaultCode
        return names[c] ?? c
    }

    /// The sentence that makes the resolved output language authoritative in a model request (prep brief, refresh).
    public static func promptLine(_ code: String?) -> String {
        "Write the whole brief in \(name(code)): every section, and the text of the cards and facts the live tips are made from. This is the call's output language: it overrides any language named in the project config, the context or the skill files, and the language of the app's interface or of these instructions is never a reason to switch. Names, titles and quoted words stay as they are."
    }

    /// The project's client_language free text ("English", "Ukrainian (formal)") -> a code, nil when not recognised.
    public static func hint(fromClientLanguage text: String?) -> String? {
        let t = (text ?? "").trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        for (k, v) in clientHints where t.hasPrefix(k) { return v }
        return normalize(t)
    }

    static func codes(_ items: [String]?) -> [String] {
        var out: [String] = []
        for x in items ?? [] { if let c = normalize(x), !out.contains(c) { out.append(c) } }
        return out
    }

    /// What the recorder says was spoken: the dominant language and the share of each language (ordered, first seen first).
    public struct Spoken: Equatable {
        public var dominant: String?
        public var shares: [(code: String, share: Double)]
        public init(dominant: String? = nil, shares: [(code: String, share: Double)] = []) { self.dominant = dominant; self.shares = shares }
        public static func == (a: Spoken, b: Spoken) -> Bool {
            a.dominant == b.dominant && a.shares.map { $0.code } == b.shares.map { $0.code } && a.shares.map { $0.share } == b.shares.map { $0.share }
        }

        /// The dominant language first, then those at or above the spoken threshold, the biggest share first (ties: first seen).
        public func languages() -> [String] {
            let ranked = shares.enumerated().sorted { $0.element.share != $1.element.share ? $0.element.share > $1.element.share : $0.offset < $1.offset }
            let rest = ranked.filter { $0.element.share >= CallLanguage.spokenMinShare - 1e-9 && $0.element.code != dominant }.map { $0.element.code }
            return Array((((dominant.map { [$0] }) ?? []) + rest).prefix(CallLanguage.maxLanguages))
        }
    }

    // A code in a transcript: two letters or a three-letter code of the list (PB-381), never "(you)" or "(all)".
    private static let tagRE = try! NSRegularExpression(pattern: #"^\[\d\d:\d\d:\d\d\][^\n(]*\((yue|haw|[a-z]{2})\):"#, options: .anchorsMatchLines)
    private static let headerRE = try! NSRegularExpression(pattern: #"^- (?:Languages|Мови):[^\n=]*=\s*(yue|haw|[a-z]{2})\b"#, options: .anchorsMatchLines)

    private static func firstGroup(_ re: NSRegularExpression, _ text: String) -> [String] {
        let ns = text as NSString
        return re.matches(in: text, range: NSRange(location: 0, length: ns.length)).map { ns.substring(with: $0.range(at: 1)) }
    }

    /// The adapter (the only function that knows the recorder's shape; PB-30 may change it, nothing else does).
    /// 1. `meta` of the call when PB-30 writes it: `dominant_language` ("uk" or empty) and `languages` ({"uk": 0.71, ...}
    ///    shares, {"uk": 1260.5, ...} seconds of speech as the recorder's LangShare counts them, or ["uk", "en"]).
    /// 2. Otherwise the transcript: the majority of the line tags "[13:01:04] Name (uk): ..." (the value
    ///    callnotes.call_lang gives) and the share of each tag; no tags: the header's first language, no shares.
    public static func spoken(transcript: String = "", meta: [String: Any]? = nil) -> Spoken {
        var dom = normalize(meta?["dominant_language"] as? String)
        var shares: [(code: String, share: Double)] = []
        if let d = meta?["languages"] as? [String: Any] {
            for (k, v) in d.sorted(by: { $0.key < $1.key }) {
                guard let c = normalize(k), let n = v as? NSNumber, String(cString: n.objCType) != "c", n.doubleValue > 0 else { continue }
                shares.append((c, n.doubleValue))
            }
        } else if let l = meta?["languages"] as? [Any] {
            let list = codes(l.compactMap { $0 as? String })
            shares = list.map { ($0, 1.0 / Double(list.count)) }
        }
        let total = shares.reduce(0) { $0 + $1.share }
        if total > 1.0 + 1e-9 { shares = shares.map { ($0.code, $0.share / total) } }   // seconds of speech per language (the recorder's LangShare.secs): to shares of the call
        if dom == nil, let top = shares.max(by: { $0.share < $1.share }) {   // no dominant field: the largest share (ties: the first code in alphabetical order; a list: first listed)
            dom = shares.first { $0.share == top.share }?.code
        }
        if shares.isEmpty || dom == nil {
            let tags = firstGroup(tagRE, transcript)
            if !tags.isEmpty {
                var order: [String] = [], counts: [String: Int] = [:]
                for t in tags { if counts[t] == nil { order.append(t) }; counts[t, default: 0] += 1 }
                if shares.isEmpty { shares = order.map { ($0, Double(counts[$0]!) / Double(tags.count)) } }
                if dom == nil { dom = order.first { counts[$0] == counts.values.max() } }   // the biggest, ties: first seen
            } else if dom == nil {
                dom = firstGroup(headerRE, transcript).first
            }
        }
        return Spoken(dominant: dom, shares: shares)
    }

    /// The output language of a call. Pass `dominant` from `spoken(...).dominant` after the call, nil before it.
    public static func resolve(explicit: String? = nil, dominant: String? = nil, startLangs: [String] = [],
                               clientLanguage: String = "", settings: String = "") -> String {
        normalize(explicit) ?? normalize(dominant) ?? codes(startLangs).first ?? hint(fromClientLanguage: clientLanguage)
            ?? normalize(settings) ?? defaultCode
    }

    /// PB-315: the call languages a preparation is made for, the same ones the call starts with
    /// (`CallLanguageDefaults.newer`, as the start request does): a pick in the tips window made after the form's
    /// languages were set (a saved Up Next call, a series' last call, an open form) wins. Before, Prepare sent the form's
    /// older languages, so the brief was Ukrainian while the call started English.
    public static func prepLanguages(_ formLanguage: String, setAt: Date, remembered: String?, rememberedAt: Date?) -> [String] {
        CallLanguageDefaults.codes(CallLanguageDefaults.newer(formLanguage, setAt: setAt, remembered: remembered, rememberedAt: rememberedAt))
    }

    /// The languages the Output language control lists: after the call those spoken from 10% of it, before the call
    /// the ones chosen in Start call (up to 3). The control is shown only for two or more.
    public static func toggleLanguages(_ sp: Spoken?, startLangs: [String] = [], afterCall: Bool = true) -> [String] {
        if afterCall, let sp = sp, !sp.languages().isEmpty { return sp.languages() }
        return Array(codes(startLangs).prefix(maxLanguages))
    }

    public static func isMulti(_ languages: [String]) -> Bool { languages.count >= 2 }

    // MARK: the follow-up Write rules (the call page tab and the tips window share them)

    /// A draft exists when a language is remembered or any text is in it.
    public static func followUpHasDraft(language: String?, subject: String, body: String) -> Bool { language != nil || !subject.isEmpty || !body.isEmpty }

    /// Write runs when nothing is running and there is no draft, or the caller replaces it.
    public static func followUpMayWrite(busy: Bool, hasDraft: Bool, replacingDraft: Bool) -> Bool { !busy && (!hasDraft || replacingDraft) }

    /// The tips window's Write: an emptied draft (its language is still remembered) is written again; a draft with text is kept.
    public static func tipsWriteReplacesDraft(body: String) -> Bool { body.isEmpty }

    // MARK: the per-call sidecar (<stem>.outlang.json, in the call folder's .work/)

    public struct Sidecar: Equatable {
        public var outputLanguage: String?
        public var setBy: String?
        public var followUpUsesClientLanguage = false
        public var staleArtifacts: [String] {
            CallLanguage.staleArtifacts(artifacts, outputLanguage: outputLanguage,
                                        followUpUsesClientLanguage: followUpUsesClientLanguage)
        }
        public var artifacts: [String: String]
        public init(outputLanguage: String? = nil, setBy: String? = nil, artifacts: [String: String] = [:]) {
            self.outputLanguage = outputLanguage; self.setBy = setBy; self.artifacts = artifacts
        }
    }

    /// "X.named.md" and "X.md" are one call: one sidecar.
    static func plainTranscript(_ t: String) -> String { t.hasSuffix(".named.md") ? String(t.dropLast(9)) + ".md" : t }

    public static func sidecarPath(transcript: String) -> String { CallLayout.sidecar(of: plainTranscript(transcript), suffix) }

    /// The call's own metadata, nil when absent or unreadable: the recorder's <project>/video/<stem>.recording.json
    /// (RecordingFiles: ".app" and ".md" stripped from the stem), where PB-30 puts `dominant_language` and `languages`.
    static func loadMeta(transcript: String) -> [String: Any]? {
        guard let d = FileManager.default.contents(atPath: RecordingFiles.metaPath(transcript: plainTranscript(transcript))) else { return nil }
        return (try? JSONSerialization.jsonObject(with: d)) as? [String: Any]
    }

    /// What was spoken in this call, from its metadata when it has some and else from the transcript text: the one result
    /// the Output language menu, its default and every artifact read (the menu must not disagree with the default).
    public static func spoken(forCall transcript: String, text: String) -> Spoken {
        spoken(transcript: text, meta: loadMeta(transcript: transcript))
    }

    /// Absent, empty, half-written or unreadable: nothing chosen; never an error.
    public static func readSidecar(transcript: String) -> Sidecar {
        guard let data = FileManager.default.contents(atPath: sidecarPath(transcript: transcript)),
              let d = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else { return Sidecar() }
        var s = Sidecar(outputLanguage: normalize(d["output_language"] as? String), setBy: d["set_by"] as? String)
        for (k, v) in (d["artifacts"] as? [String: Any]) ?? [:] where artifacts.contains(k) {
            if let c = normalize(v as? String) { s.artifacts[k] = c }
        }
        s.followUpUsesClientLanguage = d["followup_uses_client_language"] as? Bool == true
        return s
    }

    /// Set the PM's choice (`outputLanguage`) and/or record the language an artifact was written in. Atomic; keeps what
    /// is already there; returns what is stored now (nil when the file could not be written).
    @discardableResult
    public static func writeSidecar(transcript: String, outputLanguage: String? = nil, artifact: String? = nil, writtenIn: String? = nil,
                                    followUpUsesClientLanguage: Bool = false) -> Sidecar? {
        let path = sidecarPath(transcript: transcript)
        do { try FileManager.default.createDirectory(atPath: (path as NSString).deletingLastPathComponent, withIntermediateDirectories: true) } catch { return nil }
        // One flock around read, merge and replace, the same lock the Python side takes: two writers never drop each other's update.
        let fd = open(path + ".lock", O_CREAT | O_RDWR, 0o644)
        if fd >= 0 { flock(fd, LOCK_EX) }
        defer { if fd >= 0 { flock(fd, LOCK_UN); close(fd) } }
        var cur = readSidecar(transcript: transcript)
        if let c = normalize(outputLanguage) { cur.outputLanguage = c; cur.setBy = "user" }
        if let a = artifact, artifacts.contains(a), let c = normalize(writtenIn) {
            cur.artifacts[a] = c
            if a == "followup" { cur.followUpUsesClientLanguage = followUpUsesClientLanguage }
        }
        var body: [String: Any] = ["artifacts": cur.artifacts]
        if let c = cur.outputLanguage { body["output_language"] = c }
        if let b = cur.setBy { body["set_by"] = b }
        if cur.followUpUsesClientLanguage { body["followup_uses_client_language"] = true }
        do {
            try JSONSerialization.data(withJSONObject: body, options: [.sortedKeys, .prettyPrinted]).write(to: URL(fileURLWithPath: path), options: .atomic)
        } catch { return nil }
        return cur
    }

    /// Artifacts written in another language than the output language ("out of date"), in the fixed artifact order.
    public static func staleArtifacts(_ written: [String: String], outputLanguage: String?,
                                      followUpUsesClientLanguage: Bool = false) -> [String] {
        guard let out = normalize(outputLanguage) else { return [] }
        return artifacts.filter { a in
            guard !(a == "followup" && followUpUsesClientLanguage) else { return false }
            return written[a].map { normalize($0) != out } ?? false
        }
    }

    /// The whole chain for a call with a transcript: sidecar choice > dominant (adapter) > the rest.
    public static func outputLanguage(transcript: String, text: String = "", meta: [String: Any]? = nil, startLangs: [String] = [],
                                      clientLanguage: String = "", settings: String = "") -> String {
        resolve(explicit: readSidecar(transcript: transcript).outputLanguage, dominant: spoken(transcript: text, meta: meta ?? loadMeta(transcript: transcript)).dominant,
                startLangs: startLangs, clientLanguage: clientLanguage, settings: settings)
    }
}

/// PB-32: the gate a call start and Regenerate share, held for the whole Regenerate job. A call start stops every
/// Regenerate running then: its notes run is ended by the caller, and no further step (Notion page, follow-up) starts.
public struct RegenerateGate: Equatable {
    public private(set) var running: Set<String> = []
    public private(set) var stopped: Set<String> = []
    public init() {}
    public mutating func enter(_ file: String) { running.insert(file); stopped.remove(file) }
    /// A call starts: the calls whose Regenerate must stop now.
    public mutating func callStarts() -> Set<String> { stopped.formUnion(running); return running }
    /// The next step of this Regenerate may start: no call started since it began and none is recording.
    public func mayContinue(_ file: String, recording: Bool) -> Bool { !recording && !stopped.contains(file) }
    public mutating func leave(_ file: String) { running.remove(file); stopped.remove(file) }
}

/// PB-64: the model requests of a Regenerate that run as child processes (the notes run, wrapup_notion, the follow-up),
/// by call file. A call start ends them and waits until they exited before recording starts; a request whose launch
/// was deferred (the Notion token check first) starts only when the gate, checked at that moment, lets its Regenerate
/// continue. The Python tool leads its own process group (`ownGroup`, livetips_m0/__init__.py), so the AI command it runs
/// (Claude Code, Codex) is ended with it. Main thread only.
public final class RegenerateRequests {
    private var procs: [String: [Process]] = [:]
    public init() {}

    /// The environment of a Regenerate request: the tool makes itself a process group leader.
    public static func ownGroup(_ env: [String: String]?) -> [String: String] {
        var e = env ?? ProcessInfo.processInfo.environment; e["LT_OWN_PGROUP"] = "1"; return e
    }

    /// Starts `p` for this call's Regenerate when `allowed` (the gate checked now, at the launch). False: not started.
    public func launch(_ p: Process, file: String, allowed: Bool) throws -> Bool {
        guard allowed else { return false }
        p.environment = Self.ownGroup(p.environment)
        try p.run()
        procs[file] = (procs[file] ?? []).filter(\.isRunning) + [p]
        return true
    }

    /// The requests of these calls still running.
    public func running(_ files: Set<String>) -> [Process] { files.flatMap { procs[$0] ?? [] }.filter(\.isRunning) }

    /// A call starts: end the requests of these calls (and `also`, started elsewhere) with everything they started, and
    /// wait until all of it exited: SIGTERM, then SIGKILL after `timeout`. True when nothing of them runs any more.
    @discardableResult
    public func stopAndWait(_ files: Set<String>, also: [Process] = [], timeout: TimeInterval = 3) -> Bool {
        let ps = running(files) + also.filter(\.isRunning)
        for f in files { procs[f] = nil }
        // a group is signalled only when the request leads it, read while the request still runs (its pid is not reused yet)
        let groups = ps.map(\.processIdentifier).filter { getpgid($0) == $0 }
        func signal(_ s: Int32) {
            for p in ps where p.isRunning { kill(p.processIdentifier, s) }
            for g in groups { killpg(g, s) }
        }
        func gone() -> Bool { !ps.contains(where: \.isRunning) && groups.allSatisfy { killpg($0, 0) != 0 } }
        func exited(within t: TimeInterval) -> Bool {
            let end = Date().addingTimeInterval(t)
            while !gone(), Date() < end { usleep(20_000) }
            return gone()
        }
        signal(SIGTERM)
        if exited(within: timeout) { return true }
        signal(SIGKILL)
        return exited(within: 2)
    }
}

/// PB-64: how a Regenerate step hands its launcher (the gate checked at the real launch, the process kept where a call
/// start finds it) to the tool run it starts, when the call site takes no launcher (the Notion page write).
public enum RegenerateLaunch {
    /// Starts the process instead of `run()`; false: not started (a call started).
    public typealias Launcher = @Sendable (Process) throws -> Bool
    /// The launcher of the runs started inside `$scoped.withValue` in this task.
    @TaskLocal public static var scoped: Launcher?
    /// The launcher of a run: the one given, else this task's. Read when the run is asked for, before any deferred
    /// launch (the Notion token check), since the deferred part no longer runs in this task.
    public static func resolve(_ given: Launcher?) -> Launcher? { given ?? scoped }
}

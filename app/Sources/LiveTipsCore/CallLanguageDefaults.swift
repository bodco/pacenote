import Foundation

/// PB-266: the languages a call starts with. The languages picked in the tips window during a call become the default
/// for the next call of the same project; the global default stays Settings > Transcription. Before, every call of a
/// project with an English client started English only (the Settings languages were dropped), the Start call form
/// turned any set other than uk, en, uk+en and en+es into uk+en, and a switch in the tips window was forgotten when the
/// call ended.
public enum CallLanguageDefaults {
    /// UserDefaults key of the languages remembered for one project (the start request's slug).
    public static func storageKey(slug: String) -> String { "callLangs." + slug }

    /// A language value ("en", "uk+en", "de+en", the recorder's legacy "mix") as the Start call form keeps it; nil when
    /// it names no language.
    public static func clean(_ value: String?) -> String? {
        let c = codes(value)
        return c.isEmpty ? nil : c.joined(separator: "+")
    }

    /// The Whisper codes of a value, as the recorder takes them: two or three lowercase letters ("yue", "haw" too), no
    /// repeats, at most five.
    public static func codes(_ value: String?) -> [String] {
        let v = (value ?? "").trimmingCharacters(in: .whitespaces).lowercased()
        var out: [String] = []
        for p in (v == "mix" ? "uk+en" : v).split(whereSeparator: { "+, ".contains($0) }) {
            let c = String(p.split(whereSeparator: { $0 == "-" || $0 == "_" }).first ?? "")     // "en-US" -> "en"
            if (2...3).contains(c.count), c.unicodeScalars.allSatisfy({ $0.value >= 97 && $0.value <= 122 }), !out.contains(c) { out.append(c) }
        }
        return Array(out.prefix(TranscribeLanguages.maxLanguages))
    }

    /// The language of a new call when the PM did not pick one: what was last picked in the tips window for this
    /// project, else the Settings languages (Ukrainian and English when not set). An English client puts English first and keeps the
    /// other Settings languages, so a Ukrainian line is still heard as Ukrainian.
    public static func start(remembered: String?, settings: String, englishClient: Bool) -> String {
        if let r = clean(remembered) { return r }
        var own = codes(settings)
        if own.isEmpty { own = TranscribeLanguages.fallback }
        if englishClient { own = ["en"] + own.filter { $0 != "en" } }
        return own.prefix(TranscribeLanguages.maxLanguages).joined(separator: "+")
    }

    /// A series entry saved before PB-266 (`marked` false) that holds "en" for a project with an English client was the
    /// old default (English only), not a pick: such a call starts with the Settings languages, English first.
    public static func seriesLanguage(_ language: String, marked: Bool, settings: String, englishClient: Bool) -> String {
        guard !marked, englishClient, language == "en" else { return language }
        return start(remembered: nil, settings: settings, englishClient: true)
    }

    /// The newest choice wins: a form's languages (set at `setAt`: a pick in the form, a series' last call, a saved Up
    /// Next call) stay unless the tips window changed this project's languages after that.
    public static func newer(_ language: String, setAt: Date, remembered: String?, rememberedAt: Date?) -> String {
        if let r = clean(remembered), let at = rememberedAt, at > setAt { return r }
        return language
    }

    /// What the start request tells the recorder. The first language is the main one (and the PM's own); a set with
    /// Ukrainian and English lets the PM's mic switch between its languages, any other set keeps the mic on the first.
    public struct Request: Equatable {
        public let me: String
        public let langs: [String]
        public let meLangs: [String]
        public init(me: String, langs: [String], meLangs: [String]) { self.me = me; self.langs = langs; self.meLangs = meLangs }
    }

    public static func request(_ language: String) -> Request {
        let codes = clean(language).map { $0.split(separator: "+").map(String.init) } ?? ["uk", "en"]
        let mixed = codes.contains("uk") && codes.contains("en")
        return Request(me: codes[0], langs: codes, meLangs: mixed ? codes : [codes[0]])
    }

    /// Remembers a language picked in the tips window for the project `slug`. A value that names no language, or a call
    /// with no project, is not remembered.
    public static func remember(_ value: String, slug: String, in defaults: UserDefaults, now: Date = Date()) {
        guard !slug.isEmpty, let v = clean(value) else { return }
        defaults.set(["langs": v, "at": now], forKey: storageKey(slug: slug))
    }

    /// The languages remembered for `slug` and when they were picked; nil when nothing is remembered.
    public static func remembered(slug: String, in defaults: UserDefaults) -> (value: String, at: Date?)? {
        guard !slug.isEmpty, let d = defaults.dictionary(forKey: storageKey(slug: slug)),
              let v = clean(d["langs"] as? String) else { return nil }
        return (v, d["at"] as? Date)
    }
}

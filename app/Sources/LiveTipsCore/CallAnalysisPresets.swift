import Foundation

/// PB-15 A1 (rules/call-analysis.yaml): the six team-type presets of call analysis as data. Each preset is a list of
/// criteria with a weight (1 to 3), whether it may be "not applicable" (with its condition), what good looks like,
/// the behavior that counts as evidence and an example phrase, in EN and UK. The Sales preset also takes the call's
/// method criteria from rules/sales.yaml. Pure: the file is parsed here so CoreChecks reads the same rules the app
/// ships (check callAnalysisPresetsPB15; pytest test_call_analysis_presets_pb15 reads it with PyYAML).
public enum CallAnalysisPresets {
    public struct Text: Equatable, Sendable {
        public var en = "", uk = ""
        public init(en: String = "", uk: String = "") { self.en = en; self.uk = uk }
        public func text(_ lang: String) -> String { lang == "uk" ? uk : en }
    }

    public struct Criterion: Equatable, Sendable {
        public var key = ""
        /// 1, 2 or 3; 0 for a hard flag (never scored).
        public var weight = 0
        public var naAllowed = false
        /// "" for a scored criterion, "flag" for a hard flag (shown to the person only, section 8).
        public var kind = ""
        public var name = Text(), standard = Text(), test = Text(), phrase = Text(), naWhen = Text()
        public init() {}
        public var isFlag: Bool { kind == "flag" }
    }

    public struct Preset: Equatable, Sendable {
        public var key = ""
        public var name = Text(), when = Text()
        /// Sales only: the call's method criteria from rules/sales.yaml are added with this weight.
        public var methodCriteria = false
        public var methodWeight = 0
        public var methodDefault = ""
        public var criteria: [Criterion] = []
        public init() {}
    }

    public struct File: Equatable, Sendable {
        public var schemaVersion = 0
        public var defaultPreset = ""
        /// The longest sentence (in words) any text of the file may have.
        public var maxSentenceWords = 0
        public var presets: [Preset] = []
        public init() {}
        public func preset(_ key: String) -> Preset? { presets.first { $0.key == key } }
    }

    /// Reads the subset of YAML rules/call-analysis.yaml uses: top-level `key: value`, `presets:` with `  - key:`
    /// items and `    field: value` inside, `    criteria:` with `      - key:` items and `        field: value`.
    /// One scalar per line; values plain or double-quoted; `#` starts a comment outside quotes.
    public static func parse(_ text: String) -> File {
        var f = File(), cur: Preset?, crit: Criterion?, inPresets = false
        func value(_ raw: Substring) -> String {
            var s = raw.trimmingCharacters(in: .whitespaces)
            if s.hasPrefix("\"") {
                var r = "", esc = false
                for ch in s.dropFirst() {
                    if esc { r.append(ch == "n" ? "\n" : ch); esc = false } else if ch == "\\" { esc = true } else if ch == "\"" { break } else { r.append(ch) }
                }
                return r
            }
            if let i = s.range(of: " #") { s = String(s[..<i.lowerBound]) }
            return s.trimmingCharacters(in: .whitespaces)
        }
        func lang(_ t: inout Text, _ k: String, _ base: String, _ v: String) -> Bool {
            if k == base + "_en" { t.en = v; return true }
            if k == base + "_uk" { t.uk = v; return true }
            return false
        }
        func closeCrit() { if let c = crit { cur?.criteria.append(c) }; crit = nil }
        func closePreset() { closeCrit(); if let p = cur { f.presets.append(p) }; cur = nil }
        for line in text.components(separatedBy: "\n") {
            let t = line.trimmingCharacters(in: .whitespaces)
            if t.isEmpty || t.hasPrefix("#") { continue }
            let indent = line.prefix { $0 == " " }.count
            var body = Substring(t)
            if indent == 0 {
                inPresets = t == "presets:"
                guard let colon = body.firstIndex(of: ":") else { continue }
                let k = String(body[..<colon]), v = value(body[body.index(after: colon)...])
                switch k {
                case "schema_version": f.schemaVersion = Int(v) ?? 0
                case "default_preset": f.defaultPreset = v
                case "max_sentence_words": f.maxSentenceWords = Int(v) ?? 0
                default: break
                }
                continue
            }
            guard inPresets else { continue }
            let item = body.hasPrefix("- ")
            if item { body = body.dropFirst(2) }
            guard let colon = body.firstIndex(of: ":") else { continue }
            let k = String(body[..<colon]).trimmingCharacters(in: .whitespaces), v = value(body[body.index(after: colon)...])
            if indent <= 4 {
                if item && indent == 2 { closePreset(); cur = Preset() }
                guard cur != nil else { continue }
                if k == "criteria" { closeCrit(); continue }
                switch k {
                case "key": cur!.key = v
                case "method_criteria": cur!.methodCriteria = v == "true"
                case "method_weight": cur!.methodWeight = Int(v) ?? 0
                case "method_default": cur!.methodDefault = v
                default: if !lang(&cur!.name, k, "name", v) { _ = lang(&cur!.when, k, "when", v) }
                }
            } else {
                if item && indent == 6 { closeCrit(); crit = Criterion() }
                guard crit != nil else { continue }
                switch k {
                case "key": crit!.key = v
                case "weight": crit!.weight = Int(v) ?? 0
                case "na_allowed": crit!.naAllowed = v == "true"
                case "kind": crit!.kind = v
                default:
                    if lang(&crit!.name, k, "name", v) || lang(&crit!.standard, k, "standard", v) || lang(&crit!.test, k, "test", v)
                        || lang(&crit!.phrase, k, "phrase", v) { break }
                    _ = lang(&crit!.naWhen, k, "na_when", v)
                }
            }
        }
        closePreset()
        return f
    }

    /// Words of the longest sentence of a text (sentences end at ". ", "! ", "? " or the end).
    public static func longestSentence(_ s: String) -> Int {
        var best = 0, words = 0, inWord = false
        let chars = Array(s)
        for (i, ch) in chars.enumerated() {
            if ch.isWhitespace { inWord = false } else if !inWord { inWord = true; words += 1 }
            let end = ".!?".contains(ch) && (i + 1 == chars.count || chars[i + 1].isWhitespace)
            if end { best = max(best, words); words = 0; inWord = false }
        }
        return max(best, words)
    }
}

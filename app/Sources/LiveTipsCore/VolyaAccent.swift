import Foundation

/// Volya title accent words (PB-75, handoff spec 3.5): a title has at most two accent words, drawn in the link colour.
/// They come from Resources/i18n/accent.json, `{"en": {"<i18n key>": "<words>"}, "uk": {...}}`; a key without an entry
/// has no accent. Pure logic here so CoreChecks can test it; the app (Volya/VolyaAccentStore) loads the file.
public enum VolyaAccent {
    public static let maxWords = 2

    /// One piece of a title: its text and whether it is an accent word.
    public struct Run: Equatable {
        public let text: String
        public let accent: Bool
        public init(_ text: String, accent: Bool) { self.text = text; self.accent = accent }
    }

    /// The accent words of a key in a language ("" or a missing entry: none). The two languages never fall back to each other.
    public static func words(forKey key: String, lang: String, in table: [String: [String: String]]) -> String? {
        guard let w = table[lang]?[key]?.trimmingCharacters(in: .whitespacesAndNewlines), !w.isEmpty else { return nil }
        return w
    }

    /// Parses accent.json; anything that is not `{lang: {key: string}}` is dropped.
    public static func parse(_ data: Data) -> [String: [String: String]] {
        guard let o = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else { return [:] }
        var out: [String: [String: String]] = [:]
        for (lang, v) in o {
            guard let m = v as? [String: Any] else { continue }
            out[lang] = m.compactMapValues { $0 as? String }
        }
        return out
    }

    /// Splits a title into runs. `words` is a phrase of up to two whole words (letters, Cyrillic included, case ignored).
    /// It is one contiguous phrase (two separate words are not supported). It must occur in the title as whole words; otherwise, or when it is longer than two words, the title has no accent.
    public static func runs(of title: String, accentWords words: String?) -> [Run] {
        guard let words, !words.isEmpty else { return [Run(title, accent: false)] }
        let parts = words.split(whereSeparator: { $0.isWhitespace })
        guard !parts.isEmpty, parts.count <= maxWords else { return [Run(title, accent: false)] }
        let phrase = parts.joined(separator: " ")
        let chars = Array(title)
        let target = Array(phrase)
        func isLetter(_ c: Character) -> Bool { c.isLetter || c.isNumber || c == "'" || c == "\u{2019}" }
        var i = 0
        while i + target.count <= chars.count {
            let slice = String(chars[i..<(i + target.count)])
            let leftOK = i == 0 || !isLetter(chars[i - 1])
            let rightOK = i + target.count == chars.count || !isLetter(chars[i + target.count])
            if leftOK, rightOK, slice.compare(phrase, options: [.caseInsensitive]) == .orderedSame {
                var out: [Run] = []
                if i > 0 { out.append(Run(String(chars[0..<i]), accent: false)) }
                out.append(Run(slice, accent: true))
                if i + target.count < chars.count { out.append(Run(String(chars[(i + target.count)...]), accent: false)) }
                return out
            }
            i += 1
        }
        return [Run(title, accent: false)]
    }
}

import Foundation

/// The call's languages as a choice before the start (Daybook, 23.12.2026): the first one is the main one, at most five, never
/// none; and in which of its places a language was chosen, so that the hint can say why the call would start in it.
public enum CallLanguagePick {
    public static let maxLanguages = TranscribeLanguages.maxLanguages

    /// Ticks or unticks a language. The last one stays, a sixth one is not added.
    public static func toggle(_ code: String, in codes: [String]) -> [String] {
        if codes.contains(code) { return codes.count > 1 ? codes.filter { $0 != code } : codes }
        return codes.count < maxLanguages ? codes + [code] : codes
    }

    /// The language goes first; the others keep their order.
    public static func main(_ code: String, in codes: [String]) -> [String] {
        codes.contains(code) ? [code] + codes.filter { $0 != code } : codes
    }

    public static func full(_ codes: [String]) -> Bool { codes.count >= maxLanguages }

    /// "EN + UA", for a narrow row. Ukrainian is UA here: "UK" next to "EN" reads as the United Kingdom.
    public static func short(_ codes: [String]) -> String {
        let s = codes.map { $0 == "uk" ? "UA" : $0.uppercased() }
        return s.count > 2 ? s[0] + " + \(s.count - 1)" : s.joined(separator: " + ")
    }

    public enum Source: String, CaseIterable { case call, series, tips, settings, standard }

    /// Where the languages of a call come from, in the order the start itself uses (CallLanguageDefaults).
    /// `tipsNewer`: picked in the tips window after the call's own languages were set; `tipsKnown`: picked there at any time.
    public static func source(picked: Bool, saved: Bool, series: Bool, tipsNewer: Bool, tipsKnown: Bool, settings: String) -> Source {
        if tipsNewer { return .tips }
        if picked || saved { return .call }
        if series { return .series }
        if tipsKnown { return .tips }
        return CallLanguageDefaults.codes(settings).isEmpty ? .standard : .settings
    }
}

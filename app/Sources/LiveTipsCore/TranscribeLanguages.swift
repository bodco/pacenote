import Foundation

/// PB-173: the languages the Transcribe window offers before Start. The interface language is never an input: an
/// English UI with a Ukrainian recording used to force Whisper to English. Order: the languages remembered for this
/// project (or workspace), else the PM's call languages from Settings (several = auto-detect among them), else the same
/// catch-all as the Start call form: Ukrainian and English together, so detection decides (Settings is empty until the PM
/// sets it, and one forced language would break a recording in the other).
public enum TranscribeLanguages {
    public static let fallback = ["uk", "en"]
    public static let maxLanguages = 5

    /// "uk+en" / "uk, en" -> ["uk", "en"] (normalized, no repeats, at most `maxLanguages`).
    public static func parse(_ s: String?) -> [String] {
        var out: [String] = []
        for p in (s ?? "").split(whereSeparator: { "+, ".contains($0) }) {
            if let c = CallLanguage.normalize(String(p)), !out.contains(c) { out.append(c) }
        }
        return Array(out.prefix(maxLanguages))
    }

    public static func defaults(settings callLanguage: String?, remembered: [String]? = nil) -> [String] {
        let mine = parse((remembered ?? []).joined(separator: "+"))
        if !mine.isEmpty { return mine }
        let own = parse(callLanguage)
        return own.isEmpty ? fallback : own
    }

    public static func storageKey(target: String) -> String { "transcribeLangs." + (target.isEmpty ? "none" : target) }
}

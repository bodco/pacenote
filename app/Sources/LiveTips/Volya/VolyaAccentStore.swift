// Volya title accent words, loaded from Resources/i18n/accent.json (PB-75, handoff spec 3.5).
// The split of a title into plain and accent runs is VolyaAccent in LiveTipsCore (tested by CoreChecks).

import Foundation
import LiveTipsCore

enum VolyaAccentStore {
    /// Read once: the bundle first; during development (swift run) the source tree next to this file.
    static let table: [String: [String: String]] = {
        var urls: [URL] = []
        if let r = Bundle.main.resourceURL { urls.append(r.appendingPathComponent("i18n/accent.json")) }
        let app = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        urls.append(app.appendingPathComponent("Resources/i18n/accent.json"))
        for u in urls {
            if let d = try? Data(contentsOf: u) { return VolyaAccent.parse(d) }
        }
        return [:]
    }()

    /// The accent words of an i18n key in the interface language; nil when the key has no entry.
    static func words(forKey key: String) -> String? {
        VolyaAccent.words(forKey: key, lang: L10n.lang, in: table)
    }
}

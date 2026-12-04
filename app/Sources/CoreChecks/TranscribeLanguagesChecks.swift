import Foundation
import LiveTipsCore

/// PB-173: the Transcribe window's default languages are the PM's call languages, never the interface language.
func transcribeLanguagesPB173() {
    // A Ukrainian PM with an English interface: Settings says uk+en, the chips say uk+en (auto-detect among them)
    expect(TranscribeLanguages.defaults(settings: "uk+en") == ["uk", "en"], "PB-173: Settings languages are the default")
    expect(TranscribeLanguages.defaults(settings: "uk") == ["uk"], "PB-173: one Settings language")
    expect(TranscribeLanguages.defaults(settings: "") == ["uk", "en"] && TranscribeLanguages.defaults(settings: nil) == ["uk", "en"], "PB-173: not set -> uk+en, detection decides")
    expect(TranscribeLanguages.defaults(settings: "UK-ua, en_US, uk") == ["uk", "en"], "PB-173: normalized, no repeats")
    // remembered for the project wins
    expect(TranscribeLanguages.defaults(settings: "uk+en", remembered: ["en"]) == ["en"], "PB-173: remembered per project")
    expect(TranscribeLanguages.defaults(settings: "uk+en", remembered: []) == ["uk", "en"], "PB-173: nothing remembered")
    expect(TranscribeLanguages.storageKey(target: "project:acme") != TranscribeLanguages.storageKey(target: ""), "PB-173: key per target")

    // wiring: the window never derives the chips from the interface language (the old line 69)
    let app = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    let src = (try? String(contentsOf: app.appendingPathComponent("Sources/LiveTips/TranscribeWindow.swift"), encoding: .utf8)) ?? ""
    expect(!src.isEmpty, "PB-173: window source readable")
    expect(!src.contains("langs = [cfg.uiLanguage"), "PB-173: chips are not set from the UI language")
    expect(src.contains("TranscribeLanguages.defaults(settings: cfg.callLanguage"), "PB-173: chips come from Settings call languages")
    expect(src.contains("TranscribeLanguages.storageKey(target: target)"), "PB-173: languages are remembered per target")
}

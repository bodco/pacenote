import Foundation
import LiveTipsCore

/// The language of a call is chosen and seen before the start (Daybook, 23.12.2026).
func callLanguagePickChecks() {
    typealias P = CallLanguagePick
    expect(P.toggle("en", in: ["uk"]) == ["uk", "en"] && P.toggle("uk", in: ["uk", "en"]) == ["en"], "call language: tick and untick")
    expect(P.toggle("uk", in: ["uk"]) == ["uk"], "call language: the last one stays")
    let five = ["uk", "en", "pl", "de", "es"]
    expect(P.toggle("fr", in: five) == five && P.full(five) && !P.full(["uk"]), "call language: no sixth")
    expect(P.toggle("de", in: five) == ["uk", "en", "pl", "es"], "call language: one of five can go")
    expect(P.main("en", in: ["uk", "pl", "en"]) == ["en", "uk", "pl"] && P.main("fr", in: ["uk"]) == ["uk"], "call language: make main")
    expect(P.short(["en", "uk"]) == "EN + UA" && P.short(["en"]) == "EN" && P.short(["en", "uk", "pl"]) == "EN + 2", "call language: short form")

    func s(_ picked: Bool = false, saved: Bool = false, series: Bool = false, newer: Bool = false, known: Bool = false, settings set: String = "") -> P.Source {
        P.source(picked: picked, saved: saved, series: series, tipsNewer: newer, tipsKnown: known, settings: set)
    }
    expect(s() == .standard && s(settings: "en") == .settings, "call language: from Settings, or the standard pair")
    expect(s(known: true, settings: "en") == .tips && s(series: true, known: true) == .series, "call language: the series goes before an older tips window pick")
    expect(s(series: true, newer: true) == .tips && s(saved: true, newer: true, known: true) == .tips, "call language: a later tips window pick wins")
    expect(s(true, series: true) == .call && s(saved: true, series: true) == .call, "call language: the call's own pick")

    // every place before the start shows it
    let app = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    let read: (String) -> String = { (try? String(contentsOf: app.appendingPathComponent("Sources/LiveTips/" + $0), encoding: .utf8)) ?? "" }
    expect(read("Daybook/DayHome.swift").contains("DayLanguageButton("), "call language: on the open call of the day")
    expect(read("Daybook/DayPrep.swift").contains("DayLanguageButton("), "call language: on the preparation (Quick, Expert, a new call)")
    expect(read("MenuBarPanel.swift").contains("CallLanguageRow("), "call language: in the menu bar")
    expect(read("MeetingSheetPrep.swift").contains("L(\"lang.callLanguage\")"), "call language: in the preparation of the other styles")
}

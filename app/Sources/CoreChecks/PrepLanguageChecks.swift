import Foundation
import LiveTipsCore

/// PB-315 (PREP-59): a preparation follows the language the call starts with (PB-32, PB-266). The tester's input:
/// interface Ukrainian, Settings English, a form that still holds "uk" (a saved Up Next call or a series' last call) and
/// English picked in the tips window after it. The call started English (the start request applies `newer`), Prepare sent
/// the form's "uk", so the brief and its cards were Ukrainian.
func prepLanguagePB315() {
    let formAt = Date(timeIntervalSince1970: 1_000), pickAt = Date(timeIntervalSince1970: 2_000)
    // the tester's case: the prep languages are the ones the call starts with, so the brief is English
    let langs = CallLanguage.prepLanguages("uk", setAt: formAt, remembered: "en", rememberedAt: pickAt)
    expect(langs == ["en"], "PB-315: a later English pick in the tips window wins over the form's older uk (got \(langs))")
    expect(CallLanguage.resolve(startLangs: langs, settings: "en") == "en", "PB-315: the brief of that call is English")
    expect(CallLanguageDefaults.request("en").me == "en", "PB-315: that call starts English")
    // a pick in the form made after the tips window's one stays
    expect(CallLanguage.prepLanguages("uk+en", setAt: pickAt, remembered: "en", rememberedAt: formAt) == ["uk", "en"],
           "PB-315: a newer form pick keeps its languages and their order")
    // nothing remembered, or no date: the form's languages
    expect(CallLanguage.prepLanguages("en+uk", setAt: formAt, remembered: nil, rememberedAt: nil) == ["en", "uk"], "PB-315: nothing remembered: the form")
    expect(CallLanguage.prepLanguages("en", setAt: formAt, remembered: "uk", rememberedAt: nil) == ["en"], "PB-315: an undated remembered value does not win")
    // PB-32 order kept: explicit Output language, then the call language, then Settings, then English; never the interface
    expect(CallLanguage.resolve(explicit: "uk", startLangs: langs, settings: "en") == "uk", "PB-315: an explicit Output language still wins")
    expect(CallLanguage.resolve(startLangs: [], settings: "en") == "en", "PB-315: no call language: Settings English is English")
    expect(CallLanguage.promptLine("en").contains("in English"), "PB-315: the prompt line names the call language")

    // wiring: Prepare (every prepRequest caller: Up Next, Prepare again, calendar prep, Sheet refresh) and the Meeting
    // Sheet use the start languages, not the form's raw value
    let app = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    let read: (String) -> String = { (try? String(contentsOf: app.appendingPathComponent("Sources/LiveTips/" + $0), encoding: .utf8)) ?? "" }
    let menu = read("MenuBar.swift"), sheet = read("MeetingSheetPrep.swift")
    expect(!menu.isEmpty && !sheet.isEmpty, "PB-315: sources readable")
    expect(menu.contains("CallLanguage.prepLanguages(language, setAt: languageAt, remembered: r?.value, rememberedAt: r?.at)"),
           "PB-315: the start languages apply the start request's newer pick")
    expect(menu.contains("languages: startLanguages,") && !menu.contains("languages: language.split(separator: \"+\").map(String.init), context:"),
           "PB-315: prepRequest sends the start languages")
    expect(sheet.contains(".onAppear { draft.model.adoptStartLanguages();"), "PB-315: the Meeting Sheet takes the start languages when it opens")
    let builds = sheet.components(separatedBy: "await draft.build()").count - 1
    let adopted = sheet.components(separatedBy: "draft.model.adoptStartLanguages()").count - 1
    expect(builds == 3 && adopted == builds + 1, "PB-315: every Sheet build takes the start languages first (builds \(builds), adoptions \(adopted))")
}

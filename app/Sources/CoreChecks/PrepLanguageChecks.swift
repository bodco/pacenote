import Foundation
import LiveTipsCore

/// PB-315 (PREP-59): a preparation follows the language the call starts with (PB-32). The tester's input: interface
/// Ukrainian, Settings English, a form that still holds "uk" (a saved Up Next call or a series' last call) and English
/// picked in the tips window after it. The call started English (the start request applies `newer`), Prepare sent the
/// form's "uk", so the brief and its cards were Ukrainian.
func prepLanguagePB315() {
    let formAt = Date(timeIntervalSince1970: 1_000), pickAt = Date(timeIntervalSince1970: 2_000)
    // the tester's case: the prep languages are the ones the call starts with, so the brief is English
    let langs = CallLanguage.prepLanguages("uk", setAt: formAt, remembered: "en", rememberedAt: pickAt)
    expect(langs == ["en"], "PB-315: a later English pick in the tips window wins over the form's older uk (got \(langs))")
    expect(CallLanguage.resolve(startLangs: langs, settings: "en") == "en", "PB-315: the brief of that call is English")
    let start = CallLanguageDefaults.request(CallLanguageDefaults.newer("uk", setAt: formAt, remembered: "en", rememberedAt: pickAt))
    expect(langs.first == start.me, "PB-315: the prep language is the language the call starts with")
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
}

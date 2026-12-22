import Foundation
import LiveTipsCore

/// PB-315: a preparation follows the call language (PB-32). The prompt line covers every text the preparation writes
/// (brief, cards, facts: the live tips read them) and says that the interface language and Ukrainian skill files or
/// project config do not change it; the order call language > Settings > English stays, never the interface language.
func prepLanguagePB315() {
    let en = CallLanguage.promptLine("en")
    expect(en.contains("in English") && !en.contains("in Ukrainian"), "PB-315: the prompt line names only the call language")
    expect(en.contains("cards") && en.contains("facts"), "PB-315: the prompt line covers the cards and facts the live tips read")
    expect(en.contains("interface") && en.contains("skill files") && en.contains("project config"),
           "PB-315: the prompt line says the interface, the skill files and the project config do not change the language")
    expect(CallLanguage.promptLine("uk").contains("in Ukrainian"), "PB-315: a Ukrainian call still writes Ukrainian")
    // PB-32 order kept: the first Start call language beats Settings, Settings beats English, the interface is no input
    expect(CallLanguage.resolve(startLangs: ["en"], settings: "uk") == "en", "PB-315: an English call with Ukrainian Settings is English")
    expect(CallLanguage.resolve(startLangs: [], settings: "en") == "en", "PB-315: no Start call language: Settings English is English")
    expect(CallLanguage.resolve(explicit: "uk", startLangs: ["en"], settings: "en") == "uk", "PB-315: an explicit Output language still wins")
}

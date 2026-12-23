import Foundation
import LiveTipsCore

/// PB-266: the languages picked in the tips window become the next call's default for the project; Settings languages
/// are kept for an English client; the start request keeps any set in its order.
func callLanguageDefaultsPB266() {
    typealias D = CallLanguageDefaults
    // the start request: the old form turned en+uk into uk+en (main uk) and any other set into uk+en
    expect(D.request("en+uk") == D.Request(me: "en", langs: ["en", "uk"], meLangs: ["en", "uk"]), "PB-266: en+uk reaches the recorder as en+uk")
    expect(D.request("uk+en") == D.Request(me: "uk", langs: ["uk", "en"], meLangs: ["uk", "en"]), "PB-266: uk+en as before")
    expect(D.request("en") == D.Request(me: "en", langs: ["en"], meLangs: ["en"]), "PB-266: en as before")
    expect(D.request("uk") == D.Request(me: "uk", langs: ["uk"], meLangs: ["uk"]), "PB-266: uk as before")
    expect(D.request("en+es") == D.Request(me: "en", langs: ["en", "es"], meLangs: ["en"]), "PB-266: en+es as before")
    expect(D.request("de+en") == D.Request(me: "de", langs: ["de", "en"], meLangs: ["de"]), "PB-266: another set is kept, not uk+en")
    expect(D.request("") == D.Request(me: "uk", langs: ["uk", "en"], meLangs: ["uk", "en"]), "PB-266: nothing chosen: uk+en, detection decides")

    // the default of a new call: Settings list en and uk, the project has an English client -> en+uk, not en
    expect(D.start(remembered: nil, settings: "en+uk", englishClient: true) == "en+uk", "PB-266: English client keeps the Settings languages")
    expect(D.start(remembered: nil, settings: "uk+en", englishClient: true) == "en+uk", "PB-266: English client: English first")
    expect(D.start(remembered: nil, settings: "en", englishClient: true) == "en", "PB-266: English only when Settings say so")
    expect(D.start(remembered: nil, settings: "", englishClient: false) == "uk+en", "not set: Ukrainian and English")
    expect(D.start(remembered: nil, settings: "", englishClient: true) == "en+uk", "not set, an English client: English first")
    expect(D.start(remembered: nil, settings: "uk+en", englishClient: false) == "uk+en", "PB-266: Settings languages")
    expect(D.start(remembered: "en+uk", settings: "en", englishClient: true) == "en+uk", "PB-266: the tips window pick wins")
    expect(D.start(remembered: "mix", settings: "en", englishClient: false) == "uk+en", "PB-266: the legacy mix value")
    expect(D.start(remembered: "???", settings: "uk", englishClient: false) == "uk", "PB-266: a bad remembered value is ignored")

    // three-letter Whisper codes are kept, as the recorder takes them
    expect(D.clean("yue+en") == "yue+en" && D.clean("haw") == "haw", "PB-266: three-letter codes")
    expect(D.clean("en+EN+uk+x+abcd") == "en+uk" && D.clean(nil) == nil && D.clean("") == nil, "PB-266: bad codes dropped, no repeats")
    expect(D.request("yue+en") == D.Request(me: "yue", langs: ["yue", "en"], meLangs: ["yue"]), "PB-266: yue+en is not turned into uk+en")

    // a series entry saved before PB-266: its "en" for an English client was the old default, not a pick
    expect(D.seriesLanguage("en", marked: false, settings: "en+uk", englishClient: true) == "en+uk", "PB-266: an old series en starts with the Settings languages")
    expect(D.seriesLanguage("en", marked: true, settings: "en+uk", englishClient: true) == "en", "PB-266: a new series en is a pick and stays")
    expect(D.seriesLanguage("en", marked: false, settings: "en+uk", englishClient: false) == "en", "PB-266: no English client: the old en was a pick")
    expect(D.seriesLanguage("uk", marked: false, settings: "en+uk", englishClient: true) == "uk", "PB-266: an old pick other than en stays")
    expect(D.seriesLanguage("en", marked: false, settings: "en", englishClient: true) == "en", "PB-266: Settings en only: en")

    // newest wins: a series entry, a saved Up Next call or an open form keep their languages unless the tips window
    // changed this project's languages after they were set
    let t0 = Date(timeIntervalSince1970: 1_800_000_000)
    expect(D.newer("en", setAt: t0, remembered: "en+uk", rememberedAt: t0.addingTimeInterval(600)) == "en+uk", "PB-266: a later switch wins over the series")
    expect(D.newer("en", setAt: t0, remembered: "en+uk", rememberedAt: t0.addingTimeInterval(-600)) == "en", "PB-266: an older switch does not")
    expect(D.newer("en", setAt: t0, remembered: "en+uk", rememberedAt: nil) == "en", "PB-266: a switch with no time does not")
    expect(D.newer("uk", setAt: .distantPast, remembered: "en+uk", rememberedAt: t0) == "en+uk", "PB-266: an Up Next call saved before PB-266 takes the switch")
    expect(D.newer("uk", setAt: t0, remembered: "bad!", rememberedAt: t0.addingTimeInterval(600)) == "uk", "PB-266: a bad remembered value never wins")

    // remembered per project, through UserDefaults (the scenario: switch to en+uk in a call, the next call starts en+uk)
    let suite = "pb266-checks-" + UUID().uuidString
    if let ud = UserDefaults(suiteName: suite) {
        expect(D.remembered(slug: "acme", in: ud) == nil, "PB-266: nothing remembered yet")
        D.remember("en+uk", slug: "acme", in: ud, now: t0)
        D.remember("uk", slug: "", in: ud, now: t0)
        D.remember("12+?!", slug: "orbit", in: ud, now: t0)
        let r = D.remembered(slug: "acme", in: ud)
        expect(r?.value == "en+uk" && r?.at == t0, "PB-266: the switch is remembered for the project")
        expect(D.remembered(slug: "orbit", in: ud) == nil && D.remembered(slug: "", in: ud) == nil, "PB-266: no project or no language: nothing kept")
        let next = D.request(D.start(remembered: r?.value, settings: "en", englishClient: true))
        expect(next.langs.joined(separator: "+") == "en+uk", "PB-266: the next call of the project starts allowed=en+uk")
        ud.removePersistentDomain(forName: suite)
    } else { expect(false, "PB-266: test defaults suite") }

    // wiring: the form, the series and the tips window use these rules
    let app = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    let read: (String) -> String = { (try? String(contentsOf: app.appendingPathComponent("Sources/LiveTips/" + $0), encoding: .utf8)) ?? "" }
    let menu = read("MenuBar.swift"), home = read("HomeData.swift"), tips = read("Prompter.swift")
    let upnext = read("UpNext.swift"), engine = read("CallEngine.swift")
    expect(!menu.isEmpty && !home.isEmpty && !tips.isEmpty && !upnext.isEmpty && !engine.isEmpty, "PB-266: sources readable")
    expect(menu.contains("CallLanguageDefaults.request(language)") && !menu.contains("language == \"en+es\" ? (\"en\""), "PB-266: the request keeps the chosen set")
    expect(menu.contains("CallLanguageDefaults.newer(language, setAt: languageAt"), "PB-266: the start takes a later tips window switch")
    expect(menu.contains("CallLanguageDefaults.start(") && !menu.contains("hasPrefix(\"english\") ?? false) ? \"en\""), "PB-266: project defaults keep Settings languages")
    expect(home.contains("CallLanguageDefaults.newer(base, setAt: e.savedAt") && home.contains("CallLanguageDefaults.seriesLanguage(e.language"),
           "PB-266: a series call takes a later tips window switch, an old entry's default is not kept")
    expect(home.contains("languageKept: true"), "PB-266: new series entries are marked")
    expect(upnext.contains("m.languageAt = s.languageAt ?? .distantPast") && upnext.contains("languageAt: m.languageAt"), "PB-266: Up Next keeps when its languages were set")
    expect(tips.contains("CallLanguageDefaults.remember("), "PB-266: the tips window switch is remembered")
    expect(engine.contains("\"langs\": Self.sidecarLangs(callRequest") && !engine.contains("\"langs\": core[\"langs\"] ?? [\"en\"]"), "PB-266: the tips engine gets the call's languages")
}

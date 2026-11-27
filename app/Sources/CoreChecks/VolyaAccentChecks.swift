import Foundation
import LiveTipsCore

/// PB-75 (Volya theme 2/4): the accent words of a Volya title. At most two whole words, in the interface language only,
/// a key without an entry has no accent, accent.json is well formed and every entry matches its catalog text.
func volyaAccentPB75() {
    func plain(_ r: [VolyaAccent.Run]) -> String { r.map(\.text).joined() }
    func accents(_ r: [VolyaAccent.Run]) -> [String] { r.filter(\.accent).map(\.text) }

    // No entry, an empty entry: no accent, the title is one plain run
    for words in [nil, "", "   "] as [String?] {
        let r = VolyaAccent.runs(of: "Start a call", accentWords: words)
        expect(r == [.init("Start a call", accent: false)], "PB-75: no accent words, no accent: \(String(describing: words))")
    }
    // One word, two words, in the middle, at the start, at the end; the text always reassembles
    let one = VolyaAccent.runs(of: "Start a call", accentWords: "call")
    expect(accents(one) == ["call"] && plain(one) == "Start a call" && one.count == 2, "PB-75: one accent word at the end \(one)")
    let two = VolyaAccent.runs(of: "Your calls, your notes", accentWords: "your notes")
    expect(accents(two) == ["your notes"] && plain(two) == "Your calls, your notes", "PB-75: two accent words, case ignored, the title keeps its own case \(two)")
    let mid = VolyaAccent.runs(of: "Prepare the brief now", accentWords: "brief")
    expect(mid.count == 3 && accents(mid) == ["brief"] && plain(mid) == "Prepare the brief now", "PB-75: an accent word in the middle")
    let first = VolyaAccent.runs(of: "Meeting Sheet", accentWords: "Meeting")
    expect(first.first == .init("Meeting", accent: true) && plain(first) == "Meeting Sheet", "PB-75: an accent word at the start")
    // More than two words: no accent at all (the spec's limit), never a partial one
    let three = VolyaAccent.runs(of: "One two three four", accentWords: "two three four")
    expect(accents(three).isEmpty && plain(three) == "One two three four", "PB-75: three words are not an accent")
    // Whole words only: "call" is not inside "recall"
    let inside = VolyaAccent.runs(of: "Recall everything", accentWords: "call")
    expect(accents(inside).isEmpty, "PB-75: an accent is a whole word, not a part of one")
    // A word that is not in the title: no accent
    expect(accents(VolyaAccent.runs(of: "Start a call", accentWords: "meeting")).isEmpty, "PB-75: a word that is not in the title is no accent")
    // Ukrainian (Cyrillic, apostrophes), accents are per language
    let uk = VolyaAccent.runs(of: "Почніть дзвінок зараз", accentWords: "дзвінок")
    expect(accents(uk) == ["дзвінок"] && plain(uk) == "Почніть дзвінок зараз", "PB-75: a Ukrainian accent word \(uk)")
    let apos = VolyaAccent.runs(of: "Ваші дзвінки та п'ять нотаток", accentWords: "п'ять")
    expect(accents(apos) == ["п'ять"], "PB-75: an apostrophe stays inside a word")
    let table = ["en": ["k": "call"], "uk": ["k": "дзвінок"]]
    expect(VolyaAccent.words(forKey: "k", lang: "uk", in: table) == "дзвінок" && VolyaAccent.words(forKey: "k", lang: "en", in: table) == "call",
           "PB-75: accent words per language")
    expect(VolyaAccent.words(forKey: "k", lang: "de", in: table) == nil && VolyaAccent.words(forKey: "other", lang: "en", in: table) == nil,
           "PB-75: a key or language without an entry has no accent (no fallback to English)")
    expect(VolyaAccent.words(forKey: "k", lang: "en", in: ["en": ["k": "  "]]) == nil, "PB-75: an empty entry has no accent")
    // Parsing drops what is not {lang: {key: string}}
    let parsed = VolyaAccent.parse(Data(#"{"en":{"a":"x","b":3},"uk":"bad"}"#.utf8))
    expect(parsed == ["en": ["a": "x"]], "PB-75: accent.json parsing keeps only string entries \(parsed)")
    expect(VolyaAccent.parse(Data("not json".utf8)).isEmpty, "PB-75: an unreadable accent.json means no accents")

    // The shipped file: both languages, the same keys, every key is a catalog key and its words are in its text (at most two)
    let res = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .appendingPathComponent("Resources/i18n")
    func load(_ name: String) -> [String: Any] {
        ((try? JSONSerialization.jsonObject(with: (try? Data(contentsOf: res.appendingPathComponent(name))) ?? Data())) as? [String: Any]) ?? [:]
    }
    let file = load("accent.json")
    expect(Set(file.keys) == ["en", "uk"], "PB-75: accent.json has en and uk")
    let table2 = VolyaAccent.parse((try? Data(contentsOf: res.appendingPathComponent("accent.json"))) ?? Data())
    expect(Set(table2["en"]?.keys ?? [:].keys) == Set(table2["uk"]?.keys ?? [:].keys), "PB-75: accent.json has the same keys in en and uk")
    for lang in ["en", "uk"] {
        let catalog = load(lang + ".json")
        for (key, words) in table2[lang] ?? [:] {
            guard let text = catalog[key] as? String else { expect(false, "PB-75: accent key \(lang)/\(key) is not an i18n key"); continue }
            expect(!accents(VolyaAccent.runs(of: text, accentWords: words)).isEmpty, "PB-75: accent words '\(words)' of \(lang)/\(key) are not whole words of '\(text)'")
            expect(words.split(whereSeparator: { $0.isWhitespace }).count <= VolyaAccent.maxWords, "PB-75: more than two accent words in \(lang)/\(key)")
            expect(!words.contains("\u{2014}"), "PB-75: long dash in accent words \(lang)/\(key)")
        }
    }
}

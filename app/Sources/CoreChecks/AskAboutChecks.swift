import Foundation
import LiveTipsCore

/// PB-178: Help > Ask about Pacenote. The engine's JSON line, the docs link, the support mail, the gap event and its
/// consent gate, the variant's support address, the analytics catalog entry.
func askAboutPB178() {
    typealias A = AskAbout
    // 1. The engine's line: an AI answer, a card, noise before the line, a broken line
    let ai = #"{"answered": true, "source": "ai", "what": "Writes the follow-up email after a call.", "how": "Turn it on in Settings > General.", "where": "Settings > General", "limits": "Needs an AI.", "setting_ids": ["gen.name", "gen.lang"], "docs": [{"anchor": "follow-up", "title": "Follow-up"}], "gap": false, "topic": "followup"}"#
    let a = A.parse(output: "warming up\n" + ai + "\n")
    expect(a.answered && a.source == "ai" && !a.isCard && a.what.hasPrefix("Writes") && a.whereIs == "Settings > General" && a.limits == "Needs an AI.",
           "PB-178: an AI answer keeps its four parts")
    expect(a.settingIDs == ["gen.name", "gen.lang"] && a.docs == [A.DocLink(anchor: "follow-up", title: "Follow-up")] && a.topic == "followup" && !a.gap,
           "PB-178: setting ids, docs and topic are read")
    let card = A.parse(output: #"{"answered": true, "source": "card", "what": "Card text", "how": "", "where": "", "limits": "", "setting_ids": [], "docs": [], "gap": false, "topic": null}"#)
    expect(card.answered && card.isCard && card.topic == nil && card.what == "Card text", "PB-178: a card answer is a card, a null topic is nil")
    let none = A.parse(output: #"{"answered": false, "source": "card", "what": "", "how": "", "where": "", "limits": "", "setting_ids": [], "docs": [], "gap": true, "topic": null}"#)
    expect(!none.answered && none.gap, "PB-178: nothing found: not answered, a gap")
    expect(!A.parse(output: #"{"answered": true, "source": "ai", "what": "  "}"#).answered, "PB-178: an answer with no text is not an answer")
    for bad in ["", "Traceback (most recent call last):\n  boom", "{not json", "[1,2]"] {
        let r = A.parse(output: bad)
        expect(!r.answered && !r.gap && !r.hasText, "PB-178: no JSON line gives not answered and no gap (the engine did not speak), never raw text: \(bad.prefix(12))")
    }
    expect(A.parse(output: #"{"answered": true, "source": "other", "what": "x", "setting_ids": [1, "a", ""], "docs": [{"title": "no anchor"}, 5]}"#).source == "card"
           && A.parse(output: #"{"answered": true, "what": "x", "setting_ids": [1, "a", ""], "docs": [{"title": "no anchor"}, 5]}"#).settingIDs == ["a"]
           && A.parse(output: #"{"answered": true, "what": "x", "docs": [{"title": "no anchor"}, 5]}"#).docs.isEmpty,
           "PB-178: odd values are dropped")
    expect(SettingsSearch.entries.contains { $0.id == "gen.name" }, "PB-178: Open setting finds entries by id")

    // 2. Docs link: GitHub heading anchor on the variant's source repository, none without one
    let u = A.docsURL(source: "https://github.com/example/app", lang: "en", anchor: "follow-up-email")
    expect(u?.absoluteString == "https://github.com/example/app/blob/main/docs/en/live-tips.md#follow-up-email", "PB-178: docs link, English")
    expect(A.docsURL(source: "https://github.com/example/app/", lang: "uk", anchor: "лист")?.absoluteString.hasPrefix("https://github.com/example/app/blob/main/docs/uk/live-tips.md#") == true,
           "PB-178: docs link, Ukrainian page and anchor")
    expect(A.docsURL(source: "", lang: "en", anchor: "x") == nil && A.docsURL(source: "http://example.com/a", lang: "en", anchor: "x") == nil
           && A.docsURL(source: "https://github.com/example/app", lang: "en", anchor: "") == nil, "PB-178: no https source or no anchor: no link")
    expect(BuildVariant.from(plist: ["id": "volya"])?.source == "" && A.docsURL(source: BuildVariant.from(plist: ["id": "volya"])!.source, lang: "en", anchor: "x") == nil,
           "PB-178: a variant without a repository has no docs links")

    // 3. The support mail: address, question and version prefilled; no address, no mail
    let m = A.mailto(to: "help@example.com", subject: "Question about Pacenote", question: "How do I add Mike & Emily to a call? 1+1", version: "0.30.0")
    let comps = m.flatMap { URLComponents(url: $0, resolvingAgainstBaseURL: false) }
    expect(m?.scheme == "mailto" && comps?.path == "help@example.com", "PB-178: mailto goes to the support address")
    let q = Dictionary(uniqueKeysWithValues: (comps?.queryItems ?? []).map { ($0.name, $0.value ?? "") })
    expect(q["subject"] == "Question about Pacenote" && q["body"] == "How do I add Mike & Emily to a call? 1+1\n\nPacenote 0.30.0",
           "PB-178: the question and the app version are in the body: \(q)")
    expect(!(m?.absoluteString.contains("&Emily") ?? true) && !(m?.absoluteString.contains("1+1") ?? true), "PB-178: & and + in the question are encoded")
    expect(A.mailto(to: "", subject: "s", question: "q", version: "1") == nil && A.mailto(to: "no-at-sign", subject: "s", question: "q", version: "1") == nil
           && A.mailto(to: "a@b.c?cc=x@y.z", subject: "s", question: "q", version: "1") == nil, "PB-178: no address, no mail")

    // 4. The variant's support address: its own file field, empty for Volya, through the Info.plist too
    let app = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    func load(_ id: String) -> BuildVariant? { (try? Data(contentsOf: app.appendingPathComponent("variants/\(id).json"))).flatMap { BuildVariant.from(json: $0) } }
    expect(load("pacenote")?.support.contains("@") == true && load("volya")?.support == "", "PB-178: Pacenote has a support address, Volya none")
    expect(BuildVariant.from(plist: ["id": "x", "support": " help@example.com "])?.support == "help@example.com" && BuildVariant.empty.support == "",
           "PB-178: the Info.plist carries the support address")
    expect(BuildVariant.current.support == load("pacenote")?.support, "PB-178: this run reads the Pacenote support address")

    // 5. The gap event: topic and hash only, and only with Help improve Pacenote on
    var gap = A.Answer(); gap.gap = true; gap.topic = "Follow-up"
    let question = "How do I get Emily's notes into Notion?"
    let e = A.gapEvent(answer: gap, question: question, shareUsage: true)
    expect(e?.name == "ask_docs_gap" && Set((e?.params ?? [:]).keys) == ["topic", "hash"], "PB-178: the gap event carries topic and hash only")
    expect(e?.params["topic"] as? String == "follow_up" && (e?.params["hash"] as? String)?.count == 16, "PB-178: topic is a catalog id, hash is 16 hex")
    expect(!String(describing: e?.params ?? [:]).contains("Notion") && !String(describing: e?.params ?? [:]).contains("Emily"), "PB-178: no word of the question leaves")
    expect(A.gapEvent(answer: gap, question: question, shareUsage: false) == nil, "PB-178: sharing off: no event")
    var fine = gap; fine.gap = false
    expect(A.gapEvent(answer: fine, question: question, shareUsage: true) == nil && A.gapEvent(answer: gap, question: "  ", shareUsage: true) == nil,
           "PB-178: no gap or no question: no event")
    expect(A.gapEvent(answer: A.Answer.init().withGap(), question: "x", shareUsage: true)?.params["topic"] as? String == "none", "PB-178: no topic goes as none")
    expect(A.questionHash("How do I  start?") == A.questionHash("  how do i start? ") && A.questionHash("a") != A.questionHash("b"),
           "PB-178: the hash ignores case and spacing")
    expect(A.topicParam(String(repeating: "A-b", count: 30)).count == 40 && A.topicParam("a.b c") == "a_b_c" && A.topicParam("") == "none", "PB-178: topic ids are cleaned")
    // the event passes the analytics catalog as it is sent, and a free-text param would not
    let cleaned = Analytics.clean("ask_docs_gap", e?.params ?? [:], scr: nil)
    expect(cleaned != nil && cleaned?.dropped == 0 && cleaned?.p.count == 2, "PB-178: the catalog takes ask_docs_gap (topic, hash)")
    expect(Analytics.clean("ask_docs_gap", ["topic": "x", "hash": "How do I start?"], scr: nil)?.dropped == 1, "PB-178: a question text as hash is dropped")
    expect(Analytics.clean("ask_docs_gap", ["topic": "x", "hash": "abcdef0123456789", "question": "text"], scr: nil)?.dropped == 1, "PB-178: a text parameter is dropped")

    // 6. The engine's own hash (qhash) is the one that goes, so the event and the engine's local file agree
    let withHash = A.parse(output: #"{"answered": false, "source": "card", "what": "", "gap": true, "topic": null, "qhash": "0123456789abcdef"}"#)
    expect(withHash.qhash == "0123456789abcdef" && A.gapEvent(answer: withHash, question: question, shareUsage: true)?.params["hash"] as? String == "0123456789abcdef",
           "PB-178: the engine's qhash goes as the hash")
    let badHash = A.parse(output: #"{"answered": false, "gap": true, "qhash": "How do I start?"}"#)
    expect(badHash.qhash == nil && A.gapEvent(answer: badHash, question: question, shareUsage: true)?.params["hash"] as? String == A.questionHash(question),
           "PB-178: a qhash that is not 16 hex is never sent; the app's own hash goes instead")
    expect(A.gapEvent(answer: A.unavailable, question: question, shareUsage: true) == nil, "PB-178: an engine that did not run is not a docs gap")
    expect(A.questionHash("abc") == "ba7816bf8f01cfea", "PB-178: the hash is the engine's (first 16 hex of the SHA-256 of the normalized question)")

    // 7. The history file
    let h = A.historyJSON([("Q1", "A1")]).flatMap { try? JSONSerialization.jsonObject(with: $0) as? [[String: String]] }
    expect(h?.first?["question"] == "Q1" && h?.first?["answer"] == "A1", "PB-178: history is a list of question and answer")

    // 8. The strings exist in both languages
    let i18n = app.appendingPathComponent("Resources/i18n")
    for lang in ["en", "uk"] {
        let t = (try? Data(contentsOf: i18n.appendingPathComponent("\(lang).json"))).flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: String] } ?? [:]
        for k in ["ask.title", "ask.placeholder", "ask.send", "ask.clear", "ask.privacy", "ask.working", "ask.card", "ask.how", "ask.where", "ask.limits",
                  "ask.open", "ask.docs", "ask.docsTitle", "ask.none", "ask.noneNoMail", "ask.write", "ask.mail.subject"] {
            expect(!(t[k] ?? "").isEmpty, "PB-178: \(lang) string \(k)")
        }
        expect(!(t["ask.privacy"] ?? "").contains("\u{2014}"), "PB-178: \(lang) no long dash")
    }
}

private extension AskAbout.Answer {
    func withGap() -> AskAbout.Answer { var a = self; a.gap = true; return a }
}

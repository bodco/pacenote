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
        for k in ["ask.missing", "ask.unavailable", "ask.step"] {
            expect(!(t[k] ?? "").isEmpty && !(t[k] ?? "").contains("\u{2014}"), "PB-193: \(lang) string \(k)")
        }
        for k in ["ask.title", "ask.placeholder", "ask.send", "ask.clear", "ask.privacy", "ask.working", "ask.card", "ask.how", "ask.where", "ask.limits",
                  "ask.open", "ask.docs", "ask.docsTitle", "ask.none", "ask.noneNoMail", "ask.write", "ask.mail.subject"] {
            expect(!(t[k] ?? "").isEmpty, "PB-178: \(lang) string \(k)")
        }
        expect(!(t["ask.privacy"] ?? "").contains("\u{2014}"), "PB-178: \(lang) no long dash")
    }
    askAboutPB193()
}

/// PB-193 T6: blocks, verdicts, partial and off-topic answers, docs language, history as plain text, runner timeout.
func askAboutPB193() {
    typealias A = AskAbout
    let blocksLine = #"{"answered": true, "source": "ai", "verdict": "full", "type": "howto", "language": "en", "docs_lang": "en", "blocks": [{"kind": "p", "text": "Intro for Mike."}, {"kind": "steps", "title": "Set up once", "items": ["Open Settings", "Turn on Follow-up"]}, {"kind": "list", "items": ["Option A: fast", "Option B: slow"]}, {"kind": "table", "text": "dropped"}, {"kind": "p", "text": "  "}], "missing": [], "what": "Intro for Mike.", "how": "", "where": "", "limits": "", "setting_ids": ["gen.name"], "docs": [{"anchor": "a", "title": "A"}], "gap": false, "topic": "t"}"#
    let a = A.parse(output: blocksLine)
    expect(a.answered && a.verdict == .full && a.type == "howto" && a.docsLang == "en", "PB-193: verdict, type and docs language are read")
    expect(a.blocks == [.paragraph("Intro for Mike."), .steps(title: "Set up once", items: ["Open Settings", "Turn on Follow-up"]),
                        .list(title: nil, items: ["Option A: fast", "Option B: slow"])],
           "PB-193: three block kinds are read, an unknown kind and an empty paragraph are dropped: \(a.blocks)")
    expect(a.hasText, "PB-193: hasText counts blocks")

    // an old four-field line (and a card): blocks are built from what, how, where, limits
    let old = A.parse(output: ai0)
    expect(old.blocks == [.paragraph("Writes the follow-up email."), .paragraph("Turn it on in Settings."), .paragraph("Settings > General"), .paragraph("Needs an AI.")]
           && old.hasText, "PB-193: an old line builds its blocks from the four parts: \(old.blocks)")
    expect(old.verdict == .full && old.docsLang.isEmpty, "PB-193: an old answered line is full, no docs language")
    expect(A.parse(output: #"{"answered": false, "gap": true, "what": ""}"#).verdict == .notCovered, "PB-193: old not answered with a gap is notCovered")
    expect(A.parse(output: #"{"answered": false, "gap": false}"#).verdict == .unavailable && A.unavailable.verdict == .unavailable
           && !A.unavailable.hasText && !A.unavailable.gap, "PB-193: old not answered with no gap, and the engine that did not run, are unavailable")
    expect(A.parse(output: #"{"answered": true, "verdict": "bogus", "what": "x"}"#).verdict == .unavailable, "PB-193: an unknown verdict is unavailable")
    let hollow = A.parse(output: #"{"answered": true, "verdict": "full", "blocks": [{"kind": "table"}], "what": "", "gap": true}"#)
    expect(!hollow.answered && hollow.verdict == .unavailable && !hollow.gap && !hollow.hasText && hollow.showsSupport,
           "PB-193: a full answer with no text is unavailable (support, no gap), never an empty card")
    let bogus = A.parse(output: #"{"verdict": "bogus", "gap": true}"#)
    expect(bogus.verdict == .unavailable && !bogus.gap && A.gapEvent(answer: bogus, question: "q", shareUsage: true) == nil,
           "PB-193: an unknown verdict clears the gap, so no gap event")
    let unGap = A.parse(output: #"{"answered": false, "verdict": "unavailable", "gap": true}"#)
    expect(unGap.verdict == .unavailable && !unGap.gap, "PB-193: unavailable never carries a gap")
    // an old card that only came close: text, not answered, gap: the card text and the support button, as today
    let close = A.parse(output: #"{"answered": false, "source": "card", "what": "A card that came close.", "gap": true}"#)
    expect(close.verdict == .notCovered && close.hasText && close.showsSupport && close.gap, "PB-193: a card that came close keeps its text, the support button and the gap")
    expect(A.parse(output: #"{"answered": true, "verdict": "full", "blocks": [], "what": "From parts"}"#).blocks == [.paragraph("From parts")],
           "PB-193: empty blocks fall back to the parts")

    // partial keeps gap and shows missing; not_covered and offtopic
    let partial = A.parse(output: #"{"answered": true, "source": "ai", "verdict": "partial", "blocks": [{"kind": "p", "text": "Some of it."}], "missing": ["The limit per call", "", 5], "gap": true, "what": "Some of it."}"#)
    expect(partial.answered && partial.verdict == .partial && partial.gap && partial.missing == ["The limit per call"], "PB-193: partial is answered, keeps gap, lists what is missing")
    expect(A.gapEvent(answer: partial, question: "q", shareUsage: true) != nil, "PB-193: a partial answer sends the gap event (topic and hash only)")
    let notCovered = A.parse(output: #"{"answered": false, "source": "ai", "verdict": "not_covered", "blocks": [], "gap": true, "what": ""}"#)
    expect(!notCovered.answered && notCovered.verdict == .notCovered && notCovered.gap && !notCovered.hasText && notCovered.showsSupport, "PB-193: not_covered: gap, no text, support")
    let off = A.parse(output: #"{"answered": false, "source": "ai", "verdict": "offtopic", "type": "offtopic", "blocks": [{"kind": "p", "text": "This field is about Pacenote only."}], "gap": false, "what": "This field is about Pacenote only."}"#)
    expect(!off.answered && off.verdict == .offtopic && !off.gap && off.hasText && !off.showsSupport && A.gapEvent(answer: off, question: "q", shareUsage: true) == nil,
           "PB-193: offtopic keeps its line, no gap, no support button")
    let un = A.parse(output: #"{"answered": false, "source": "ai", "verdict": "unavailable", "blocks": [], "gap": false, "reason": "timeout"}"#)
    expect(un.verdict == .unavailable && un.showsSupport && A.gapEvent(answer: un, question: "q", shareUsage: true) == nil, "PB-193: unavailable: support, no gap event")
    expect(a.showsSupport == false && partial.showsSupport, "PB-193: a full answer has no support button, a partial one has")

    // the plain text for the history of the next question
    expect(a.plainText == "Intro for Mike.\nSet up once:\n1. Open Settings\n2. Turn on Follow-up\n- Option A: fast\n- Option B: slow", "PB-193: plainText flattens blocks: \(a.plainText)")
    expect(old.plainText == "Writes the follow-up email.\nTurn it on in Settings.\nSettings > General\nNeeds an AI.", "PB-193: plainText of old parts, same rule: \(old.plainText)")

    // docs link by the answer's language
    let ukAnswer = A.parse(output: #"{"answered": true, "docs_lang": "uk", "what": "x"}"#)
    expect(ukAnswer.docsLang == "uk" && A.docsURL(source: "https://github.com/example/app", lang: ukAnswer.docsLang, anchor: "a")?.absoluteString.contains("/docs/uk/live-tips.md#a") == true,
           "PB-193: a Ukrainian answer links to the Ukrainian page")
    expect(A.parse(output: #"{"answered": true, "docs_lang": "de", "what": "x"}"#).docsLang == "en", "PB-193: any docs language but uk is en")
    expect(A.linkLang(answer: old, interface: "uk") == "uk" && A.linkLang(answer: a, interface: "uk") == "en" && A.linkLang(answer: ukAnswer, interface: "en") == "uk",
           "PB-193: no docs_lang falls back to the interface language, else the answer's")

    // the runner timeout
    expect(A.runnerTimeout == 150, "PB-193: the runner stops the engine at 150 seconds")
    func proc(_ shell: String) -> Process { let p = Process(); p.executableURL = URL(fileURLWithPath: "/bin/sh"); p.arguments = ["-c", shell]; return p }
    let ok = A.runEngine(proc("echo hello"), timeout: 5)
    expect(ok.flatMap { String(data: $0, encoding: .utf8) }?.trimmingCharacters(in: .whitespacesAndNewlines) == "hello", "PB-193: the runner returns the output of a finished process")
    expect(A.runEngine(proc("echo partial; exit 3"), timeout: 5) == nil, "PB-193: a non-zero exit is no output")
    var t0 = Date()
    expect(A.runEngine(proc("echo partial; sleep 5"), timeout: 1) == nil && Date().timeIntervalSince(t0) < 4, "PB-193: a process that outlives the timeout is stopped, no output even if some was printed")
    t0 = Date()
    expect(A.runEngine(proc("sleep 5 & sleep 5"), timeout: 1) == nil && Date().timeIntervalSince(t0) < 4,
           "PB-193: a child that keeps the pipe open does not hold the runner past the timeout")
    expect(A.runEngine({ let p = Process(); p.executableURL = URL(fileURLWithPath: "/nonexistent/python"); return p }(), timeout: 1) == nil, "PB-193: a process that cannot start is no output")
}
private let ai0 = #"{"answered": true, "source": "card", "what": "Writes the follow-up email.", "how": "Turn it on in Settings.", "where": "Settings > General", "limits": "Needs an AI."}"#

private extension AskAbout.Answer {
    func withGap() -> AskAbout.Answer { var a = self; a.gap = true; return a }
}

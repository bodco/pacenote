import Foundation
import LiveTipsCore

/// PB-430 (part 2, QA 27.12 on Dev 0.36.3): with the components installed and no AI signed in, Call memory and an answer
/// in the tips window showed the raw "Codex: not logged in with ChatGPT", the notes after End call said "could not be
/// written ... logs/notes.log", Ask about Pacenote said "The answer is not available right now" under its promise of a
/// built-in card, and the Meeting Sheet form kept "(The sheet engine stopped (code 127).)" after the install. One
/// shared check (NoAIGate, the engine's code no_ai), one shared sentence with Open Settings > AI, the raw text in the log.
func noAISignedInPB430() {
    // 1. The shared rule: the same cases pytest runs on livetips_m0.prepfail.no_ai
    let repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    let fixture = repo.deletingLastPathComponent().appendingPathComponent("spikes/m0/tests/fixtures/no_ai_cases_pb430.json")
    let cases = ((try? JSONSerialization.jsonObject(with: (try? Data(contentsOf: fixture)) ?? Data())) as? [[Any]]) ?? []
    expect(cases.count >= 20, "PB-430: the shared no-AI cases load (\(cases.count))")
    for c in cases {
        guard c.count == 3, let route = c[0] as? String, let text = c[1] as? String, let want = c[2] as? Bool else {
            expect(false, "PB-430: a shared case is [route, text, expected]"); continue
        }
        expect(NoAIGate.matches(text, route: route) == want, "PB-430: \(route) \"\(text)\" is \(want ? "no AI signed in" : "a real failure")")
    }
    // criterion 3: a real failure of a signed-in AI is never named as not signed in
    for (route, text) in [("codex", "You've hit your usage limit"), ("api", "invalid x-api-key"), ("openai", "OpenAI: HTTP 401"), ("", "timed out")] {
        expect(!NoAIGate.matches(text, route: route), "PB-430: \(route) \"\(text)\" keeps its own sentence")
    }

    // the tool's answer: an app sentence with the code, so the windows that read ComponentsGate.failure show it
    let out = NoAIGate.output(sentence: "S")
    expect(NoAIGate.isNoAI(out) && ComponentsGate.failure(out) == .sentence("S") && !ComponentsGate.isMissing(out),
           "PB-430: the no-AI answer is its own state, shown as the shared sentence")
    expect(!NoAIGate.isNoAI(["ok": false, "error": "Codex: not logged in with ChatGPT"]), "PB-430: only the code makes the state")

    // the notes notice reads the engine's last line of this run only: an earlier run's "not logged in" never counts
    let header = "=== notes | 2026-12-27 10:00 | Pacenote 0.36.3 (100) | macOS 15.2"
    let noAI = "{\"ok\": false, \"error\": \"RuntimeError: model request failed: Codex: not logged in with ChatGPT\", \"code\": \"no_ai\"}"
    let other = "{\"ok\": false, \"error\": \"RuntimeError: the call agent failed: TimeoutError\"}"
    expect(NoAIGate.notesNoAI(logTail: header + "\nnotes check: x\n" + noAI + "\n"), "PB-430: the notes of this run failed for no AI")
    expect(!NoAIGate.notesNoAI(logTail: header + "\n" + noAI + "\n" + header + "\n" + other + "\n"),
           "PB-430: an earlier run's no AI does not name this run's failure")
    expect(!NoAIGate.notesNoAI(logTail: "Codex: not logged in with ChatGPT\n"), "PB-430: words in the log alone are not the state")
    expect(!NoAIGate.notesNoAI(logTail: ""), "PB-430: an empty log is no state")

    // Ask about Pacenote: the engine's reason no_ai is read, on a card and on no answer
    let card = AskAbout.parse(output: "{\"answered\": true, \"source\": \"card\", \"what\": \"After the call\", \"reason\": \"no_ai\"}")
    expect(card.noAI && card.answered && card.isCard, "PB-430: a card answer says no AI was signed in")
    let none = AskAbout.parse(output: "{\"answered\": false, \"source\": \"card\", \"verdict\": \"unavailable\", \"reason\": \"no_ai\"}")
    expect(none.noAI && none.verdict == .unavailable && !none.gap, "PB-430: no answer and no AI is the no-AI state")
    let failed = AskAbout.parse(output: "{\"answered\": false, \"source\": \"card\", \"verdict\": \"unavailable\", \"reason\": \"error\"}")
    expect(!failed.noAI, "PB-430: a real failure keeps not available right now")

    // 2. The wiring in the app target (not built into CoreChecks)
    func src(_ name: String) -> String {
        (try? String(contentsOf: repo.appendingPathComponent("Sources/LiveTips/" + name), encoding: .utf8)) ?? ""
    }
    let shared = src("ComponentsMissing.swift")
    expect(shared.contains("struct OpenAISettingsButton: View") && shared.contains("SettingsWindow.show(tab: NoAIGate.settingsTab)")
           && shared.contains("L(NoAIGate.buttonKey)") && shared.contains("static var sentence: String { L(NoAIGate.textKey) }"),
           "PB-430: one shared sentence and one button to Settings > AI")
    let py = src("PyTool.swift")
    expect(py.contains("done(NoAIGate.isNoAI(obj) ? AIGate.output : obj)") && py.contains("!AIRoute.canRun(job: \"after\", config: c) { done(AIGate.output); return }")
           && !py.contains("L(\"prep.err.noKey\")"),
           "PB-430: Call memory and the other tools get the shared sentence, also when no AI way can run")
    let ai = py.range(of: "!AIRoute.canRun(job: \"after\""), gate = py.range(of: "guard installed else")
    expect(ai != nil && gate != nil && gate!.lowerBound < ai!.lowerBound, "PB-430: the components are still checked before the AI")
    expect(src("Memory.swift").contains("if AIGate.isSentence(error) { OpenAISettingsButton() }"), "PB-430: Call memory shows Open Settings > AI")
    expect(src("Prompter.swift").contains("case \"ai-settings\": MainActor.assumeIsolated { SettingsWindow.show(tab: \"ai\") }"),
           "PB-430: the tips window's button opens Settings > AI")

    let engine = src("CallEngine.swift")
    expect(engine.contains("CallEngine.shared.notifyNotesFailed(key: \"preflight.notesFailed\")")
           && engine.contains("guard NoAIGate.notesNoAI(logTail: self.logTail(\"notes.log\") ?? \"\") else {")
           && engine.contains("self.notify(AIGate.sentence + \" \" + L(key + \".noAI\"), level: .error, settingsTab: NoAIGate.settingsTab)"),
           "PB-430: the notes notice says no AI with Settings > AI when the engine said so")
    expect(engine.contains("if NoAIGate.isNoAI(d) { done(AIGate.sentence, []); return }") && engine.contains(": NoAIGate.isNoAI(d) ? AIGate.sentence"),
           "PB-430: making the notes again on the call page says the shared sentence, not the engine's raw text")
    expect(src("CallPage.swift").contains("if AIGate.isSentence(makeNote) { OpenAISettingsButton() }")
           && src("NotesRewrite.swift").contains("if AIGate.isSentence(f) { OpenAISettingsButton() }"),
           "PB-430: the call page's Make meeting notes and Rewrite notes show Open Settings > AI")

    let ask = src("SettingsAskAbout.swift")
    let noAIAt = ask.range(of: "} else if a.noAI {"), unavailableAt = ask.range(of: "} else if a.verdict == .unavailable {")
    expect(noAIAt != nil && unavailableAt != nil && noAIAt!.lowerBound < unavailableAt!.lowerBound
           && ask.contains("if a.noAI { noAIRow }") && ask.contains("OpenAISettingsButton()")
           && ask.contains("if !a.componentsMissing && !a.noAI { supportButton(t) }"),
           "PB-430: Ask about says no AI with Settings > AI before the retry text, also under a built-in card")

    // the Meeting Sheet form checks again when it opens and when the components are installed
    let draft = src("MeetingSheetDraft.swift"), form = src("MeetingSheetPrep.swift"), setup = src("Setup.swift")
    expect(draft.contains("self.checkWorked(size: true)") && draft.contains("self.checkWorked(size: false)")
           && draft.contains("self.checkFailed(SheetCLI.formError(r, key: \"sheet.ui.size.local\", what: \"size\") ?? \"\", size: true)"),
           "PB-430: a size or sources check that works takes away the note an earlier failure left")
    expect(draft.contains("self.candidatesFailed = folders") && draft.contains("if let folders = candidatesFailed { candidateNote = \"\"; candidatesFailed = nil; loadCandidates(folders: folders) }"),
           "PB-430: a project folder listing the engine could not run is listed again")
    expect(form.contains("if draft.size == nil || draft.sizeFailed { draft.checkSize() }"),
           "PB-430: the size is counted again on open when the engine could not count it")
    expect(form.contains("publisher(for: ComponentsInstalled.note)) { _ in draft.checkAgain() }")
           && form.contains("publisher(for: SheetPrepWindow.reopened)) { _ in draft.checkAgain() }")
           && form.contains("NotificationCenter.default.post(name: reopened, object: nil)"),
           "PB-430: the open form checks again after the install and when Get ready brings it forward")
    expect(setup.components(separatedBy: "ComponentsInstalled.post()").count - 1 == 2, "PB-430: both installs say the components are there")

    // 3. The words, en and uk: one sentence for the Mac, the tips page and the engine, no raw text, code or log path
    let page = (try? String(contentsOf: repo.appendingPathComponent("Resources/tips/tips.js"), encoding: .utf8)) ?? ""
    let feed = (try? String(contentsOf: repo.appendingPathComponent("Resources/tips/feed.js"), encoding: .utf8)) ?? ""
    expect(page.contains("data-act=\"menu\" data-item=\"ai-settings\"") && page.contains("a.error === 'no_ai'")
           && page.contains("c.noAI ? t.noAI.text : keyText") && feed.contains("noAI: it.no_ai === true"),
           "PB-430: the tips window shows the shared sentence and the button for a card and a question")
    let dir = repo.appendingPathComponent("Resources/i18n")
    for lang in ["en", "uk"] {
        let d = (try? Data(contentsOf: dir.appendingPathComponent(lang + ".json"))) ?? Data()
        let t = ((try? JSONSerialization.jsonObject(with: d)) as? [String: Any]) ?? [:]
        let sentence = (t["ai.none"] as? String) ?? ""
        expect(!sentence.isEmpty && page.contains("noAI: { text: '" + sentence + "'"), "PB-430: \(lang) the tips page says the same sentence")
        expect(!((t["ai.none.open"] as? String) ?? "").isEmpty && page.contains("open: '" + ((t["ai.none.open"] as? String) ?? "-") + "'"),
               "PB-430: \(lang) the same button words")
        let later = (t["preflight.notesFailed.noAI"] as? String) ?? ""
        expect(!later.isEmpty && later.contains(lang == "uk" ? "сторінці дзвінка" : "call page"), "PB-430: \(lang) the notes can be made later on the call page")
        for k in ["ai.none", "ai.none.open", "preflight.notesFailed.noAI", "preflight.notesFailed.other"] {
            let s = (t[k] as? String) ?? ""
            expect(!s.contains(".log") && !s.lowercased().contains("codex") && !s.contains("\u{2014}") && s.range(of: "code \\d", options: .regularExpression) == nil,
                   "PB-430: \(lang) \(k) has no raw text, code or log path")
        }
    }
}

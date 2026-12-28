import Foundation
import LiveTipsCore

/// PB-430: without the components (the saved Python path is there, its file is not) Search, the follow-up draft,
/// Prepare, the preparation form's Sources and project folder, and the related items said the system's raw "The file
/// python doesn't exist." or "The sheet engine stopped (code 127)", and "Looking for related items..." never ended.
/// One shared check runs before a Python tool starts; one shared sentence with Install shows instead.
func componentsMissingPB430() {
    // 1. The shared check: a saved path whose file is gone is not installed (the old guard only tested for an empty text)
    let there: Set<String> = ["/app/.venv/bin/python", "/app/engine"]
    func installed(_ py: String, _ dir: String) -> Bool {
        ComponentsGate.installed(python: py, dir: dir, isExecutable: { there.contains($0) }, exists: { there.contains($0) })
    }
    expect(installed("/app/.venv/bin/python", "/app/engine"), "PB-430: the program and its folder there: installed")
    expect(!installed("/gone/.venv/bin/python", "/app/engine"), "PB-430: a saved Python whose file is gone is not installed")
    expect(!installed("/app/.venv/bin/python", "/gone/engine"), "PB-430: a folder that is gone is not installed")
    expect(!installed("", "/app/engine") && !installed("/app/.venv/bin/python", ""), "PB-430: an empty path is not installed")
    expect(!ComponentsGate.installedOnDisk(python: "/nonexistent-pb430/python", dir: "/nonexistent-pb430"),
           "PB-430: the same check on this Mac's files")

    // the launch error of a missing program (Foundation's "The file python doesn't exist.") is recognised
    expect(ComponentsGate.isMissingProgram(NSError(domain: NSCocoaErrorDomain, code: NSFileNoSuchFileError))
           && ComponentsGate.isMissingProgram(NSError(domain: NSPOSIXErrorDomain, code: Int(ENOENT)))
           && !ComponentsGate.isMissingProgram(NSError(domain: NSCocoaErrorDomain, code: NSFileReadNoPermissionError)),
           "PB-430: a launch error of a missing program is the components state, another is not")
    let p = Process()
    p.executableURL = URL(fileURLWithPath: "/nonexistent-pb430/python")
    var thrown: Error?
    do { try p.run() } catch { thrown = error }
    expect(thrown.map(ComponentsGate.isMissingProgram) == true, "PB-430: the real launch error of a missing python is recognised")
    let line = ComponentsGate.logLine("tool memory", NSError(domain: NSCocoaErrorDomain, code: 4, userInfo: [NSFilePathErrorKey: "/opt/pb430-sample/python"]))
    expect(line == "tool memory: could not start (NSCocoaErrorDomain 4)" && !line.contains("pb430-sample"), "PB-430: the log line has no path")

    // what the window says: the components sentence, an app sentence, or the place's own sentence (never the raw text)
    let out = ComponentsGate.output(sentence: "S")
    expect(ComponentsGate.isMissing(out) && ComponentsGate.failure(out) == .components, "PB-430: the missing answer is the components state")
    expect(ComponentsGate.failure(["ok": false, "error": "The file \u{201C}python\u{201D} doesn\u{2019}t exist."]) == .generic,
           "PB-430: a raw system error never becomes the window's text")
    expect(ComponentsGate.failure(["ok": false, "error": "Connect an AI", ComponentsGate.readableKey: true]) == .sentence("Connect an AI"),
           "PB-430: an app sentence stays")

    // the related items row ends: a preview that failed is no longer "looking", without the components it says so
    expect(EvidenceSourcesText.wizard(nil, off: false).map(\.key) == ["ev.wiz.checking"], "PB-430: while it checks")
    expect(EvidenceSourcesText.wizard(nil, off: false, failed: true).map(\.key) == ["ev.wiz.unavailable"], "PB-430: a failed preview ends")
    expect(EvidenceSourcesText.wizard(nil, off: false, failed: true, missing: true).map(\.key) == ["components.missing"],
           "PB-430: without the components the row says so")

    // 2. The wiring in the app target (not built into CoreChecks): every place takes the shared check and sentence
    let repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    func src(_ name: String) -> String {
        (try? String(contentsOf: repo.appendingPathComponent("Sources/LiveTips/" + name), encoding: .utf8)) ?? ""
    }
    let shared = src("ComponentsMissing.swift")
    expect(shared.contains("struct InstallComponentsButton: View") && shared.contains("L(\"components.install\")") && shared.contains("SetupWindow.show()"),
           "PB-430: one shared Install button opens the Setup window, where the other screens install the components")
    expect(shared.contains("ComponentsGate.installedOnDisk(python: e.sidecarPython, dir: e.sidecarDir)") && shared.contains("L(\"components.missing\")"),
           "PB-430: one shared check and one shared sentence")

    let py = src("PyTool.swift")
    expect(py.contains("let installed = EngineGate.installed(engine)") && py.contains("guard installed else { done(EngineGate.output); return }"),
           "PB-430: PyTool checks the components before a tool starts")
    expect(!py.contains("\"error\": error.localizedDescription"), "PB-430: PyTool never answers with the raw launch error")
    let ai = py.range(of: "AIRoute.canRun(job: \"after\""), gate = py.range(of: "guard installed else")
    expect(ai != nil && gate != nil && gate!.lowerBound < ai!.lowerBound, "PB-430: the components are checked before the AI")

    let memory = src("Memory.swift")
    expect(!memory.contains("[\"err\": r[\"error\"]") && memory.contains("error: ok ? \"\" : Self.errorText(r, code: code)")
           && memory.contains("if EngineGate.isSentence(error) { InstallComponentsButton() }"),
           "PB-430: Search shows the components sentence with Install, never the raw error")
    let after = src("AfterCall.swift"), page = src("CallPage.swift")
    expect(after.contains("case .components: return EngineGate.sentence") && !after.contains("L(\"followup.failed\", [\"err\""),
           "PB-430: the follow-up draft says the components sentence, never the raw error")
    expect(page.components(separatedBy: "if EngineGate.isSentence(model.error) { InstallComponentsButton() }").count - 1 == 3,
           "PB-430: the follow-up's three layouts show Install")

    let prep = src("PrepRunner.swift"), runner = src("SheetRunner.swift")
    let gateAt = prep.range(of: "if !ComponentsGate.installed(python: engine.sidecarPython, dir: engine.sidecarDir,")
    let creditAt = prep.range(of: "AIRoute.checkCredit(\"preparation\")")
    expect(gateAt != nil && creditAt != nil && gateAt!.lowerBound < creditAt!.lowerBound && prep.contains("return EngineGate.sentence"),
           "PB-430: Prepare checks the components before any AI or route check")
    expect(!prep.contains("[\"err\": error.localizedDescription]") && !runner.contains("[\"err\": error.localizedDescription]"),
           "PB-430: Prepare never says the raw launch error")

    let svc = src("MeetingSheetService.swift"), draft = src("MeetingSheetDraft.swift"), form = src("MeetingSheetPrep.swift"), day = src("Daybook/DayPrep.swift")
    expect(svc.contains("guard ComponentsGate.installedOnDisk(python: p.executableURL?.path ?? \"\", dir: p.currentDirectoryURL?.path ?? \"\") else {")
           && svc.contains("let noEngine = EngineGate.sentence"),
           "PB-430: the sheet engine's tools take the shared check and sentence")
    expect(!svc.contains("failed = error.localizedDescription"), "PB-430: a sheet build never says the raw launch error")
    expect(draft.contains("SheetCLI.formError(r, key: \"sheet.ui.err.sources\"") && draft.contains("SheetCLI.formError(r, key: \"sheet.ui.err.candidates\""),
           "PB-430: Sources and the project folder say the components sentence alone, not inside another sentence")
    expect(draft.contains("SheetCLI.formError(r, key: \"sheet.ui.size.local\", what: \"size\")") && !draft.contains("SheetCLI.error("),
           "PB-430: the size check (Quick step 4, Expert Check) keeps the components sentence alone and never the raw engine output")
    expect(form.components(separatedBy: "if EngineGate.isSentence(draft.note) { InstallComponentsButton() }").count - 1 == 2
           && day.contains("if EngineGate.isSentence(draft.note) { InstallComponentsButton() }")
           && form.contains("if EngineGate.isSentence(draft.candidateNote)") && day.contains("if EngineGate.isSentence(draft.candidateNote)"),
           "PB-430: the preparation form (Quick, Expert, Daybook) shows Install under the sentence")
    expect(draft.contains("self.evidenceFailed = p == nil") && form.contains("missing: draft.evidenceMissing"),
           "PB-430: Looking for related items ends")

    // Help > Ask about Pacenote: the built-in help comes with the components, so without them it says so with Install,
    // never "The answer is not available right now" (which contradicted the promise of the built-in help next to it)
    let none = AskAbout.componentsMissing
    expect(none.componentsMissing && !none.hasText && !none.answered && !none.gap && !AskAbout.unavailable.componentsMissing,
           "PB-430: Ask about has its own components state, apart from unavailable")
    let ask = src("SettingsAskAbout.swift")
    let askGate = ask.range(of: "guard ComponentsGate.installedOnDisk(python: python, dir: dir) else {")
    let askRun = ask.range(of: "AskAbout.runEngine(p")
    expect(askGate != nil && askRun != nil && askGate!.lowerBound < askRun!.lowerBound
           && ask.contains("!c.engine.sidecarDir.isEmpty else { done(AskAbout.componentsMissing); return }"),
           "PB-430: Ask about checks the components before the engine starts")
    expect(ask.contains("if a.componentsMissing {") && ask.contains("Text(EngineGate.sentence)") && ask.contains("InstallComponentsButton()")
           && ask.contains("if !a.componentsMissing && !a.noAI { supportButton(t) }"),      // PB-430 part 2: no AI has no support button either
           "PB-430: Ask about shows the shared sentence with Install, not the retry text")

    // 3. The words, en and uk, with no file name and no system text
    let dir = repo.appendingPathComponent("Resources/i18n")
    for lang in ["en", "uk"] {
        let d = (try? Data(contentsOf: dir.appendingPathComponent(lang + ".json"))) ?? Data()
        let t = ((try? JSONSerialization.jsonObject(with: d)) as? [String: Any]) ?? [:]
        expect(!((t["ask.needsComponents"] as? String) ?? "").isEmpty
               && ((t["ask.privacy"] as? String) ?? "").contains(lang == "uk" ? "компонентів Pacenote" : "Pacenote's components"),
               "PB-430: \(lang) Ask about says the built-in help comes with the components, next to the promise and in the answer")
        for k in ["components.missing", "components.install", "ev.wiz.unavailable"] {
            expect(!((t[k] as? String) ?? "").isEmpty, "PB-430: \(lang).json has \(k)")
        }
        for k in ["components.missing", "memory.failed", "followup.failed", "prep.err.cantStart"] {
            let s = (t[k] as? String) ?? ""
            expect(!s.contains("{err}") && !s.lowercased().contains("python") && !s.contains(".log"), "PB-430: \(lang) \(k) has no raw error or file name")
        }
    }
}

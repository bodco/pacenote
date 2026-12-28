import AppKit
import LiveTipsCore
import SwiftUI

/// PB-178: Settings > About and Settings > Help, "Ask about Pacenote". A short conversation about any feature in plain
/// words, answered by the engine one-shot `livetips_m0.docs_ask` on the preparation route and model. Only the question,
/// the earlier turns and the chosen help text go to the AI, never call data. Without a working AI the engine answers from
/// built-in help cards (shown as a card). Nothing answered: a mail to support, prefilled.
@MainActor
final class AskAboutStore: ObservableObject {
    static let shared = AskAboutStore()

    struct Turn: Identifiable {
        let id = UUID()
        let question: String
        var answer: AskAbout.Answer?      // nil while the engine runs
        let lang: String                  // the interface language of the question: the docs links and mail follow it
    }

    @Published var turns: [Turn] = []
    @Published var input = ""
    private var generation = 0            // Clear while an answer is on the way: that answer is dropped

    var busy: Bool { turns.contains { $0.answer == nil } }

    func clear() { generation += 1; turns = []; input = "" }

    func send() {
        let q = input.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !q.isEmpty, !busy else { return }
        input = ""
        let lang = L10n.lang
        let history = turns.compactMap { t -> (question: String, answer: String)? in
            guard let a = t.answer else { return nil }
            return (t.question, a.plainText)       // PB-193: the blocks as plain text, not what+how+where+limits
        }
        let turn = Turn(question: q, answer: nil, lang: lang)
        turns.append(turn)
        let gen = generation
        Self.run(question: q, lang: lang, history: history) { [weak self] a in
            guard let self, gen == self.generation, let i = self.turns.firstIndex(where: { $0.id == turn.id }) else { return }
            self.turns[i].answer = a
            self.recordGap(a, question: q)
        }
    }

    /// A question the help could not answer. The engine keeps the words in its local file (<app root>/help/docs-gaps.jsonl);
    /// the event (topic and hash only) goes out only with Help improve Pacenote on (AskAbout.gapEvent).
    private func recordGap(_ a: AskAbout.Answer, question q: String) {
        if let e = AskAbout.gapEvent(answer: a, question: q, shareUsage: AppConfigStore.shared.config.shareUsage) {
            AnalyticsTracker.shared.track(e.name, e.params)
        }
    }

    /// The engine one-shot, like the other one-shot jobs (PyTool) but on the preparation route (AIRoute.env job "prep").
    /// No `canRun` gate: without a working AI the engine answers from the built-in cards itself. A missing engine, a
    /// failed run or no JSON line is "not answered", which shows the support mail.
    private static func run(question: String, lang: String, history: [(question: String, answer: String)],
                            done: @escaping (AskAbout.Answer) -> Void) {
        let c = AppConfigStore.shared.config
        // PB-430: no saved engine path is the components state too (the built-in help comes with them)
        guard !c.engine.sidecarPython.isEmpty, !c.engine.sidecarDir.isEmpty else { done(AskAbout.componentsMissing); return }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: c.engine.sidecarPython)
        var args = ["-m", "livetips_m0.docs_ask", "--question", question, "--lang", lang == "uk" ? "uk" : "en"]
        let hist = history.isEmpty ? nil : AskAbout.historyJSON(history)
        let histPath = NSTemporaryDirectory() + "pacenote-ask-" + UUID().uuidString + ".json"
        if hist != nil { args += ["--history", histPath] }
        // the repository root with docs/ next to the engine, when the engine has one (the engine has its own default)
        if FileManager.default.fileExists(atPath: (c.engine.sidecarDir as NSString).appendingPathComponent("docs")) {
            args += ["--repo-root", c.engine.sidecarDir]
        }
        p.arguments = args
        p.currentDirectoryURL = URL(fileURLWithPath: c.engine.sidecarDir)
        var env = AIRoute.env(job: "prep", config: c)
        env["LT_LEDGER"] = SpendLedger.defaultPath
        env["LT_AI_STAGE"] = "ask_about"
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        p.environment = env
        // the workQueue is concurrent: a long request does not hold up other work
        let python = c.engine.sidecarPython, dir = c.engine.sidecarDir
        BackgroundIO.workQueue.async {
            // PB-430: the shared check before the tool starts (file access, off the main thread): a saved path whose
            // program is gone says the components are not installed, never "not available right now"
            guard ComponentsGate.installedOnDisk(python: python, dir: dir) else {
                DispatchQueue.main.async { MainActor.assumeIsolated { done(AskAbout.componentsMissing) } }
                return
            }
            var result = AskAbout.unavailable
            do {
                if let hist { try hist.write(to: URL(fileURLWithPath: histPath)) }
                // PB-193: stopped at AskAbout.runnerTimeout (150 s); a timeout, a non-zero exit or no output is unavailable
                if let data = AskAbout.runEngine(p, timeout: AskAbout.runnerTimeout) {
                    result = AskAbout.parse(output: String(data: data, encoding: .utf8) ?? "")
                }
            } catch { result = AskAbout.unavailable }
            if hist != nil { try? FileManager.default.removeItem(atPath: histPath) }
            DispatchQueue.main.async { MainActor.assumeIsolated { done(result) } }
        }
    }
}

struct AskAboutSection: View {
    @ObservedObject var model: SettingsModel
    @ObservedObject private var store = AskAboutStore.shared

    private var version: String { (Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String) ?? "dev" }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(L("ask.title")).font(PN.Font.title)
            HStack(spacing: 8) {
                TextField(L("ask.placeholder"), text: $store.input)
                    .textFieldStyle(.roundedBorder).onSubmit { store.send() }
                Button(L("ask.send")) { store.send() }
                    .buttonStyle(.pnSecondary).disabled(store.busy || store.input.trimmingCharacters(in: .whitespaces).isEmpty)
                if !store.turns.isEmpty {
                    Button(L("ask.clear")) { store.clear() }.buttonStyle(.pnTertiary)
                }
            }
            // what goes where: the turns of the conversation go too, call data never
            Text(L("ask.privacy")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
            ForEach(store.turns) { turn in turnView(turn) }
        }
        .settingsAnchor("help.ask")
    }

    @ViewBuilder private func turnView(_ t: AskAboutStore.Turn) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(t.question).font(PN.sys(13)).fontWeight(.semibold).textSelection(.enabled)
            if let a = t.answer {
                if a.hasText { answerView(a, turn: t) } else { noAnswerView(a, t) }
            } else {
                HStack(spacing: 6) { ProgressView().controlSize(.small); Text(L("ask.working")).font(PN.Font.caption).foregroundStyle(PN.C.text3) }
            }
        }
        .padding(10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: PN.r(8)).fill(PN.C.text3.opacity(0.08)))
    }

    @ViewBuilder private func answerView(_ a: AskAbout.Answer, turn t: AskAboutStore.Turn) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            if a.isCard {
                Text(L("ask.card")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
            }
            if a.noAI { noAIRow }      // PB-430 (part 2): why no AI answered, and where to sign in
            ForEach(Array(a.blocks.enumerated()), id: \.offset) { _, b in blockView(b) }
            // PB-193: a partial answer says what the docs do not
            if a.verdict == .partial && !a.missing.isEmpty {
                VStack(alignment: .leading, spacing: 3) {
                    Text(L("ask.missing")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                    ForEach(Array(a.missing.enumerated()), id: \.offset) { _, m in bulletRow(m) }
                }
            }
            let entries = a.settingIDs.compactMap { id in SettingsSearch.entries.first { $0.id == id } }
            // the docs page follows the language of the answer, not the interface language
            let docsLang = AskAbout.linkLang(answer: a, interface: t.lang)
            let links = a.docs.compactMap { d in AskAbout.docsURL(source: BuildVariant.current.source, lang: docsLang, anchor: d.anchor).map { (d, $0) } }
            if !entries.isEmpty || !links.isEmpty {
                HStack(spacing: 8) {
                    ForEach(entries, id: \.id) { e in
                        Button(L("ask.open", ["setting": L(e.titleKey)])) { model.jump(e) }.buttonStyle(.pnSecondary)
                    }
                    ForEach(links, id: \.1) { d, u in
                        Link(d.title.isEmpty ? L("ask.docs") : L("ask.docsTitle", ["title": d.title]), destination: u)
                    }
                }
            }
            // partial, not covered, unavailable (a card only came close): support is one click away; off-topic: none
            if a.showsSupport { supportButton(t) }
        }
    }

    @ViewBuilder private func noAnswerView(_ a: AskAbout.Answer, _ t: AskAboutStore.Turn) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            if a.componentsMissing {
                // PB-430: the shared sentence and Install, the same as the other screens; no support mail, no retry
                Text(EngineGate.sentence).font(PN.sys(13)).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true)
                Text(L("ask.needsComponents")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
                InstallComponentsButton()
            } else if a.noAI {
                noAIRow       // PB-430 (part 2): the shared sentence and Settings > AI, no retry text, no support mail
            } else if a.verdict == .unavailable {
                Text(L("ask.unavailable")).font(PN.sys(13)).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true)
            } else if hasSupport { Text(L("ask.none")).font(PN.sys(13)).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true) }
            else { Text(L("ask.noneNoMail")).font(PN.sys(13)).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true) }
            if !a.componentsMissing && !a.noAI { supportButton(t) }
        }
    }

    /// PB-430 (part 2): no AI is signed in: the shared sentence with Open Settings > AI.
    private var noAIRow: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(AIGate.sentence).font(PN.sys(13)).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true)
            OpenAISettingsButton()
        }
    }

    private var hasSupport: Bool { AskAbout.mailto(to: BuildVariant.current.support, subject: "s", question: "q", version: "1") != nil }

    @ViewBuilder private func supportButton(_ t: AskAboutStore.Turn) -> some View {
        if let u = AskAbout.mailto(to: BuildVariant.current.support, subject: L("ask.mail.subject"), question: t.question, version: version) {
            Button(L("ask.write")) { NSWorkspace.shared.open(u) }.buttonStyle(.pnSecondary)
        }
    }

    /// PB-193: one block. A paragraph; steps as numbered rows; a list as bullet rows. Selectable, PN tokens only.
    @ViewBuilder private func blockView(_ b: AskAbout.Block) -> some View {
        switch b {
        case .paragraph(let text):
            bodyText(text)
        case .steps(let title, let items):
            VStack(alignment: .leading, spacing: 3) {
                blockTitle(title)
                ForEach(Array(items.enumerated()), id: \.offset) { i, item in
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        // a fixed-width column, so wrapped lines align and "10." does not push the text
                        Text("\(i + 1).").font(PN.sys(13)).foregroundStyle(PN.C.text3)
                            .frame(width: 24, alignment: .trailing)
                            .accessibilityLabel(L("ask.step", ["n": String(i + 1)]))
                        bodyText(item)
                    }
                }
            }
        case .list(let title, let items):
            VStack(alignment: .leading, spacing: 3) {
                blockTitle(title)
                ForEach(Array(items.enumerated()), id: \.offset) { _, item in bulletRow(item) }
            }
        }
    }

    @ViewBuilder private func blockTitle(_ title: String?) -> some View {
        if let title { Text(title).font(PN.Font.caption).foregroundStyle(PN.C.text3) }
    }

    private func bulletRow(_ text: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            Text("\u{2022}").font(PN.sys(13)).foregroundStyle(PN.C.text3).frame(width: 24, alignment: .trailing).accessibilityHidden(true)
            bodyText(text)
        }
    }

    private func bodyText(_ text: String) -> some View {
        Text(text).font(PN.sys(13)).fixedSize(horizontal: false, vertical: true).textSelection(.enabled)
    }
}

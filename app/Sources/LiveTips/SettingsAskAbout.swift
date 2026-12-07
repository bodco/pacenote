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
            return (t.question, [a.what, a.how, a.whereIs, a.limits].filter { !$0.isEmpty }.joined(separator: " "))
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
        guard !c.engine.sidecarPython.isEmpty, !c.engine.sidecarDir.isEmpty else { done(AskAbout.unavailable); return }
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
        let out = Pipe()
        p.standardOutput = out
        p.standardError = FileHandle.nullDevice
        // the workQueue is concurrent: a long request does not hold up other work
        BackgroundIO.workQueue.async {
            var result = AskAbout.unavailable
            do {
                if let hist { try hist.write(to: URL(fileURLWithPath: histPath)) }
                try p.run()
                let data = out.fileHandleForReading.readDataToEndOfFile()
                p.waitUntilExit()
                if p.terminationStatus == 0 { result = AskAbout.parse(output: String(data: data, encoding: .utf8) ?? "") }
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
                if a.hasText { answerView(a, turn: t) } else { noAnswerView(t) }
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
            part(nil, a.what)
            part(L("ask.how"), a.how)
            part(L("ask.where"), a.whereIs)
            part(L("ask.limits"), a.limits)
            let entries = a.settingIDs.compactMap { id in SettingsSearch.entries.first { $0.id == id } }
            let links = a.docs.compactMap { d in AskAbout.docsURL(source: BuildVariant.current.source, lang: t.lang, anchor: d.anchor).map { (d, $0) } }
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
            // not answered (a card only came close): support is one click away
            if !a.answered { supportButton(t) }
        }
    }

    @ViewBuilder private func noAnswerView(_ t: AskAboutStore.Turn) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            if hasSupport { Text(L("ask.none")).font(PN.sys(13)).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true) }
            else { Text(L("ask.noneNoMail")).font(PN.sys(13)).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true) }
            supportButton(t)
        }
    }

    private var hasSupport: Bool { AskAbout.mailto(to: BuildVariant.current.support, subject: "s", question: "q", version: "1") != nil }

    @ViewBuilder private func supportButton(_ t: AskAboutStore.Turn) -> some View {
        if let u = AskAbout.mailto(to: BuildVariant.current.support, subject: L("ask.mail.subject"), question: t.question, version: version) {
            Button(L("ask.write")) { NSWorkspace.shared.open(u) }.buttonStyle(.pnSecondary)
        }
    }

    @ViewBuilder private func part(_ label: String?, _ text: String) -> some View {
        if !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            VStack(alignment: .leading, spacing: 1) {
                if let label { Text(label).font(PN.Font.caption).foregroundStyle(PN.C.text3) }
                Text(text).font(PN.sys(13)).fixedSize(horizontal: false, vertical: true).textSelection(.enabled)
            }
        }
    }
}

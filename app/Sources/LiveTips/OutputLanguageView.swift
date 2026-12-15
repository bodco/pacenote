import Foundation
import SwiftUI
import LiveTipsCore

/// PB-32 (FB2, D56, S6): the call page's Output language. Shown only for a call with two or three languages that each
/// have 10% of it. Choosing a language only remembers it for this call (<stem>.outlang.json); nothing is rewritten and
/// nothing is sent until Regenerate. Regenerate writes the notes (full notes, Summary, Recap), the Notion Summary, Recap and
/// meeting notes (wrapup_notion) and an existing follow-up draft again in that language; a call over an hour asks first.
@MainActor
final class OutputLanguageModel: ObservableObject {
    private static var all: [String: OutputLanguageModel] = [:]
    static func of(_ file: String) -> OutputLanguageModel {
        if let m = all[file] { return m }
        let m = OutputLanguageModel(file: file); all[file] = m; return m
    }

    /// A call longer than this asks before Regenerate spends (owner answer to question 2, option C).
    static let longCallMinutes = 60.0

    let file: String
    @Published private(set) var languages: [String] = []
    @Published private(set) var current = CallLanguage.defaultCode
    @Published private(set) var sidecar = CallLanguage.Sidecar()
    @Published private(set) var running = false
    @Published private(set) var failed: String? = nil
    init(file: String) { self.file = file; refresh() }

    private var refreshInFlight = false

    /// Read the sidecar and the transcript off the main thread and publish the result.
    func refresh() {
        guard !refreshInFlight else { return }
        refreshInFlight = true
        let path = file
        BackgroundIO.workQueue.async { [weak self] in
            let text = (try? String(contentsOfFile: path, encoding: .utf8)) ?? ""
            let langs = CallLanguage.toggleLanguages(CallLanguage.spoken(forCall: path, text: text))
            let sc = CallLanguage.readSidecar(transcript: path)
            let cur = CallLanguage.outputLanguage(transcript: path, text: text)
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    guard let self else { return }
                    self.refreshInFlight = false
                    self.languages = langs
                    self.sidecar = sc
                    self.current = cur
                }
            }
        }
    }

    var isMulti: Bool { CallLanguage.isMulti(languages) }

    /// The choice is remembered for this call only; no model is called.
    func choose(_ code: String) {
        guard !running else { return }
        CallLanguage.writeSidecar(transcript: file, outputLanguage: code)
        refresh()
    }

    var stale: [String] { sidecar.staleArtifacts }

    /// "Notes: Ukrainian, follow-up: English (out of date)"; empty when nothing was written yet.
    var stateLine: String {
        let rows: [(String, String)] = [("notes", "call.outlang.art.notes"), ("followup", "call.outlang.art.followup"),
                                        ("notion", "call.outlang.art.notion")]
        let stale = Set(self.stale)
        return rows.compactMap { a, key in
            sidecar.artifacts[a].map { L(key) + ": " + CallLanguage.name($0) + (stale.contains(a) ? " (" + L("call.outlang.outOfDate") + ")" : "") }
        }.joined(separator: ", ")
    }

    /// Not while any call records or a notes run is going (one request at a time, no clash with the local model of a live call).
    var canRegenerate: Bool {
        !running && !NotesRewrite.of(file).running && !Self.recordingLive
    }

    /// The gate a call start and Regenerate share (held from Regenerate's start to its finish).
    private static var gate = RegenerateGate()

    /// Regenerate's steps running now (PB-64): the notes run, the Notion page write (wrapup_notion), the follow-up.
    private static let requests = RegenerateRequests()

    /// A call is starting (CallEngine.start): every Regenerate stops here. Its running request (notes run, Notion page or
    /// follow-up) is ended and has exited before this returns, so before recording starts (PB-64); it starts no further
    /// step, and a launch still waiting for the Notion token check does not start, so no model request of Regenerate runs during the call.
    static func stopForCall() {
        let files = gate.callStarts()
        guard !files.isEmpty else { return }
        let notes = files.compactMap { CallEngine.shared.notesRewriteProcess(file: $0) }
        let n = requests.running(files).count + notes.count
        let ok = requests.stopAndWait(files, also: notes)
        AppLog.app("outlang: call start stopped Regenerate (\(n) request(s)\(ok ? "" : ", one did not exit"))")
    }

    /// Starts a request of this Regenerate only while the gate lets it continue (checked at the real launch) and keeps it
    /// where a call start finds it.
    private var launcher: PyTool.Launcher {
        { [file] p in try MainActor.assumeIsolated { try Self.requests.launch(p, file: file, allowed: Self.gate.mayContinue(file, recording: Self.recordingLive)) } }
    }

    /// True when the next step must not start: a call started (or is recording) since this Regenerate began.
    private var stopped: Bool { !Self.gate.mayContinue(file, recording: Self.recordingLive) }

    /// Any call recording or starting, this one or another (cached live state, no main-thread status read).
    private static var recordingLive: Bool {
        LiveStatusStore.shared.isLive
    }

    /// The call is long enough to ask first.
    func needsConfirm(minutes: Double?) -> Bool { (minutes ?? 0) > Self.longCallMinutes }

    func regenerate() {
        guard canRegenerate else { return }
        running = true; failed = nil
        Self.gate.enter(file)     // held until the whole job is done (finish below)
        let job = NotesRewrite.of(file)
        job.start(syncNotion: false)     // full notes, Summary and Recap in the output language; the Notion page is written below by the one ownership-aware writer (wrapup_notion --page), never by the heading-based section sync
        Task { @MainActor in
            while job.running { try? await Task.sleep(nanoseconds: 500_000_000) }
            if self.stopped { self.finish([]); return }       // the call start ended the notes run: its error is not the story
            if let err = job.failed { self.finish([err]); return }
            var problems: [String] = []                // every step that did not finish, shown together; each language is recorded only by the step that wrote it
            let meetingFailed = !job.failedSteps.isEmpty
            if meetingFailed { problems.append(L("call.outlang.meetingFailed")) }
            if let page = CallPageSync.of(self.file).notionURL {
                if meetingFailed { problems.append(L("call.outlang.notionSkipped")) }     // the page would lose its meeting notes
                else if self.stopped { self.finish(problems); return }
                // PB-6 T4a: a call deleted from Notion (or being deleted there) keeps its page as it is, and says so
                else if let pass = await NotionWriteGate.autoPass(file: self.file, what: "regenerate") {
                    if self.stopped { self.finish(problems); return }
                    // PB-64: the page write goes through the launcher, so the gate is checked again after the token check
                    if let err = await RegenerateLaunch.$scoped.withValue(self.launcher, operation: { await self.rewriteNotionPage(page: page, pass: pass) }) {
                        if self.stopped { self.finish(problems); return }     // PB-64: ended or not started by a call start
                        problems.append(err)
                    }
                } else { problems.append(L("call.outlang.notionDeleted")) }
            }
            let fu = FollowUpModel.of(self.file)
            if fu.hasDraft, !CallLanguage.readSidecar(transcript: self.file).followUpUsesClientLanguage {
                while fu.busy { try? await Task.sleep(nanoseconds: 500_000_000) }     // a revision in flight first: write(replacingDraft:) would be refused while it runs
                if self.stopped { self.finish(problems); return }     // no follow-up model request once a call started
                fu.write(replacingDraft: true, launcher: self.launcher, stoppedByCall: { [weak self] in self?.stopped ?? false })
                if !fu.busy {                                                          // refused anyway: never report success for a draft that stayed in the old language
                    if self.stopped { self.finish(problems); return }
                    problems.append(L("call.outlang.followUpFailed", ["why": fu.error]))
                } else {
                    while fu.busy { try? await Task.sleep(nanoseconds: 500_000_000) }     // the follow-up records its language when it is done
                    if self.stopped { fu.error = ""; self.finish(problems); return }   // PB-64: ended by a call start, not a failure of the draft
                    if !fu.error.isEmpty { problems.append(L("call.outlang.followUpFailed", ["why": fu.error])) }
                }
            }
            self.finish(problems)
        }
    }

    /// The end of every Regenerate: what did not finish (and a call start, when one stopped it), the gate released.
    private func finish(_ problems: [String]) {
        if stopped { failed = ([L("call.outlang.stoppedByCall")] + problems).joined(separator: "\n") }
        else { failed = problems.isEmpty ? nil : problems.joined(separator: "\n") }
        Self.gate.leave(file)
        running = false
        refresh()
    }

    /// The page's Summary, Recap and Meeting notes: the same wrapup_notion run as after a call, on the call's own page (--page: never a lookup by date, never a new page). wrapup_notion
    /// records the Notion language in the sidecar itself, after Notion took the write; a failure leaves "out of date" and shows here.
    /// PB-6 T4a: `pass` is NotionWriteGate's answer for this call; only the gate makes one.
    private func rewriteNotionPage(page: String, pass: NotionGatePass) async -> String? {
        guard pass.covers(file) else { return L("call.outlang.notionDeleted") }
        let c = AppConfig.load(from: AppPaths.config)
        let appRoot = c.effectiveAppRoot(appSupport: AppPaths.support.path)
        let (proj, ws) = PyTool.project(of: file)
        var args = ["--md", file, "--page", page, "--lt", c.engine.python, (appRoot as NSString).appendingPathComponent("bin/lt"), "--model", c.models.analysis]
        args += proj != nil ? NotionTargets.projectArgs(c, proj) : NotionTargets.workspaceArgs(c, ws, kind: "meetings")
        if !c.notionMeetingsDB.isEmpty { args += ["--meetings-db", c.notionMeetingsDB] }
        let title = CallPageView.title(file)
        if !title.isEmpty { args += ["--title", title] }
        let r: [String: Any] = await withCheckedContinuation { k in
            PyTool.run("wrapup_notion", args, notion: true, needsAI: false) { k.resume(returning: $0) }   // PB-127: no model request, no AI keys
        }
        if let usd = r["cost_usd"] as? Double, usd > 0 { SpendDays.add(usd); CallHistory.shared.addCost(file: file, usd) }
        if (r["code"] as? String) == "no_notes" { return L("call.outlang.notionNoNotes") }     // PB-127: in the PM's language
        if (r["ok"] as? Bool) != true { return L("call.outlang.notionFailed", ["why": (r["error"] as? String) ?? ""]) }
        if let n = r["legacy_blocks"] as? Int, n > 0 { return L("call.outlang.notionLegacy", ["n": String(n)]) }     // the language stays "out of date"
        return nil
    }
}

/// The line under the status lines of a call page: Output language menu, Regenerate, what each text was written in.
struct OutputLanguageBar: View {
    let file: String
    let minutes: Double?
    @ObservedObject private var model: OutputLanguageModel
    @ObservedObject private var job: NotesRewrite
    @State private var confirm = false
    @Environment(\.pnTheme) private var t

    init(file: String, minutes: Double?) {
        self.file = file; self.minutes = minutes
        model = OutputLanguageModel.of(file); job = NotesRewrite.of(file)
    }

    var body: some View {
        if model.isMulti {
            VStack(alignment: .leading, spacing: 6) {
                HStack(spacing: 12) {
                    Text(L("call.outlang.label")).font(t.homeText(13)).foregroundStyle(PN.C.text2)
                    PrepMenuField(value: CallLanguage.name(model.current)) {
                        ForEach(model.languages, id: \.self) { c in
                            Button(CallLanguage.name(c)) { model.choose(c) }
                        }
                    }
                    .disabled(model.running)
                    .accessibilityLabel(L("call.outlang.label"))
                    if model.running || job.running {
                        PNSpinner(size: 18)
                        Text(L("call.outlang.running")).font(t.homeText(13)).foregroundStyle(PN.C.text2)
                    } else {
                        HomeLink(L("call.outlang.regenerate"), size: 13) {
                            if model.needsConfirm(minutes: minutes) { confirm = true } else { model.regenerate() }
                        }
                        .disabled(!model.canRegenerate)
                        .help(L("call.outlang.help"))
                    }
                }
                if !model.stateLine.isEmpty {
                    Text(model.stateLine).font(t.homeText(13)).foregroundStyle(model.stale.isEmpty ? PN.C.text3 : PN.C.notreadyText)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if let f = model.failed {
                    Text(f).font(t.homeText(13)).foregroundStyle(PN.C.notreadyText).fixedSize(horizontal: false, vertical: true)
                }
            }
            .padding(.top, 10)
            .frame(maxWidth: .infinity, alignment: .leading)
            .alert(L("call.outlang.confirm.title", ["lang": CallLanguage.name(model.current)]), isPresented: $confirm) {
                Button(L("call.outlang.regenerate")) { model.regenerate() }
                Button(L("common.cancel"), role: .cancel) {}
            } message: { Text(L("call.outlang.confirm.body")) }
            .onReceive(FollowUpModel.of(file).$busy) { busy in if !busy { model.refresh() } }     // also a follow-up written from its tab
            .onReceive(NotificationCenter.default.publisher(for: NotesRewrite.finished)) { n in
                if (n.object as? String) == file { model.refresh() }
            }
        }
    }
}

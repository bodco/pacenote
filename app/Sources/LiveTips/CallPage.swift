import AppKit
import SwiftUI
import LiveTipsCore

/// Pacenote 0.8 (F6): the page of a held call (REDESIGN-SPEC 4.4 "Recent: a click opens the call page"): what was
/// decided, what is on you and on them (the register), open questions, the agenda, the risks; then the follow-up
/// email, the transcript, Notion and the series. Everything is read from the call's own files.
/// 0.8.7 (A2): the call page is pushed into Home (HomeNav), not a window of its own.
@MainActor
enum CallPageWindow {
    static func show(file: String) { HomeNav.shared.open(.call(file)) }
}

/// Background-loaded data model for a held call page so switching between calls and redrawing tabs never touches disk on the main thread.
@MainActor
final class CallPageModel: ObservableObject {
    private static var cache: [String: CallPageModel] = [:]
    private static var order: [String] = []

    static func of(_ file: String) -> CallPageModel {
        if let m = cache[file] { return m }
        let m = CallPageModel(file: file)
        cache[file] = m
        order.append(file)
        if order.count > 40 {
            let drop = order.removeFirst()
            cache.removeValue(forKey: drop)
        }
        return m
    }

    let file: String
    @Published private(set) var loaded = false
    @Published private(set) var outcome = CallOutcome()
    @Published private(set) var agenda: [(text: String, state: String)] = []
    @Published private(set) var meeting: MeetingNotes.Notes?
    @Published private(set) var lists = CallLists.Lists()
    @Published private(set) var inShort: [String] = []
    @Published private(set) var topics: [CallNotes.Topic] = []
    @Published private(set) var nextCall: [String] = []
    @Published private(set) var hasNotesFile = false
    /// PB-377: the notes were tried NotesOwed.maxTries times after the app closed and are still missing (read off the main thread).
    @Published private(set) var notesOwedFailed = false
    /// PB-122-int-G (BUG H): the transcript file is there (read off the main thread); false while an M2 call's files are wiped.
    @Published private(set) var transcriptOnDisk = true
    @Published private(set) var notesStale = false
    @Published private(set) var hasSales = false
    @Published private(set) var salesBadge = ""
    @Published private(set) var salesData: [String: Any]?
    @Published private(set) var recordingMeta: RecordingMeta?
    /// PB-122-int-H (BUG J): at least one part of the recording is on disk (read off the main thread; false while an M2 call's files are wiped).
    @Published private(set) var recordingOnDisk = false
    @Published private(set) var followUpLanguage = CallLanguage.defaultCode
    @Published private(set) var notionLinks: [String: [String: [String: String]]] = [:]
    /// PB-15 A8: the call's analysis runs (<stem>.analysis.json, latest first) and the rules they are read with.
    @Published private(set) var analysisRuns: [CallAnalysisRuns.Stored] = []
    @Published private(set) var analysisRules = CallAnalysisPresets.File()

    private var seq = 0
    private var agendaWrite = 0
    private var savingAgenda = false

    init(file: String) {
        self.file = file
        reload()
    }

    func notionURL(_ kind: String, _ text: String) -> String? {
        notionLinks[kind]?[NotionCallLinks.norm(text)].map { $0["url"] ?? "" }
    }

    func saveAgenda(_ items: [(text: String, state: String)], done: @escaping @MainActor () -> Void) {
        agendaWrite += 1
        let write = agendaWrite, path = file
        savingAgenda = true
        agenda = items
        BackgroundIO.saveQueue.async {
            let saved = CallPageEdit.saveAgenda(file: path, items: items)
            DispatchQueue.main.async {
                if self.agendaWrite == write {
                    self.savingAgenda = false
                    self.reload()
                }
                if saved { done() }
            }
        }
    }

    /// `timed`: the page was just opened (a switch); the time until its data shows goes to app.log (SwitchTiming).
    func reload(timed: Bool = false) {
        seq += 1
        let mySeq = seq
        let path = file
        let appeared = ProcessInfo.processInfo.systemUptime, changed = HomeNav.shared.changedAt
        if timed && loaded {          // reopened: the data is on screen with the first frame
            AppLog.app(SwitchTiming.line(ms: SwitchTiming.ms(changed: changed, appeared: appeared, shown: appeared), cached: true))
        }
        let logFirst = timed && !loaded
        let owedPath = CallEngine.shared.notesOwedPath
        BackgroundIO.workQueue.async { [weak self] in
            let outcome = CallOutcome.read(transcript: path) ?? CallOutcome()
            let agenda = StartCallModel.agenda(transcript: path)
            let meeting = CallNotes.meeting(path)
            let lists = CallLists.read(transcript: path)
            let inShort = CallNotes.inShort(path)
            let topics = CallNotes.topics(path)
            let nextCall = CallNotes.nextCall(path)
            let hasNotesFile = FileManager.default.fileExists(atPath: CallNotes.path(path))
            let notesTime = (try? FileManager.default.attributesOfItem(atPath: CallNotes.path(path)))?[.modificationDate] as? Date
            let owedFailed = NotesOwed.failed(NotesOwed.load(path: owedPath), file: path, notesWritten: notesTime)
            let notesStale = NotesRewrite.stale(path)
            let stem = path.hasSuffix(".md") ? String(path.dropLast(3)) : path
            let salesPath = CallLayout.sidecar(stem, ".sales.json")
            let hasSales = FileManager.default.fileExists(atPath: salesPath)
            let salesData = hasSales ? SalesFile.load(path) : nil
            let salesBadge: String = {
                guard let d = salesData, let crit = d["criteria"] as? [[String: Any]], !crit.isEmpty else { return "" }
                let known = crit.filter { ($0["state"] as? String) == "known" }.count
                return "\(known)/\(crit.count)"
            }()
            let recMeta = RecordingMeta.load(RecordingFiles.metaPath(transcript: path))
            let recFolder = RecordingFiles.folder(transcript: path)
            let recOnDisk = recMeta?.parts.contains { FileManager.default.fileExists(atPath: (recFolder as NSString).appendingPathComponent($0.file)) } ?? false
            let transcriptText = (try? String(contentsOfFile: path, encoding: .utf8)) ?? ""
            let onDisk = FileManager.default.fileExists(atPath: path)
            let hasNotes = (try? String(contentsOfFile: CallLayout.sidecar(stem, ".notes.md"), encoding: .utf8)).flatMap { MeetingNotes.homeLine($0) } != nil
            let fuLang = CallLanguage.outputLanguage(transcript: path, text: transcriptText)
            let nLinks = NotionCallLinks.all(path)
            let aRuns: [CallAnalysisRuns.Stored]
            if case .runs(let r) = CallAnalysisRuns.load(path: CallAnalysisRuns.path(transcript: path)) { aRuns = r } else { aRuns = [] }
            let aRules = callAnalysisRules      // PB-15 A9: also without a run, for "Analyse with..."
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    guard let self, self.seq == mySeq else { return }
                    self.outcome = outcome
                    if !self.savingAgenda { self.agenda = agenda }
                    self.meeting = meeting
                    self.lists = lists
                    self.inShort = inShort
                    self.topics = topics
                    self.nextCall = nextCall
                    self.hasNotesFile = hasNotesFile
                    self.notesOwedFailed = owedFailed
                    self.transcriptOnDisk = onDisk
                    // PB-122-int-G (BUG D): the page has the call's files (opened from the server): keep what Home rows say
                    if onDisk, CallSyncService.shared.onServer(path) {
                        ServerCallFacts.shared.learn(path, notes: hasNotes, decisions: outcome.decisions.count, tasks: outcome.onMe.count)
                    }
                    self.notesStale = notesStale
                    self.hasSales = hasSales
                    self.salesBadge = salesBadge
                    self.salesData = salesData
                    self.recordingMeta = recMeta
                    self.recordingOnDisk = recOnDisk
                    self.followUpLanguage = fuLang
                    self.notionLinks = nLinks
                    self.analysisRuns = aRuns
                    self.analysisRules = aRules
                    self.loaded = true
                    if logFirst {
                        let shown = ProcessInfo.processInfo.systemUptime
                        AppLog.app(SwitchTiming.line(ms: SwitchTiming.ms(changed: changed, appeared: appeared, shown: shown), cached: false))
                    }
                }
            }
        }
    }
}

struct CallPageView: View {
    let file: String
    @ObservedObject var page: CallPageModel
    @ObservedObject var register = Register.shared
    @ObservedObject var history = CallHistory.shared
    @ObservedObject var sync: CallPageSync
    @ObservedObject var serverSync = CallSyncService.shared
    @ObservedObject var analysis = CallAnalysisService.shared     // PB-15 A8: running, the last outcome
    @ObservedObject private var regStore = ProjectRegistryStore.shared
    @ObservedObject private var leadStore = LeadItemsStore.shared       // PB-330: a lead's tasks and comments
    @State var note = ""
    @State private var added: [String: String] = [:]     // risk text -> its Notion page URL ("" when none came back)
    @State private var tick = 0
    @State private var cardDraft: AnswerCard? = nil     // 0.8.7 (H5): Save as answer card
    @ObservedObject private var sm = SalesMethods.shared
    @ObservedObject private var links = NotionLinksVersion.shared   // 0.8.8: "In register" after an automatic add
    @State private var supersede: [String: [String: String]] = [:]  // 0.8.8: decision -> the active one it may replace
    @State private var adding = Set<String>()
    @State var tab = "summary"          // 0.9.0: Summary, Decisions, Tasks, Risks, Transcript (+ Sales)
    @State var meetNote = ""          // 0.9.1: the Google Meet record, one line
    @State var meetAsk: MeetAsk?       // which Meet conference was this call (MeetPick)
    @State var exportOpen = false
    @State var transcriptAt: String? = nil     // 0.9.5.2: a time in the Meeting notes opens the transcript there
    @State var making = false
    @State var makeNote = ""
    @State var copied = false
    @State var reassigning = false       // 0.10.1 (A3): the project picker in the header
    @State var seriesPicking = false     // PB-109: the series picker in the header
    @State private var confirmServerDelete = false  // 0.12.1 (B8): "Delete from server"
    @State private var serverDeleteError = ""
    @ObservedObject var nav = HomeNav.shared       // 0.25 (R2): Follow-up is a tab of the page
    @State private var riskAsk: RiskAsk?                    // 0.25 (R2 tail): the risk waiting for "Add to Tracker"
    @State private var remoteSession = RemoteOpen.newSession()   // PB-122 app-T16: an old M2 or M3 call reopened from the server
    @State var remoteDown = false
    @State var remoteBusy = false         // PB-122-int-G (BUG H): the call is being opened from the server
    @State var remoteLanded = 0           // PB-122-int-G (BUG H): bumped each time files came back from the server
    @Environment(\.pnTheme) var t

    /// Shot mode only: the tab the page opens on.
    static var shotTab: String? = nil
    static var shotExport = false        // shot mode only: the export panel open, in Preview

    init(file: String) {
        self.file = file
        _page = ObservedObject(wrappedValue: CallPageModel.of(file))
        _sync = ObservedObject(wrappedValue: CallPageSync.of(file))
        _tab = State(initialValue: Self.shotTab ?? "summary")
        _exportOpen = State(initialValue: Self.shotExport)
    }

    /// A date format in the interface language.
    static func fmt(_ template: String) -> DateFormatter {
        let f = DateFormatter(); f.locale = Locale(identifier: L10n.lang == "uk" ? "uk_UA" : "en_US"); f.setLocalizedDateFormatFromTemplate(template)
        return f
    }

    static func title(_ file: String) -> String {
        CallHistory.shared.records.first { $0.file == file }?.title
            ?? ((file as NSString).lastPathComponent as NSString).deletingPathExtension
    }

    var record: CallHistory.Record? { history.records.first { $0.file == file } }
    var folder: String { CallLayout.liveFolder(of: file) }
    var folderRoot: String { (folder as NSString).deletingLastPathComponent }      // <root>/live -> <root>
    /// This call's register items in every status (dropped too: a deleted task must not come back from the notes).
    private var callItems: [Commitment] {
        register.items(in: folder).filter { CommitmentRegister.callKey($0.call) == CommitmentRegister.callKey(file) }
    }
    var items: [Commitment] { callItems.filter { $0.status != "dropped" } }
    /// 0.13.3 (L5): the picture tasks still shown as they are (none once the call has its own register items).
    func legacyTasks(_ o: CallOutcome) -> [CallLists.Task] {
        CommitmentRegister.legacy(o.tasks, items: callItems, call: file, them: L("callEdit.them"))
    }

    /// Earlier and later calls of the same meeting (same project, same title key), or of the series the PM put
    /// together (PB-109, CallSeriesStore).
    static func series(of r: CallHistory.Record) -> [CallHistory.Record] {
        CallSeriesStore.shared.records(of: r)
    }

    /// PB-122 app-T16 (spec 4.2 item 6): an old call of an M2 or M3 project whose files were wiped is downloaded into
    /// the workspace (purpose own) when the page opens, and wiped again when it closes. A call still on disk is read as is.
    private func remoteOpenOwn() {
        remoteDown = false
        // PB-328: a call at a workspace path was recorded for the server: it opens from there whatever mode this Mac's
        // registry reads now (the project on the server first, CallHistoryPlaces.workspaceProject)
        guard let env = RemoteOpen.appEnv(), let rel = WorkspaceService.relative(file, root: env.root), let folder = rel.split(separator: "/").first.map(String.init),
              let p = CallHistoryPlaces.workspaceProject(file, projects: ProjectRegistryStore.shared.registry.projects, workspaceRoot: env.root, flagOn: true)
        else { return }
        let prefixes = RemoteOpen.ownPrefixes(transcript: file, projectDir: (env.root as NSString).appendingPathComponent(folder))
        remoteSession = RemoteOpen.newSession()
        let session = remoteSession, shown = file
        RemoteOpen.activate(session)
        remoteBusy = true
        Task {
            defer { if remoteSession == session { remoteBusy = false } }
            // a call still on disk is read as it is (the check runs off the main thread)
            guard await Task.detached(operation: { !FileManager.default.fileExists(atPath: shown) }).value else { return }
            // PB-122-int-C (D5): the objects are kept under the server project id (POST /v1/projects), not the store id
            // no fallback to the store id: those objects are not there, so a failed lookup says the server is down
            let sid = try? await SX3Service.shared.serverProjectID(for: p)
            guard remoteSession == session else { return }
            guard let uid = sid, !uid.isEmpty else { RemoteOpen.serverDown(session: session, env: env); remoteDown = true; return }
            let target = RemoteOpen.Target.own(projectID: uid, folder: folder, prefixes: prefixes)
            switch await RemoteOpen.list(target, env: env) {
            case .offline:
                RemoteOpen.serverDown(session: session, env: env)
                if remoteSession == session { remoteDown = true }
            case .items(let items):
                // the text first, so a long recording download never holds back the notes and the transcript
                let all = RemoteOpen.picks(items, target: target)
                for part in [all.filter { $0.item.kind != "recording" }, all.filter { $0.item.kind == "recording" }] where !part.isEmpty {
                    let out = await RemoteOpen.open(session: session, target: target, picks: part, env: env)
                    guard remoteSession == session, RemoteOpen.isActive(session) else { return }     // the page moved on meanwhile
                    if out == .serverDown { remoteDown = true; return }
                    page.reload()
                    remoteLanded += 1
                }
            case .refused: break
            }
        }
    }

    private func remoteClose() {
        guard let env = RemoteOpen.appEnv() else { return }
        RemoteOpen.close(session: remoteSession, env: env)
    }

    @State private var width: CGFloat = 1000      // 2026-11-05 (redesign): two columns on a wide window
    @State var dayTalk = false                    // Daybook, a narrow window: the conversation is on screen, not the notes
    @StateObject var player = DayCallPlayer()     // Daybook: the recording under the page and the place in the call
    @State private var allQuotes = false
    @State var openQuotes = Set<Int>()       // Daybook: the topics that are open

    private var wide: Bool { width >= 860 }

    var body: some View {
        Group {
        let o = page.outcome
        let agenda = page.agenda
        let pw = PyTool.project(of: file)
        let proj = pw.project, ws = pw.workspace
        // 0.25 (R2, boards CP, CT, SL): the bar stays, the page scrolls under it; everything is flat sections
        Group {
        if t.style == .daybook { dayPage(o, agenda, proj, ws) } else {      // Daybook/DayCallPage.swift
        VStack(spacing: 0) {
            PageBackBar(crumb: crumb) { barActions(proj, o) }
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    titleBlock(proj, ws, o)
                    statusLines(o)
                    if remoteDown {                    // PB-122 app-T16: nothing stale is shown, the page says why
                        Text(L("storage.serverDown")).font(t.homeText(13)).foregroundStyle(PN.C.recText)
                            .padding(.horizontal, PageMetrics.side).padding(.bottom, 8)
                    }
                    if exportOpen {
                        ExportPanel(file: file, title: Self.title(file), outcome: o, commitments: items) { exportOpen = false }
                            .padding(.horizontal, PageMetrics.side).padding(.bottom, 16)
                    }
                    PageTabBar(tabs: pageTabs(o), selection: $tab, counts: tabCounts(o), badges: hasSales ? ["sales": salesBadge] : [:],
                               note: ["decisions", "tasks", "risks"].contains(tab) ? L("page.trackerNote") : "")
                    Group {
                        switch tab {
                        case "decisions":
                            decisionsSection(o, proj, ws)      // 0.8.8 (rules/decisions.yaml > after_call)
                        case "tasks":
                            tasksTab(o, proj, ws)
                        case "risks":
                            risks(o, proj)
                        case "followup":
                            followUpTab(o)
                        case "transcript":
                            VStack(alignment: .leading, spacing: 0) {
                                if page.loaded && !page.transcriptOnDisk {
                                    // PB-122-int-G (BUG H): an M2 call whose files are wiped: no scroll view over empty content
                                    // while the server copy is on its way; the page says what is happening, or that there is nothing
                                    Text(remoteDown ? L("storage.serverDown") : remoteBusy ? L("transcript.fromServer") : L("transcript.empty"))
                                        .font(t.homeText(15)).foregroundStyle(PN.C.text3)
                                        .padding(PageMetrics.side).frame(maxWidth: .infinity, minHeight: 120, alignment: .topLeading)
                                } else {
                                    TranscriptView(file: file, at: transcriptAt, reloadToken: remoteLanded)
                                        .frame(minHeight: 560)
                                }
                                Text(L("page.transcript.local")).font(t.homeText(13)).foregroundStyle(PN.C.text3)
                                    .padding(.horizontal, PageMetrics.side).pageRow(12)
                            }
                        case "sales":
                            salesSection(cardRoot(proj, ws))
                        case "analysis":
                            CallAnalysisSectionView(file: file, runs: page.analysisRuns, rules: page.analysisRules, status: analysisStatus) { at in
                                transcriptAt = at; tab = "transcript"
                            }
                        case "discussed":
                            summaryTab(o, agenda)        // 0.9.5.2: the former Summary, as it was
                        default:
                            meetingTab(o)
                        }
                    }
                    .padding(.horizontal, tab == "transcript" ? 0 : PageMetrics.side)
                    .padding(.top, tab == "transcript" ? 0 : 24).padding(.bottom, 32)
                    .onChange(of: tab) { _, t in if t != "transcript" { transcriptAt = nil } }
                }
                .id(tick)
                .environment(\.pageFlat, true)
                .environment(\.pageWide, width >= 900)
                .background(GeometryReader { g in
                    Color.clear.onAppear { width = g.size.width }.onChange(of: g.size.width) { _, w in width = w }
                })
            }
        }
        }
        }
        .onReceive(NotificationCenter.default.publisher(for: CallReassignService.changed)) { _ in tick += 1; page.reload() }   // 0.10.1 (A3)
        .onChange(of: seriesPicking) { if !seriesPicking { tick += 1 } }      // PB-109: the series' count after the picker
        .onReceive(NotificationCenter.default.publisher(for: NotesRewrite.finished)) { n in if (n.object as? String) == file { tick += 1; page.reload() } }
        .onReceive(NotificationCenter.default.publisher(for: CallAnalysisService.finished)) { n in if (n.object as? String) == file { page.reload() } }   // PB-15 A8
        .onReceive(NotificationCenter.default.publisher(for: CallSyncService.listsChanged)) { n in if (n.object as? String) == file { tick += 1; page.reload() } }   // PB-325: a decision or risk edited on the phone
        .onReceive(NotificationCenter.default.publisher(for: CallEngine.callEnded)) { n in if (n.userInfo?["file"] as? String) == file { page.reload() } }   // PB-262: the tail landed
        .onChange(of: tick) { page.reload() }
        .onChange(of: links.n) { page.reload() }
        .onChange(of: file) { page.reload(timed: true); remoteClose(); remoteOpenOwn() }     // PB-164; PB-122 app-T16
        .onAppear {
            page.reload(timed: true)          // PB-164: the switch timing line (acceptance 6)
            DriveRecordings.shared.syncTranscript(file, create: false)   // 0.11.0 (B7b): a changed transcript in Drive
            CallSyncService.shared.sync(file)                            // 0.12.0 (B8b): changed notes to the server
            takeFollowUp()
            remoteOpenOwn()
        }
        .onDisappear { remoteClose() }
        .onChange(of: nav.followUp) { _, _ in takeFollowUp() }
        .onReceive(NotificationCenter.default.publisher(for: .pnShotTab)) { n in if let s = n.object as? String { tab = s } }
        .textSelection(.enabled)      // 2026-11-10 (owner): the call's title and every text on the page can be selected and copied
        .background(PN.C.bg)
        .alert(L("sync.call.delete.q"), isPresented: $confirmServerDelete) {
            Button(L("sync.call.delete.ok"), role: .destructive) {
                Task { serverDeleteError = await CallSyncService.shared.deleteFromServer(file) ?? "" }
            }
            Button(L("common.cancel"), role: .cancel) {}
        } message: { Text(L("sync.call.delete.m")) }
        .alert(L("sync.call.delete.failed"), isPresented: Binding(get: { !serverDeleteError.isEmpty }, set: { if !$0 { serverDeleteError = "" } })) {
            Button("OK", role: .cancel) {}
        } message: { Text(serverDeleteError) }
        .sheet(item: $cardDraft) { c in
            AnswerCardForm(card: c, title: L("cards.saveAs"), onSave: { saveCard($0, proj, ws) }, onCancel: { cardDraft = nil })
        }
        .sheet(item: $riskAsk) { r in
            PageConfirmSheet(title: L("risk.confirm.title"), text: L("risk.confirm.body", ["risk": r.text, "project": proj?.name ?? ""]),
                             go: L("risk.add"), onCancel: { riskAsk = nil },
                             onGo: { riskAsk = nil; CallWriteGate.manualExtras(file: file, system: .notion, origin: .window) { addRiskNow(r.text, proj) } })
        }
    }
        .trackScreen("call_page", sub: tab, o: CallSyncService.shared.callOrg(of: file))
    }

    /// 0.25 (R2, board CT row 5): the follow-up email as a tab: the draft on the left, who it goes to and what it is
    /// written from on the right.
    @ViewBuilder func followUpTab(_ o: CallOutcome) -> some View {
        let people = attendees
        let lang = page.followUpLanguage
        let langName = Locale(identifier: L10n.lang == "uk" ? "uk_UA" : "en_US").localizedString(forLanguageCode: lang)?.capitalized ?? lang
        let written: [String] = [L("followup.from.notes"), L("page.tab.decisions") + " " + "\(decisions(o).count)",
                                 L("followup.from.onYou") + " " + "\(items.filter { $0.mine && $0.status != "done" }.count)", L("followup.from.lang") + " " + langName]
        if t.style == .daybook {
            FollowUpView(file: file, page: true, to: people.first ?? "",
                         copyTo: people.count > 1 ? L("followup.copyTo", ["people": people.dropFirst().joined(separator: ", ")]) : "",
                         from: L("followup.from") + ": " + written.joined(separator: ", "))
        } else { PageColumns(side: 320) {
            FollowUpView(file: file, page: true)
        } right: {
            VStack(alignment: .leading, spacing: 20) {
                if let first = people.first {
                    VStack(alignment: .leading, spacing: 0) {
                        PageSectionHead(title: L("followup.to"))
                        Text(first).font(t.homeText(15, .semibold)).foregroundStyle(PN.C.text).pageRow(8)
                        if people.count > 1 {
                            Text(L("followup.copyTo", ["people": people.dropFirst().joined(separator: ", ")])).font(t.homeText(15)).foregroundStyle(PN.C.text2).pageRow(8)
                        }
                    }
                }
                VStack(alignment: .leading, spacing: 0) {
                    PageSectionHead(title: L("followup.from"))
                    fromRow(L("followup.from.notes"), "")
                    fromRow(L("page.tab.decisions"), "\(decisions(o).count)")
                    fromRow(L("followup.from.onYou"), "\(items.filter { $0.mine && $0.status != "done" }.count)")
                    fromRow(L("followup.from.lang"), langName)
                }
                Text(L("followup.shortcut")).font(t.homeText(13)).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
            }
        } }
    }

    private func fromRow(_ k: String, _ v: String) -> some View {
        HStack {
            Text(k).font(t.homeText(15)).foregroundStyle(PN.C.text)
            Spacer(minLength: 8)
            Text(v).font(v.allSatisfy(\.isNumber) ? t.homeMono(12) : t.homeText(14)).foregroundStyle(v.allSatisfy(\.isNumber) ? PN.C.text3 : PN.C.text2)
        }
        .pageRow(8)
    }

    /// 0.25 (R2): "Draft follow-up email" anywhere (Home's menu, Option-Command-I) opens the Follow-up tab of this page.
    private func takeFollowUp() {
        guard nav.followUp == file else { return }
        nav.followUp = nil
        tab = "followup"
    }

    // MARK: header (0.25 R2: the bar, the title block and the status lines of the boards CP and SL)

    /// "Mon, Nov 2 · 14:55-15:11"
    private var whenText: String {
        guard let r = record else { return "" }
        let d = Self.fmt("EEEMMMd"), t = Self.fmt("HHmm")
        let end = r.end ?? r.minutes.map { r.start.addingTimeInterval($0 * 60) }
        return d.string(from: r.start) + " · " + t.string(from: r.start) + (end.map { "-" + t.string(from: $0) } ?? "")
    }

    /// The bar's mono text: "Past call · 3rd in this series".
    private var crumb: String { nth.map { L("page.crumb.pastNth", ["nth": $0]) } ?? L("page.crumb.past") }

    /// "3rd": which call of its series this is; nil when it is the only one.
    var nth: String? {
        guard let r = record else { return nil }
        let s = Self.series(of: r).sorted { $0.start < $1.start }
        guard s.count > 1, let i = s.firstIndex(where: { $0.file == r.file }) else { return nil }
        let f = NumberFormatter(); f.numberStyle = .ordinal; f.locale = Locale(identifier: L10n.lang == "uk" ? "uk_UA" : "en_US")
        return f.string(from: NSNumber(value: i + 1)) ?? "\(i + 1)"
    }

    /// The people of the call from its calendar event: "Emily Carter, Mike Reed and you".
    var peopleText: String {
        guard let r = record else { return "" }
        let key = EditLog.seriesKey(r.title)
        guard let e = CalendarService.shared.events.first(where: { abs($0.start.timeIntervalSince(r.start)) < 1800 && EditLog.seriesKey($0.title) == key }),
              !e.attendees.isEmpty else { return "" }
        return L("page.people.andYou", ["people": e.attendees.prefix(5).joined(separator: ", ")])
    }

    /// The state of the call after the title (board TAG): ended and how it was recorded, transcript only, or not synced.
    func callTag(_ o: CallOutcome) -> (HomeTag, String) {
        let notes = page.meeting.map { !$0.isEmpty } ?? false
        if !notes && o.isEmpty { return (.notReady, L("page.tag.transcriptOnly")) }
        if case .failed = sync.state { return (.notReady, L("page.tag.notSynced")) }
        if let m = page.recordingMeta, !m.parts.isEmpty {
            return (.ready, L(m.parts.contains { $0.kind == "video" } ? "page.tag.screen" : "page.tag.sound"))
        }
        return (.ready, L("page.tag.ended"))
    }

    @ViewBuilder private func titleBlock(_ proj: Project?, _ ws: Workspace?, _ o: CallOutcome) -> some View {
        let projName = CallReassignService.shared.pendingName(for: file) ?? proj?.name ?? ws?.name ?? record?.project ?? ""
        let series = record.map { Self.series(of: $0).count } ?? 0
        let mins = record?.minutes.map { L("call.page.minutes", ["n": "\(max(1, Int($0.rounded())))"]) } ?? ""
        let (kind, tag) = callTag(o)
        PageTitleBlock(meta: [whenText, mins].filter { !$0.isEmpty }.joined(separator: " · "), title: Self.title(file)) {
            HStack(spacing: 16) {
                // 0.10.1 (A3): the project is a picker: the call, its tasks, series and Notion pages move to another one
                Button { reassigning = true } label: { HomeField(text: projName.isEmpty ? L("reassign.noProject") : projName, height: 28) }
                    .buttonStyle(.plain).help(L("reassign.help")).accessibilityLabel(L("reassign.help"))
                    .popover(isPresented: $reassigning, arrowEdge: .bottom) { ReassignPickerView(file: file, done: { reassigning = false }) }
                HomeTagView(kind: kind, text: tag)
                if !peopleText.isEmpty { Text(peopleText).font(t.homeText(14)).foregroundStyle(PN.C.text2).lineLimit(1) }
                if series > 1, let r = record { HomeLink(L("page.seriesLink", ["n": "\(series)"])) { SeriesWindow.show(record: r) } }
                // PB-109: pick earlier calls of this project into the series, rename it, take a call out
                if let r = record {
                    HomeLink(L("page.seriesPick")) { if ModuleGate.allow("series") { seriesPicking = true } }.help(L("page.seriesPick.help"))
                        .popover(isPresented: $seriesPicking, arrowEdge: .bottom) {
                            SeriesPickerView(anchor: SeriesAnchor(file: r.file, title: r.title, project: r.project), done: { seriesPicking = false })
                        }
                }
            }
            if !meetNote.isEmpty { Text(meetNote).font(t.homeText(13)).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true) }
            meetQuestion
            if !note.isEmpty { Text(note).font(t.homeText(13)).foregroundStyle(PN.C.notreadyText).fixedSize(horizontal: false, vertical: true) }
        }
    }

    /// The status lines under the title (board SL): Notion, consent, recording, server, organization; then the offer
    /// to update the organization's shared state.
    @ViewBuilder func statusLines(_ o: CallOutcome) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            CallPageSyncLine(sync: sync)       // 0.8.7 (E5)
            CRMNoTargetLine(file: file)        // PB-175: no HubSpot contact or company for this call: why, and a picker
            CallConsentLine(file: file)        // 0.13.0 (B8 part 2): the consent record of the call
            RecordingRow(file: file)           // 0.9.5: the call recording, if there is one
            ServerSyncRow(file: file)          // 0.12.1 (B8): the call's copy on the Pacenote server
            SX3CallNote(file: file)            // PB-122 app-T11: M1 and an organization project: what the team does not see
            CallOrgRow(file: file)             // 0.17.0 (B6b): its organization, who sees it, Private
            EvidenceNoticePageLine()           // PB-15 A16 (6.1): the evidence notice on each call page until Got it
            OrgStateUpdateLine(file: file, decisions: decisions(o), risks: o.risks).padding(.top, 10)   // 0.17.0 (contract 9 block 5)
            OutputLanguageBar(file: file, minutes: record?.minutes)     // PB-32 (FB2): only for a call with 2-3 languages
            PromptStampLine(transcript: file).padding(.top, 6)          // PB-8: which prompt wrote what (default or your additions)
        }
        .overlay(alignment: .top) { if t.style != .daybook { Rectangle().fill(PN.C.rule).frame(height: 1) } }
        .padding(.horizontal, t.style == .daybook ? 0 : PageMetrics.side).padding(.bottom, 16)
    }

    /// 0.8.7 (H5): where a card from this call goes: the project's folder, else the workspace's.
    func cardRoot(_ proj: Project?, _ ws: Workspace?) -> String { proj?.root.isEmpty == false ? proj!.root : (ws?.root ?? "") }

    private func saveCard(_ c: AnswerCard, _ proj: Project?, _ ws: Workspace?) -> String? {
        if let e = AnswerCards.add(c, root: cardRoot(proj, ws)) { return e }
        cardDraft = nil
        note = L("cards.savedFrom", ["project": proj?.name ?? ws?.name ?? ""])
        return nil
    }

    private func saveCardAction(_ title: String, _ answer: String, root: String) -> PageRowAction {
        PageRowAction(title: L("cards.saveAs"), enabled: !root.isEmpty, note: L("cards.noRoot"),
                      run: { _ in cardDraft = AnswerCard(title: title, answer: answer) })
    }

    /// 0.8.7 (H6, H6.1): the Sales section and the scorecard (<stem>.sales.json), facts of the call only. Edited like
    /// the other sections: the criterion's state is a chip (a click moves it on), what is known and the next step are
    /// edited in place; an objection's menu has Save as answer card. Changes go to the Notion page's Sales heading.
    @ViewBuilder func salesSection(_ root: String) -> some View {
        if let d = page.salesData {
            let crit = (d["criteria"] as? [[String: Any]]) ?? []
            let objections = ((d["objections"] as? [Any]) ?? []).map { o -> [String: Any] in (o as? [String: Any]) ?? ["what": (o as? String) ?? ""] }
            let next = (d["next_step"] as? [String: Any]) ?? ["what": (d["next_step"] as? String) ?? ""]
            let sc = (d["scorecard"] as? [String: Any]) ?? [:]
            let method = sm.methods.first { $0.key == (d["method"] as? String) }
            let f = file
            let save: ([String: Any]) -> Void = { nd in
                SalesFile.save(f, nd); changed("sales")
                // PB-113 (SX6): the edited scorecard goes to the server too (only the changed part; none when not synced)
                DispatchQueue.main.asyncAfter(deadline: .now() + 2) { MainActor.assumeIsolated { CallSyncService.shared.sync(f) } }
            }
            // 0.25 (R2, board SL): Qualification on the left, Next step and Objections on the right
            let known = crit.filter { ($0["state"] as? String) == "known" }.count
            let card = SalesScore.card(d)      // PB-113 (SX6): the score by the method, computed from the file as it is now
            PageColumns(side: 380) {
                VStack(alignment: .leading, spacing: 2) {
                    PageSectionHead(title: L("sales.qualification")) {
                        if let m = method { HomeField(text: m.name, height: 26) }
                        Spacer()
                        PageCount(text: L("sales.knownOf", ["known": "\(known)", "total": "\(crit.count)"]))
                    }
                ForEach(Array(crit.enumerated()), id: \.offset) { i, c in
                    let key = (c["criterion"] as? String) ?? (c["key"] as? String) ?? ""
                    let name = method?.criteria.first { $0.key == key }?.name ?? (c["name"] as? String) ?? (key.prefix(1).uppercased() + key.dropFirst())
                    let what = (c["what"] as? String) ?? ""
                    let quote = SalesScore.shortQuote((c["quote"] as? String) ?? "")
                    // PB-113 (SX6): the score 0/1/2 (N/A when skipped), the short quote and its time in the transcript
                    let skip = (c["skip"] as? Bool) == true
                    let score = i < card.rows.count ? card.rows[i].score : nil
                    let scoreText = skip ? L("sales.score.na") : L("sales.score", ["score": "\(score ?? 0)"])
                    EditableRow(text: what.isEmpty ? L("sales.criterionPh") : what,
                                sub: [scoreText, quote.isEmpty ? "" : "\u{201C}" + quote + "\u{201D}"].filter { !$0.isEmpty }.joined(separator: " · "),
                                copy: name + ": " + what,
                                menu: [PageRowAction(title: L(skip ? "sales.unskip" : "sales.skip"), run: { _ in
                                    var nd = d; var l = crit; if i < l.count { l[i]["skip"] = !skip }; nd["criteria"] = l; save(nd) })],
                                onSave: { v in var nd = d; var l = crit; if i < l.count { l[i]["what"] = v; if (l[i]["state"] as? String ?? "unknown") == "unknown" { l[i]["state"] = "partial" } }; nd["criteria"] = l; save(nd) },
                                leading: { Text(name).font(t.homeDisplay(20, t.titleWeight)).tracking(t.dTrack * 20).foregroundStyle(PN.C.text).frame(width: 110, alignment: .leading) },
                                trailing: {
                                    HStack(spacing: 8) {
                                        timeLink((c["t"] as? String) ?? "")
                                        SalesStateChip(state: (c["state"] as? String) ?? "unknown") {
                                            var nd = d; var l = crit; if i < l.count { l[i]["state"] = SalesFile.nextState((l[i]["state"] as? String) ?? "unknown") }; nd["criteria"] = l; save(nd)
                                        }
                                    }
                                })
                }
                    salesScore(d, card: card, method: method)
                Text(L("sales.scorecard", ["known": "\(crit.filter { ($0["state"] as? String) == "known" }.count)", "total": "\(crit.count)",
                                           "open": "\((sc["open_questions"] as? Int) ?? 0)",
                                           "share": (sc["pm_talk_share"] as? Double).map { "\(Int(($0 * 100).rounded()))%" } ?? "-"]))
                    .font(t.homeMono(12)).foregroundStyle(PN.C.text2).pageRow(12)
                    salesBlocks(d, root: root, save: save)
                }
            } right: {
                VStack(alignment: .leading, spacing: 26) {
                    VStack(alignment: .leading, spacing: 6) {
                        PageSectionHead(title: L("sales.next"))
                let nw = (next["what"] as? String) ?? "", due = (next["due"] as? String) ?? "", owner = (next["owner"] as? String) ?? ""
                // PB-113 (SX6): the next step with its date and owner, or "No next step"
                EditableRow(text: nw.isEmpty ? L("sales.nextPh") : nw,
                            sub: nw.isEmpty ? L("sales.noNextStep") : [due.isEmpty ? L("sales.noNext") : L("sales.due", ["due": due]),
                                                                       owner.isEmpty ? L("sales.noOwner") : L("sales.nextOwner", ["owner": owner])].joined(separator: " · "),
                            subColor: card.nextStep == "set" ? PN.C.text3 : PN.C.onMe, copy: nw,
                            menu: [PageRowAction(title: L("callEdit.setDue"), prompt: .date(value: due), run: { v in
                                var nd = d; var n = next; n["due"] = v; nd["next_step"] = n; save(nd) }),
                                   PageRowAction(title: L("sales.setOwner"), prompt: .text(title: L("sales.setOwner"), value: owner, placeholder: L("sales.ownerPh")), run: { v in
                                var nd = d; var n = next; n["owner"] = v; nd["next_step"] = n; save(nd) })],
                            onSave: { v in var nd = d; var n = next; n["what"] = v; nd["next_step"] = n; save(nd) },
                            leading: { EmptyView() })
                    }
                    .pageTint()
                    VStack(alignment: .leading, spacing: 2) {
                        PageSectionHead(title: L("sales.objections"), count: objections.isEmpty ? "" : "\(objections.count)")
                ForEach(Array(objections.enumerated()), id: \.offset) { i, ob in
                    let what = (ob["what"] as? String) ?? ""
                    let ans = (ob["answer"] as? String) ?? ""
                    EditableRow(text: what, sub: ans.isEmpty ? "" : L("sales.answered", ["answer": ans]), copy: what + (ans.isEmpty ? "" : " -> " + ans),
                                menu: [saveCardAction(what, ans, root: root), .separator,
                                       PageRowAction(title: L("callEdit.delete"), destructive: true, run: { _ in
                                           var nd = d; var l = objections; if i < l.count { l.remove(at: i) }; nd["objections"] = l; save(nd) })],
                                onSave: { v in var nd = d; var l = objections; if i < l.count { l[i]["what"] = v }; nd["objections"] = l; save(nd) },
                                leading: { EmptyView() })
                }
                AddRowField(placeholder: L("sales.objection")) { v in
                    var nd = d; nd["objections"] = objections + [["what": v, "answer": "", "t": ""]]; save(nd)
                }
                        Text(L("sales.objection.cardNote")).font(t.homeText(13)).foregroundStyle(PN.C.text3).padding(.top, 8)
                    }
                }
            }
            .onAppear { sm.load() }
        }
    }

    /// PB-113 (SX6, rules/sales.yaml > after_call > method_score): plan vs fact, the deal risks and the next-call list,
    /// computed from <stem>.sales.json as it is now (LiveTipsCore SalesScore), so an edit above moves them at once.
    @ViewBuilder private func salesScore(_ d: [String: Any], card: SalesScore.Card, method: SalesMethods.Method?) -> some View {
        let p = card.plan
        Text(p.has ? L("sales.planFact", ["share": SalesScore.percent(p.share), "planned": "\(p.planned)", "covered": "\(p.covered)",
                                         "partly": "\(p.partly)", "bonus": "\(p.bonus)"]) : L("sales.noPlan"))
            .font(t.homeMono(12)).foregroundStyle(PN.C.text2).pageRow(12)
        let risks = SalesScore.risks(d)
        if !risks.isEmpty { subheading(L("sales.risks")) }
        ForEach(Array(risks.enumerated()), id: \.offset) { _, r in
            Text(L("sales.risk." + r.kind, ["what": r.what])).font(t.homeText(15)).foregroundStyle(PN.C.text)
                .fixedSize(horizontal: false, vertical: true).pageRow()
        }
        let next = SalesScore.nextCall(d)
        if !next.isEmpty { subheading(L("sales.nextCall")) }
        ForEach(Array(next.enumerated()), id: \.offset) { _, n in
            let name = method?.criteria.first { $0.key == n.key }?.name ?? n.key
            Text(n.kind == "criterion" ? (n.what.isEmpty ? L("sales.askAbout", ["name": name]) : name + ": " + n.what)
                 : n.kind == "objection" ? L("sales.answerObjection", ["what": n.what]) : L("sales.agreeNext"))
                .font(t.homeText(15)).foregroundStyle(PN.C.text).fixedSize(horizontal: false, vertical: true).pageRow()
        }
    }

    /// S1 (rules/sales.yaml > after_call > blocks): stakeholders, the mutual action plan, competitors, prices and the
    /// CRM stage of <stem>.sales.json. Edited in place like the rows above; empty blocks are not shown, except the plan,
    /// which can be started here (it goes into the follow-up email).
    @ViewBuilder private func salesBlocks(_ d: [String: Any], root: String, save: @escaping ([String: Any]) -> Void) -> some View {
        let rows = { (k: String) -> [[String: Any]] in (d[k] as? [[String: Any]]) ?? [] }
        let people = rows("stakeholders"), plan = rows("mutual_plan"), comps = rows("competitors")
        let prices = rows("price_talk"), breaches = rows("limit_breach")
        let edit = { (k: String, i: Int, f: String, v: String) in var nd = d; var l = rows(k); if i < l.count { l[i][f] = v }; nd[k] = l; save(nd) }
        let drop = { (k: String, i: Int) in var nd = d; var l = rows(k); if i < l.count { l.remove(at: i) }; nd[k] = l; save(nd) }
        let del = { (k: String, i: Int) in PageRowAction(title: L("callEdit.delete"), destructive: true, run: { _ in drop(k, i) }) }
        if let st = d["stage_crm"] as? String, !st.isEmpty {
            Text(L("sales.stage", ["stage": st])).font(PN.Font.caption).foregroundStyle(PN.C.text3).padding(.top, 4)
        }
        if !people.isEmpty { subheading(L("sales.stakeholders")) }
        ForEach(Array(people.enumerated()), id: \.offset) { i, p in
            let role = (p["role"] as? String) ?? "unknown", stance = (p["stance"] as? String) ?? "unknown"
            let quote = (p["quote"] as? String) ?? ""
            EditableRow(text: (p["name"] as? String) ?? "",
                        sub: L("sales.role." + role) + (stance == "unknown" ? "" : " · " + L("sales.stance." + stance)) + (quote.isEmpty ? "" : " · \u{201C}" + quote + "\u{201D}"),
                        subColor: stance == "against" ? PN.C.onMe : PN.C.text3, copy: (p["name"] as? String) ?? "",
                        menu: ["decider", "champion", "blocker", "influencer", "user", "unknown"].map { r in
                                   PageRowAction(title: L("sales.setRole", ["role": L("sales.role." + r)]), run: { _ in edit("stakeholders", i, "role", r) }) }
                              + [.separator, del("stakeholders", i)],
                        onSave: { v in edit("stakeholders", i, "name", v) })
        }
        subheading(L("sales.plan"))
        ForEach(Array(plan.enumerated()), id: \.offset) { i, m in
            let owner = (m["owner"] as? String) ?? "", due = (m["due"] as? String) ?? ""
            EditableRow(text: (m["step"] as? String) ?? "",
                        sub: [owner == "us" ? L("sales.owner.us") : owner == "them" ? L("sales.owner.them") : owner, due.isEmpty ? "" : L("sales.due", ["due": due])].filter { !$0.isEmpty }.joined(separator: " · "),
                        copy: (m["step"] as? String) ?? "",
                        menu: [PageRowAction(title: L("callEdit.setDue"), prompt: .date(value: due), run: { v in edit("mutual_plan", i, "due", v) }),
                               PageRowAction(title: L("sales.owner.setUs"), run: { _ in edit("mutual_plan", i, "owner", "us") }),
                               PageRowAction(title: L("sales.owner.setThem"), run: { _ in edit("mutual_plan", i, "owner", "them") }),
                               .separator, del("mutual_plan", i)],
                        onSave: { v in edit("mutual_plan", i, "step", v) })
        }
        AddRowField(placeholder: L("sales.planPh")) { v in var nd = d; nd["mutual_plan"] = plan + [["step": v, "owner": "", "due": ""]]; save(nd) }
        if !comps.isEmpty { subheading(L("sales.competitors")) }
        ForEach(Array(comps.enumerated()), id: \.offset) { i, c in
            let name = (c["name"] as? String) ?? "", what = (c["what"] as? String) ?? ""
            EditableRow(text: name, sub: what, copy: name + (what.isEmpty ? "" : ": " + what),
                        menu: [PageRowAction(title: L("cards.saveAs"), enabled: !root.isEmpty, note: L("cards.noRoot"),
                                             run: { _ in cardDraft = AnswerCard(title: name, answer: what, type: "competitor") }),
                               .separator, del("competitors", i)],
                        onSave: { v in edit("competitors", i, "name", v) })
        }
        if !(prices.isEmpty && breaches.isEmpty) { subheading(L("sales.prices")) }
        ForEach(Array(breaches.enumerated()), id: \.offset) { i, b in
            EditableRow(text: (b["what"] as? String) ?? "", sub: L("sales.overLimit", ["limit": (b["limit"] as? String) ?? ""]),
                        subColor: PN.C.danger, copy: (b["what"] as? String) ?? "", menu: [del("limit_breach", i)],
                        onSave: { v in edit("limit_breach", i, "what", v) })
        }
        ForEach(Array(prices.enumerated()), id: \.offset) { i, p in
            EditableRow(text: (p["what"] as? String) ?? "", sub: (p["who"] as? String) == "us" ? L("sales.owner.us") : L("sales.owner.them"),
                        copy: (p["what"] as? String) ?? "", menu: [del("price_talk", i)],
                        onSave: { v in edit("price_talk", i, "what", v) })
        }
    }

    private func subheading(_ s: String) -> some View {
        PageSectionHead(title: s).padding(.top, 18)
    }

    // MARK: 0.9.0 tabs

    var hasSales: Bool { page.hasSales }

    /// Decisions of the call: the call picture's, else the "## Decisions" of the notes (the follow-up email reads those too).
    /// 0.12.1: a line that only says there are none ("Жодних рішень не приймалося.") is not a decision, so the tab no
    /// longer counts it as 1 (the server sync already sent 0).
    private func decisions(_ o: CallOutcome) -> [String] {
        o.decisions   // 0.12.2 (L2): CallOutcome.read already applies the one rule (CallLists)
    }

    func pageTabs(_ o: CallOutcome) -> [(String, String)] {
        [("summary", L("page.tab.summary")), ("discussed", L("page.sum.discussed")), ("decisions", L("page.tab.decisions")), ("tasks", L("page.tab.nextSteps")),
         ("risks", L("page.tab.risks")), ("followup", L("page.tab.followup")), ("transcript", L("call.page.transcript"))]
            + (hasSales ? [("sales", L("sales.section"))] : [])
            + (CallAnalysisSection.visible(hasRuns: !page.analysisRuns.isEmpty, status: analysisStatus,
                                           canAnalyse: !(CallEngine.shared.isRunning && CallEngine.shared.lastFile == file)
                                               && !page.analysisRules.presets.isEmpty) ? [("analysis", L("analysis.title"))] : [])   // PB-15 A9
    }

    /// PB-15 A8: the analysis job's state line for this call (running, or how the last run of this session ended).
    var analysisStatus: CallAnalysisSection.Text? {
        CallAnalysisSection.status(running: analysis.runningFile == file, last: analysis.last[file], rerun: analysis.lastRerun.contains(file))
    }

    /// "2/4": the criteria of the sales method known so far (board SL).
    private var salesBadge: String { page.salesBadge }

    /// 2026-11-05 (redesign): the counts are badges on the tabs, not part of the name.
    func tabCounts(_ o: CallOutcome) -> [String: Int] {
        ["decisions": decisions(o).count, "tasks": items.count + legacyTasks(o).count, "risks": o.risks.count]
    }

    private var trackerNote: some View {
        Text(L("page.trackerNote")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
    }

    // MARK: Summary = Meeting notes (0.9.5.2, owner: readable notes people will read, with Copy and Export)

    /// 0.25 (R2, board CP): In short and Topics on the left; Decisions, On you, On them, Risks on the right, as
    /// equal columns; every time is a link to the transcript. Without notes: the "No notes yet" state of board CT row 7.
    /// Theme pass stage 2 (prototype "After the call"): Decisions with who made them, Next steps with the owner and the
    /// date, Risks on the left; the follow-up card, In short and Topics on the right.
    @ViewBuilder private func meetingTab(_ o: CallOutcome) -> some View {
        if !(CallEngine.shared.isRunning && CallEngine.shared.lastFile == file) && page.notesStale {
            NotesStaleBar(file: file).padding(.bottom, 20)     // 0.26.2 (B3): the speakers changed after these notes
        }
        if let m = page.meeting, !m.isEmpty {
            let lists = page.lists
            PageColumns(side: 380) {
                VStack(alignment: .leading, spacing: 26) { summaryLists(m, lists) }
            } right: {
                VStack(alignment: .leading, spacing: 26) { followUpCard(lists); summaryLeft(m) }
            }
        } else {
            noNotes(o)
        }
    }

    /// PB-329: the blocks are CallNotesSummaryBlocks (shared with the lead's page of a team call).
    @ViewBuilder private func summaryLeft(_ m: MeetingNotes.Notes) -> some View {
        CallNotesSummaryBlocks(m: m, onTime: { at in transcriptAt = at; tab = "transcript" }, onTopics: { tab = "discussed" }) {
            HomeLink(copied ? L("page.mn.copied") : L("page.mn.copyNotes")) { copyMeeting() }.help(L("page.mn.copyHelp"))
        }
    }

    /// Theme pass stage 2: one row of Decisions, Next steps or Risks (PB-329: CallNotesOwnerLine, shared).
    private func ownerLine<A: View, B: View>(_ main: A, owner: String, @ViewBuilder tail: () -> B) -> some View {
        CallNotesOwnerLine(main: main, owner: owner, tail: tail)
    }

    /// "you" from the notes reads "You"; a name stays as written.
    private func ownerName(_ s: String) -> String { CallNotesOwnerLine<Text, EmptyView>.name(s) }

    /// PB-329: the blocks are CallNotesListBlocks (shared); the register's tasks of this call stand for Next steps.
    @ViewBuilder private func summaryLists(_ m: MeetingNotes.Notes, _ lists: CallLists.Lists) -> some View {
        let lc = leadCall
        CallNotesListBlocks(m: m, lists: lists, hasOwnTasks: !items.isEmpty, onTime: { at in transcriptAt = at; tab = "transcript" },
                            leadTasks: leadMember(lc)) {
            let open = items.filter { $0.status != "done" }.count
            VStack(alignment: .leading, spacing: 0) {
                PageSectionHead(title: L("page.tab.nextSteps"), count: open > 0 ? L("page.tasks.open", ["n": "\(open)"]) : "", warn: open > 0)
                ForEach(items.filter(\.mine) + items.filter { !$0.mine }) { c in
                    summaryTask(c)
                    if let lc { LeadCommentsView(call: lc.call, org: lc.org, taskID: leadTaskID(c)) }     // PB-330: the lead's comments
                }
            }
        }
        .task(id: lc?.call ?? "") { await loadLead(lc) }
    }

    // MARK: PB-330: a lead's tasks and comments on this call (the server's; the notes and the register stay as they are)

    /// The call's server id and organization (from its sync state), nil before the call was sent.
    var leadCall: (call: String, org: String)? {
        if let s = LeadItemsStore.shotMemberCall { return (s, "") }
        guard let st = serverSync.cachedState(for: file), LeadItems.safeID(st.callID) else { return nil }
        return (st.callID, st.orgID)
    }

    /// The server task id of a register item of this call, for the lead's comments on it.
    func leadTaskID(_ c: Commitment) -> String? {
        if LeadItemsStore.shotMemberCall != nil { return "shot-" + c.id }
        return LeadItems.serverTaskID(register: c.id, text: c.text, state: serverSync.cachedState(for: file))
    }

    func loadLead(_ lc: (call: String, org: String)?) async {
        guard let lc else { return }
        let pw = PyTool.project(of: file)
        let slug = pw.project?.slug ?? pw.workspace?.name ?? record?.project ?? ""
        await leadStore.load(call: lc.call, org: lc.org, place: .init(org: lc.org, file: file, folder: folder, project: slug))
    }

    /// The lead's tasks in the tasks block, with "Added by", and their comments on tasks this page no longer has.
    func leadMember(_ lc: (call: String, org: String)?) -> AnyView? {
        guard let lc, let l = leadStore.list(lc.call), !l.items.isEmpty else { return nil }
        let known = Set(items.compactMap { leadTaskID($0) })
        return AnyView(VStack(alignment: .leading, spacing: 0) {
            LeadTasksMemberView(call: lc.call)
            LeadLooseCommentsView(call: lc.call, known: known)
        })
    }

    /// The people of the call from its calendar event (the follow-up goes to them).
    var attendees: [String] {
        guard let r = record else { return [] }
        let key = EditLog.seriesKey(r.title)
        return CalendarService.shared.events.first { abs($0.start.timeIntervalSince(r.start)) < 1800 && EditLog.seriesKey($0.title) == key }?.attendees ?? []
    }

    /// Theme pass stage 2: the follow-up card of the Summary: whether a draft is there, whom it goes to, what it is
    /// written from, and "Review follow-up", which opens the Follow-up tab (nothing is sent from there either).
    @ViewBuilder private func followUpCard(_ lists: CallLists.Lists) -> some View {
        let ready = !FollowUpModel.of(file).body.isEmpty
        let people = attendees
        let steps = items.isEmpty ? lists.tasks.count : items.filter { $0.status != "done" }.count
        VStack(alignment: .leading, spacing: 8) {
            HomeTagView(kind: ready ? .ready : .neutral, text: L(ready ? "page.fu.ready" : "page.fu.notYet"))
            Text((people.isEmpty ? "" : L("page.fu.to", ["people": people.prefix(4).joined(separator: ", ")]) + " ")
                 + L("page.fu.counts", ["d": "\(lists.decisions.count)", "s": "\(steps)", "r": "\(lists.risks.count)"]))
                .font(t.homeText(15)).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true)
            Button(L("page.fu.review")) { tab = "followup" }.buttonStyle(.pnPrimary).fixedSize().padding(.top, 4)
                .help(L("page.fu.reviewHelp"))
        }
        .padding(.vertical, 18).padding(.horizontal, 20)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(PN.C.focus)
        .overlay { Rectangle().strokeBorder(PN.C.ruleStrong, lineWidth: 2) }
    }

    /// A next step of the Summary: a check box when it is on you, the text, the owner, the due date.
    @ViewBuilder private func summaryTask(_ c: Commitment) -> some View {
        let done = c.status == "done"
        let late = !done && CommitmentRegister.isOverdue(c)
        ownerLine(HStack(alignment: .firstTextBaseline, spacing: 10) {
            if c.mine {
                Toggle("", isOn: Binding(get: { done }, set: { on in     // PB-17: a linked item ticks its HubSpot task
                    if !HubSpotTasks.shared.mark(c, on ? "done" : "reopen") { register.mark(c, on ? "done" : "reopen") } }))
                    .toggleStyle(.pnCheckbox).labelsHidden().accessibilityLabel(L("reg.markDoneA11y", ["text": c.text]))
            }
            Text(c.text).font(t.homeText(16)).foregroundStyle(done ? PN.C.text3 : PN.C.text).strikethrough(done)
                .fixedSize(horizontal: false, vertical: true)
        }, owner: c.mine ? L("page.owner.you") : ownerName(c.owner)) {
            Text(done ? L("page.tasks.doneWord") : c.due.isEmpty ? L("page.tasks.noDate") : Register.dueText(c.due))
                .font(t.homeMono(12)).foregroundStyle(late ? PN.C.recText : PN.C.text3).lineLimit(1).fixedSize()
        }
    }

    /// No notes yet (board CT row 7): what this call has, and one button that writes the notes from the transcript.
    @ViewBuilder private func noNotes(_ o: CallOutcome) -> some View {
        let hasNotes = page.hasNotesFile
        let rec = page.recordingMeta
        let mins = record?.minutes.map { L("call.page.minutes", ["n": "\(max(1, Int($0.rounded())))"]) } ?? ""
        PageColumns(side: 360) {
            VStack(alignment: .leading, spacing: 12) {
                PageSectionHead(title: L("page.mn.label"))
                Text(t.cased(L("page.mn.noneTitle"))).font(t.homeDisplay(34, t.heroWeight)).tracking(t.dTrack * 34).foregroundStyle(PN.C.text)
                Text(L(hasNotes ? "page.mn.none" : "page.mn.noneNoNotes")).font(t.homeText(17)).foregroundStyle(PN.C.text2)
                    .frame(maxWidth: 560, alignment: .leading).fixedSize(horizontal: false, vertical: true)
                if page.notesOwedFailed {       // PB-377: the tries after the app closed did not write them
                    Text(L("page.mn.owedFailed", ["n": "\(NotesOwed.maxTries)"])).font(t.homeText(15)).foregroundStyle(PN.C.notreadyText)
                        .frame(maxWidth: 560, alignment: .leading).fixedSize(horizontal: false, vertical: true)
                }
                HStack(spacing: 14) {
                    Button(making ? L("page.mn.making") : L("page.mn.make")) { makeMeeting() }
                        .buttonStyle(PNHeroButtonStyle()).disabled(making)
                    if making { PNSpinner(size: 18) }
                    Text(L(hasNotes ? "page.mn.cost" : "page.mn.costFull")).font(t.homeText(13)).foregroundStyle(PN.C.text3)
                        .frame(maxWidth: 300, alignment: .leading).fixedSize(horizontal: false, vertical: true)
                }
                .padding(.top, 6)
                if !makeNote.isEmpty {
                    Text(makeNote).font(t.homeText(13)).foregroundStyle(PN.C.notreadyText).fixedSize(horizontal: false, vertical: true)
                }
                if AIGate.isSentence(makeNote) { OpenAISettingsButton() }      // PB-430 (part 2): no AI signed in
                HomeLink(L("page.mn.openTranscript")) { tab = "transcript" }.padding(.top, 4)
            }
        } right: {
            VStack(alignment: .leading, spacing: 0) {
                PageSectionHead(title: L("page.has.title"))
                hasRow(L("call.page.transcript"), .ready, mins.isEmpty ? L("page.has.yes") : mins)
                if let rec, !rec.parts.isEmpty {
                    hasRow(L(rec.parts.contains { $0.kind == "video" } ? "page.has.screen" : "page.has.sound"), .ready,
                           L(rec.notUploaded.isEmpty ? "page.has.inDrive" : "page.has.onMac"))
                }
                hasRow(L("page.has.notes"), o.isEmpty ? .notReady : .ready, L(o.isEmpty ? "page.has.notWritten" : "page.has.partly"))
                Text(L("page.has.note")).font(t.homeText(13)).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true).pageRow(10)
            }
        }
    }

    private func hasRow(_ k: String, _ kind: HomeTag, _ v: String) -> some View {
        HStack {
            Text(k).font(t.homeText(15)).foregroundStyle(PN.C.text)
            Spacer(minLength: 8)
            HomeTagView(kind: kind, text: v)
        }
        .pageRow()
    }

    /// A time of the notes: a click opens the transcript at that line.
    @ViewBuilder private func timeLink(_ t: String, width w: CGFloat? = nil) -> some View {
        if t.isEmpty {
            if let w { Color.clear.frame(width: w, height: 1) }
        } else {
            Button { transcriptAt = t; tab = "transcript" } label: {
                Text(String(t.prefix(5))).font(PN.Font.caption.monospacedDigit()).foregroundStyle(PN.C.accent)
            }
            .buttonStyle(.plain).help(L("page.mn.jump")).accessibilityLabel(L("page.mn.jumpTo", ["time": String(t.prefix(5))]))
            .frame(width: w, alignment: .leading)
        }
    }

    @ViewBuilder private func itemRow(_ it: MeetingNotes.Item) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            timeLink(it.t, width: 38)
            Text(CallNotes.md(it.text)).font(PN.Font.body).lineSpacing(2).foregroundStyle(PN.C.text)
                .textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    func makeMeeting() {
        making = true; makeNote = ""
        CallEngine.shared.makeMeetingNotes(file: file) { err in
            // 0.26.3: a missing module heals the engine Python and tries once more
            if let err, SetupModel.isModuleError(err) {
                SetupModel.healEnginePython { healed in
                    guard healed else { making = false; makeNote = L("page.mn.moduleMissing"); return }
                    CallEngine.shared.makeMeetingNotes(file: file) { err2 in
                        making = false
                        if let err2 { makeNote = SetupModel.isModuleError(err2) ? L("page.mn.moduleMissing") : err2 } else { tick += 1 }
                    }
                }
                return
            }
            making = false
            if let err { makeNote = err } else { tick += 1 }
        }
    }

    /// Copy: Markdown as text and the same as rich text (HTML), so a paste into Notion, Google Docs, Word, Mail or
    /// Slack keeps the headings, lists and bold.
    func copyMeeting() {
        guard let md = CallNotes.meetingMarkdown(file, title: Self.title(file)) else { return }
        let pb = NSPasteboard.general
        pb.clearContents()
        pb.declareTypes([.html, .string], owner: nil)
        pb.setString(DocMD.html(DocMD.parse(md)), forType: .html)
        pb.setString(md, forType: .string)
        copied = true
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.6) { copied = false }
    }

    /// PB-117 (SX8): the link to this page as text; opening it brings Pacenote forward here.
    private func copyCallLink() {
        let link = CallLink.url(file: file)
        guard !link.isEmpty else { return }
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(link, forType: .string)
        NoticeCenter.shared.post(L("callLink.copied", ["link": link]), level: .info)
    }

    // MARK: What was discussed (the Summary before 0.9.5.2; 2026-11-05 redesign: the story on the left, what is next on the right)

    @ViewBuilder func summaryTab(_ o: CallOutcome, _ agenda: [(text: String, state: String)]) -> some View {
        // 0.25 (R2, board CT row 1): the story on the left, a 360 pt column of what is next on the right
        PageColumns(side: 360) { summaryMain(o, agenda) } right: { summarySide(o, agenda) }
    }

    @ViewBuilder private func summaryMain(_ o: CallOutcome, _ agenda: [(text: String, state: String)]) -> some View {
        let short = page.inShort, topics = page.topics
        PageCard(spacing: 0) {
            if short.isEmpty && topics.isEmpty {
                Text(o.line.isEmpty ? L("home.noNotes") : o.line).font(PN.Font.body).foregroundStyle(PN.C.text2)
                    .fixedSize(horizontal: false, vertical: true)
                if o.isEmpty && items.isEmpty && agenda.isEmpty {
                    Text(L("call.page.empty")).font(PN.Font.body).foregroundStyle(PN.C.text3).padding(.top, 8)
                }
            }
            if !short.isEmpty {
                PageLabel(text: L("page.sum.inShort")).padding(.bottom, 2)
                Text(CallNotes.md(short.joined(separator: " "))).font(t.homeText(17)).lineSpacing(3).foregroundStyle(PN.C.text)
                    .textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
            }
            if !short.isEmpty && !topics.isEmpty { Color.clear.frame(height: 24) }
            if !topics.isEmpty {
                let hasQuotes = topics.contains { !$0.quotes.isEmpty }
                PageLabel(text: L("page.sum.discussed")) {
                    if hasQuotes {
                        Button(allQuotes ? L("page.quotes.hideAll") : L("page.quotes.showAll")) { allQuotes.toggle(); openQuotes = [] }
                            .buttonStyle(.plain).font(t.homeText(14, .semibold)).foregroundStyle(PN.C.accent)
                    }
                }
                ForEach(Array(topics.enumerated()), id: \.offset) { i, tp in
                    topicRow(i, tp)
                }
            }
        }
    }

    /// 0.25 (R2, board CT row 1): the time as a link in its own 52 pt column, the title in the display face, the points
    /// as "·" lines, the quotes behind a thin line.
    @ViewBuilder private func topicRow(_ i: Int, _ tp: CallNotes.Topic) -> some View {
        let showQuotes = allQuotes || openQuotes.contains(i)
        HStack(alignment: .top, spacing: 12) {
            Group {
                if tp.time.isEmpty { Text("\(i + 1)").font(t.homeMono(12)).foregroundStyle(PN.C.text3) }
                else { PageTimeLink(time: tp.time) { transcriptAt = tp.time; tab = "transcript" } }
            }
            .frame(width: 52, alignment: .leading).padding(.top, 3)
            VStack(alignment: .leading, spacing: 4) {
                if !tp.title.isEmpty {
                    Text(CallNotes.md(tp.title)).font(t.homeDisplay(20, t.titleWeight)).tracking(t.dTrack * 20).foregroundStyle(PN.C.text)
                        .fixedSize(horizontal: false, vertical: true)
                }
                // 0.26.1 (owner: "the points run together"): half a line between the points of a topic
                VStack(alignment: .leading, spacing: 9) {
                    ForEach(Array(tp.body.enumerated()), id: \.offset) { _, b in
                        HStack(alignment: .firstTextBaseline, spacing: 8) {
                            Text("·").font(t.homeText(15)).foregroundStyle(PN.C.text3).accessibilityHidden(true)
                            Text(CallNotes.md(b)).font(t.homeText(15)).lineSpacing(2).foregroundStyle(PN.C.text2)
                                .textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                        }
                    }
                }
                if !tp.quotes.isEmpty {
                    if showQuotes {
                        VStack(alignment: .leading, spacing: 4) {
                            ForEach(Array(tp.quotes.enumerated()), id: \.offset) { _, q in
                                Text(CallNotes.md(q)).font(t.homeText(14)).lineSpacing(2).foregroundStyle(PN.C.text3)
                                    .textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                            }
                        }
                        .padding(.leading, 12)
                        .overlay(alignment: .leading) { Rectangle().fill(PN.C.rule).frame(width: 2) }
                        .padding(.top, 4)
                    }
                    if !allQuotes {
                        HomeLink(showQuotes ? L("page.quotes.hide") : L("page.quotes.n", ["n": "\(tp.quotes.count)"]), size: 13) {
                            if showQuotes { openQuotes.remove(i) } else { openQuotes.insert(i) }
                        }
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .pageRow(12)
    }

    @ViewBuilder private func summarySide(_ o: CallOutcome, _ agenda: [(text: String, state: String)]) -> some View {
        let next = page.nextCall
        VStack(alignment: .leading, spacing: 24) {
            if !next.isEmpty {
                PageCard(tint: PN.C.accent) {
                    PageLabel(text: nextCallLabel, color: PN.C.answer)
                    VStack(alignment: .leading, spacing: 8) {
                        ForEach(next, id: \.self) { d in
                            HStack(alignment: .firstTextBaseline, spacing: 10) {
                                Circle().fill(PN.C.accent).frame(width: 6, height: 6).offset(y: -2)
                                Text(CallNotes.md(d)).font(PN.Font.body).foregroundStyle(PN.C.text).lineSpacing(2)
                                    .textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                            }
                        }
                    }
                }
            }
            if !agenda.isEmpty {
                PageCard { agendaSection(agenda) }
            }
            PageCard {
                lines("open", L("call.page.open"), o.openQuestions) { saveLists(o, open: $0, section: "open") }
            }
        }
    }

    /// "FOR THE NEXT CALL · WED 15:00" when the calendar has the next call of this series.
    var nextCallLabel: String {
        let key = EditLog.seriesKey(Self.title(file))
        let base = L("page.sum.next")
        guard let e = CalendarService.shared.events.first(where: { $0.start > ShotDemo.now && EditLog.seriesKey($0.title) == key }) else { return base }
        let f = DateFormatter(); f.locale = Locale(identifier: L10n.lang == "uk" ? "uk_UA" : "en_US"); f.setLocalizedDateFormatFromTemplate("EEEHHmm")
        return base + " · " + f.string(from: e.start)
    }

    // MARK: Tasks (2026-11-05 redesign: On you and On them side by side, theirs grouped by person)

    @ViewBuilder func tasksTab(_ o: CallOutcome, _ proj: Project?, _ ws: Workspace?) -> some View {
        // 0.12.2 (L4): a call without register items shows its one-rule tasks (notes, live picture, older notes)
        // 0.13.3 (L5): a picture task the PM touches is adopted into the register (by page), so a delete sticks
        let old = legacyTasks(o)
        let isMine: (CallLists.Task) -> Bool = { CommitmentRegister.legacyOwner($0, them: "").lowercased() == "me" }
        let mine = PageCard { commitments(items.filter { $0.mine }, mine: true, legacy: old.filter(isMine), proj, ws) }
        let theirs = PageCard { commitments(items.filter { !$0.mine }, mine: false, legacy: old.filter { !isMine($0) }, proj, ws) }
        let lc = leadCall
        VStack(alignment: .leading, spacing: 20) {
            PageColumns { mine } right: { theirs }      // 0.25 (R2, board CT row 3)
            if let lead = leadMember(lc) {             // PB-330: the lead's tasks of this call
                PageCard {
                    VStack(alignment: .leading, spacing: 0) {
                        PageSectionHead(title: L("lead.member.head"))
                        lead
                    }
                }
            }
        }
        .task(id: lc?.call ?? "") { await loadLead(lc) }
    }

    /// The actions of the bar (board CP): Ask about this call, Export, the rest in "...". 0.25 (R2): the follow-up
    /// email is a tab; Option-Command-I still opens it.
    @ViewBuilder private func barActions(_ proj: Project?, _ o: CallOutcome) -> some View {
        HStack(spacing: 10) {
            Button("") { tab = "followup" }.keyboardShortcut("i", modifiers: [.command, .option])
                .frame(width: 0, height: 0).opacity(0).accessibilityHidden(true)
            // PB-130: Continue call, only on the page of the call that can be continued (refreshed every 2 s)
            TimelineView(.periodic(from: .now, by: 2)) { _ in
                if let o = CallEngine.shared.continueOffer(page: file, cleanup: false) {
                    Button(MenuBarPanel.continueTitle(o)) { (NSApp.delegate as? AppDelegate)?.continueCall() }
                        .buttonStyle(.pnBar).disabled(!MenuBarPanel.continueReady(o)).help(CallEngine.shared.continueTooltip())
                }
            }
            Button(L("page.ask")) { MemoryWindow.show(project: proj?.root ?? folderRoot) }
                .buttonStyle(.pnBar)
            Button(L("page.export")) { exportOpen.toggle() }.buttonStyle(.pnPrimary)
            Menu {
                barMenu
            } label: { Image(systemName: "ellipsis").foregroundStyle(PN.C.text2) }
                .menuStyle(.borderlessButton).menuIndicator(.hidden).fixedSize().frame(width: 32, height: 32).accessibilityLabel(L("home.more"))
        }
    }

    /// The rest of the actions: the "..." menu of the bar (and of the Daybook page).
    @ViewBuilder var barMenu: some View {
        // 0.9.1 (rules/google.yaml > meet): participants and, when Meet transcribed it, the Meet transcript
        if GoogleService.shared.accounts.contains(where: { $0.has(GoogleScopes.meet) }), let r = record {
            Button(L("meet.get")) { getMeet(r) }
            Divider()
        }
        if let u = record?.notionURL.flatMap({ URL(string: $0) }) { Button(L("home.recent.notion")) { NSWorkspace.shared.open(u) } }
        // 0.26.0: why there is no Notion page: too short to write one (info, not a failure)
        else if let r = record, r.source == nil, r.end != nil, NotionGate.tooShort(lines: r.lines) { Text(L("notion.tooShort")) }
        // PB-117 (SX8): pacenote://call/<id>, to paste in Notion, Slack or a task and come back to this page
        Button(L("callLink.copy")) { copyCallLink() }
        Button(L("home.recent.finder")) { NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: file)]) }
        Button(L("reassign.menu")) { reassigning = true }       // 0.10.1 (A3)
        // 0.12.0 (B8b): one call kept off the server in a project that syncs
        if serverSync.project(for: file) != nil, serverSync.offersSkip(file) {     // PB-122 app-T6: M1 only
            let skipped = serverSync.isSkipped(file)
            Button(L(skipped ? "sync.call.allow" : "sync.call.skip")) { serverSync.setSkip(!skipped, transcript: file) }
        }
        // 0.12.1 (B8): remove the server's copy of this call; the files on this Mac stay
        if serverSync.canDelete(file) {
            Button(L("sync.call.delete")) { confirmServerDelete = true }
        }
        Button(L("call.page.transcript")) { TranscriptWindow.show(file: file) }
        if let r = record, Self.series(of: r).count > 1 { Button(L("call.page.series", ["n": "\(Self.series(of: r).count)"])) { SeriesWindow.show(record: r) } }
        // PB-6 T10a: the call everywhere (Pacenote, files, Notion, HubSpot, server), from one sheet
        if record != nil { Button(L("call.delete.menu")) { DeleteCallPanel.show(file: file) } }
        Divider()
        // 0.8.7 (I5, L2): Update <CRM> is always listed; without a connection it leads to Settings
        if CRMService.shared.connected {
            Button(L("crm.update.title", ["crm": "HubSpot"])) { CRMUpdateWindow.show(file: file) }
        } else {
            Button(L("crm.update.connect")) { SettingsWindow.show(tab: "hubspot") }
        }
    }

    /// <stem>.meet.md as a sidecar of the call (CallLayout); the call's own transcript is not changed, its unnamed voices get Meet names (0.9.4).
    private func getMeet(_ r: CallHistory.Record) {
        meetNote = L("meet.looking"); meetAsk = nil
        let end = r.end ?? r.start.addingTimeInterval((r.minutes ?? 60) * 60), file = file
        Task {
            do {
                var code = r.meetCode
                if code == nil { code = await CalendarService.shared.meetCode(title: r.title, start: r.start, end: end) }
                switch try await GoogleService.shared.meet(code: code, start: r.start, end: end) {
                case .none: meetNote = L("meet.none")
                case .one(let m): await saveMeet(m, file: file, title: r.title)
                case .ask(let list):       // not clear which meeting it was: the PM says, nothing is written before that
                    var rows: [MeetAsk.Row] = []
                    for c in list.prefix(6) { rows.append(.init(conference: c, label: MeetPick.label(c, people: await GoogleService.shared.meetPeople(c)))) }
                    meetNote = ""; meetAsk = MeetAsk(file: file, title: r.title, rows: rows)
                }
            } catch { meetNote = error.localizedDescription }
        }
    }

    private func saveMeet(_ m: GoogleService.MeetResult, file: String, title: String) async {
        // 0.9.4: the same as after End call: <stem>.meet.md and the voices named from Meet
        let stem = CallSync.stem(file), out = CallLayout.sidecar(stem, ".meet.md")
        await MeetAfterCall.save(stem: stem, meet: m, title: title)
        UsageLog.log("google_meet", ["transcript": !m.transcript.isEmpty])
        meetNote = m.transcript.isEmpty ? L("meet.savedNoTranscript", ["n": "\(m.participants.count)"]) : L("meet.saved")
        NSWorkspace.shared.open(URL(fileURLWithPath: out))
    }

    /// Google has several meetings around this call, or one at another time: which one was it?
    struct MeetAsk {
        struct Row: Identifiable { var conference: MeetPick.Conference; var label: String; var id: String { conference.name } }
        var file: String, title: String, rows: [Row]
    }

    @ViewBuilder var meetQuestion: some View {
        if let q = meetAsk, q.file == file {
            VStack(alignment: .leading, spacing: 6) {
                Text(L("meet.which")).font(PN.Font.body).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true)
                ForEach(q.rows) { row in
                    HomeLink(row.label, size: 13) {
                        meetAsk = nil; meetNote = L("meet.looking")
                        Task {
                            do { await saveMeet(try await GoogleService.shared.meet(row.conference), file: q.file, title: q.title) }
                            catch { meetNote = error.localizedDescription }
                        }
                    }
                }
                HomeLink(L("meet.noneOfThese"), size: 13, color: PN.C.text2) { meetAsk = nil; meetNote = L("meet.none") }
            }
        }
    }

    // MARK: edits (E1-E5)

    /// Every change: EditLog and the usage log as other PM edits, a redraw, and the Notion sync 2 s later.
    private func changed(_ section: String) {
        let title = Self.title(file), project = record?.project ?? "", file = file
        BackgroundIO.saveQueue.async {
            EditLog.add(kind: "call_page_edit", title: title, project: project, file: file)
        }
        UsageLog.log("call_page_edited", ["section": section])
        tick += 1
        sync.changed(section)
    }

    func saveLists(_ o: CallOutcome, decisions: [String]? = nil, owners: [String]? = nil, open: [String]? = nil, risks: [String]? = nil, section: String) {
        CallPageEdit.save(file: file, decisions: decisions ?? o.decisions, open: open ?? o.openQuestions, risks: risks ?? o.risks, lists: [section],
                          owners: owners)
        changed(section)
        if section == "decisions" || section == "risks" {   // 0.12.2 (L2, L3): the PM's edits go to the server too (only the changed part)
            let f = file
            DispatchQueue.main.asyncAfter(deadline: .now() + 2) { MainActor.assumeIsolated { CallSyncService.shared.sync(f) } }
        }
    }

    @ViewBuilder private var bullet: some View { if t.style != .daybook { Text("•").font(PN.Font.body).foregroundStyle(PN.C.text3) } }

    /// 2026-11-05 (redesign): every block opens with the same small uppercase label as "In short".
    private func heading(_ t: String, _ tail: String = "") -> some View {
        PageLabel(text: t) { if !tail.isEmpty { PageCount(text: tail) } }      // 0.25 (R2): a flat section head
    }

    /// Decisions and open questions: a list of lines in the call picture.
    @ViewBuilder func lines(_ id: String, _ title: String, _ list: [String], cardRoot: String? = nil, set: @escaping ([String]) -> Void) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            heading(title)
            ForEach(Array(list.enumerated()), id: \.offset) { i, t in
                // 0.8.7 (E2, H5): decisions can become an answer card (the PM writes the question and edits the answer)
                EditableRow(text: t, copy: t,
                            menu: (cardRoot.map { [saveCardAction("", t, root: $0)] } ?? []) + [.separator, PageRowAction(title: L("callEdit.delete"), destructive: true, run: { _ in
                                var l = list; if i < l.count { l.remove(at: i) }; set(l) })],
                            onSave: { v in var l = list; if i < l.count { l[i] = v }; set(l) }) { bullet }
            }
            AddRowField(placeholder: L("callEdit.addPh")) { set(list + [$0]) }
        }
    }

    /// On you and On them: register items (ops edit, drop, add). `legacy`: an old call's picture without register items.
    /// 2026-11-05 (redesign): On them is grouped by person, the name once with its initials.
    @ViewBuilder private func commitments(_ list: [Commitment], mine: Bool, legacy: [CallLists.Task], _ proj: Project?, _ ws: Workspace?) -> some View {
        let section = mine ? "onYou" : "onThem"
        let open = list.filter { $0.status == "open" }.count + legacy.count
        let owners: [String] = mine ? [""] : list.reduce(into: [String]()) { if !$0.contains($1.owner) { $0.append($1.owner) } }
        VStack(alignment: .leading, spacing: 2) {
            PageSectionHead(title: mine ? L("call.page.onYou") : L("call.page.onThem"),
                            count: list.isEmpty && legacy.isEmpty ? "" : L("page.tasks.open", ["n": "\(open)"]), warn: mine && open > 0)
            if list.isEmpty && legacy.isEmpty {
                Text(L(mine ? "page.tasks.noneOnYou" : "page.tasks.noneOnThem")).font(t.homeText(15)).foregroundStyle(PN.C.text3).pageRow()
            }
            ForEach(owners, id: \.self) { who in
                if !mine {
                    // 0.25 (R2, board CT row 3): the person's tile and name over their tasks
                    HStack(spacing: 8) {
                        PageAvatar(name: who)
                        Text(t.cased(who)).font(t.homeDisplay(16, .heavy)).tracking(t.style == .classic ? 0 : t.bTrack * 16).foregroundStyle(PN.C.text2)
                    }
                    .padding(.top, 10).padding(.bottom, 2)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .overlay(alignment: .top) { if t.style != .daybook { Rectangle().fill(PN.C.rule).frame(height: 1) } }
                }
                ForEach(list.filter { mine || $0.owner == who }) { c in
                    commitmentRow(c, section: section)
                    if let lc = leadCall { LeadCommentsView(call: lc.call, org: lc.org, taskID: leadTaskID(c)) }     // PB-330
                }
            }
            ForEach(Array(legacy.enumerated()), id: \.offset) { _, t in
                let shown = mine ? t.text : t.line
                EditableRow(text: shown, copy: shown, menu: legacyMenu(t, mine: mine, section, proj, ws), onSave: { v in
                    var v = v.trimmingCharacters(in: .whitespaces)
                    if !t.due.isEmpty, v.hasSuffix(" (due: " + t.due + ")") { v = String(v.dropLast(t.due.count + 8)) }
                    let parts = v.split(separator: ":", maxSplits: 1).map { $0.trimmingCharacters(in: .whitespaces) }
                    if !mine, parts.count == 2, !parts[0].isEmpty, parts[0].count <= 40 {
                        adoptLegacy(t, section, proj, ws) { CommitmentRegister.edit(folder: folder, id: $0, text: parts[1], owner: parts[0]) }
                    } else {
                        adoptLegacy(t, section, proj, ws) { CommitmentRegister.edit(folder: folder, id: $0, text: v) }
                    }
                }) {
                    Toggle("", isOn: Binding(get: { false }, set: { on in
                        if on { adoptLegacy(t, section, proj, ws) { CommitmentRegister.mark(folder: folder, id: $0, op: "done") } }
                    }))
                    .toggleStyle(.pnCheckbox).labelsHidden().accessibilityLabel(L("reg.markDoneA11y", ["text": t.text]))
                }
                .padding(.vertical, 3)
            }
            AddRowField(placeholder: mine ? L("callEdit.addPh") : L("callEdit.addTheirsPh")) { v in
                if mine { addItem(v, owner: "me", proj, ws) } else {
                    let parts = v.split(separator: ":", maxSplits: 1).map { $0.trimmingCharacters(in: .whitespaces) }
                    if parts.count == 2, !parts[0].isEmpty, parts[0].count <= 40, !parts[1].isEmpty { addItem(parts[1], owner: parts[0], proj, ws) }
                    else { addItem(v, owner: L("callEdit.them"), proj, ws) }
                }
                changed(section)
            }
            .padding(.top, 4)
        }
    }

    @ViewBuilder private func commitmentRow(_ c: Commitment, section: String) -> some View {
        let overdue = c.status == "open" && CommitmentRegister.isOverdue(c)
        // 0.8.7 (J4): only the due date is red when overdue, never the owner
        // 0.8.8: an item sent to the Notion tasks (by a click or the automatic add) says so
        // 0.25 (R2 tail, board CT row 3): the due date in its own column on the right, red only when late
        EditableRow(text: c.text, sub: !c.mine ? "" : !c.notionPage.isEmpty ? L("call.page.inNotionTasks") : !c.crmTask.isEmpty ? L("call.page.inHubSpotTasks") : "", subColor: PN.C.text3,
                    subTail: "", done: c.status == "done",
                    copy: (c.mine ? "" : c.owner + ": ") + c.text + (c.due.isEmpty ? "" : " (" + Register.dueText(c.due) + ")"),
                    menu: commitmentMenu(c, section),
                    onSave: { v in register.edit(c, text: v); changed(section) },
                    leading: {
                        Toggle("", isOn: Binding(get: { c.status == "done" }, set: { on in     // PB-17: a linked item ticks its HubSpot task
                    if !HubSpotTasks.shared.mark(c, on ? "done" : "reopen") { register.mark(c, on ? "done" : "reopen") } }))
                            .toggleStyle(.pnCheckbox).labelsHidden().accessibilityLabel(L("reg.markDoneA11y", ["text": c.text]))
                    },
                    trailing: {
                        Text(c.status == "done" ? L("page.tasks.doneWord") : c.due.isEmpty ? L("page.tasks.noDate") : Register.dueText(c.due))
                            .font(t.homeMono(12, .semibold)).foregroundStyle(overdue ? PN.C.recText : PN.C.text3).lineLimit(1).fixedSize()
                    })
    }

    private func commitmentMenu(_ c: Commitment, _ section: String) -> [PageRowAction] {
        var m: [PageRowAction] = []
        if c.mine {
            m.append(PageRowAction(title: L("callEdit.moveOnThem"), prompt: .text(title: L("callEdit.moveOnThem"), value: "", placeholder: L("callEdit.ownerPh")),
                                   run: { v in guard !v.isEmpty else { return }; register.edit(c, owner: v); changed(section) }))
        } else {
            m.append(PageRowAction(title: L("callEdit.moveOnYou"), run: { _ in register.edit(c, owner: "me"); changed(section) }))
        }
        m.append(PageRowAction(title: L("callEdit.changeOwner"), prompt: .text(title: L("callEdit.changeOwner"), value: c.mine ? "" : c.owner, placeholder: L("callEdit.ownerPh")),
                               run: { v in register.edit(c, owner: v.isEmpty ? "me" : v); changed(section) }))
        m.append(PageRowAction(title: L("callEdit.setDue"), prompt: .date(value: c.due), run: { v in register.edit(c, due: v); changed(section) }))
        if c.mine && c.notionPage.isEmpty && c.crmTask.isEmpty && NotionTasks.shared.settings.ready {     // 0.8.6 (D5)
            m.append(PageRowAction(title: L("ntask.addToNotion"), run: { _ in Task { await NotionTasks.shared.add(c) } }))
        }
        if c.mine && c.notionPage.isEmpty && c.crmTask.isEmpty && HubSpotTasks.shared.ready {           // PB-17
            m.append(PageRowAction(title: L("htask.add"), run: { _ in Task { await HubSpotTasks.shared.add(c) } }))
        }
        m.append(.separator)
        m.append(PageRowAction(title: L("callEdit.delete"), destructive: true, run: { _ in
            if !HubSpotTasks.shared.mark(c, "drop") { register.mark(c, "drop") }; changed(section) }))   // PB-17: a linked task goes too
        return m
    }

    private func addItem(_ text: String, owner: String, _ proj: Project?, _ ws: Workspace?) {
        let slug = proj?.slug ?? ws?.name ?? record?.project ?? ""
        // 0.13.3 (L5): by page, so an old call's untouched picture tasks keep showing next to it
        register.add(folder: folder, text: text, owner: owner, project: slug, title: Self.title(file), call: file, by: CommitmentRegister.pageBy)
    }

    /// 0.13.3 (L5): the PM touched a picture task of an old call: it goes into the register (op add, by page), then
    /// the PM's op is applied to it. From then on it shows from the register; dropped, it never comes back.
    func adoptLegacy(_ t: CallLists.Task, _ section: String, _ proj: Project?, _ ws: Workspace?, _ op: (String) -> Void) {
        let slug = proj?.slug ?? ws?.name ?? record?.project ?? ""
        guard let id = CommitmentRegister.adopt(t, folder: folder, project: slug, title: Self.title(file), call: file, them: L("callEdit.them")) else { return }
        op(id)
        register.touch(folder)
        changed(section)
    }

    /// 0.13.3 (L5): the same menu as a register item's (commitmentMenu), for a picture task of an old call.
    private func legacyMenu(_ t: CallLists.Task, mine: Bool, _ section: String, _ proj: Project?, _ ws: Workspace?) -> [PageRowAction] {
        let edit: (String?, String?) -> Void = { owner, due in
            adoptLegacy(t, section, proj, ws) { CommitmentRegister.edit(folder: folder, id: $0, owner: owner, due: due) }
        }
        var m: [PageRowAction] = [PageRowAction(title: L("reg.markDone"), run: { _ in
            adoptLegacy(t, section, proj, ws) { CommitmentRegister.mark(folder: folder, id: $0, op: "done") } })]
        if mine {
            m.append(PageRowAction(title: L("callEdit.moveOnThem"), prompt: .text(title: L("callEdit.moveOnThem"), value: "", placeholder: L("callEdit.ownerPh")),
                                   run: { v in guard !v.isEmpty else { return }; edit(v, nil) }))
        } else {
            m.append(PageRowAction(title: L("callEdit.moveOnYou"), run: { _ in edit("me", nil) }))
        }
        m.append(PageRowAction(title: L("callEdit.changeOwner"), prompt: .text(title: L("callEdit.changeOwner"), value: mine ? "" : t.owner, placeholder: L("callEdit.ownerPh")),
                               run: { v in edit(v.isEmpty ? "me" : v, nil) }))
        m.append(PageRowAction(title: L("callEdit.setDue"), prompt: .date(value: t.due), run: { v in edit(nil, v) }))
        m.append(.separator)
        m.append(PageRowAction(title: L("callEdit.delete"), destructive: true, run: { _ in
            adoptLegacy(t, section, proj, ws) { CommitmentRegister.mark(folder: folder, id: $0, op: "drop") } }))
        return m
    }

    /// 0.8.7 (E3): the agenda; the state is a chip on the right, a click moves it on and saves a new agenda line.
    @ViewBuilder func agendaSection(_ agenda: [(text: String, state: String)]) -> some View {
        let save: ([(text: String, state: String)]) -> Void = { items in
            page.saveAgenda(items) { changed("agenda") }
        }
        VStack(alignment: .leading, spacing: 2) {
            let done = agenda.filter { $0.state == "done" }.count
            heading(L("call.page.agenda"), L("page.agenda.progress", ["done": "\(done)", "n": "\(agenda.count)"]))
            PageProgress(value: agenda.isEmpty ? 0 : Double(done) / Double(agenda.count)).padding(.bottom, 6)
            ForEach(Array(agenda.enumerated()), id: \.offset) { i, a in
                EditableRow(text: a.text, copy: a.text,
                            menu: [.separator, PageRowAction(title: L("callEdit.delete"), destructive: true, run: { _ in
                                var l = agenda; if i < l.count { l.remove(at: i) }; save(l) })],
                            onSave: { v in var l = agenda; if i < l.count { l[i].text = v }; save(l) },
                            leading: { EmptyView() },       // 0.25 (R2, board CT): no bullet, the tag on the right
                            trailing: {
                                AgendaChip(state: a.state) { var l = agenda; if i < l.count { l[i].state = CallPageEdit.nextAgendaState(a.state) }; save(l) }
                            })
            }
            AddRowField(placeholder: L("callEdit.addPh")) { save(agenda + [(text: $0, state: "todo")]) }
        }
    }

    @ViewBuilder private func section(_ title: String, _ rows: [Text]) -> some View {
        if !rows.isEmpty {
            VStack(alignment: .leading, spacing: 6) {
                Text(title).pnSection().foregroundStyle(PN.C.text)
                ForEach(Array(rows.enumerated()), id: \.offset) { _, t in
                    HStack(alignment: .top, spacing: 8) {
                        Text("•").foregroundStyle(PN.C.text3)
                        t.font(PN.Font.body).foregroundStyle(PN.C.text).fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
        }
    }

    /// Risks (rules/risks.yaml > after_call): "Add to risk register" is a hover action and a menu item; it writes one
    /// Notion page after the PM confirms. Without a Risks database or Notion it is greyed out with the reason.
    @ViewBuilder func risks(_ o: CallOutcome, _ proj: Project?) -> some View {
        let hasDB = SettingsWindow.model.notionConnected && !NotionTargets.risksDB(SettingsWindow.model.config, proj).isEmpty && proj != nil
        PageCard(spacing: 2) {
            PageSectionHead(title: L("call.page.risks"), count: o.risks.isEmpty ? "" : "\(o.risks.count)")
            let _ = links.n
            if o.risks.isEmpty { PageEmpty(icon: "exclamationmark.triangle", title: L("page.empty.risks"), text: L("page.empty.risks.body")) }
            ForEach(Array(o.risks.enumerated()), id: \.offset) { i, r in
                let known = added[r] ?? page.notionURL("risks", r)     // 0.8.8: kept next to the call
                let inRegister = known != nil
                let addAction = PageRowAction(title: L("risk.add"), icon: "exclamationmark.shield", enabled: hasDB, note: L("risk.noDB"),
                                              run: { _ in addRisk(r, proj) })
                EditableRow(text: r, copy: r,
                            menu: (inRegister ? [] : [addAction]) + [.separator, PageRowAction(title: L("callEdit.delete"), destructive: true, run: { _ in
                                var l = o.risks; if i < l.count { l.remove(at: i) }; saveLists(o, risks: l, section: "risks") })],
                            hoverButton: inRegister ? nil : addAction,
                            onSave: { v in var l = o.risks; if i < l.count { l[i] = v }; saveLists(o, risks: l, section: "risks") },
                            leading: { PageIconTile(icon: "exclamationmark.triangle", color: PN.C.onMe) },
                            trailing: {
                                if inRegister {
                                    if let u = known.flatMap({ URL(string: $0) }), !(known ?? "").isEmpty {
                                        Button(L("risk.inRegister")) { NSWorkspace.shared.open(u) }.buttonStyle(.link)
                                            .font(PN.Font.caption).foregroundStyle(PN.C.text3)
                                    } else {
                                        Text(L("risk.inRegister")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                                    }
                                }
                            })
            }
            AddRowField(placeholder: L("callEdit.addPh")) { saveLists(o, risks: o.risks + [$0], section: "risks") }
        }
        // 2026-11-05 (owner): every block is as wide as the header card
    }

    /// 0.8.8 (rules/decisions.yaml > after_call): "Add to decision register" on a row and "Add all N" above the section.
    /// Greyed out with the reason (and Settings) without Notion, a project or a Decisions database.
    @ViewBuilder func decisionsSection(_ o: CallOutcome, _ proj: Project?, _ ws: Workspace?) -> some View {
        let c = SettingsWindow.model.config
        let token = SettingsWindow.model.notionConnected
        let hasDB = token && proj != nil && !NotionTargets.decisionsDB(c, proj).isEmpty
        let reason = !token ? L("dec.noNotion") : proj == nil ? L("dec.noProject") : L("dec.noDB")
        let _ = links.n
        let decs = decisions(o)
        let by = decs.indices.map { $0 < o.decisionBy.count ? o.decisionBy[$0] : "" }   // theme pass stage 2: who decided
        let pending = decs.filter { page.notionURL("decisions", $0) == nil }
        let set: ([String], [String]) -> Void = { saveLists(o, decisions: $0, owners: $1, section: "decisions") }
        let root = cardRoot(proj, ws)
        PageCard(spacing: 2) {
            PageSectionHead(title: L("call.page.decisions"), count: decs.isEmpty ? "" : "\(decs.count)") {
                if hasDB && pending.count > 1 {
                    // PB-6 T9: decision pages deleted with the call ask "Send it again?" first
                    Button(L("dec.addAll", ["n": "\(pending.count)"])) {
                        CallWriteGate.manualExtras(file: file, system: .notion, origin: .window) { addDecisions(pending, proj, owners: o) }
                    }
                        .buttonStyle(.pnBar).disabled(!adding.isEmpty)
                }
            }
            if decs.isEmpty { PageEmpty(icon: "checkmark.seal", title: L("page.empty.decisions"), text: L("page.empty.decisions.body")) }
            if !hasDB && !decs.isEmpty {
                HStack(spacing: 6) {
                    Text(reason).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                    Button(L("common.openSettings")) { SettingsWindow.show(tab: "notion") }.buttonStyle(.link).font(PN.Font.caption)
                }
            }
            ForEach(Array(decs.enumerated()), id: \.offset) { i, d in
                let url = page.notionURL("decisions", d)
                let add = PageRowAction(title: L("dec.add"), icon: "checkmark.seal", enabled: hasDB && !adding.contains(d), note: reason,
                                        run: { _ in CallWriteGate.manualExtras(file: file, system: .notion, origin: .window) { addDecisions([d], proj, owners: o) } })
                EditableRow(text: d, copy: d,
                            menu: (url == nil ? [add] : []) + [saveCardAction("", d, root: root), .separator,
                                  PageRowAction(title: L("callEdit.delete"), destructive: true, run: { _ in
                                      var l = decs, b = by; if i < l.count { l.remove(at: i); b.remove(at: i) }; set(l, b) })],
                            hoverButton: url == nil ? add : nil,
                            onSave: { v in var l = decs; if i < l.count { l[i] = v }; set(l, by) },
                            leading: { PageIconTile(icon: "checkmark", color: PN.C.turn) },
                            trailing: {
                                if i < by.count, !by[i].isEmpty {
                                    Text(ownerName(by[i])).font(t.homeText(14)).foregroundStyle(PN.C.text2).lineLimit(1)
                                        .accessibilityLabel(L("page.owner.a11y", ["who": by[i]]))
                                }
                                if let url {
                                    if let u = URL(string: url), !url.isEmpty {
                                        Button(L("dec.inRegister")) { NSWorkspace.shared.open(u) }.buttonStyle(.link)
                                            .font(PN.Font.caption).foregroundStyle(PN.C.text3)
                                    } else {
                                        Text(L("dec.inRegister")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                                    }
                                } else if adding.contains(d) {
                                    PNSpinner(size: 16)
                                }
                            })
                if let s = supersede[d] { supersedeRow(d, s) }
            }
            AddRowField(placeholder: L("callEdit.addPh")) { set(decs + [$0], by + [""]) }
            Text(L("dec.footnote")).font(t.homeText(13)).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true).padding(.top, 12)
        }
        // 2026-11-05 (owner): every block is as wide as the header card
    }

    /// "Replaces <old, date>?": only this click marks the old decision Superseded and links the two.
    @ViewBuilder private func supersedeRow(_ d: String, _ s: [String: String]) -> some View {
        HStack(spacing: 8) {
            Text("⇄").foregroundStyle(PN.C.text3).accessibilityHidden(true)
            Text(L("dec.replaces", ["title": s["title"] ?? "", "date": s["date"] ?? ""])).font(t.homeText(14)).foregroundStyle(PN.C.text2)
                .fixedSize(horizontal: false, vertical: true)
            Button(L("dec.replaceYes")) { replace(d, s) }.buttonStyle(.pnRow).padding(.leading, 8)
            HomeLink(L("dec.replaceNo")) { supersede[d] = nil }
            Spacer()
        }
        .padding(.leading, 38).padding(.bottom, 12)
    }

    private func replace(_ d: String, _ s: [String: String]) {
        let c = SettingsWindow.model.config
        let p = PyTool.project(of: file).project
        guard let old = s["id"], let new = NotionCallLinks.pageId(file, "decisions", d), !new.isEmpty else { return }
        PyTool.run("decision_notion", ["--db", NotionTargets.decisionsDB(c, p), "--supersede", old, "--new", new], notion: true, needsAI: false) { r in
            EvidenceService.shared.superseded(file: file, old: old, new: new, notionResult: r)   // PB-52 S5: only after Notion said ok
            if (r["ok"] as? Bool) == true {
                supersede[d] = nil; note = L("dec.superseded", ["title": s["title"] ?? ""]); UsageLog.log("decision_superseded")
            } else { note = L("dec.failed", ["err": r["error"] as? String ?? ""]) }
        }
    }

    /// One at a time, so <stem>.notion.json is written by one process; "Add all" skips the supersede check.
    private func addDecisions(_ list: [String], _ proj: Project?, all: Bool? = nil, owners o: CallOutcome? = nil) {
        let all = all ?? (list.count > 1)     // 0.8.8.1: the last item of "Add all" ran the supersede check too
        guard let p = proj, let d = list.first else { return }
        adding.insert(d)
        note = L("dec.adding")
        let c = SettingsWindow.model.config
        let when = record.map { DateFormatter.localizedString(from: $0.start, dateStyle: .medium, timeStyle: .short) } ?? ""
        var args = ["--db", NotionTargets.decisionsDB(c, p), "--title", d, "--call-file", file, "--call", Self.title(file) + ", " + when]
        if let u = record?.notionURL, !u.isEmpty { args += ["--source", u] }
        if let o, let i = o.decisions.firstIndex(of: d), i < o.decisionBy.count, !o.decisionBy[i].isEmpty {
            args += ["--stated-by", o.decisionBy[i]]       // theme pass stage 2: who decided becomes Stated by
        }
        if all { args.append("--no-supersede-check") }
        PyTool.run("decision_notion", args + NotionTargets.projectArgs(c, p, kind: "decisions"), notion: true) { r in
            adding.remove(d)
            if (r["ok"] as? Bool) == true {
                note = ""
                if (r["existing"] as? Bool) != true { UsageLog.log("decision_added") }
                if let s = r["supersede"] as? [String: Any], let id = s["id"] as? String {
                    supersede[d] = ["id": id, "title": (s["title"] as? String) ?? "", "date": (s["date"] as? String) ?? ""]
                }
                links.bump()
            } else {
                note = L("dec.failed", ["err": r["error"] as? String ?? ""])
            }
            if list.count > 1 { addDecisions(Array(list.dropFirst()), proj, all: all, owners: o) }
        }
    }

    /// 0.25 (R2 tail, board CT row 4): asks in a sheet in the style first; addRiskNow writes it.
    private func addRisk(_ text: String, _ proj: Project?) {
        guard proj != nil else { return }
        riskAsk = RiskAsk(text: text)
    }

    private func addRiskNow(_ text: String, _ proj: Project?) {
        guard let p = proj else { return }
        let when = record.map { DateFormatter.localizedString(from: $0.start, dateStyle: .medium, timeStyle: .short) } ?? ""
        note = L("risk.adding")
        let c = SettingsWindow.model.config
        PyTool.run("risk_notion", ["--db", NotionTargets.risksDB(c, p), "--title", text, "--call", Self.title(file) + ", " + when, "--call-file", file]
                   + NotionTargets.projectArgs(c, p, risks: true), notion: true) { r in
            if (r["ok"] as? Bool) == true { added[text] = (r["url"] as? String) ?? ""; note = ""; UsageLog.log("risk_added") } else { note = L("risk.failed", ["err": r["error"] as? String ?? ""]) }
        }
    }
}

/// 0.8.7 (E3): an agenda item's state on the call page: discussed (green), raised (orange), not raised (grey).
/// 0.13.0 (B8 part 2, step 1): one line under the title with the call's consent record (CallConsent, from the tips
/// files). Local only.
struct CallConsentLine: View {
    let file: String
    @State private var state = CallConsent.State()

    private func time(_ d: Date?) -> String { d.map { CallPageView.fmt("jmm").string(from: $0) } ?? "" }

    private var text: String {
        switch state.mode {
        case .said where state.posted != nil, .posted where state.said != nil:
            return L("consent.page.saidPosted", ["said": time(state.said), "posted": time(state.posted)])
        case .said: return L("consent.page.said", ["time": time(state.at)])
        case .posted: return L("consent.page.posted", ["time": time(state.at)])
        case .none: return L("consent.page.none")
        case .unknown: return L("consent.page.unknown")
        }
    }

    /// 0.25 (R2, board SL): the value of the Consent line, without the "Consent:" of the older caption.
    private var value: String {
        switch state.mode {
        case .said where state.posted != nil, .posted where state.said != nil:
            return L("consent.line.saidPosted", ["said": time(state.said), "posted": time(state.posted)])
        case .said: return L("consent.line.said", ["time": time(state.at)])
        case .posted: return L("consent.line.posted", ["time": time(state.at)])
        case .none: return L("consent.line.none")
        case .unknown: return L("consent.line.unknown")
        }
    }

    var body: some View {
        let ok = state.mode == .said || state.mode == .posted
        PageStatusLine(key: L("consent.line.key"), kind: ok ? .ready : .neutral, value: value)
            .task(id: file) {
                let path = file
                let loaded = await Task.detached(priority: .utility) { CallConsent.read(transcript: path) }.value
                state = loaded
            }
    }
}

struct AgendaChip: View {
    let state: String
    let next: () -> Void
    // 0.25 (R2, board CT row 1): the state as the boards' tag: Discussed (ready), Raised (not ready), Not raised (grey)
    var body: some View {
        let kind: HomeTag = state == "done" ? .ready : (state == "now" || state == "raised") ? .notReady : .neutral
        Button(action: next) {
            HomeTagView(kind: kind, text: L(state == "done" ? "call.page.discussed" : (state == "now" || state == "raised") ? "call.page.raised" : state == "skip" ? "call.page.skipped" : "call.page.notRaised"))
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .help(L("callEdit.agendaChip.help"))
        .accessibilityHint(L("callEdit.agendaChip.help"))
    }
}

// MARK: - Transcript

/// The transcript of a call, opened at a moment ("Jump to 12:34" from the call memory). 0.26.2: after the call the
/// speakers can be fixed here (names, merges, a line said by someone else), through src/fromfile.py edit.
@MainActor
enum TranscriptWindow {
    static func show(file: String, at: String? = nil) { HomeNav.shared.open(.transcript(file, at)) }
}

struct TranscriptView: View {
    let file: String
    let at: String?
    /// PB-122-int-G (BUG H): bumped by the call page when the server copy of the call landed; the transcript reads again.
    var reloadToken = 0
    /// Daybook's page of a past call: the conversation next to the notes, with the player it moves together with.
    var day: DayCallPlayer? = nil
    @State var loadedOnce = false        // PB-122-int-G: nothing is built before the first read answers
    @State var q = ""
    @State var who: String? = nil       // 2026-11-05 (redesign): one speaker only (a line key, see key(_:))
    @State var sp = CallSpeakers()       // 0.26.2 (speakers on the call page): lines with their speakers
    @State var busy = false
    @State private var failed: String? = nil
    @State private var renaming: String? = nil   // the speaker being named by hand
    @State private var saidBy: String? = nil     // the line (hh:mm:ss) being given to someone typed by hand
    @State private var typed = ""
    @State private var notesWritten: Date? = nil
    @State private var nothingReason: String? = nil
    @State private var tailFinishing = false          // PB-262: Finishing transcript
    @Environment(\.pnTheme) var t

    var lines: [CallSpeakers.Line] { sp.lines }

    private var target: Int? {
        guard let at = at else { return nil }
        return lines.first { $0.t >= at }?.id ?? lines.last?.id
    }

    /// 0.26.2: speakers are fixed only after the call (while it records, the recorder owns speakers.json).
    private var live: Bool { CallEngine.shared.isRunning && CallEngine.shared.lastFile == file }
    var canEdit: Bool { sp.editable && !live }

    /// The people of the project the call belongs to (the Rename and "Said by" lists).
    private var team: [String] {
        (PyTool.project(of: file).project?.people.map(\.name) ?? []).filter { !$0.isEmpty }
    }

    /// A speaker of the call ("sid:S2") or an untagged label ("label:Me").
    func key(_ l: CallSpeakers.Line) -> String { sp.owner(l).map { "sid:" + $0 } ?? "label:" + l.label }
    func name(_ key: String) -> String {
        if key.hasPrefix("sid:") { let s = String(key.dropFirst(4)); return sp.speaker(s)?.display ?? "Speaker " + String(s.dropFirst()) }
        return String(key.dropFirst(6))
    }

    /// The speakers with the most lines first (at most 6 chips).
    var speakers: [String] {
        var n: [String: Int] = [:]
        for l in lines { n[key(l), default: 0] += 1 }
        return n.sorted { $0.value != $1.value ? $0.value > $1.value : name($0.key) < name($1.key) }.prefix(6).map(\.key)
    }

    /// Lines in a row from the same speaker are one turn: the name and the time once.
    var turns: [[CallSpeakers.Line]] {
        let shown = lines.filter { l in
            (who == nil || key(l) == who) && (q.isEmpty || l.text.localizedCaseInsensitiveContains(q) || sp.display(l).localizedCaseInsensitiveContains(q))
        }
        var out: [[CallSpeakers.Line]] = []
        for l in shown {
            if let last = out.last?.last, key(last) == key(l), last.id + 1 == l.id { out[out.count - 1].append(l) } else { out.append([l]) }
        }
        return out
    }

    var body: some View {
        Group {
        Group {
        if let day { dayTalk(day) } else {       // Daybook/DayCallPage.swift
        VStack(spacing: 0) {
            // 0.25 (R2, board CT row 6): find, the speaker chips in the field look, Show in Finder; a rule under it
            HStack(spacing: 10) {
                TextField("", text: $q, prompt: Text(L("transcript.find"))).labelsHidden().pageField(32)
                    .frame(maxWidth: 300)
                if speakers.count > 1 {
                    ScrollView(.horizontal, showsIndicators: false) {
                        HStack(spacing: 6) {
                            chip(L("transcript.everyone"), on: who == nil) { who = nil }
                            ForEach(speakers, id: \.self) { k in
                                chip(name(k), on: who == k) { who = who == k ? nil : k }
                                    .contextMenu { if canEdit, k.hasPrefix("sid:") { speakerMenu(String(k.dropFirst(4))) } }
                            }
                        }
                    }
                    .padding(.leading, 6)
                }
                Spacer(minLength: 0)
                if busy { PNSpinner(size: 16) }
                Button(L("home.recent.finder")) { NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: file)]) }.buttonStyle(.pnBar)
            }
            .padding(.horizontal, PageMetrics.side).padding(.vertical, 16)
            .overlay(alignment: .bottom) { Rectangle().fill(PN.C.rule).frame(height: 1) }
            notes
            if lines.isEmpty {
                // PB-122-int-G (BUG H): no lines (a wiped M2 call, or none recorded): plain content, no scroll view built over it
                if loadedOnce { emptyState }
                Spacer(minLength: 0)
            } else {
            ScrollViewReader { proxy in
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 0) {
                        ForEach(turns, id: \.first!.id) { turn in
                            let first = turn[0]
                            let me = sp.isMe(first)
                            HStack(alignment: .top, spacing: 14) {
                                Text(first.t).font(t.homeMono(12)).monospacedDigit().foregroundStyle(PN.C.text3)
                                    .frame(width: 62, alignment: .leading).padding(.top, 2)
                                VStack(alignment: .leading, spacing: 4) {
                                    turnName(first, me: me)
                                    ForEach(turn) { l in
                                        let hit = l.id == target
                                        Text(l.text).font(t.homeText(16)).lineSpacing(2).foregroundStyle(PN.C.text).textSelection(.enabled)
                                            .fixedSize(horizontal: false, vertical: true)
                                            .padding(.horizontal, hit ? 8 : 0).padding(.vertical, hit ? 2 : 0)
                                            .background(hit ? PN.C.surface2 : .clear)
                                            .overlay(alignment: .leading) { if hit { Rectangle().fill(PN.C.accent).frame(width: 3) } }
                                            .contextMenu { lineMenu(l) }
                                            .id(l.id)
                                    }
                                }
                                .frame(maxWidth: .infinity, alignment: .leading)
                            }
                            .padding(.horizontal, PageMetrics.side).padding(.vertical, 10)
                            .background(me ? PN.C.surface2 : Color.clear)
                        }
                    }
                    .padding(.vertical, 6)
                }
                .onAppear {
                    if let t = target { DispatchQueue.main.async { proxy.scrollTo(t, anchor: .center) } }
                }
            }
            }
        }
        }
        }
        .onAppear { load() }
        .onChange(of: reloadToken) { load() }
        .background(PN.C.bg)
        .alert(L("transcript.spk.renameTitle"), isPresented: Binding(get: { renaming != nil }, set: { if !$0 { renaming = nil } })) {
            TextField(L("transcript.spk.name"), text: $typed)
            Button(L("common.ok")) { if let s = renaming, let e = sp.plan(rename: s, to: typed) { apply(e) }; renaming = nil }
            Button(L("common.cancel"), role: .cancel) { renaming = nil }
        }
        .alert(L("transcript.spk.saidByTitle"), isPresented: Binding(get: { saidBy != nil }, set: { if !$0 { saidBy = nil } })) {
            TextField(L("transcript.spk.name"), text: $typed)
            Button(L("common.ok")) { if let l = saidBy, let e = sp.plan(line: l, to: typed) { apply(e) }; saidBy = nil }
            Button(L("common.cancel"), role: .cancel) { saidBy = nil }
        }
    }
        .trackScreen("call_page", sub: "transcript", o: CallSyncService.shared.callOrg(of: file))
        .onReceive(NotificationCenter.default.publisher(for: NotesRewrite.finished)) { n in if (n.object as? String) == file { load() } }
        // PB-262: the call's tail is transcribed: the rest of the lines, and the Finishing note goes
        .onReceive(NotificationCenter.default.publisher(for: CallEngine.callEnded)) { n in if (n.userInfo?["file"] as? String) == file { load() } }
    }

    // MARK: speakers (0.26.2)

    /// The speaker's name over a turn: a menu when the speakers can be fixed.
    @ViewBuilder func turnName(_ l: CallSpeakers.Line, me: Bool) -> some View {
        let label = sp.display(l)
        let text = Text(t.caps ? label.uppercased() : label).font(t.homeMono(12, .semibold)).foregroundStyle(me ? PN.C.text : PN.C.text2)
        if canEdit, let s = sp.owner(l) {
            Menu { speakerMenu(s) } label: { text }
                .menuStyle(.borderlessButton).menuIndicator(.visible).fixedSize()
                .help(L("transcript.spk.menuHelp"))
        } else {
            text
        }
    }

    /// Rename (voice suggestions, the project's people, a typed name), Same person as, Remember this voice, Team / Client.
    @ViewBuilder func speakerMenu(_ sid: String) -> some View {
        if let s = sp.speaker(sid) {
            let taken = Set(sp.speakers.compactMap { $0.name?.lowercased() })
            Section(L("transcript.spk.rename")) {
                ForEach(s.suggestions.filter { $0.lowercased() != s.name?.lowercased() }, id: \.self) { n in
                    Button(L("transcript.spk.soundsLike", ["name": n])) { if let e = sp.plan(rename: sid, to: n) { apply(e) } }
                }
                ForEach(team.filter { n in !s.suggestions.contains(n) && n.lowercased() != s.name?.lowercased() }, id: \.self) { n in
                    // a name another speaker has is the same person: a merge (CallSpeakers.plan)
                    Button(taken.contains(n.lowercased()) ? L("transcript.spk.sameAs", ["name": n]) : n) { if let e = sp.plan(rename: sid, to: n) { apply(e) } }
                }
                Button(L("transcript.spk.typeName")) { typed = s.name ?? ""; renaming = sid }
            }
            let others = sp.speakers.filter { $0.id != sid }
            if !others.isEmpty {
                AppSubMenu(L("tr.samePerson")) {
                    ForEach(others) { o in Button(o.display) { apply(.merge(sid, into: o.id)) } }
                }
            }
            Divider()
            if sp.voices {
                Toggle(L("tr.remember"), isOn: Binding(get: { s.remember }, set: { apply(.remember(sid, $0)) }))
                    .disabled(s.name == nil)
            } else {
                Button(L("transcript.spk.noVoicesShort")) {}.disabled(true)
            }
            AppSubMenu(L("transcript.spk.side")) {
                Toggle(L("transcript.spk.team"), isOn: Binding(get: { s.side == "team" }, set: { if $0 { apply(.side(sid, "team")) } }))
                Toggle(L("transcript.spk.client"), isOn: Binding(get: { s.side == "client" }, set: { if $0 { apply(.side(sid, "client")) } }))
            }
        }
    }

    /// A line: "Said by..." (another speaker of the call, the project's people, a typed name) and Copy.
    @ViewBuilder func lineMenu(_ l: CallSpeakers.Line) -> some View {
        if canEdit {
            let cur = sp.owner(l)
            AppSubMenu(L("transcript.spk.saidBy")) {
                ForEach(sp.speakers.filter { $0.id != cur }) { s in Button(s.display) { apply(.lineTo(l.t, sid: s.id)) } }
                let named = Set(sp.speakers.compactMap { $0.name?.lowercased() })
                let people = team.filter { !named.contains($0.lowercased()) }
                if !people.isEmpty {
                    Divider()
                    ForEach(people, id: \.self) { n in Button(n) { if let e = sp.plan(line: l.t, to: n) { apply(e) } } }
                }
                Divider()
                Button(L("transcript.spk.someoneElse")) { typed = ""; saidBy = l.t }
            }
        }
        Button(L("reg.copy")) { NSPasteboard.general.clearContents(); NSPasteboard.general.setString(l.text, forType: .string) }
    }

    /// Under the header: why the speakers cannot be fixed now, what this call cannot remember, notes out of date.
    @ViewBuilder var notes: some View {
        let items: [String] = {
            var out: [String] = []
            if tailFinishing { out.append(L("cp.tailFinishing")) }      // PB-262
            if let f = failed { out.append(L("transcript.spk.failed", ["error": f])) }
            if live && sp.editable { out.append(L("transcript.spk.live")) }
            if canEdit {
                if !sp.voices && day == nil { out.append(L("transcript.spk.noVoices")) }
            }
            return out
        }()
        let stale = canEdit && CallSpeakers.notesStale(editedAt: sp.editedAt, notesWritten: notesWritten)
        if !items.isEmpty || (stale && day == nil) {
            VStack(alignment: .leading, spacing: 4) {
                ForEach(items, id: \.self) { s in
                    Text(s).font(t.homeText(13)).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true)
                }
                if stale && day == nil { NotesStaleBar(file: file) }      // 0.26.2 (B3): Rewrite notes
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, day == nil ? PageMetrics.side : 13).padding(.vertical, 10)
            .background(PN.C.surface2)
            .overlay(alignment: .bottom) { Rectangle().fill(PN.C.rule).frame(height: 1) }
        }
    }

    /// 0.24.1 (F6): a call with no line says "Nothing was recorded" and why.
    @ViewBuilder var emptyState: some View {
        if let why = nothingReason {
            VStack(alignment: .leading, spacing: 4) {
                Text(L("transcript.nothing.title")).font(PN.Font.body.weight(.semibold)).foregroundStyle(PN.C.text)
                Text(L("transcript.nothing.\(why)")).font(PN.Font.caption).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true)
            }.padding(PageMetrics.side)
        } else {
            Text(L("transcript.empty")).font(t.homeText(15)).foregroundStyle(PN.C.text3).padding(PageMetrics.side)
        }
    }

    private func load() {
        let path = file
        let root = CallEngine.shared.appRoot
        if day != nil, !loadedOnce, let known = DayCallPlayer.known(path) { sp = known; loadedOnce = true }     // on screen with the first frame
        BackgroundIO.workQueue.async {
            let finishing = CallTail.finishing(appRoot: root, file: path)      // PB-262: the tail still runs
            let md = (try? String(contentsOfFile: path, encoding: .utf8)) ?? ""
            func json(_ suffix: String) -> [String: Any]? {
                FileManager.default.contents(atPath: CallLayout.sidecar(of: path, suffix))
                    .flatMap { (try? JSONSerialization.jsonObject(with: $0)) as? [String: Any] }
            }
            let parsed = CallSpeakers.parse(md: md, snapshot: json(".speakers.json"), voicesFile: json(".voices.json"), me: PyTool.meLabel)
            let written = (try? FileManager.default.attributesOfItem(atPath: CallNotes.path(path)))?[.modificationDate] as? Date
            let reason = parsed.lines.isEmpty ? NothingRecordedNote.reason(path) : nil
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    sp = parsed
                    loadedOnce = true
                    if day != nil { DayCallPlayer.keep(parsed, path) }
                    notesWritten = written
                    nothingReason = reason
                    tailFinishing = finishing
                    if let w = who, !lines.contains(where: { key($0) == w }) { who = nil }   // a merged speaker's chip is gone
                }
            }
        }
    }

    /// One change through src/fromfile.py edit (the same names logic as Transcribe), then the page reads it back.
    private func apply(_ e: CallSpeakers.Edit) {
        guard canEdit, !busy else { return }
        let c = AppConfigStore.shared.config
        let root = CallEngine.shared.appRoot
        let pw = PyTool.project(of: file)
        let args = [(root as NSString).appendingPathComponent("src/fromfile.py"), "edit", "--md", file,
                    "--project", pw.project?.slug ?? "", "--workspace", pw.project?.workspace ?? pw.workspace?.name ?? ""] + e.args
        busy = true; failed = nil
        let p = Process()
        p.executableURL = URL(fileURLWithPath: c.engine.python)
        p.arguments = args
        p.currentDirectoryURL = URL(fileURLWithPath: (root as NSString).appendingPathComponent("src"))
        var env = ProcessInfo.processInfo.environment
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        p.environment = env
        let out = Pipe(), err = Pipe()
        p.standardOutput = out; p.standardError = err
        p.terminationHandler = { proc in
            let text = String(data: out.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8) ?? ""
            let tail = String(data: err.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8) ?? ""
            let last = text.split(separator: "\n").last(where: { $0.hasPrefix("{") }).map(String.init) ?? ""
            let obj = (try? JSONSerialization.jsonObject(with: Data(last.utf8))) as? [String: Any]
            let ok = proc.terminationStatus == 0 && (obj?["ok"] as? Bool) == true
            let why = ok ? nil : (tail.split(separator: "\n").last.map(String.init) ?? "exit \(proc.terminationStatus)")
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    busy = false
                    if let w = why { failed = w; AppLog.app("transcript: speakers edit failed (\(w))") }
                    load()
                }
            }
        }
        do { try p.run() } catch { busy = false; failed = error.localizedDescription }
    }

    private func chip(_ label: String, on: Bool, _ tap: @escaping () -> Void) -> some View {
        let fill: Color = on ? (t.hlBg.map { Color(pnHex: $0) } ?? PN.C.text) : .clear
        let ink: Color = on ? (t.hlBg != nil ? Color(pnHex: t.hlFg) : PN.C.bg) : PN.C.text2
        let shape = PNRoundRect(radius: t.corner(6, .chip))
        return Button(action: tap) {
            Text(t.caps ? label.uppercased() : label).font(t.homeMono(12, .semibold)).lineLimit(1)
                .foregroundStyle(ink)
                .padding(.horizontal, 10).frame(height: 28)
                .background(fill, in: shape)
                .overlay(shape.strokeBorder(on ? fill : PN.C.field, lineWidth: 1.5))
                .contentShape(shape)
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(on ? .isSelected : [])
    }
}

// MARK: - Follow-up email

/// Idea 04 (rules/followup.yaml): a draft in the call's output language to edit, Copy or Open in Mail. Nothing is sent.
/// 0.8.7 (A3): the follow-up email is the call page's right panel, not a window.
@MainActor
enum FollowUpWindow {
    static func show(file: String) {
        guard SignInGate.pass("follow-up", again: { show(file: file) }) else { return }      // PB-443
        guard ModuleGate.allow("followup") else { return }          // 0.18.0 (B3)
        HomeNav.shared.open(.call(file))
        HomeNav.shared.followUp = file
    }

    static func language(of file: String) -> String {
        let text = (try? String(contentsOfFile: file, encoding: .utf8)) ?? ""
        return CallLanguage.outputLanguage(transcript: file, text: text)
    }
}

struct FollowUpView: View {
    let file: String
    /// 0.25 (R2, board CT row 5): the Follow-up tab of the call page, in the boards' look.
    var page = false
    /// Daybook: who gets it ("Emily Clark"), who gets a copy, and what the draft was written from (a hint).
    var to = "", copyTo = "", from = ""
    @ObservedObject var model: FollowUpModel
    @State private var instruction = ""
    @State private var offeredLanguage: String?
    @State private var showLanguageOffer = false
    @State private var confirmRewrite = false
    @State private var lessons = 0
    @Environment(\.pnTheme) private var t
    @Environment(\.pageDay) private var day

    init(file: String, page: Bool = false, to: String = "", copyTo: String = "", from: String = "") {
        self.file = file; self.page = page; self.to = to; self.copyTo = copyTo; self.from = from; self.model = FollowUpModel.of(file)
    }

    var body: some View {
        Group {
            if day != nil { dayBody } else if page { pageBody } else { panelBody }
        }
        .onAppear {
            BackgroundIO.workQueue.async {
                let count = Learning.standing(EditLog.all(), kinds: ["followup_instruction", "followup_edit"]).count
                DispatchQueue.main.async { MainActor.assumeIsolated { lessons = count } }
            }
            guard !model.busy, !model.hasDraft else { return }
            if let language = model.languageOffer {
                offeredLanguage = language
                showLanguageOffer = true
            } else if model.error.isEmpty {
                model.write()
            }
        }
        .alert(L("followup.languageOffer", ["lang": offeredLanguage.map { code in
            Locale(identifier: L10n.lang).localizedString(forLanguageCode: code) ?? code
        } ?? ""]), isPresented: $showLanguageOffer) {
            Button(L("followup.useClientLanguage")) { model.answerLanguageOffer(offeredLanguage) }
            Button(L("followup.keepOutputLanguage"), role: .cancel) { model.answerLanguageOffer(nil) }
        }
        .confirmationDialog(L("followup.confirmRewrite"), isPresented: $confirmRewrite, titleVisibility: .visible) {
            Button(L("followup.again"), role: .destructive) { model.write(replacingDraft: true) }
            Button(L("common.cancel"), role: .cancel) {}
        }
        .onDisappear { model.logHandEdits() }
    }

    /// Daybook's page of a past call: who it goes to, the letter, what to change and one main button.
    private var dayBody: some View {
        VStack(alignment: .leading, spacing: 8) {
            if model.busy {
                HStack(spacing: 8) { PNSpinner(size: 16); Text(L("followup.writing")).font(t.homeText(14)).foregroundStyle(PN.C.text2) }
            }
            if !model.error.isEmpty { Text(model.error).font(t.homeText(14)).foregroundStyle(PN.C.recText).fixedSize(horizontal: false, vertical: true) }
            if EngineGate.isSentence(model.error) { InstallComponentsButton() }      // PB-430
            if AIGate.isSentence(model.error) { OpenAISettingsButton() }      // PB-430 (part 2)
            if !model.body.isEmpty || !model.subject.isEmpty {
                if !to.isEmpty { dayLine(L("followup.to")) { Text(to).lineLimit(1).frame(maxWidth: .infinity, alignment: .leading) }.help(copyTo) }
                dayLine(L("followup.subject")) {
                    TextField("", text: $model.subject).labelsHidden().textFieldStyle(.plain).disabled(model.busy).accessibilityLabel(L("followup.subject"))
                }
                TextEditor(text: $model.body).font(t.homeText(15)).lineSpacing(3).foregroundStyle(PN.C.text).disabled(model.busy)
                    .scrollContentBackground(.hidden).padding(.horizontal, 9).padding(.vertical, 11).frame(minHeight: 280)
                    .background(PN.C.surface2, in: RoundedRectangle(cornerRadius: t.radiusField))
                    .help(L("followup.note")).accessibilityLabel(L("followup.tabTitle"))
                HStack(spacing: 8) {
                    TextField("", text: $instruction, prompt: Text("")).labelsHidden().modifier(DaySetEmptyHint(text: L("after.instruct"), empty: instruction.isEmpty, side: .leading)).dayField()
                        .onSubmit { model.revise(instruction); instruction = "" }.accessibilityLabel(L("after.instruct"))
                        .help(lessons > 0 ? L("followup.uses", ["n": "\(lessons)"]) : "")
                    Button(L("after.rewrite")) { model.revise(instruction); instruction = "" }.buttonStyle(.pnBar)
                        .disabled(instruction.trimmingCharacters(in: .whitespaces).isEmpty || model.busy)
                }
                DayActionsRow(spacing: 8, top: 4) {
                    Button(L("followup.copyFollowUp")) { model.copy() }.buttonStyle(PNSolidButtonStyle(height: 40)).disabled(model.body.isEmpty)
                        .help(L("after.neverSends"))
                    Button(L("after.openMail")) { model.openMail() }.buttonStyle(.pnBar).disabled(model.body.isEmpty).help(L("after.neverSends"))
                    HomeLink(L("followup.again")) { confirmRewrite = true }.disabled(model.busy).padding(.horizontal, 6).frame(height: 40).help(from)
                }
            }
        }
    }

    private func dayLine<V: View>(_ name: String, @ViewBuilder _ value: () -> V) -> some View {
        HStack(spacing: 10) {
            Text(name).font(t.homeText(14)).foregroundStyle(PN.C.text2).lineLimit(1).fixedSize()
            value().font(t.homeText(15)).foregroundStyle(PN.C.text)
        }
        .padding(.horizontal, 14).frame(height: 40).background(PN.C.surface2, in: RoundedRectangle(cornerRadius: t.radiusField))
    }

    private var pageBody: some View {
        VStack(alignment: .leading, spacing: 10) {
            PageSectionHead(title: L("followup.tabTitle")) {
                if lessons > 0 { Text(L("followup.uses", ["n": "\(lessons)"])).font(t.homeText(13)).foregroundStyle(PN.C.text3) }
            }
            Text(L("followup.note")).font(t.homeText(14)).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
            if model.busy {
                HStack(spacing: 8) { PNSpinner(size: 16); Text(L("followup.writing")).font(t.homeText(14)).foregroundStyle(PN.C.text2) }
            }
            if !model.error.isEmpty { Text(model.error).font(t.homeText(13)).foregroundStyle(PN.C.recText) }
            if EngineGate.isSentence(model.error) { InstallComponentsButton() }      // PB-430
            if AIGate.isSentence(model.error) { OpenAISettingsButton() }      // PB-430 (part 2)
            if !model.body.isEmpty || !model.subject.isEmpty {
                Text(t.caps ? L("followup.subject").uppercased() : L("followup.subject"))
                    .font(t.homeMono(11, t.labelWeight)).tracking(t.style == .classic ? 0 : t.lblTrack * 11).foregroundStyle(PN.C.text3)
                    .padding(.top, 4)
                TextField("", text: $model.subject).labelsHidden().pageField(36).disabled(model.busy)
                TextEditor(text: $model.body).font(t.homeText(15)).lineSpacing(3).disabled(model.busy)
                    .scrollContentBackground(.hidden)
                    .padding(.horizontal, 12).padding(.vertical, 10)
                    .frame(minHeight: 280)
                    .background(PN.C.surface)
                    .overlay(PNRoundRect(radius: t.corner(6, .field)).strokeBorder(PN.C.field, lineWidth: 1.5))
                HStack(spacing: 8) {
                    TextField("", text: $instruction, prompt: Text(L("after.instruct"))).pageField(32)
                        .onSubmit { model.revise(instruction); instruction = "" }
                    Button(L("after.rewrite")) { model.revise(instruction); instruction = "" }.buttonStyle(.pnBar)
                        .disabled(instruction.trimmingCharacters(in: .whitespaces).isEmpty || model.busy)
                }
                HStack(spacing: 10) {
                    Button(L(page ? "followup.copyFollowUp" : "after.copy")) { model.copy() }.buttonStyle(.pnPrimary).disabled(model.body.isEmpty).fixedSize()
                    Button(L("after.openMail")) { model.openMail() }.buttonStyle(.pnBar).disabled(model.body.isEmpty).fixedSize()
                    Text(L("after.neverSends")).font(t.homeText(13)).foregroundStyle(PN.C.text3).padding(.leading, 6)
                    Spacer()
                    HomeLink(L("followup.again")) { confirmRewrite = true }.disabled(model.busy).fixedSize()
                }
                .padding(.top, 4)
            }
        }
    }

    private var panelBody: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(L("followup.note")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
            if model.busy {
                HStack(spacing: 8) { PNSpinner(size: 16); Text(L("followup.writing")).foregroundStyle(PN.C.text2) }
            }
            if !model.error.isEmpty { Text(model.error).font(PN.Font.caption).foregroundStyle(PN.C.danger) }
            if EngineGate.isSentence(model.error) { InstallComponentsButton() }      // PB-430
            if AIGate.isSentence(model.error) { OpenAISettingsButton() }      // PB-430 (part 2)
            if lessons > 0 && model.body.isEmpty { Text(L("after.lessons", ["n": "\(lessons)"])).font(PN.Font.caption).foregroundStyle(PN.C.text3) }
            if !model.body.isEmpty || !model.subject.isEmpty {
                Text(L("followup.subject")).font(PN.Font.caption.weight(.semibold)).foregroundStyle(PN.C.text3)
                TextField("", text: $model.subject).textFieldStyle(.roundedBorder).labelsHidden().disabled(model.busy)
                TextEditor(text: $model.body).font(PN.Font.body).frame(minHeight: 260).disabled(model.busy)
                    .overlay(RoundedRectangle(cornerRadius: PN.Radius.s).stroke(PN.C.text3.opacity(0.3)))
                HStack(spacing: 8) {
                    TextField("", text: $instruction, prompt: Text(L("after.instruct"))).textFieldStyle(.roundedBorder)
                        .onSubmit { model.revise(instruction); instruction = "" }
                    Button(L("after.rewrite")) { model.revise(instruction); instruction = "" }.buttonStyle(.pnSecondary)
                        .disabled(instruction.trimmingCharacters(in: .whitespaces).isEmpty || model.busy)
                }
                // 0.8.7.1: in the 380 pt panel the caption squeezed the buttons ("Write ag...", "Open in Mail" on two lines)
                HStack(spacing: 8) {
                    Button(L("after.copy")) { model.copy() }.buttonStyle(.pnPrimary).disabled(model.body.isEmpty).fixedSize()
                    Button(L("after.openMail")) { model.openMail() }.buttonStyle(.pnSecondary).disabled(model.body.isEmpty).fixedSize()
                    Spacer()
                    Button(L("followup.again")) { confirmRewrite = true }.buttonStyle(.pnTertiary).disabled(model.busy).fixedSize()
                }
                Text(L("after.neverSends")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
            }
        }
        .padding(20)
        .background(PN.C.bg)
    }
}

// MARK: - Call page building blocks (2026-11-05 redesign, in the style of Home)
// 0.25 (R2): on the call pages (environment pageFlat) a block is a flat section by the boards CP, CT, UT, SL: no card,
// a heavy rule over its name, rows split by thin rules. Elsewhere (Meeting Sheet, prep windows) the cards stay as they were.

enum PageStyle { static let radius: CGFloat = 16 }

private struct PageFlatKey: EnvironmentKey { static let defaultValue = false }
extension EnvironmentValues {
    /// 0.25 (R2): the call pages draw their blocks flat (boards CP, CT, UP, UT, SL).
    var pageFlat: Bool { get { self[PageFlatKey.self] } set { self[PageFlatKey.self] = newValue } }
}

/// A white block on the grey page, like Home's cards. `tint`: a soft accent wash and border (For the next call).
/// 0.25 (R2): flat on the call pages; a tinted one is the surface2 block with a 3 pt line on top.
struct PageCard<Content: View>: View {
    var spacing: CGFloat = 10
    var tint: Color? = nil
    @ViewBuilder var content: () -> Content
    @Environment(\.pageFlat) private var flat
    var body: some View {
        if flat {
            if tint != nil {
                VStack(alignment: .leading, spacing: spacing) { content() }.pageTint()
            } else {
                VStack(alignment: .leading, spacing: spacing) { content() }
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
        } else {
            VStack(alignment: .leading, spacing: spacing) { content() }
                .padding(.horizontal, 24).padding(.vertical, 22)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background {
                    ZStack {
                        RoundedRectangle(cornerRadius: PageStyle.radius).fill(PN.C.surface)
                        if let tint { RoundedRectangle(cornerRadius: PageStyle.radius).fill(tint.opacity(0.06)) }
                    }
                }
                .overlay { if let tint { RoundedRectangle(cornerRadius: PageStyle.radius).stroke(tint.opacity(0.22)) } }
        }
    }
}

/// The small uppercase label of a block, with an optional note or action on the right.
/// 0.25 (R2): on the call pages the head of a section (heavy rule, the style's section face).
struct PageLabel<Trailing: View>: View {
    let text: String
    var color: Color = PN.C.text3
    @ViewBuilder var trailing: () -> Trailing
    @Environment(\.pageFlat) private var flat
    var body: some View {
        if flat {
            PageSectionHead(title: text, trailing: trailing)
        } else {
            HStack(alignment: .firstTextBaseline) {
                Text(text.uppercased()).pnLabel().kerning(0.4).foregroundStyle(color)
                Spacer(minLength: 8)
                trailing()
            }
        }
    }
}

extension PageLabel where Trailing == EmptyView {
    init(text: String, color: Color = PN.C.text3) { self.init(text: text, color: color, trailing: { EmptyView() }) }
}

struct PagePill: View {
    let text: String
    let color: Color
    @Environment(\.pageFlat) private var flat
    var body: some View {
        if flat {
            HomeField(text: text, height: 28)
        } else {
            Text(text).font(PN.sys(12, .semibold)).foregroundStyle(color).lineLimit(1)
                .padding(.horizontal, 8).padding(.vertical, 2)
                .background(color.opacity(0.12), in: RoundedRectangle(cornerRadius: PN.r(6)))
        }
    }
}

/// Initials in a circle, for the person a task is on. 0.25 (R2): on the call pages a 24 pt tile (square in Roadbook).
struct PageAvatar: View {
    let name: String
    @Environment(\.pageFlat) private var flat
    @Environment(\.pnTheme) private var t
    var body: some View {
        let parts = name.split(whereSeparator: { $0 == " " || $0 == "." }).prefix(2)
        let ini = parts.compactMap { $0.first.map(String.init) }.joined().uppercased()
        if flat {
            Text(ini.isEmpty ? "?" : ini).font(t.homeMono(10, .semibold)).foregroundStyle(PN.C.text)
                .frame(width: 24, height: 24)
                .background(PN.C.surface2, in: RoundedRectangle(cornerRadius: t.statusSquare ? 0 : 12))
                .overlay(RoundedRectangle(cornerRadius: t.statusSquare ? 0 : 12).strokeBorder(PN.C.rule, lineWidth: 1))
                .accessibilityHidden(true)
        } else {
            Text(ini.isEmpty ? "?" : ini).font(PN.sys(10, .bold)).foregroundStyle(PN.C.answer)
                .frame(width: 22, height: 22).background(Circle().fill(PN.C.accent.opacity(0.13)))
                .accessibilityHidden(true)
        }
    }
}

/// A row's kind as a small tinted square (a decision, a risk).
/// 0.25 (R2): on the call pages an outlined 22 pt square: ✓ in the ready colour, ! on the not-ready plate (board CT).
struct PageIconTile: View {
    let icon: String
    let color: Color
    @Environment(\.pageFlat) private var flat
    @Environment(\.pnTheme) private var t
    @Environment(\.pageDay) private var day
    var body: some View {
        if day != nil {
            EmptyView()                 // Daybook: the page's name has said what the lines are
        } else if flat {
            let risk = icon.contains("exclamation")
            let shape = RoundedRectangle(cornerRadius: t.statusSquare ? 0 : 11)
            Text(risk ? "!" : "✓").font(t.homeText(13, .heavy))
                .foregroundStyle(risk ? PN.C.notreadyText : PN.C.readyText)
                .frame(width: 22, height: 22)
                .background(risk ? (t.nrBg.map { Color(pnHex: $0) } ?? .clear) : .clear, in: shape)
                .overlay(shape.strokeBorder(risk ? PN.C.notready : PN.C.ready, lineWidth: 1.5))
                .accessibilityHidden(true)
        } else {
            Image(systemName: icon).font(PN.sys(11, .semibold)).foregroundStyle(color)
                .frame(width: 22, height: 22).background(color.opacity(0.12), in: RoundedRectangle(cornerRadius: PN.r(6)))
                .accessibilityHidden(true)
        }
    }
}

/// An empty block: what would be here and how it gets here.
struct PageEmpty: View {
    let icon: String
    let title: String
    let text: String
    @Environment(\.pageFlat) private var flat
    @Environment(\.pnTheme) private var t
    var body: some View {
        if flat {
            VStack(alignment: .leading, spacing: 2) {
                Text(title).font(t.homeText(16, .semibold)).foregroundStyle(PN.C.text)
                Text(text).font(t.homeText(14)).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
            }
            .pageRow(10)
        } else {
            HStack(alignment: .top, spacing: 12) {
                Image(systemName: icon).font(PN.sys(14, .medium)).foregroundStyle(PN.C.text3)
                    .frame(width: 34, height: 34).background(Circle().fill(PN.C.surface2)).accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    Text(title).font(PN.Font.body.weight(.semibold)).foregroundStyle(PN.C.text)
                    Text(text).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
                }
            }
            .padding(.horizontal, 6).padding(.vertical, 6)
        }
    }
}

struct PageProgress: View {
    let value: Double
    @Environment(\.pageFlat) private var flat
    var body: some View {
        if flat {
            Rectangle().fill(PN.C.rule).frame(height: 6)
                .overlay(alignment: .leading) {
                    GeometryReader { g in Rectangle().fill(PN.C.ready).frame(width: max(0, min(1, value)) * g.size.width) }
                }
                .accessibilityElement().accessibilityLabel(L("page.agenda.a11y")).accessibilityValue("\(Int(value * 100))%")
        } else {
            Capsule().fill(PN.C.surface2).frame(height: 6)
                .overlay(alignment: .leading) {
                    GeometryReader { g in Capsule().fill(PN.C.turn).frame(width: max(0, min(1, value)) * g.size.width) }
                }
                .accessibilityHidden(true)
        }
    }
}

/// 0.25 (R2): the tabs of the call pages (boards CP, CT, UT, SL): the name in the display face, a count or a word next
/// to it (on the not-ready plate when it asks for work), a 3 pt line under the chosen one, a note on the right.
struct PageTabBar: View {
    let tabs: [(String, String)]
    @Binding var selection: String
    var counts: [String: Int] = [:]
    var badges: [String: String] = [:]
    var warn: Set<String> = []
    var note = ""
    @Environment(\.pnTheme) private var t

    var body: some View {
        let row = HStack(alignment: .bottom, spacing: tabs.count > 7 ? 26 : 28) {
            ForEach(tabs, id: \.0) { tab in item(tab.0, tab.1) }
        }
        ViewThatFits(in: .horizontal) {
            HStack(alignment: .center, spacing: 12) {
                row
                Spacer(minLength: 8)
                if !note.isEmpty { Text(note).font(t.homeText(13)).foregroundStyle(PN.C.text3).lineLimit(1).fixedSize() }
            }
            ScrollView(.horizontal, showsIndicators: false) { row }
        }
        .padding(.horizontal, PageMetrics.side)
        .overlay(alignment: .bottom) { Rectangle().fill(PN.C.rule).frame(height: 1) }
    }

    private func item(_ id: String, _ label: String) -> some View {
        let on = selection == id
        let badge = badges[id] ?? counts[id].flatMap { $0 > 0 ? "\($0)" : nil } ?? ""
        let classic = t.style == .classic
        return Button { selection = id } label: {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text(t.cased(label))
                    .font(t.homeDisplay(t.tabSize, on ? (classic ? .semibold : .heavy) : (classic ? .regular : .semibold)))
                    .tracking(classic ? 0 : t.bTrack * t.tabSize)
                    .foregroundStyle(on ? PN.C.text : PN.C.text2)
                    .lineLimit(1).fixedSize()
                if !badge.isEmpty { PageCount(text: badge, warn: warn.contains(id)) }
            }
            .padding(.top, 10).padding(.bottom, 9)
            .overlay(alignment: .bottom) { Rectangle().fill(on ? PN.C.accent : Color.clear).frame(height: 3) }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(on ? .isSelected : [])
    }
}


/// 0.24.1 (F6): the reason CallEngine left next to a transcript with no line (model_loading, not_started, silence).
enum NothingRecordedNote {
    static func reason(_ transcript: String) -> String? {
        guard let d = FileManager.default.contents(atPath: NothingRecorded.path(transcript: transcript)),
              let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any], let r = o["reason"] as? String,
              ["model_loading", "not_started", "silence"].contains(r) else { return nil }
        return r
    }
}

// MARK: the three-dot menu of the Daybook page (PB-379)

extension CallPageView {
    /// The actions of barMenu, in groups: go to a part of the notes; ask and the series; open or copy; this call; last, in
    /// the danger colour, the deletes. The groups and where the lines go come from DayMorePlan (CoreChecks). barMenu keeps
    /// its own order for the other styles. Without a CRM there is no "Connect HubSpot" row here.
    @ViewBuilder func dayMoreItems(_ proj: Project?, places: [(String, String)]) -> some View {
        let groups = DayMorePlan.layout(dayMoreSet(places: places))
        ForEach(Array(groups.enumerated()), id: \.offset) { gi, group in
            if gi > 0 { Divider() }
            ForEach(group, id: \.self) { item in dayMoreRow(item, proj, places: places) }
        }
    }

    private func dayMoreSet(places: [(String, String)]) -> Set<DayMorePlan.Item> {
        var s: Set<DayMorePlan.Item> = [.ask, .copyLink, .finder, .transcript, .reassign]
        if !places.isEmpty { s.insert(.place) }
        if let r = record {
            if nth != nil { s.insert(.nth) }
            s.insert(.seriesPick); s.insert(.deleteCall)
            if Self.series(of: r).count > 1 { s.insert(.callSeries) }
            if r.notionURL.flatMap({ URL(string: $0) }) != nil { s.insert(.notion) }
            else if r.source == nil, r.end != nil, NotionGate.tooShort(lines: r.lines) { s.insert(.notionNote) }
            if GoogleService.shared.accounts.contains(where: { $0.has(GoogleScopes.meet) }) { s.insert(.meet) }
        }
        if serverSync.project(for: file) != nil, serverSync.offersSkip(file) { s.insert(.syncSkip) }
        if serverSync.canDelete(file) { s.insert(.deleteServer) }
        if CRMService.shared.connected { s.insert(.crmUpdate) }
        return s
    }

    @ViewBuilder private func dayMoreRow(_ item: DayMorePlan.Item, _ proj: Project?, places: [(String, String)]) -> some View {
        switch item {
        case .place:
            ForEach(places, id: \.0) { k, name in Button(name) { tab = k; dayTalk = false } }
        case .ask: Button(L("page.ask")) { MemoryWindow.show(project: proj?.root ?? folderRoot) }
        case .nth: if let r = record, let n = nth { Button(L("day.page.nth", ["nth": n])) { SeriesWindow.show(record: r) } }
        case .seriesPick: Button(L("page.seriesPick")) { if ModuleGate.allow("series") { seriesPicking = true } }
        case .callSeries:
            if let r = record { Button(L("call.page.series", ["n": "\(Self.series(of: r).count)"])) { SeriesWindow.show(record: r) } }
        case .notion:
            if let u = record?.notionURL.flatMap({ URL(string: $0) }) { Button(L("home.recent.notion")) { NSWorkspace.shared.open(u) } }
        case .notionNote: Text(L("notion.tooShort")).foregroundStyle(PN.C.text2)
        case .copyLink: Button(L("callLink.copy")) { copyCallLink() }
        case .finder: Button(L("home.recent.finder")) { NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: file)]) }
        case .transcript: Button(L("call.page.transcript")) { TranscriptWindow.show(file: file) }
        case .meet: if let r = record { Button(L("meet.get")) { getMeet(r) } }
        case .reassign: Button(L("reassign.menu")) { reassigning = true }
        case .syncSkip:
            let skipped = serverSync.isSkipped(file)
            Button(L(skipped ? "sync.call.allow" : "sync.call.skip")) { serverSync.setSkip(!skipped, transcript: file) }
        case .crmUpdate: Button(L("crm.update.title", ["crm": "HubSpot"])) { CRMUpdateWindow.show(file: file) }
        case .deleteCall: Button(L("call.delete.menu"), role: .destructive) { DeleteCallPanel.show(file: file) }
        case .deleteServer: Button(L("sync.call.delete"), role: .destructive) { confirmServerDelete = true }
        }
    }
}

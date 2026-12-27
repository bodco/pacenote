import AppKit
import Combine
import LiveTipsCore
import SwiftUI

/// PB-6 T10a: "Delete call…" (spec docs/specs/PB-6-delete-call-everywhere.md, 4.2, 4.3). One small window per call,
/// opened from the call page's menu and the Home, Past calls and Volya lists:
/// 1. the busy check (4.3 step 1): a live call, notes in work, a Notion write or fill, a sync of this call refuse;
/// 2. the facts, read without writing anything: the files by key, the sidecars, the sync state and the ledger's
///    journal on `DeleteStore.queue` (never on the main thread); the account and the HubSpot portal from the network;
/// 3. the sheet (`CallDeleteSheet`, LiveTipsCore) and, after the Delete button, the runner with the live executor;
/// 4. the result (`CallDeleteResult`) with Retry and Stop retrying; a deletion left in the journal (a failed run, a
///    crash) opens straight on its result.
/// Nothing is written before the Delete button. Logs name the call by `AppLog.stem`, never by title.
@MainActor
final class CallDeleteFlow: ObservableObject {
    enum Phase {
        case loading
        /// Nothing was deleted: the reason, already in the PM's language.
        case refused(String)
        case sheet(CallDeleteSheet)
        case result(CallDeleteResult, running: Bool)
    }

    let file: String
    @Published var phase: Phase = .loading
    /// What the confirm button needs besides the sheet: the call's key and project and the places' ids.
    private var callKey = ""
    private var project = ""
    /// PB-361: the call's project in the registry, for the server id of its files (M2, M3).
    private var projectSlug = ""
    private var ids = DeleteIDs()
    var onClose: () -> Void = {}
    /// PB-428: the window's watch of `phase` (it fits the window to each phase), kept per flow.
    var sizeWatch: AnyCancellable?

    init(file: String) { self.file = file }

    /// A run or a Retry of this flow is going (its result is still coming).
    var isRunning: Bool { if case .result(_, true) = phase { return true }; return false }

    /// A flow that shows a fixed phase (the shot harness); it never loads or runs.
    init(file: String, shot: Phase) { self.file = file; phase = shot }

    // MARK: open

    func loadSheet() {
        let file = file
        let record = CallHistory.shared.records.first { $0.file == file }
        if let b = busyText(crmKey: "") { phase = .refused(b); return }
        let title = record?.title ?? CallPageView.title(file)
        let notionURL = record?.notionURL ?? ""
        let pageID = record?.notionPageID, created = record?.notionCreated
        let notionConnected = NotionAuth.connected, hubspotConnected = CRMService.shared.connected
        // the account as the app holds it (loaded at launch by the sync); asking the server here would read files on the
        // main thread. Not known yet: the server row says to sign in and is not ticked; the step checks the account again
        let me = PacenoteAccount.shared.signedIn ? PacenoteAccount.shared.me : nil
        // PB-122 app-T10: the stored mode of the call's project (none: M1); the flag `sx3` is read off the main thread
        let stored = PyTool.project(of: file).project?.storageMode.rawValue ?? ""
        projectSlug = PyTool.project(of: file).project?.slug ?? ""
        project = record?.project ?? ""
        let support = AppPaths.support
        DeleteStore.queue.async {
            let mode = Self.mode(stored: stored, flagOn: SX3Flag.on(AppConfig.load(from: AppPaths.config)))
            let disk = Self.readDisk(file: file, support: support)
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    if let e = disk.pending { self.phase = .result(CallDeleteResult(e), running: false); return }
                    // the HubSpot call key is known only now (.crm.json): a CRM write of this call refuses too
                    if let b = self.busyText(crmKey: disk.link?.callKey ?? "") { self.phase = .refused(b); return }
                    Task { @MainActor in
                        var portal: (id: String, region: String) = ("", "")
                        if hubspotConnected && disk.needsPortal { portal = await Self.hubspotPortalNow() }
                        self.build(title: title, notionURL: notionURL, pageID: pageID, created: created, notionConnected: notionConnected,
                                   hubspotConnected: hubspotConnected, portal: portal.id, region: portal.region, me: me, mode: mode, disk: disk)
                    }
                }
            }
        }
    }

    /// 4.3 step 1: the call is live, its notes are in work, its Notion page is being written or filled, it syncs, or a
    /// HubSpot write of it is waiting or running (`crmKey`: the HubSpot call key of `.crm.json`, the `CRMCallQueue`
    /// turn of Auto, Apply, Relink, people and timeline; or the HubSpot tasks after the call).
    /// Asked when the sheet opens and again right before a run or a Retry starts. In the PM's words, nil when free.
    func busyText(crmKey: String) -> String? {
        let notesBusy = CallEngine.notesInWork.contains(CallNotes.path(file))
        let notionBusy = CallEngine.notionWrites.contains(file) || CallEngine.notionFills.contains(file)
        let crmBusy = CRMCallQueue.shared.isBusy(crmKey) || CRMCallLogger.isWriting(file: file) || HubSpotTasks.afterCallRunning.contains(file)
        guard let b = CallDeleteSheet.busy(live: CallReassignService.shared.isLive(file), notes: notesBusy, notion: notionBusy,
                                           sync: CallSyncService.shared.running.contains(file), crm: crmBusy) else { return nil }
        return L(b.key, ["what": L(b.args["what"] ?? "")])
    }

    /// PB-122 app-T10: the mode the call's project acts in, as `CallSync.mode(of:flagOn:)`: the stored one while the flag
    /// is on, M1 while it is off.
    nonisolated static func mode(stored: String, flagOn: Bool) -> StorageMode { flagOn ? StorageMode.parse(stored) : .local }

    /// What the sheet reads from disk, off the main thread.
    struct Disk: @unchecked Sendable {
        var key = ""
        var pending: DeleteJournalEntry?
        var local = CallLocalFiles(key: "")
        var blocksPageID = ""
        var blocks: [String: Any]?
        var notionLinks: Data?
        var link: CRMLink?
        var log: [CRMSyncEntry]? = []
        var statePath = ""
        var state: CallSync.State?
        /// The HubSpot portal is asked only when something of the call is in HubSpot.
        var needsPortal: Bool { !(link?.callId ?? "").isEmpty || !(link?.callKey ?? "").isEmpty || !(log ?? []).isEmpty }
    }

    nonisolated static func readDisk(file: String, support: URL) -> Disk {
        var d = Disk()
        d.key = CallDeleteLocal.key(file)
        // a deletion of this call still in the journal (failed or stopped by a crash): its result, with Retry
        d.pending = DeleteStore.readJournal(dir: support)?.entries.first { $0.callKey == d.key && $0.hasWork }
        if d.pending != nil { return d }
        d.local = CallDeleteLocal.select(transcript: file) ?? CallLocalFiles(key: d.key)
        d.blocksPageID = ResumableCall.recordedPageID(transcript: file)
        let blocksPath = CallLayout.sidecar(of: file, ".notion-blocks.json")
        d.blocks = FileManager.default.contents(atPath: blocksPath).flatMap { (try? JSONSerialization.jsonObject(with: $0)) as? [String: Any] }
        d.notionLinks = FileManager.default.contents(atPath: CallLayout.sidecar(of: file, ".notion.json"))
        let base = file.hasSuffix(".md") ? String(file.dropLast(3)) : file
        d.link = CRMLink.load(base: base)
        d.log = CRMSyncLog.read(path: CRMSyncLog.path(stem: base))
        d.statePath = CallSync.statePath(transcript: file)
        d.state = CallSync.State.load(d.statePath)
        return d
    }

    /// The portal of the connected HubSpot key, "" when it cannot be read (the rows then say so), and its data region
    /// for the Open in HubSpot links ("" when not known: the default host).
    nonisolated static func hubspotPortalNow() async -> (id: String, region: String) {
        guard let hs = await MainActor.run(body: { CRMService.shared.connector() as? HubSpotConnector }) else { return ("", "") }
        guard let id = try? await hs.portalId(), !id.isEmpty else { return ("", "") }
        let region = (try? await hs.portal())?.region ?? ""
        return (id, region)
    }

    private func build(title: String, notionURL: String, pageID: String?, created: Bool?, notionConnected: Bool,
                       hubspotConnected: Bool, portal: String, region: String, me: PacenoteServer.Me?, mode: StorageMode, disk d: Disk) {
        var f = DeleteFacts()
        f.recordExists = CallHistory.shared.records.contains { CallDeleteLocal.key($0.file) == d.key }
        f.localFiles = d.local.count
        f.notionURL = notionURL
        f.notionConnected = notionConnected
        let kind = CallDelete.notionKind(notionURL: notionURL, pageID: pageID, created: created, blocksPageID: d.blocksPageID)
        f.notionKind = kind == .unconfirmed ? nil : kind
        f.hubspotCallID = d.link?.callId ?? ""
        f.hubspotLogged = CallDeleteSheet.hubspotLogged(callId: f.hubspotCallID, log: d.log)
        f.hubspotConnected = hubspotConnected
        f.hubspotPortal = portal
        f.hubspotRegion = region
        f.hubspotPortalOK = CRMPortal.matches(link: d.link?.portalId ?? "", current: portal)
        f.serverState = d.state
        f.me = me
        f.notionExtras = CallDelete.notionExtras(d.notionLinks)
        f.hubspotLog = d.log
        callKey = d.key
        var i = DeleteIDs()
        i.files = d.local.files
        if !notionURL.isEmpty { i = CallDeleteNotion.journalIDs(i, notionURL: notionURL, kind: kind, blocksRecord: d.blocks) }
        if let l = d.link { i = CallDeleteHubSpot.journalIDs(i, callId: l.callId, portalId: l.portalId, callKey: l.callKey) }
        if let s = d.state {
            i = CallDeleteServer.journalIDs(i, state: s, statePath: d.statePath, me: me)
            i = CallDeleteServer.journalFiles(i, transcript: file, project: projectSlug, mode: mode)     // PB-361
        }
        ids = i
        phase = .sheet(CallDeleteSheet(title: title, facts: f, localBytes: d.local.bytes, mode: mode))
    }

    // MARK: PB-122 app-T10 (spec 4.5): the choice of an M2 or M3 dialog

    /// Export first (the default): nothing is deleted; the window closes and Settings > Account opens on Export.
    func exportFirst() {
        guard case .sheet(var s) = phase else { return }
        s.choose(.exportFirst); phase = .sheet(s)
        AppLog.app("delete: export first, nothing deleted call=\(AppLog.stem(file))")
        onClose()
        SettingsWindow.show(tab: "account")
    }

    /// Delete everywhere: the choice, then the same run as the Delete button (the sheet's entry is nil without it).
    func deleteEverywhere() {
        guard case .sheet(var s) = phase else { return }
        s.choose(.deleteEverywhere); phase = .sheet(s)
        startDelete()
    }

    // MARK: the sheet's ticks

    func toggle(_ p: DeletePlace, on: Bool) { if case .sheet(var s) = phase { s.toggle(p, on: on); phase = .sheet(s) } }
    func toggleExtras(_ x: ExtraSystem, on: Bool) { if case .sheet(var s) = phase { s.toggleExtras(x, on: on); phase = .sheet(s) } }
    func expand(_ x: ExtraSystem) { if case .sheet(var s) = phase { s.expand(x); phase = .sheet(s) } }

    // MARK: run, retry, stop

    /// The Delete button: the journal entry, then the runner on the delete queue.
    func startDelete() {
        guard case .sheet(let s) = phase, let e = s.entry(callKey: callKey, project: project, ids: ids) else { return }
        if let b = busyText(crmKey: e.ids.hubspotCallKey) { phase = .refused(b); return }       // nothing written yet
        AppLog.app("delete: started places=\(e.plan.map(\.rawValue).joined(separator: ",")) extras=\(e.extras.map(\.rawValue).joined(separator: ",")) call=\(AppLog.stem(file))")
        phase = .result(CallDeleteResult(e), running: true)
        let ex = LiveDeleteExecutor()
        CallDeleteRunner.start(e, dir: AppPaths.support, executor: ex) { [weak self] out in
            ex.endUploadHold()
            DispatchQueue.main.async { MainActor.assumeIsolated { self?.finished(out, entry: e) } }
        }
    }

    /// Retry: every failed row and item of the entry, with the journal's ids.
    func retryDelete() {
        guard case .result(let r, false) = phase else { return }
        if let b = busyText(crmKey: r.entry.ids.hubspotCallKey) { NoticeCenter.shared.post(b, level: .error); return }    // the entry stays for a later Retry
        phase = .result(r, running: true)
        let ex = LiveDeleteExecutor()
        CallDeleteRunner.retry(entryID: r.entry.id, dir: AppPaths.support, executor: ex) { [weak self] out in
            ex.endUploadHold()
            DispatchQueue.main.async { MainActor.assumeIsolated { self?.finished(out, entry: r.entry) } }
        }
    }

    /// Stop retrying: the journal entry goes; the ledger keeps what was deleted.
    func stopRetry() {
        guard case .result(let r, false) = phase else { return }
        phase = .result(r, running: true)
        CallDeleteRunner.cancel(entryID: r.entry.id, dir: AppPaths.support) { [weak self] ok in
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    guard let self else { return }
                    if ok { self.onClose() } else { self.phase = .result(r, running: false) }
                }
            }
        }
    }

    private func finished(_ out: DeleteRunOutcome, entry: DeleteJournalEntry) {
        switch out {
        case .ran(let e):
            phase = .result(CallDeleteResult(e), running: false)
            let failed = e.plan.filter { e.result($0)?.isFailed == true }.map(\.rawValue)
            AppLog.app("delete: finished failed=\(failed.joined(separator: ",")) call=\(AppLog.stem(file))")
            // the record is gone from the lists: the call page of this call goes back
            if let r = e.result(.pacenote), r.isDone, HomeNav.shared.path.last == .call(file) { HomeNav.shared.back() }
        case .refused(.alreadyPending):
            // another run of this call is in the journal: show it, with its Retry
            let key = entry.callKey, support = AppPaths.support
            DeleteStore.queue.async {
                let e = DeleteStore.readJournal(dir: support)?.entries.first { $0.callKey == key }
                DispatchQueue.main.async {
                    MainActor.assumeIsolated { self.phase = e.map { .result(CallDeleteResult($0), running: false) } ?? .refused(Self.refusal(.notFound)) }
                }
            }
        case .refused(let why):
            AppLog.app("delete: refused \(why.rawValue) call=\(AppLog.stem(file))")
            phase = .refused(Self.refusal(why))
        }
    }

    /// Why a run did not start, in the PM's words. Nothing was deleted in any of these cases.
    static func refusal(_ r: DeleteRefusal) -> String {
        let k: String
        switch r {
        case .journalUnreadable, .ledgerUnreadable: k = "call.delete.why.listUnreadable"
        case .writeFailed, .mainThread: k = "call.delete.why.listNotSaved"
        case .notFound, .alreadyPending, .emptyPlan: k = "call.delete.why.nothingToRun"
        }
        return L("call.delete.refused", ["why": L(k)])
    }
}

/// The real steps of a deletion, on `DeleteStore.queue` (the runner calls them there, never on the main thread).
/// PB-361: in a project kept on the server the workspace upload pass is held from the server step until the Local step
/// has moved the call's files to the Trash (or the run ends), so no pass sends a file of the call back in between.
final class LiveDeleteExecutor: DeleteStepExecutor, @unchecked Sendable {
    private let lock = NSLock()
    private var holds = false

    func run(_ place: DeletePlace, ids: DeleteIDs, callKey: String) -> DeleteStepResult {
        switch place {
        case .hubspot: return CallDeleteHubSpotStep.run(ids: ids, callKey: callKey)
        case .notion: return CallDeleteNotionStep.run(ids: ids, callKey: callKey)
        case .server:
            // best effort here: the step takes the hold itself and fails (Retry) when a pass keeps running
            if ids.serverFilesOn || CallDeleteServer.journalBeforeFiles(ids), !lock.withLock({ holds }),
               CallDeleteUploadHold.holdFromQueue() { lock.withLock { holds = true } }
            return CallDeleteServerStep.run(ids: ids, callKey: callKey)
        case .local:
            let r = CallDeleteLocal.trash(files: ids.files, callKey: callKey)
            endUploadHold()
            return r
        case .pacenote: return CallDeletePacenote.run(callKey: callKey, dir: AppPaths.support)
        }
    }

    /// Gives the hold back (after Local, and when the run ends); a second call does nothing.
    func endUploadHold() {
        let had = lock.withLock { () -> Bool in let h = holds; holds = false; return h }
        if had { Task { @MainActor in CallDeleteUploadHold.unhold() } }
    }

    func runExtras(_ system: ExtraSystem, items: [DeleteExtra], callKey: String) -> [DeleteStepResult] {
        CallDeleteExtrasStep.run(system: system, items: items, callKey: callKey)
    }
}

/// The small window of "Delete call…", one at a time, like Change project.
@MainActor
enum DeleteCallPanel {
    static var window: NSWindow?

    /// Flows whose run is still going: opening "Delete call…" again for that call shows the same run (no Retry on an
    /// entry that is still running).
    static var live: [String: CallDeleteFlow] = [:]

    static func show(file: String) {
        guard SignInGate.pass("delete call", again: { show(file: file) }) else { return }      // PB-443
        window?.close()
        live = live.filter { $0.value.isRunning }
        let running = live[file]
        let flow = running ?? CallDeleteFlow(file: file)
        live[file] = flow
        let w = makeWindow(flow: flow)
        w.center()
        window = w
        w.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        if running == nil { flow.loadSheet() }
    }

    /// The window of one flow, the way `show` opens it. PB-428: `CallDeleteWindowCheck` (run inside `--shots`) measures
    /// this same window, so the gate sees its real height.
    static func makeWindow(flow: CallDeleteFlow) -> NSWindow {
        let host = NSHostingController(rootView: Localized { CallDeleteView(flow: flow) })
        let w = NSWindow(contentViewController: host)
        w.styleMask = [.titled, .closable]
        w.title = L("call.delete.title")
        w.isReleasedWhenClosed = false
        w.level = .floating
        flow.onClose = { [weak w] in w?.close() }
        // PB-428: the window grows from the loading line to the list and to the result. The watch belongs to the flow,
        // so a second "Delete call…" window for another call does not take it from the first one.
        flow.sizeWatch = flow.$phase.dropFirst().receive(on: DispatchQueue.main).sink { [weak w, weak host] _ in
            guard let w, let host else { return }
            fit(w, host.view)
        }
        return w
    }

    /// PB-428: the window takes the fitting size of what it shows now, its top edge staying where it is, and stays on
    /// its screen: never taller than the visible frame, moved up when its bottom would leave it.
    static func fit(_ w: NSWindow, _ view: NSView) {
        view.layoutSubtreeIfNeeded()
        var size = view.fittingSize
        guard size.width > 0, size.height > 0 else { return }
        let top = w.frame.maxY
        let vis = (w.screen ?? NSScreen.main)?.visibleFrame
        if let vis {
            let chrome = w.frame.height - w.contentRect(forFrameRect: w.frame).height
            size.height = min(size.height, vis.height - chrome)
        }
        w.setContentSize(size)
        var y = top - w.frame.height
        if let vis { y = max(vis.minY, min(top, vis.maxY) - w.frame.height) }
        w.setFrameOrigin(NSPoint(x: w.frame.minX, y: y))
    }
}

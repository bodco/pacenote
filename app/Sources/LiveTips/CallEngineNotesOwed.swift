import Foundation
import LiveTipsCore

/// PB-377: notes owed after a quit or a crash. The rules are pure values in LiveTipsCore (NotesOwed.swift); this file
/// writes the mark at the end of a call, removes it when the notes are written (or no longer due), keeps an M2 or M3
/// call on this Mac while its notes are owed, and writes the owed notes once at the next start.
extension CallEngine {
    var notesOwedPath: String { NotesOwed.path(appRoot: appRoot) }

    /// PB-377: the launch writer runs once per app run (closeDeadCallAtLaunch is called twice at launch).
    private static let owedLaunch = LockedSet()
    /// The calls this app run already attempted (each one at most once per start). Main thread only.
    @MainActor private static var owedTried = Set<String>()
    /// One round of the owed writer at a time, and a call that asked for another look while it ran. Main thread only.
    @MainActor private static var owedRound = false
    @MainActor private static var owedAgain = false

    // MARK: the mark

    /// The call ended and its notes are due (NotesOwed.due): the mark is written now, before the tail is finished and
    /// before any after-call step, so a quit at any moment after End call leaves it. Small file, first on the ordered
    /// save queue (never on the main thread); a quit waits for that queue (`BackgroundIO.flushSaves`).
    func oweNotes(file: String, continued: Bool, at: Date = Date()) {
        guard !file.isEmpty else { return }
        let path = notesOwedPath, end = at.timeIntervalSince1970
        BackgroundIO.saveQueue.async { NotesOwed.update(path: path) { $0.owe(file, at: end, continued: continued) } }
        AppLog.app("notes: owed call=\(AppLog.stem(file))" + (continued ? " (continued)" : ""))
    }

    /// Whether a call that ends now owes its notes, from the project's permission and the After the call way now.
    func notesDue(saved: Bool, apiAllowed: Bool, lines: Int, tailRunning: Bool) -> Bool {
        let c = config
        return NotesOwed.due(saved: saved, aiAllowed: apiAllowed,
                             routeOK: AIRoute.canRun(job: "after", config: c) && !c.engine.sidecarPython.isEmpty && !c.engine.sidecarDir.isEmpty,
                             lines: lines, tailRunning: tailRunning)
    }

    /// The notes of `file` may be written (or are not due, `notDue`): the mark goes when the notes file is newer than
    /// the call's end (or always with `notDue`), and the call's workspace hold goes with it. Off the main thread.
    func settleOwedNotes(file: String, notDue: Bool = false) {
        let path = notesOwedPath, notes = CallNotes.path(file)
        BackgroundIO.saveQueue.async { [self] in
            var removed = false
            NotesOwed.update(path: path) { s in
                guard let m = s.calls[file] else { return }
                let t = (try? FileManager.default.attributesOfItem(atPath: notes))?[.modificationDate] as? Date
                if notDue || NotesOwed.settled(m, notesWritten: t) { s.calls[file] = nil; removed = true }
            }
            guard removed else { return }
            AppLog.app("notes: no longer owed (\(notDue ? "not due" : "written")) call=\(AppLog.stem(file))")
            workspaceReleaseNotesHold(file: file)
        }
    }

    /// The call's files moved (CallEngine.callMoved): the mark follows them, and so does the workspace hold.
    func owedNotesMoved(from old: String, to new: String) {
        let path = notesOwedPath
        BackgroundIO.saveQueue.async { [self] in
            var had = false
            NotesOwed.update(path: path) { s in had = s.calls[old] != nil; s.moved(from: old, to: new) }
            guard had else { return }
            workspaceReleaseNotesHold(file: old)
            workspaceHoldNotes(file: new)
        }
    }

    /// A status a dead recorder left live (the app and the recorder both ended during the call): the call ended
    /// now. Its notes are owed when the project allows the AI and the recorder wrote lines.
    func oweNotesOfDeadStatus(_ st: EngineStatus) {
        guard let file = st.file, !file.isEmpty, FileManager.default.fileExists(atPath: file) else { return }
        let api = ProjectRegistry.load(from: AppPaths.projects).projects.first { $0.slug == st.slug }?.apiAllowed ?? true
        guard notesDue(saved: true, apiAllowed: api, lines: st.lines, tailRunning: false) else { return }
        oweNotes(file: file, continued: st.resumedN != nil)
        workspaceHoldNotes(file: file)
    }

    /// Quit during a call: the recorder saves the call on its own after the app is gone, so the mark is written now (the
    /// quit waits for the save queue). Its end is this moment: the notes written at the next start are newer. With no
    /// line yet the recorder's tail may still bring them; the next start drops the mark of a call that stayed empty.
    func oweNotesAtQuit(_ st: EngineStatus) {
        guard let file = st.file, !file.isEmpty, FileManager.default.fileExists(atPath: file) else { return }
        let api = ProjectRegistry.load(from: AppPaths.projects).projects.first { $0.slug == st.slug }?.apiAllowed ?? true
        guard notesDue(saved: true, apiAllowed: api, lines: st.lines, tailRunning: true) else { return }
        oweNotes(file: file, continued: st.resumedN != nil)
    }

    // MARK: the workspace hold (M2, M3)

    func workspaceHoldNotes(file: String) {
        let c = config
        guard SX3Flag.on(c) else { return }
        let root = WorkspaceService.root(support: AppPaths.support.path)
        guard WorkspaceService.callKey(transcript: file, root: root) != nil else { return }
        let bridge = workspaceBridge(c)
        Self.workspaceQueue.async { self.workspaceNote("notes hold", WorkspaceService.holdForNotes(transcript: file, root: root, bridge: bridge)) }
    }

    func workspaceReleaseNotesHold(file: String) {
        let c = config
        guard SX3Flag.on(c) else { return }
        let root = WorkspaceService.root(support: AppPaths.support.path)
        guard WorkspaceService.callKey(transcript: file, root: root) != nil else { return }
        let bridge = workspaceBridge(c)
        workspaceRegister(file: file)           // first the notes are pending, then the hold goes: a pass uploads them, then wipes the call
        Self.workspaceQueue.async {
            self.workspaceNote("notes hold released", WorkspaceService.releaseNotesHold(transcript: file, root: root, bridge: bridge))
        }
    }

    /// The call keys the workspace keeps while their notes are owed (read on the workspace queue).
    func workspaceHeldCalls(root: String) -> Set<String> {
        BackgroundIO.flushSaves()           // a mark on its way to the file counts too
        return NotesOwed.heldCalls(NotesOwed.load(path: notesOwedPath), root: root)
    }

    // MARK: the next start

    /// Once per app run, after the dead call's status is closed and a left tail's finisher started: the owed notes are
    /// written one call at a time, each once per start, never during a live call, with the route and the permission of
    /// the project now. A call whose tail is still finished, or whose continued-call rebuild is pending, waits for it.
    @MainActor func writeOwedNotesAtLaunch() {
        guard !Self.owedLaunch.contains("started") else { return }
        Self.owedLaunch.insert("started")
        owedStart()
    }

    /// Starts the owed writer's round in 30 s, or asks the running one for another look.
    @MainActor private func owedStart() {
        guard !Self.owedRound else { Self.owedAgain = true; return }
        Self.owedRound = true
        DispatchQueue.main.asyncAfter(deadline: .now() + 30) { MainActor.assumeIsolated { self.owedPump() } }
    }

    /// Notes that did not start because a run from before an app restart still writes them (NotesOwed.busyExit): the owed
    /// writer waits for that run, then its notes count, or they are written here.
    @MainActor func owedAfterOtherRun(file: String) {
        Self.owedTried.remove(file)
        owedStart()
    }

    @MainActor private func owedPump() {
        let path = notesOwedPath, root = appRoot, c = config, status = statusPath
        let running = isRunning || isFinalizing || CallStartState.shared.starting != nil
        let tried = Self.owedTried
        let rebuilds = Set(loadRebuilds().keys)
        let projects = ProjectRegistryStore.shared.registry.projects, support = AppPaths.support.path
        let routeOK = AIRoute.canRun(job: "after", config: c) && !c.engine.sidecarPython.isEmpty && !c.engine.sidecarDir.isEmpty
        BackgroundIO.workQueue.async { [self] in
            // a recorder of an earlier app run may still record: a live call too
            let live = AskRules.isLive(running: running, state: EngineStatus.load(path: status).state)
            let owed = NotesOwed.load(path: path)
            let next = NotesOwed.next(owed, live: live, tried: tried) { f in
                let fm = FileManager.default
                let notes = CallNotes.path(f)
                let dir = (CallLayout.liveFolder(of: f) as NSString).deletingLastPathComponent
                let project = WorkspaceService.project(ofDir: dir, projects: projects, support: support)
                // read before the notes file: a run that ends in between has its notes on disk already
                let busy = CallTail.finishing(appRoot: root, file: f) || Self.tailsRunning.contains(f)
                    || rebuilds.contains(f) || Self.notesInWork.contains(notes) || NotesOwed.writerRunning(appRoot: root, file: f)
                return NotesOwed.Facts(exists: fm.fileExists(atPath: f),
                                       notesWritten: (try? fm.attributesOfItem(atPath: notes))?[.modificationDate] as? Date,
                                       busy: busy,
                                       aiAllowed: project?.apiAllowed ?? true, routeOK: routeOK,
                                       reachable: CallDeleteLocal.projectListable(f, fm: fm),
                                       lines: busy ? nil : NotesOwed.transcriptLines(f))
            }
            DispatchQueue.main.async { MainActor.assumeIsolated { self.owedStep(next) } }
        }
    }

    @MainActor private func owedStep(_ next: NotesOwed.Next) {
        switch next {
        case .none:
            Self.owedRound = false
            if Self.owedAgain { Self.owedAgain = false; owedStart() }
        case .wait:
            DispatchQueue.main.asyncAfter(deadline: .now() + 30) { MainActor.assumeIsolated { self.owedPump() } }
        case .drop(let f, let why):
            // a run that outlived the app wrote them: the call's Notion page gets them now, as after a run of this app
            if why == .written { fillNotionNotes(file: f); NotionAutoAdd.notesDone(file: f) }
            let path = notesOwedPath
            BackgroundIO.saveQueue.async { [self] in
                NotesOwed.update(path: path) { o in o.calls[f] = nil }
                AppLog.app("notes: owed mark removed at launch (\(why.rawValue)) call=\(AppLog.stem(f))")
                if why != .gone { workspaceReleaseNotesHold(file: f) } else { releaseGoneHold(file: f) }
                DispatchQueue.main.async { MainActor.assumeIsolated { self.owedPump() } }       // reads the file after the change
            }
        case .write(let f, let rewrite):
            Self.owedTried.insert(f)
            let path = notesOwedPath, cfg = PyTool.project(of: f).project?.config ?? ""
            BackgroundIO.saveQueue.async { [self] in
                let s = NotesOwed.update(path: path) { o in o.calls[f]?.tries += 1; return }     // counted before it starts
                AppLog.app("notes: writing owed notes at launch (try \(s.calls[f]?.tries ?? 0) of \(NotesOwed.maxTries)) call=\(AppLog.stem(f))")
                let hasConfig = !cfg.isEmpty && FileManager.default.fileExists(atPath: cfg)      // looked up off the main thread (PB-164)
                DispatchQueue.main.async { MainActor.assumeIsolated { self.writeOwed(f, rewrite: rewrite, config: cfg, hasConfig: hasConfig) } }
            }
        }
    }

    @MainActor private func writeOwed(_ f: String, rewrite: Bool, config cfg: String, hasConfig: Bool) {
        // a call started, or the notes began, while the try was counted: the next round decides again
        if isRunning || isFinalizing || CallStartState.shared.starting != nil || Self.notesInWork.contains(CallNotes.path(f)) {
            owedPutBack(f)
            return
        }
        let after: @MainActor (Bool) -> Void = { [weak self] ok in
            AppLog.app("notes: owed notes \(ok ? "written" : "failed, tried again at the next start") call=\(AppLog.stem(f))")
            DispatchQueue.main.asyncAfter(deadline: .now() + 2) { MainActor.assumeIsolated { self?.owedPump() } }
        }
        if rewrite {
            // a continued call (part 1 notes on disk): the whole call's notes, then its Notion page's notes section
            rewriteCallNotes(file: f, syncNotion: false, done: { [weak self] err, _ in
                if err == nil { self?.fillNotionNotes(file: f) }
                after(err == nil)
            }, busy: { [weak self] in self?.owedPutBack(f) })
        } else {
            let started = writeCallNotes(file: f, config: config, hasConfig: hasConfig,
                                         projectConfig: cfg, done: { ok in after(ok) }, busy: { [weak self] in self?.owedPutBack(f) })
            if !started { after(false) }
        }
    }

    /// The try did not happen (a call started, or another run writes these notes): it is not counted, and the round looks
    /// again in 30 s.
    @MainActor private func owedPutBack(_ f: String) {
        Self.owedTried.remove(f)
        let path = notesOwedPath
        BackgroundIO.saveQueue.async { NotesOwed.update(path: path) { o in if let n = o.calls[f]?.tries, n > 0 { o.calls[f]?.tries = n - 1 } } }
        DispatchQueue.main.asyncAfter(deadline: .now() + 30) { MainActor.assumeIsolated { self.owedPump() } }
    }

    /// A deleted call's hold entry goes too (its transcript path is gone, so no file is touched).
    private func releaseGoneHold(file: String) {
        let c = config
        guard SX3Flag.on(c) else { return }
        let root = WorkspaceService.root(support: AppPaths.support.path), bridge = workspaceBridge(c)
        Self.workspaceQueue.async {
            self.workspaceNote("notes hold released", WorkspaceService.releaseNotesHold(transcript: file, root: root, bridge: bridge))
        }
    }
}

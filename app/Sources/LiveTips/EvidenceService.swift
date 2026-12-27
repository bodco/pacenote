import AppKit
import LiveTipsCore

/// PB-52 G2 (S5): project memory, the app side (docs/specs/PB-52-g2-evidence-store.md, section 17 S5). Runs
/// `python -m livetips_m0.evidence` for each project; the pure rules are LiveTipsCore/Evidence.swift. The flag
/// `evidence_store` is on by default since PB-158 (owner 01.12); turned off, nothing here starts a process, writes a file or shows a row; the one exception is removing a
/// `call-active.json` left over from a time the flag was on.
@MainActor
final class EvidenceService: ObservableObject {
    static let shared = EvidenceService()

    /// Per project uid: the last `evidence status`, and whether a pass of it runs now.
    @Published private(set) var status: [String: [String: Any]] = [:]
    @Published private(set) var running: Set<String> = []
    /// PB-158: the share done of each running update (0...1), and the projects whose last update did not finish.
    @Published private(set) var progress: [String: Double] = [:]
    @Published private(set) var failed: Set<String> = []
    /// Stores of projects no longer in Pacenote, listed when Settings opens and after a delete (not in the view body).
    @Published private(set) var orphanUIDs: [String] = []
    private var timer: Timer?
    private var lastChange: [String: Date] = [:]
    private var changeWait: Set<String> = []
    private var lastPassAt: [String: Date] = [:]
    private var queue = EvidenceQueue()
    private var stateQueue = EvidenceStateQueue()
    private var busy = false
    /// PB-382: every engine process running now, so the app ends them when it quits (an update installs on quit too).
    private var procs: [Int32: Process] = [:]
    /// PB-382: projects whose last pass found the store held by another update; their line says changes wait.
    private var held: Set<String> = []
    private var reaped = false

    /// The settings in memory (the Settings model keeps config.json and itself in step), so a folder event with the
    /// flag off costs no file read.
    var config: AppConfig { SettingsWindow.model.config }
    var on: Bool { EvidenceFlag.on(config) }

    // MARK: launch, calls

    /// At launch: a stale call-active.json goes (also with the flag off); with the flag on, every project gets its uid,
    /// requests not yet applied are sent again and the idle check starts.
    func start() {
        Self.cleanCallActive()
        // PB-158 (owner 01.12): on by default; the model's didSet saves config.json, so the engine sees it on too
        var c = SettingsWindow.model.config
        if EvidenceFlag.applyDefault(&c) { SettingsWindow.model.config = c }
        NotificationCenter.default.addObserver(forName: CallEngine.callEnded, object: nil, queue: .main) { _ in
            MainActor.assumeIsolated {
                // PB-262: a tail can finish during the next call: its call-active.json stays until that call ends
                if CallEngine.shared.isRunning { return }
                Self.callEnded()
                EvidenceService.shared.drain()             // a pass queued during the call starts now (notes may never come)
            }
        }
        startWorker()
    }

    /// With the flag on, at launch (and when Settings turns the flag on): uids, requests not yet applied, the idle check. Every
    /// project with a store also gets one fresh `exclude` with its current hidden and revoked lists: a pass the app
    /// left running when it quit may have applied older lists, and nothing else would send them again. PB-6 T6: and the
    /// forget of every deleted call a project does not list yet, also when the flag comes back on in the same session.
    func startWorker() {
        guard on else { return }
        reapOrphans()
        Self.resendForgotten()
        guard timer == nil else { return }
        ensureUIDs()
        for p in projects() {
            // Notion pages lost while the app was closed, then the requests with the lists that hold them
            refreshNotionRevoked(p) { [weak self] _, _ in self?.resendPending(p, all: true) }
        }
        timer = Timer.scheduledTimer(withTimeInterval: 600, repeats: true) { _ in let span = ActionTrail.span(UITimerPolicy.tickName("evidence")); defer { span.end() }
            MainActor.assumeIsolated { EvidenceService.shared.tick() }
        }
    }

    /// PB-382: once per launch, the passes of this data folder an earlier run left running (parent gone) are ended by
    /// the engine (TERM, KILL after 10 s, off the main thread); one app.log line when it ended any.
    private func reapOrphans() {
        guard !reaped, !SheetShots.active else { return }
        reaped = true
        run(EvidenceCommand.reap(config: AppPaths.config.path), env: [:], uid: "", nice: false) { o in
            if let line = EvidenceOrphans.logLine(o) { AppLog.app(line) }
        }
    }

    /// PB-382: the app quits (also to install an update): every engine process it started ends now (TERM; SQLite
    /// keeps what was committed). Never waits: a pass also ends by itself once it sees its app gone.
    func endForQuit() {
        let running = procs.values.filter { $0.isRunning }
        for p in running { p.terminate() }
        if !running.isEmpty { AppLog.app("project memory: ended \(running.count) engine run(s) at quit") }
        procs = [:]
    }

    nonisolated static var callActivePath: String { CallActive.path(statePath: AIRoute.statePath) }

    /// Written at call start (only with the flag on): the worker sends no request while it exists (spec section 8.5).
    nonisolated static func callStarted() {
        guard EvidenceFlag.on(AppConfig.load(from: AppPaths.config)) else { return }
        let path = callActivePath
        try? FileManager.default.createDirectory(atPath: (path as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
        try? CallActive.payload(.init(startedAt: Date(), pid: getpid())).write(to: URL(fileURLWithPath: path), options: .atomic)
    }

    /// Removed when the call ends (whatever the flag says now) and when the app quits.
    nonisolated static func callEnded() {
        try? FileManager.default.removeItem(atPath: callActivePath)
    }

    nonisolated static func cleanCallActive() {
        let path = callActivePath
        let d = FileManager.default.contents(atPath: path)
        if CallActive.shouldRemoveAtLaunch(d, now: Date(), ownPid: getpid(), pidAlive: writer(d.flatMap(CallActive.parse))) {
            try? FileManager.default.removeItem(atPath: path)
        }
    }

    nonisolated static var callActiveNow: Bool {
        let d = FileManager.default.contents(atPath: callActivePath)
        guard let d = d else { return false }
        let i = CallActive.parse(d)
        return !CallActive.isStale(i, now: Date(), pidAlive: writer(i))
    }

    /// The pid of the file is alive and started before the file was written (a pid reused after a reboot is not).
    nonisolated static func writer(_ i: CallActive.Info?) -> (Int32) -> Bool {
        { pid in
            guard kill(pid, 0) == 0 || errno == EPERM else { return false }
            return i.map { CallActive.writtenBy($0, processStart: CallActive.processStart(pid)) } ?? true
        }
    }

    // MARK: triggers

    /// After a call's notes are written (or failed to be written): a pass of its project.
    nonisolated static func notesWritten(file: String) {
        Task { @MainActor in
            let s = EvidenceService.shared
            guard s.on, let p = PyTool.project(of: file).project.map(s.current) else { return }
            s.request(p, .afterNotes)
        }
    }

    /// The folder watcher saw a change: a pass 10 minutes after the last change.
    func folderChanged(root: String) {
        guard on else { return }
        ensureUIDs()
        guard let p = projects().first(where: { ProjectRegistry.norm($0.root) == ProjectRegistry.norm(root) }), let uid = p.evidenceUid else { return }
        lastChange[uid] = Date()
        guard !changeWait.contains(uid) else { return }       // one wait per project; it moves with later changes
        changeWait.insert(uid)
        waitQuiet(p, uid)
    }

    private func waitQuiet(_ p: Project, _ uid: String) {
        let due = (lastChange[uid] ?? Date()).addingTimeInterval(EvidenceSchedule.debounce + 1)
        DispatchQueue.main.asyncAfter(deadline: .now() + max(1, due.timeIntervalSinceNow)) { [weak self] in
            MainActor.assumeIsolated {
                guard let self = self else { return }
                if let l = self.lastChange[uid], Date().timeIntervalSince(l) < EvidenceSchedule.debounce { self.waitQuiet(p, uid); return }
                self.changeWait.remove(uid)
                self.request(p, .folderChange)
            }
        }
    }

    func updateNow(_ p: Project) {
        engineBackoff.retryNow()                  // PB-165: the PM's click tries a missing engine again at once
        request(p, .indexNow)
    }

    private func lastPass(_ uid: String) -> Date? {
        lastPassAt[uid] ?? (status[uid]?["last_pass"] as? String).flatMap { ISO8601DateFormatter().date(from: $0) }
    }

    /// PB-158: a folder change or a queued update waits.
    func waiting(_ uid: String) -> Bool {
        held.contains(uid) || queue.entries.contains { $0.uid == uid }
            || lastChange[uid].map { c in lastPass(uid).map { c > $0 } ?? true } == true
    }

    /// PB-158: updated at least once, no update runs, the last did not fail and none waits (EvidenceText.upToDate).
    func upToDate(_ uid: String) -> Bool {
        EvidenceText.upToDate(lastPass: lastPass(uid), lastChange: lastChange[uid], running: running.contains(uid),
                              failed: failed.contains(uid))
            && !queue.entries.contains { $0.uid == uid } && !held.contains(uid)
    }

    private func tick() {
        mirrorFinished()                      // a mirror the PM runs with their own job is picked up within 10 minutes
        guard on, Self.idleSeconds() >= 300, Self.onPower() else { return }
        ensureUIDs()
        for p in projects() { request(p, .idleHourly) }
    }

    private func request(_ p: Project, _ t: EvidenceSchedule.Trigger) {
        guard on, let uid = p.evidenceUid else { return }
        let prefs = config.evidencePrefs ?? EvidencePrefs()
        let last = lastPassAt[uid] ?? (status[uid]?["last_pass"] as? String).flatMap { ISO8601DateFormatter().date(from: $0) }
        guard EvidenceSchedule.shouldRun(t, now: Date(), lastPass: last, lastChange: lastChange[uid], callActive: Self.callActiveNow,
                                         idle: Self.idleSeconds() >= 300, onPower: Self.onPower(), paused: prefs.paused) else { return }
        queue.add(uid, t, running: running)
        drain()
    }

    /// One pass at a time across all projects (the engine also holds a global worker lock). A queued pass waits while
    /// a call runs and starts when it ends.
    func drain() {
        // PB-166: a call, a preparation or a Meeting Sheet build holds project memory (battery keeps its meaning from
        // before, EvidenceSchedule); IndexService drains again when the hold ends
        guard on, !IndexGentle.holdsMemory(IndexService.shared.holdReasons),
              let next = queue.next(busy: busy, callActive: Self.callActiveNow) else { return }
        guard let p = projects().first(where: { $0.evidenceUid == next.uid }), let t = target(p) else { drain(); return }
        busy = true
        running.insert(next.uid)
        // PB-272: the engine quits about 40 s after a call now, and this pass waits for the call's notes: wake it (off
        // the main thread, no-op when Local AI does not use the built-in engine) so the pass gets its vectors
        LocalAIService.shared.ensureInBackground()
        writeTrackerSnapshot(p)
        progress[next.uid] = 0
        // the pass carries the current revoked list, read off the main thread first
        refreshNotionRevoked(p) { [weak self] changed, web in self?.startPass(next, p, t, webDirs: web, lostPages: changed) }
    }

    /// The second half of `drain`, once the mirror is read. A call that began meanwhile (or project memory turned off)
    /// puts the pass back: the queue starts it when the call ends.
    private func startPass(_ next: EvidenceQueue.Entry, _ p: Project, _ t: EvidenceCommand.Target, webDirs: [String],
                           lostPages: Bool) {
        guard on, !Self.callActiveNow, !IndexGentle.holdsMemory(IndexService.shared.holdReasons) else {
            busy = false
            running.remove(next.uid)
            progress[next.uid] = nil
            if on { queue.add(next.uid, next.trigger, running: running) }
            // the lists are saved already, so no later check would see them change: the lost pages leave memory now
            if lostPages { stateRequest(p, .exclude(hidden: false, revoked: true)) }
            return
        }
        let c = config
        let passed = (hidden: hiddenCalls(p), revoked: loadRequests(next.uid).revoked)
        let args = EvidenceCommand.pass(t, hidden: passed.hidden, revoked: passed.revoked, webDirs: webDirs,
                                        tracker: TrackerSnapshot.path(statePath: AIRoute.statePath, uid: next.uid))
        var env = AIRoute.env(job: AIChain.evidenceJob, config: c)
        if let d = try? JSONSerialization.data(withJSONObject: (c.evidencePrefs ?? EvidencePrefs()).limits),
           let s = String(data: d, encoding: .utf8) { env["LT_EVIDENCE_LIMITS"] = s }
        run(args, env: env, uid: next.uid, nice: true, line: { [weak self] l in
            if let v = (l["progress"] as? NSNumber)?.doubleValue { self?.progress[next.uid] = v }
        }) { [weak self] o in
            guard let self = self else { return }
            self.running.remove(next.uid)
            self.progress[next.uid] = nil
            // PB-158: an update that did not finish says so in plain words until one does (busy keeps the earlier state)
            if EvidenceSchedule.failedAfter(o, was: self.failed.contains(next.uid)) { self.failed.insert(next.uid) }
            else { self.failed.remove(next.uid) }
            // the hourly idle pass counts from here, except when the engine was busy (its worker lock held, e.g. by the
            // skill): then nothing ran and the next idle check tries again
            if EvidenceSchedule.countsAsPass(o) { self.lastPassAt[next.uid] = Date() }
            // PB-382: a store held by another update shows that changes wait; a pass that ended a leftover says so once
            if EvidenceOrphans.held(o) { self.held.insert(next.uid) } else { self.held.remove(next.uid) }
            if let line = EvidenceOrphans.logLine(o) { AppLog.app(line) }
            self.busy = false
            // A hide, unhide or revoke that landed between reading the lists here and the pass applying them was
            // overwritten by them: the lists that changed go again (spec section 13.1).
            let now = self.projects().first(where: { $0.evidenceUid == next.uid }) ?? p
            self.resendPending(now, passed: passed)
            self.drain()
        }
    }

    // MARK: state-only passes (at once, also during a call)

    /// A call hidden or shown again on Home: the full hidden list of its project, with a request id.
    func hiddenChanged(file: String) {
        guard on, let p = PyTool.project(of: file).project.map(current), target(p) != nil else { return }
        stateRequest(p, .exclude(hidden: true, revoked: false))
    }

    /// PB-6 T6: a call deleted with its files: after the hide above (same per-project queue, so the order holds), the
    /// forget with the ledger's full list (`DeletedCallLedger.forgottenKeys`, read off the main thread by the caller),
    /// then a vacuum. Project memory off: nothing sent. A project with no store yet gets one that holds only the list,
    /// so a first pass after a Put Back never reads the call's files.
    func forget(file: String, calls: [String]) {
        guard on, let p = PyTool.project(of: file).project.map(current) else { return }
        sendForget(p, calls: calls)
    }

    /// PB-6 T6: the ledger's forgotten calls go again to every project whose store does not list them all
    /// (`EvidenceLists.forgetMissing`): at launch, when the flag is turned on, and after a record step that found no
    /// history row. Covers a delete while project memory was off (nothing was sent then), a forget lost to a quit
    /// before it ran, and a project with no store yet (it gets one holding only the list, so a first pass after a Put
    /// Back never reads the call's files). The ledger is read on `DeleteStore.queue`, never on the main thread.
    nonisolated static func resendForgotten() {
        DeleteStore.queue.async {
            let keys = DeleteStore.readLedger(dir: AppPaths.support)?.forgottenKeys ?? []
            guard !keys.isEmpty else { return }
            DispatchQueue.main.async { MainActor.assumeIsolated { EvidenceService.shared.forgetWhereMissing(keys) } }
        }
    }

    private func forgetWhereMissing(_ keys: [String]) {
        guard on else { return }
        ensureUIDs()
        for p in projects() where target(p) != nil {
            refreshStatus(p) { [weak self] in
                guard let self = self, self.on, let uid = p.evidenceUid,
                      !EvidenceLists.forgetMissing(ledger: keys, status: self.status[uid] ?? [:]).isEmpty else { return }
                self.sendForget(p, calls: keys)
            }
        }
    }

    /// The forget with the full list (replacing any unapplied older one; kept at once, so a quit before it runs still
    /// re-sends it), then a vacuum, through the project's state queue.
    private func sendForget(_ p: Project, calls: [String]) {
        guard let uid = p.evidenceUid, let t = target(p),
              let args = EvidenceCommand.forget(t, calls: calls, requestID: UUID().uuidString.lowercased()) else { return }
        var reqs = loadRequests(uid)
        reqs.dropForgets()
        saveRequests(uid, reqs)
        record(uid: uid, args)
        stateRequest(p, .args(args))
        stateRequest(p, .args(EvidenceCommand.vacuum(t)))
    }

    /// A Meeting Sheet reported the access of its sources: a Google or Notion document that turned denied or not found
    /// joins the project's revoked list (and one readable again leaves it).
    func sheetFinished(sheet: String?, root: String) {
        guard on, let sheet = sheet else { return }
        ensureUIDs()
        guard let p = projects().first(where: { ProjectRegistry.norm($0.root) == ProjectRegistry.norm(root) }),
              let uid = p.evidenceUid, target(p) != nil else { return }
        let json = sheet.hasSuffix(".md") ? String(sheet.dropLast(3)) + ".json" : sheet
        guard let d = FileManager.default.contents(atPath: json), let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any],
              let sources = o["sources"] as? [[String: Any]] else { return }
        var reqs = loadRequests(uid)
        let next = EvidenceLists.revoked(current: reqs.revoked, sources: sources)
        guard next != reqs.revoked else { return }
        reqs.revoked = next
        saveRequests(uid, reqs)
        stateRequest(p, .exclude(hidden: false, revoked: true))
    }

    /// The Notion mirror finished a run: a page it can no longer read joins its project's revoked list, one read again
    /// leaves it, and a project whose list changed gets the state-only pass at once (owner decision 24.11, option a).
    func mirrorFinished() {
        guard on else { return }
        ensureUIDs()
        for p in projects() where target(p) != nil {
            refreshNotionRevoked(p) { [weak self] changed, _ in
                if changed { self?.stateRequest(p, .exclude(hidden: false, revoked: true)) }
            }
        }
    }

    /// One reader at a time, so an older reading of a mirror never lands after a newer one.
    nonisolated private static let mirrorQueue = DispatchQueue(label: "pacenote.evidence.mirror", qos: .utility)

    /// The project's revoked list after reading the mirror (its `lost` map and this project's `_notion/` files), then
    /// `then(changed, webDirs)` on the main thread. Local reads only, but one per page of the mirror and one per
    /// prepared sheet: on the main thread they froze the window for 0.4 to 2.9 s every 10 minutes, so they run on
    /// `mirrorQueue`. Also run before every pass and at launch, so a mirror the PM runs with their own job is picked up.
    private func refreshNotionRevoked(_ p: Project, then: @escaping @MainActor (_ changed: Bool, _ webDirs: [String]) -> Void) {
        guard let uid = p.evidenceUid else { then(false, []); return }
        let root = p.root, workRoot = config.workRoot, webBase = (SheetCLI.stateDir as NSString).appendingPathComponent("web")
        let mirrorState = (NotionMirrorService.dir(workRoot: workRoot) as NSString).appendingPathComponent("state/state.json")
        Self.mirrorQueue.async {
            let ids = EvidenceLists.mirrorIDs(notionDir: ((root as NSString).expandingTildeInPath as NSString).appendingPathComponent("_notion"))
            let lost = workRoot.isEmpty ? [] : EvidenceLists.mirrorLost(state: FileManager.default.contents(atPath: mirrorState))
            let web = Self.webDirs(root: root, webBase: webBase)
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    let s = EvidenceService.shared
                    var reqs = s.loadRequests(uid)
                    let next = EvidenceLists.notionRevoked(current: reqs.revoked, lost: lost, archived: ids.archived, live: ids.live)
                    let changed = next != reqs.revoked
                    if changed { reqs.revoked = next; s.saveRequests(uid, reqs) }
                    then(changed, web)
                }
            }
        }
    }

    /// The supersede click: the override only after `decision_notion.py --supersede` returned ok (spec section 7.1).
    func superseded(file: String, old: String, new: String, notionResult: [String: Any]) {
        guard on, let p = PyTool.project(of: file).project.map(current), let t = target(p),
              let args = EvidenceCommand.supersede(t, notionResult: notionResult, old: old, new: new,
                                                   requestID: UUID().uuidString.lowercased(), at: Date()) else { return }
        record(uid: p.evidenceUid, args)                 // kept at once, so a quit before it runs still re-sends it
        stateRequest(p, .args(args))
    }

    /// Queues a state-only request; one process at a time per project (EvidenceStateQueue).
    private func stateRequest(_ p: Project, _ job: EvidenceStateQueue.Job) {
        guard let uid = p.evidenceUid else { return }
        stateQueue.add(uid, job)
        pumpState(uid)
    }

    /// Starts the next state-only request of this project once the previous one has exited. An `exclude` reads the
    /// current lists and gets its request id only now.
    private func pumpState(_ uid: String) {
        guard let job = stateQueue.next(uid) else { return }
        guard let p = projects().first(where: { $0.evidenceUid == uid }), let t = target(p) else {
            stateQueue.finished(uid); pumpState(uid); return
        }
        let args: [String]?
        switch job {
        case let .exclude(h, r):
            args = EvidenceCommand.exclude(t, hidden: h ? hiddenCalls(p) : nil, revoked: r ? loadRequests(uid).revoked : nil,
                                           requestID: UUID().uuidString.lowercased())
            if let a = args { record(uid: uid, a) }
        case let .args(a):
            args = a
        }
        guard let a = args else { stateQueue.finished(uid); pumpState(uid); return }
        run(a, env: [:], uid: uid, nice: false) { [weak self] _ in
            guard let self = self else { return }
            self.stateQueue.finished(uid)
            self.refreshStatus(p) {}
            self.pumpState(uid)
        }
    }

    /// Keeps a sent request until `evidence status` lists it as applied.
    private func record(uid: String?, _ args: [String]) {
        guard let uid = uid, let i = args.firstIndex(of: "--request-id"), i + 1 < args.count else { return }
        var reqs = loadRequests(uid)
        reqs.add(.init(id: args[i + 1], args: args, sentAt: Date()))
        saveRequests(uid, reqs)
    }

    /// Overrides not listed as applied by `evidence status` are sent again (a re-sent applied id is a no-op). An
    /// unapplied hide, unhide or revoke is not replayed (an old list could land after a newer one): one fresh request
    /// with the current lists replaces them. After a pass (`passed`), each list that changed while it ran goes again;
    /// with `all` (at launch) both lists go again whenever the project has a store. Everything goes through the
    /// per-project queue.
    private func resendPending(_ p: Project, passed: (hidden: [String], revoked: [String])? = nil, all: Bool = false) {
        guard let uid = p.evidenceUid else { return }
        refreshStatus(p) { [weak self] in
            guard let self = self, self.target(p) != nil else { return }
            var reqs = self.loadRequests(uid)
            let applied = EvidenceRequests.appliedIDs(status: self.status[uid] ?? [:])
            reqs.applied(applied)
            var send = (hidden: false, revoked: false)
            if reqs.staleExcludes(applied: applied) { reqs.dropExcludes(); send = (true, true) }
            if all, FileManager.default.fileExists(atPath: self.storePath(uid)) { send = (true, true) }
            if let passed = passed {
                let r = EvidenceLists.resync(passedHidden: passed.hidden, passedRevoked: passed.revoked,
                                             hidden: self.hiddenCalls(p), revoked: reqs.revoked)
                send.hidden = send.hidden || r.hidden != nil
                send.revoked = send.revoked || r.revoked != nil
            }
            self.saveRequests(uid, reqs)
            for r in reqs.toResend(applied: applied) { self.stateRequest(p, .args(r.args)) }
            if send.hidden || send.revoked { self.stateRequest(p, .exclude(hidden: send.hidden, revoked: send.revoked)) }
        }
    }

    // MARK: status, delete

    func refreshStatus(_ p: Project, then: @escaping () -> Void = {}) {
        guard on, let uid = p.evidenceUid, let t = target(p) else { then(); return }
        guard FileManager.default.fileExists(atPath: storePath(uid)) else { status[uid] = [:]; largeStores[uid] = nil; then(); return }
        checkSize(uid)                                    // PB-165: also while the engine is missing
        run(EvidenceCommand.status(t), env: [:], uid: uid, nice: false) { [weak self] o in
            // PB-165: a missing engine keeps the last status on screen instead of "Not indexed yet"
            if !EvidenceEngine.isMissing(o) { self?.status[uid] = o }
            then()
        }
    }

    func delete(_ p: Project) {
        guard on, let uid = p.evidenceUid, let t = target(p), !running.contains(uid) else { return }   // not under a running pass
        run(EvidenceCommand.delete(t), env: [:], uid: uid, nice: false) { [weak self] o in
            guard let self = self, !EvidenceEngine.isMissing(o) else { return }     // PB-165: nothing was deleted
            self.status[uid] = [:]
            self.largeStores[uid] = nil
            // The sent requests and the Tracker snapshot go with the store; the revoked list stays, so a document that
            // lost access is not indexed again as active.
            self.saveRequests(uid, self.loadRequests(uid).afterDelete())
            try? FileManager.default.removeItem(atPath: TrackerSnapshot.path(statePath: AIRoute.statePath, uid: uid))
        }
    }

    /// The files the app keeps next to a store: its request list and its Tracker snapshot (task text).
    private func removeAppFiles(_ uid: String) {
        try? FileManager.default.removeItem(atPath: requestsPath(uid))
        try? FileManager.default.removeItem(atPath: TrackerSnapshot.path(statePath: AIRoute.statePath, uid: uid))
    }

    /// Stores of projects that are no longer in Pacenote (spec section 13.4); deleted only after the PM confirms.
    /// Listed when Settings opens and after a delete, never in the view body.
    func refreshOrphans() {
        guard on else { if !orphanUIDs.isEmpty { orphanUIDs = [] }; return }
        let dir = (AppPaths.support.path as NSString).appendingPathComponent("evidence")
        let files = (try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? []
        let next = EvidenceUID.orphans(storeFiles: files, registry: SettingsWindow.model.registry)
        if next != orphanUIDs { orphanUIDs = next }
    }

    func deleteOrphans() {
        let c = config
        for uid in orphanUIDs {
            let t = EvidenceCommand.Target(uid: uid, root: "", slug: "", config: AppPaths.config.path)
            run(EvidenceCommand.delete(t), env: [:], uid: uid, nice: false, engine: c.engine) { [weak self] o in
                guard !EvidenceEngine.isMissing(o) else { return }               // PB-165: nothing was deleted
                self?.removeAppFiles(uid)
                self?.refreshOrphans()
            }
        }
    }

    // MARK: plumbing

    /// The registry Settings keeps in memory and saves, so a uid minted here is never written over by its older copy.
    func projects() -> [Project] {
        if let p = shotProjects { return p }               // PB-158: the shot harness's demo projects (SheetShotsMemory.swift)
        return SettingsWindow.model.registry.projects.filter { $0.status != "archived" && !$0.root.isEmpty }
    }

    /// PB-158 (design review): the demo projects of the shot harness; nil outside it.
    private(set) var shotProjects: [Project]?

    /// PB-158 (design review): a fixed state for the offscreen Settings > Project memory pictures. Only while
    /// `SheetShots.active`: nothing runs, nothing is read or written.
    func shotState(projects: [Project], status: [String: [String: Any]] = [:], running: Set<String> = [], progress: [String: Double] = [:],
                   failed: Set<String> = [], engineMissing: String? = nil, largeStores: [String: Int64] = [:]) {
        guard SheetShots.active else { return }
        shotProjects = projects
        self.status = status; self.running = running; self.progress = progress; self.failed = failed
        self.engineMissing = engineMissing; self.largeStores = largeStores; orphanUIDs = []
    }

    /// After each shot: the demo state does not leak into the next scene.
    func shotClear() {
        guard SheetShots.active, shotProjects != nil else { return }
        shotProjects = nil
        status = [:]; running = []; progress = [:]; failed = []; engineMissing = nil; largeStores = [:]
    }

    /// Every project gets its uid once the flag is on (projects.json is not touched while it is off). The Settings
    /// model saves its registry when it changes.
    func ensureUIDs() {
        guard on else { return }
        let m = SettingsWindow.model
        var reg = m.registry
        if EvidenceUID.mint(&reg) { m.registry = reg }
    }

    /// A project read from projects.json (PyTool) as the registry in memory holds it, with its uid: a project added
    /// since launch gets one here, so its first hide or supersede is not dropped.
    func current(_ p: Project) -> Project {
        ensureUIDs()
        let r = ProjectRegistry.norm(p.root)
        return projects().first(where: { !r.isEmpty && ProjectRegistry.norm($0.root) == r })
            ?? projects().first(where: { !p.slug.isEmpty && $0.slug == p.slug }) ?? p
    }

    // MARK: PB-53 G3 (S3): preparation

    /// The evidence uid of the project at this folder (minted now if it has none), nil with the flag off.
    func uid(root: String) -> String? {
        guard on, !root.isEmpty else { return nil }
        ensureUIDs()
        let r = ProjectRegistry.norm(root)
        return projects().first(where: { ProjectRegistry.norm($0.root) == r })?.evidenceUid
    }

    /// A Meeting Sheet request with the block's fields (spec 9.2): the flag, the project's uid and the PM's choices;
    /// with the flag off the fields are taken out again (a request file written while it was on).
    func prepare(_ req: inout [String: Any], choices: EvidencePrep.Choices?) {
        let root = ((req["project"] as? [String: Any])?["root"] as? String) ?? ""
        let known = (req["project"] as? [String: Any])?["evidence_uid"] as? String
        EvidencePrep.apply(&req, on: on, uid: on ? (uid(root: root) ?? known) : nil, choices: choices)
    }

    /// `evidence related --preview --json` for the wizard (read-only, no project lock); nil with the flag off, in the
    /// offscreen pictures, or when the CLI gives nothing usable. PB-430: the second value is true when the engine (the
    /// components) is missing, so the wizard row says so instead of looking for related items forever.
    func preview(_ req: [String: Any], root: String, done: @escaping @MainActor (EvidencePreview?, Bool) -> Void) {
        guard on, !SheetShots.active, let uid = uid(root: root), let p = projects().first(where: { $0.evidenceUid == uid }),
              let t = target(p) else { done(nil, false); return }
        var r = req
        prepare(&r, choices: nil)
        let path = (SheetCLI.stateDir as NSString).appendingPathComponent("evidence-preview-\(UUID().uuidString.prefix(8)).request.json")
        guard SheetCLI.writeRequest(r, to: path) else { done(nil, false); return }
        run(EvidenceCommand.base("related", t) + ["--preview", "--json", "--request-json", "@" + path], env: [:], uid: uid, nice: false) { o in
            try? FileManager.default.removeItem(atPath: path)
            done(EvidencePreview.parse(o), EvidenceEngine.isMissing(o))
        }
    }

    /// PB-158: before a preparation, the AI reads the few documents project memory finds for this meeting, once
    /// (cached by the engine), under the fixed daily allowance. Never during a call, never in the offscreen pictures.
    /// `done` runs once: when the read ends, after `wait` seconds (the read goes on and serves the next preparation),
    /// at once when memory is off or the project has no uid, and right after a background check when a call runs or
    /// the project has no memory yet (the build view may show "Reading the documents" for that moment).
    func readForMeeting(_ req: [String: Any], root: String, wait: TimeInterval = 60, done: @escaping @MainActor () -> Void) {
        guard on, !SheetShots.active, let uid = uid(root: root),
              let p = projects().first(where: { $0.evidenceUid == uid }), let t = target(p) else { done(); return }
        var r = req
        prepare(&r, choices: nil)
        let path = (SheetCLI.stateDir as NSString).appendingPathComponent("evidence-meeting-\(UUID().uuidString.prefix(8)).request.json")
        let store = storePath(uid)
        var called = false
        let finish: @MainActor () -> Void = { if !called { called = true; done() } }
        var env = AIRoute.env(job: AIChain.evidenceJob, config: config)
        if let d = try? JSONSerialization.data(withJSONObject: (config.evidencePrefs ?? EvidencePrefs()).limits),
           let s = String(data: d, encoding: .utf8) { env["LT_EVIDENCE_LIMITS"] = s }
        DispatchQueue.main.asyncAfter(deadline: .now() + wait) { MainActor.assumeIsolated { finish() } }
        // PB-164 (merge with main): the call check, the store check and the request file are file access, so they run
        // off the main thread; no call, a store and a written request start the read, anything else finishes at once
        nonisolated(unsafe) let request = r
        DispatchQueue.global(qos: .userInitiated).async {
            let go = !Self.callActiveNow && FileManager.default.fileExists(atPath: store) && SheetCLI.writeRequest(request, to: path)
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    guard go else { finish(); return }
                    EvidenceService.shared.run(EvidenceCommand.meeting(t, requestPath: path), env: env, uid: uid, nice: false) { _ in
                        DispatchQueue.global(qos: .utility).async { try? FileManager.default.removeItem(atPath: path) }
                        EvidenceService.shared.refreshStatus(p)
                        finish()
                    }
                }
            }
        }
    }

    /// PB-122 graph-T13 (SX3 spec 5.5, answer 5): the backfill of the person's OWN calls, newest first, last 90 days, under
    /// the fixed daily allowance. `sx3` is the switch (the `sx3` flag and a project in M2 or M3, owned by app-T1): off, this
    /// does nothing, so an M1 project never pays for a background read. `owners` maps a call's exact source uri (the path
    /// relative to the project root, forward slashes; a file name alone never matches) to the id of the person who
    /// recorded it; only calls of `uploaderId` are read, and the engine refuses any call without a known owner.
    /// `older: true` is the request of the person: without `confirm` the engine only answers with the estimate.
    /// Never during a call; one engine run at a time (the same busy flag as a pass).
    nonisolated static func backfillArgs(uid: String, root: String, ownersPath: String, older: Bool = false, confirm: Bool = false) -> [String] {
        var a = ["-m", "livetips_m0.evidence.backfill", "--project-uid", uid, "--root", root, "--owners-json", "@" + ownersPath]
        if older { a.append("--older") }
        if older && confirm { a.append("--confirm") }
        return a
    }

    func backfillOwn(_ p: Project, sx3: Bool, uploaderId: String, owners: [String: String], older: Bool = false, confirm: Bool = false,
                     done: @escaping @MainActor ([String: Any]) -> Void = { _ in }) {
        guard on, sx3, !uploaderId.isEmpty, !busy, !Self.callActiveNow, !SheetShots.active, let uid = p.evidenceUid,
              FileManager.default.fileExists(atPath: storePath(uid)), let t = target(p),
              let data = try? JSONSerialization.data(withJSONObject: ["uploader_id": uploaderId, "calls": owners] as [String: Any]) else { done([:]); return }
        let path = (SheetCLI.stateDir as NSString).appendingPathComponent("evidence-backfill-\(UUID().uuidString.prefix(8)).owners.json")
        guard (try? data.write(to: URL(fileURLWithPath: path), options: .atomic)) != nil else { done([:]); return }
        var env = AIRoute.env(job: AIChain.evidenceJob, config: config)
        if let d = try? JSONSerialization.data(withJSONObject: (config.evidencePrefs ?? EvidencePrefs()).limits),
           let s = String(data: d, encoding: .utf8) { env["LT_EVIDENCE_LIMITS"] = s }
        busy = true
        running.insert(uid)
        run(Self.backfillArgs(uid: uid, root: t.root, ownersPath: path, older: older, confirm: confirm), env: env, uid: uid, nice: true) { [weak self] o in
            try? FileManager.default.removeItem(atPath: path)
            self?.running.remove(uid)
            self?.busy = false
            self?.refreshStatus(p)
            self?.drain()
            done(o)
        }
    }

    /// The snapshot of a sheet as the loader gives it (every pending hide applied) with the changed count; nil with the
    /// flag off or when there is none. The quotes Sources opens come from here, never from the sheet (spec 9.1).
    func snapshot(root: String, base: String, done: @escaping @MainActor (EvidenceSnapshot?) -> Void) {
        guard on, !SheetShots.active, let uid = uid(root: root), let p = projects().first(where: { $0.evidenceUid == uid }),
              let t = target(p) else { done(nil); return }
        run(EvidenceCommand.base("related", t) + ["--stem", EvidenceSnapshot.stem(base: base), "--changes"], env: [:], uid: uid, nice: false) { o in
            done(EvidenceSnapshot.parse(o))
        }
    }

    /// Settings turned the flag off (spec 7.2): every project's `snapshots/<uid>/` folder goes, nothing else. Run by
    /// the Settings switch only (a flag edited by hand with the app closed leaves them; the next build replaces its own).
    static func flagTurnedOff() {
        let dir = EvidenceSnapshots.dir(support: AppPaths.support.path)
        let listing = (try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? []
        for p in EvidenceSnapshots.removalPaths(support: AppPaths.support.path, listing: listing) {
            try? FileManager.default.removeItem(atPath: p)
        }
    }

    private func target(_ p: Project) -> EvidenceCommand.Target? {
        guard let uid = p.evidenceUid, !uid.isEmpty else { return nil }
        return .init(uid: uid, root: p.root, slug: p.slug, config: AppPaths.config.path)
    }

    private func storePath(_ uid: String) -> String {
        ((AppPaths.support.path as NSString).appendingPathComponent("evidence") as NSString).appendingPathComponent(uid + ".sqlite")
    }

    private func requestsPath(_ uid: String) -> String {
        ((AppPaths.support.path as NSString).appendingPathComponent("evidence") as NSString).appendingPathComponent(uid + ".app-requests.json")
    }

    private func loadRequests(_ uid: String) -> EvidenceRequests {
        guard let d = FileManager.default.contents(atPath: requestsPath(uid)) else { return EvidenceRequests() }
        let dec = JSONDecoder(); dec.dateDecodingStrategy = .iso8601
        return (try? dec.decode(EvidenceRequests.self, from: d)) ?? EvidenceRequests()
    }

    private func saveRequests(_ uid: String, _ r: EvidenceRequests) {
        let path = requestsPath(uid)
        try? FileManager.default.createDirectory(atPath: (path as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
        let enc = JSONEncoder(); enc.dateEncodingStrategy = .iso8601; enc.outputFormatting = [.sortedKeys]
        try? enc.encode(r).write(to: URL(fileURLWithPath: path), options: .atomic)
    }

    private func hiddenCalls(_ p: Project) -> [String] {
        EvidenceLists.hiddenCalls(CallHistory.shared.records.map { ($0.file, $0.project, $0.hidden) }, slug: p.slug, root: p.root)
    }

    /// Stored page folders of this project's sheets outside its folder (`<sheet state>/web/<site>`).
    nonisolated private static func webDirs(root: String, webBase: String) -> [String] {
        let live = (root as NSString).appendingPathComponent("live")
        var sources: [[String: Any]] = []
        for f in CallLayout.prepFiles(live: live, suffix: ".sheet.json") {
            guard let d = FileManager.default.contents(atPath: f), let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any],
                  let s = o["sources"] as? [[String: Any]] else { continue }
            sources += s
        }
        return EvidenceLists.webDirs(sources: sources, root: root, webBase: webBase)
    }

    /// The Tracker snapshot from the Notion and HubSpot items the app already holds (no new request: the Notion items
    /// are the mirror the Tracker read, the HubSpot ones the list HubSpotTasks last synced). The engine reads a present
    /// file as the full list, so nothing is written before both lists have loaded (an empty list would delete every
    /// Tracker item); the older file stays meanwhile. Tasks only: the engine makes every snapshot item a task.
    private func writeTrackerSnapshot(_ p: Project) {
        guard let uid = p.evidenceUid else { return }
        let tm = TrackerModel.shared, hs = HubSpotTasks.shared
        guard !tm.loading, !tm.items.isEmpty else { if !tm.loading { tm.reload() }; return }
        guard !hs.ready || hs.syncedAt != nil else { return }
        let notion = tm.items.filter {
            $0.kind == .task && !$0.local && $0.orgItem == nil && $0.crmTask.isEmpty
                && TrackerSnapshot.belongs($0.project, name: p.name, slug: p.slug, notionValue: p.notionValue)
        }.map {
            TrackerSnapshot.Item(id: $0.id, text: $0.title, status: $0.status, owner: $0.owner, due: $0.due, kind: $0.kind.rawValue,
                                 lastEdited: TrackerSnapshot.edited($0.lastEdited), project: p.slug)
        }
        let items = notion + hs.snapshotItems(slug: p.slug)
        let path = TrackerSnapshot.path(statePath: AIRoute.statePath, uid: uid)
        try? FileManager.default.createDirectory(atPath: (path as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
        let data = TrackerSnapshot.json(items)
        if FileManager.default.contents(atPath: path) != data { try? data.write(to: URL(fileURLWithPath: path), options: .atomic) }
    }

    // MARK: PB-165: the engine program, its backoff, the store size

    /// The missing engine program, while project memory waits for it (Settings shows one line; nil when it runs).
    @Published private(set) var engineMissing: String?
    private var engineBackoff = EvidenceEngineBackoff()
    private var repairSaved: AppConfig.Engine?
    /// Stores above `EvidenceStoreSize.warnBytes`, uid to size; each is logged once per launch.
    @Published private(set) var largeStores: [String: Int64] = [:]

    private var evidenceLog: String {
        (config.effectiveAppRoot(appSupport: AppPaths.support.path) as NSString).appendingPathComponent("logs/evidence.log")
    }

    private static var bundleEngine: String { ((Bundle.main.resourcePath ?? "") as NSString).appendingPathComponent("engine/spikes/m0") }

    /// The engine one run uses, from the configured app folder and the running app (never only the saved path). A
    /// repaired engine is saved through the launch repair, which also logs it.
    private func enginePlan(_ saved: AppConfig.Engine) -> EvidenceEngine.Plan {
        let fm = FileManager.default
        let plan = EvidenceEngine.plan(saved: saved, appRoot: config.effectiveAppRoot(appSupport: AppPaths.support.path),
                                       bundleEngine: Self.bundleEngine,
                                       exists: { fm.fileExists(atPath: $0) }, isExecutable: { fm.isExecutableFile(atPath: $0) })
        if case let .ready(e, true) = plan, e != repairSaved { repairSaved = e; SetupModel.repairEnginePaths() }   // once per repaired engine
        return plan
    }

    /// The engine program is missing or did not start: reported once (app.log, evidence.log, Settings), the saved
    /// engine `saved` is tried again after the backoff.
    private func engineFailed(_ path: String, saved: AppConfig.Engine) {
        let report = engineBackoff.failed(path: path, engine: saved, now: Date())
        let wait = Int(EvidenceEngineBackoff.delay(afterFailures: engineBackoff.failures) / 60)
        guard report else { return }
        engineMissing = path
        let line = "project memory: the engine program is missing or did not start (\((path as NSString).abbreviatingWithTildeInPath)); next try in \(wait) min"
        AppLog.app(line)
        if let h = FileHandle.forAppending(path: evidenceLog) {   // creates the file when it is not there yet
            h.write(Data((ISO8601DateFormatter().string(from: Date()) + " " + line + "\n").utf8))
            try? h.close()
        }
    }

    /// The engine started again after it was missing: logged, and the hides and revokes it missed go again.
    private func engineStarted() {
        guard engineBackoff.succeeded() else { return }
        engineMissing = nil
        AppLog.app("project memory: the engine program is back")
        for p in projects() { resendPending(p, all: true) }
    }

    /// PB-165: Setup installed or repaired parts. A venv reinstalled at the same path leaves the saved engine as it
    /// was, so the wait is lifted here and one status run checks the engine at once (the Settings line clears when it
    /// starts). Not called from Check again, which runs on every Setup window open.
    func engineRepaired() {
        guard on, engineBackoff.repaired() else { return }
        for p in projects() { refreshStatus(p) }
    }

    /// The store's size (file and write-ahead log); one above the limit warns in Settings and once in app.log.
    private func checkSize(_ uid: String) {
        let path = storePath(uid)
        let b = EvidenceStoreSize.bytes(storePath: path) {
            ((try? FileManager.default.attributesOfItem(atPath: $0))?[.size] as? NSNumber)?.int64Value
        }
        guard EvidenceStoreSize.warns(bytes: b) else { largeStores[uid] = nil; return }
        if largeStores[uid] == nil {
            var e = config.engine                                         // the engine a run would use, not a stale saved one
            if case let .ready(r, _) = EvidenceEngine.plan(saved: e, appRoot: config.effectiveAppRoot(appSupport: AppPaths.support.path),
                                                           bundleEngine: Self.bundleEngine,
                                                           exists: { FileManager.default.fileExists(atPath: $0) },
                                                           isExecutable: { FileManager.default.isExecutableFile(atPath: $0) }) { e = r }
            AppLog.app("project memory: store \(uid) is \(EvidenceStoreSize.label(b)) (above \(EvidenceStoreSize.label(EvidenceStoreSize.warnBytes))); "
                       + "to see what fills it: cd '\(e.sidecarDir)' && LT_EVIDENCE=1 LT_SUPPORT_DIR='\(AppPaths.support.path)' "
                       + "'\(e.sidecarPython)' -m livetips_m0.evidence status --project-uid \(uid) --sizes")
        }
        largeStores[uid] = b
    }

    /// One CLI run off the main thread; the last JSON line of its output comes back on the main thread. PB-165: the
    /// engine is resolved from the configured app folder first; a missing program answers `EvidenceEngine.missingOutput`
    /// at once, without starting a process, until its backoff ends.
    private func run(_ args: [String], env extra: [String: String], uid: String, nice: Bool, engine e0: AppConfig.Engine? = nil,
                     line onLine: (@MainActor ([String: Any]) -> Void)? = nil, done: @escaping @MainActor ([String: Any]) -> Void) {
        guard on else { done([:]); return }
        let saved = e0 ?? config.engine
        guard engineBackoff.mayTry(saved: saved, now: Date()) else { done(EvidenceEngine.missingOutput); return }
        let e: AppConfig.Engine
        switch enginePlan(saved) {
        // PB-158 (on by default): an engine Setup never installed (empty saved path, nothing at the default one) gets no
        // warning line or log; callers still get the missing answer, so no pass, failure or delete is recorded
        case .missing where saved.sidecarPython.isEmpty: done(EvidenceEngine.missingOutput); return
        case let .missing(path): engineFailed(path, saved: saved); done(EvidenceEngine.missingOutput); return
        case let .ready(engine, _): e = engine
        }
        let base = extra.isEmpty ? ProcessInfo.processInfo.environment : extra
        var env = EvidenceCommand.env(base: base, support: AppPaths.support.path, statePath: AIRoute.statePath, uid: uid)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        // PB-166: a pass stops embedding on battery (livetips_m0.gentle.Pacer) unless indexOnBattery allows it
        if UserDefaults.standard.bool(forKey: "indexOnBattery") { env["LT_INDEX_ON_BATTERY"] = "1" }
        let p = Process()
        let cmd = EvidenceEngine.command(python: e.sidecarPython, args: args, nice: nice)
        p.executableURL = URL(fileURLWithPath: cmd.executable)
        p.arguments = cmd.arguments
        p.currentDirectoryURL = URL(fileURLWithPath: e.sidecarDir)
        p.environment = env
        if nice { p.qualityOfService = .background }     // PB-166: a pass is never urgent (it also lowers itself)
        let out = Pipe()
        p.standardOutput = out
        p.standardError = FileHandle.forAppending(path: evidenceLog)
        do { try p.run() } catch { engineFailed(e.sidecarPython, saved: saved); done(EvidenceEngine.missingOutput); return }
        let pid = p.processIdentifier
        procs[pid] = p                                    // PB-382: ended at quit (endForQuit)
        // The output is read while the process runs, so a long one (a status with many request ids) never fills the
        // pipe and blocks the process. PB-158: each line goes to `onLine` as it comes (an update's progress); the last
        // line is the result.
        DispatchQueue.global(qos: .utility).async {
            let fh = out.fileHandleForReading
            var buf = Data(), last = Data()
            while true {
                let chunk = fh.availableData
                if chunk.isEmpty { break }
                buf.append(chunk)
                while let nl = buf.firstIndex(of: 10) {
                    let l = Data(buf[buf.startIndex..<nl])
                    buf.removeSubrange(buf.startIndex...nl)
                    guard !l.isEmpty else { continue }
                    last = l
                    if let onLine = onLine, let o = (try? JSONSerialization.jsonObject(with: l)) as? [String: Any] {
                        DispatchQueue.main.async { MainActor.assumeIsolated { onLine(o) } }
                    }
                }
            }
            if !buf.isEmpty { last = buf }
            p.waitUntilExit()
            let status = p.terminationStatus
            let o = (try? JSONSerialization.jsonObject(with: last)) as? [String: Any] ?? [:]
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    let s = EvidenceService.shared
                    s.procs[pid] = nil
                    if EvidenceEngine.niceMissedProgram(status: status, nice: nice) {
                        s.engineFailed(e.sidecarPython, saved: saved); done(EvidenceEngine.missingOutput); return
                    }
                    s.engineStarted()
                    done(o)
                }
            }
        }
    }

    nonisolated static func idleSeconds() -> Double {
        CGEventSource.secondsSinceLastEventType(.combinedSessionState, eventType: CGEventType(rawValue: ~0)!)
    }

    nonisolated static func onPower() -> Bool { IndexService.onACPower() }
}

import AppKit
import Combine
import LiveTipsCore
import SwiftUI

// PB-122-int-S (SX3, docs/specs/PB-122-int-integration.md sections 2 to 5): the window that moves one project between
// storage modes. One small window per project, opened from Settings > Projects > the project > Storage (the mode picker)
// (PB-372: the projects of "Use this for all my projects" are moved by StorageMoveBatch with a host and no window, after
// one confirmation for all of them); opening it again while a move runs shows the same run (the pattern of DeleteCallPanel).
//
// What it does, in order:
// 1. the facts, read without changing anything: the organization rule and the other Macs' pending files from
//    GET /v1/projects/{id}/storage (the id from SX3Service's resolver), this Mac's pending files from the workspace
//    manifest, the folder verdict (CloudFolder.live). File work and the Python run are off the main thread;
// 2. M1 > M2 or M3: the engine's dry run on the migration screen; "Move this project" starts the real run. Progress and
//    pauses come from the worker's events, the in-call pause from CallEngine, a file gone from this Mac is fetched from
//    Drive by the existing client and handed back. After the move, in M2 in a plain local folder only, the engine's
//    delete plan and the one delete confirmation; delete_apply only on Continue;
// 3. M2 <> M3 and back to M1: the engine's switch plan, the confirmation text of the flow, the switch with progress.
//
// Three guards (CoreChecks IntS): a real run is sent only after `StorageSwitchFlow.confirm()` gave a kind; the flow takes
// the mode only from projects.json read back after the run (the worker's `mode` event is acked by SX3Service, which
// writes the registry; the event itself is never the mode); delete_apply only for the offer the person confirmed.
// One move or switch at a time on this Mac (the worker's progress lines carry no id). No secret is handled here.

@MainActor
final class StorageSwitchHost: ObservableObject {
    enum Stage: Equatable {
        case checking
        /// Nothing was changed: the reason.
        case refused(MigrationText)
        /// The migration screen (dry run, progress, pause, end) with a line under it (done, failed, finishing).
        case migration(StorageMigrationScreen, note: MigrationText?)
        case deleteOffer(StorageMigrationScreen, MigrationDeleteOffer)
        /// The confirmation of an M2 <> M3 or a to-M1 switch (`flow.confirmation`).
        case confirmSwitch
        case switching(MigrationText, fraction: Double)
        case result(MigrationText, ok: Bool)
    }

    let project: Project
    let target: StorageMode
    /// PB-372: run by StorageMoveBatch for "Use this for all my projects" (no window, the person confirmed all projects at
    /// once in StorageMoveListWindow). It stops after the move: the delete question is asked once for all by the batch.
    let firstRun: Bool
    @Published private(set) var stage: Stage = .checking
    @Published private(set) var flow: StorageSwitchFlow?
    /// A real move or a switch is going (its end is still coming).
    @Published private(set) var running = false
    /// PB-372: set once a started run has ended and its end screen is shown (the batch waits for it).
    @Published private(set) var runEnded = false
    /// PB-438: "Files that stay on this computer: N" of the last run's end (unknown names in `.work`); nil when none.
    @Published private(set) var keptHere: MigrationText?
    /// PB-438: the calls the person keeps off the server (Don't sync), never sent by the move, named when it ends.
    @Published private(set) var keptCalls: MigrationText?
    /// PB-438 review: each call the move's pass could not register, with what to do (shown when the move stops).
    @Published private(set) var callsLeft: [MigrationText] = []
    var onClose: () -> Void = {}

    private let shot: Bool
    private var serverID = ""
    private var dry = MigrationDryRun(files: 0, bytes: 0, recordingBytes: 0)
    private var planID = ""
    private var exclusions: SyncExclusions?
    private var runID = ""
    private var last = SX3Engine.Progress()
    private var pausedFor: String?
    private var sawMode = false
    private var askedFetch = Set<String>()
    private var watch: Set<AnyCancellable> = []
    /// PB-285: the backfill of the project's graph runs after the move has ended, so its progress has its own subscription.
    private var graphWatch: Set<AnyCancellable> = []

    init(project: Project, target: StorageMode, firstRun: Bool = false) {
        self.project = project; self.target = target; self.firstRun = firstRun; shot = false
    }

    /// A host that shows a fixed stage (the appshots); it never loads or runs.
    init(shot project: Project, target: StorageMode, stage: Stage, flow: StorageSwitchFlow? = nil) {
        self.project = project; self.target = target; firstRun = false; shot = true
        self.stage = stage; self.flow = flow
    }

    // MARK: 1. the facts

    struct Read {
        var facts: StorageSwitchFacts
        var serverID: String?
        var exclusions: SyncExclusions
    }

    func load() {
        guard !shot else { return }
        stage = .checking
        if let other = StorageSwitchWindow.running, other != project.slug { stage = .refused(StorageSwitchRefusal.busy.text); return }
        let p = project, target = self.target
        let config = SettingsWindow.model.config, support = AppPaths.support
        Task { @MainActor in
            let read = await Self.readFacts(p, config: config, support: support)
            self.exclusions = read.exclusions
            var f = StorageSwitchFlow(project: p.name, facts: read.facts)
            guard let sid = read.serverID else {
                AppLog.app("sx3 switch: \(p.slug) has no server project id, nothing changed")
                self.flow = f; self.refuse(.noPlan); return
            }
            self.serverID = sid
            guard let kind = StorageSwitchKind.of(from: f.mode, to: target) else { self.flow = f; self.refuse(.sameMode); return }
            if kind.usesMigration {
                if let why = f.choose(target, plan: nil) { self.flow = f; self.refuse(why); return }
                self.flow = f
                await self.dryRun()
                return
            }
            let r = await Self.result(.switchPlan(id: SX3Service.shared.newID(), project: sid, root: p.root, from: f.mode, to: target), timeout: 600)
            guard case .success(.switchPlan(let sp)) = r else {
                self.flow = f
                if let code = Self.refusedCode(r) { self.refuse(.engine(code, facts: f.facts)) } else { self.refuse(.noPlan) }
                return
            }
            if let first = sp.blockers.first { self.flow = f; self.refuse(.engine(first, facts: f.facts)); return }
            self.planID = sp.planID
            // the engine sends counts; the flow's plan keeps lists and reads their length
            let plan = StorageSwitchPlan(count: sp.files, bytes: sp.bytes, expired: Array(repeating: "", count: sp.expired),
                                         changed: Array(repeating: "", count: sp.changed), blockers: sp.blockers)
            if let why = f.choose(target, plan: plan) { self.flow = f; self.refuse(why); return }
            self.flow = f
            self.stage = .confirmSwitch
        }
    }

    /// Everything read before a switch. The folder, the exclusion list and the workspace manifest are file work and a
    /// short Python run: off the main thread. A server that does not answer leaves the policy and the other Macs unknown
    /// (the flow then refuses M1, fail closed).
    static func readFacts(_ p: Project, config: AppConfig, support: URL) async -> Read {
        // the engine as SX3Service resolves it (the saved one, else the bundled one), so the manifest is read by the same core
        let saved = config.engine, appRoot = config.effectiveAppRoot(appSupport: support.path)
        let bundleEngine = ((Bundle.main.resourcePath ?? "") as NSString).appendingPathComponent("engine/spikes/m0")
        let local = await Task.detached(priority: .utility) { () -> (CloudFolder.Verdict, Bool?, SyncExclusions) in
            let fm = FileManager.default
            let plan = EvidenceEngine.plan(saved: saved, appRoot: appRoot, bundleEngine: bundleEngine,
                                           exists: { fm.fileExists(atPath: $0) }, isExecutable: { fm.isExecutableFile(atPath: $0) })
            let bridge: WorkspaceService.Bridge
            if case let .ready(engine, _) = plan { bridge = WorkspaceService.Bridge(python: engine.sidecarPython, coreDir: engine.sidecarDir) }
            else { bridge = WorkspaceService.Bridge(python: saved.sidecarPython, coreDir: saved.sidecarDir) }
            let folder = CloudFolder.live(folder: p.root)
            let excl = ProjectExclusionStore(file: ProjectExclusionStore.file(in: support)).list(for: p.slug)
            let root = WorkspaceService.root(support: support.path)
            guard FileManager.default.fileExists(atPath: root) else { return (folder, false, excl) }   // no workspace yet: nothing waits
            return (folder, pendingHere(WorkspaceService.entries(root: root, bridge: bridge), project: p), excl)
        }.value
        var personal: Bool?
        if let me = await PacenoteAccount.shared.meNow() {
            let org = PacenoteServer.orgForCall(stored: "", onServer: false, linkedOrg: p.homeOrg, me: me)
            personal = me.org(org)?.isPersonal ?? true
        }
        var sid: String?, storage: [String: Any]?
        do {
            let id = try await SX3Service.shared.serverProjectID(for: p)
            sid = id
            let safe = id.addingPercentEncoding(withAllowedCharacters: .alphanumerics.union(CharacterSet(charactersIn: "-_"))) ?? id
            let (d, code) = try await PacenoteAccount.shared.api("GET", "/v1/projects/\(safe)/storage")
            if code == 200 { storage = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any] }
            else { AppLog.app("sx3 switch: the project storage answered \(code)") }
        } catch {
            AppLog.app("sx3 switch: the project storage was not read (\(type(of: error)))")
        }
        let allowed = (storage?["allowed_modes"] as? [Any])?.compactMap { $0 as? String }
        // the server says only true or false: an unnamed Mac (the refusal then uses the general text)
        let elsewhere: [String]? = (storage?["other_mac_pending"] as? Bool).map { $0 ? [""] : [] }
        let facts = StorageSwitchFacts(current: p.storageMode, org: org(personal: personal, allowed: allowed), pendingElsewhere: elsewhere,
                                       pendingHere: local.1, folder: local.0)
        return Read(facts: facts, serverID: sid, exclusions: local.2)
    }

    /// The organization rule: `allowed_modes` without m1 forbids M1; a personal project allows it; an organization
    /// project without an answer is unknown.
    nonisolated static func org(personal: Bool?, allowed: [String]?) -> StorageSwitchOrg {
        if let allowed, !allowed.contains("m1") { return .org(OrgStoragePolicy(["allow_local_only": false])) }
        guard let personal else { return .unknown }
        if personal { return .personal }
        guard allowed != nil else { return .unknown }
        return .org(OrgStoragePolicy(["allow_local_only": true]))
    }

    /// Whether this Mac's workspace has a `pending` file of the project; nil when the manifest was not read.
    nonisolated static func pendingHere(_ r: WorkspaceService.Report, project p: Project) -> Bool? {
        guard r.error == nil else { return nil }
        let prefix = WorkspaceService.projectID(p) + "/"
        return r.entries.contains { $0.key.hasPrefix(prefix) && $0.value.state == "pending" }
    }

    private func refuse(_ why: StorageSwitchRefusal) {
        AppLog.app("sx3 switch: \(project.slug) refused (\(why))")
        stage = .refused(why.text)
    }

    /// A confirm the flow refused (the facts changed while the window was open): its text, nothing sent.
    private func confirmRefused() {
        var g = flow
        _ = g?.confirm()
        flow = g
        refuse(g?.refusal ?? .noPlan)
    }

    // MARK: 2. M1 > M2 or M3

    private func dryRun() async {
        let p = project
        let r = await Self.result(.migrate(id: SX3Service.shared.newID(), project: serverID, root: p.root, slug: p.slug, target: target,
                                           dryRun: true, exclusions: exclusions), timeout: 3600)
        if let code = Self.refusedCode(r) {
            refuse(.engine(code, facts: flow?.facts ?? StorageSwitchFacts(current: p.storageMode, folder: .unknown)))
            return
        }
        switch r {
        case .success(.dryRun(let d)):
            dry = MigrationDryRun(files: d.files, bytes: d.bytes, recordingBytes: d.recordingBytes,
                                  excluded: d.excluded.map { MigrationExcludedRule(rule: $0.rule, files: $0.files, bytes: $0.bytes) },
                                  removeFiles: d.removeFiles, removeBytes: d.removeBytes, syncedFolders: d.syncedFolders)
            guard let s = flow?.migrationScreen(dryRun: dry) else { refuse(.noPlan); return }
            stage = .migration(s, note: nil)
        default:
            stage = .result(Self.stopText(reason: Self.outcome(r).reason ?? "error", report: Self.report(r)), ok: false)
        }
    }

    /// "Move this project".
    func startMove() {
        guard case .migration(let s, _) = stage, s.phase == .dryRun, s.canStart else { return }
        guard var f = flow, let kind = f.confirm() else { confirmRefused(); return }
        guard StorageSwitchWindow.claim(project.slug) else { refuse(.busy); return }
        flow = f
        launch(kind)
    }

    /// The local delete after the move, only for the offer on screen and with its plan id.
    func confirmDelete(_ planID: String) {
        guard case .deleteOffer(_, let offer) = stage, offer.planId == planID else { return }
        let done = MigrationText("storage.migrate.done", ["n": "\(dry.files)"])
        stage = .result(MigrationText("storage.migrate.finishing"), ok: true)
        let sid = serverID, root = project.root, slug = project.slug
        Task { @MainActor in
            let r = await Self.result(.deleteApply(id: SX3Service.shared.newID(), project: sid, root: root, planID: offer.planId))
            if case .success(.deleted(let d)) = r { AppLog.app("sx3 switch: \(slug) removed \(d.files) Pacenote files from this Mac") }
            else { AppLog.app("sx3 switch: \(slug) local delete not done (\(Self.outcome(r).reason ?? "error")), the files stay") }
            self.stage = .result(done, ok: true)
        }
    }

    /// Keep: nothing is removed.
    func keep() {
        guard case .deleteOffer = stage else { return }
        stage = .result(MigrationText("storage.migrate.done", ["n": "\(dry.files)"]), ok: true)
    }

    /// Resume after a pause on battery or a metered network (never offered during a call).
    func resumeWorker() {
        pausedFor = nil
        Task { @MainActor in try? await SX3Service.shared.send(.resume) }
    }

    // MARK: 3. M2 <> M3 and back to M1

    func startSwitch() {
        guard case .confirmSwitch = stage else { return }
        guard var f = flow, let kind = f.confirm() else { confirmRefused(); return }
        guard StorageSwitchWindow.claim(project.slug) else { refuse(.busy); return }
        flow = f
        launch(kind)
    }

    /// Continue an interrupted move or switch (the engine resumes from its saved state).
    func resumeRun() {
        guard !running, var f = flow, let kind = f.resume() else { return }
        guard StorageSwitchWindow.claim(project.slug) else { refuse(.busy); return }
        flow = f
        launch(kind)
    }

    // MARK: the run

    /// Sends the one real run of `kind`; called only after the flow confirmed or resumed it.
    private func launch(_ kind: StorageSwitchKind) {
        running = true
        keptHere = nil
        keptCalls = nil
        callsLeft = []
        let id = SX3Service.shared.newID()
        runID = id
        follow(kind)
        let p = project, sid = serverID, excl = exclusions, plan = planID, from = flow?.mode ?? p.storageMode
        let op: SX3Engine.Command
        if kind.usesMigration {
            op = .migrate(id: id, project: sid, root: p.root, slug: p.slug, target: kind.target, dryRun: false, exclusions: excl)
            if var s = flow?.migrationScreen(dryRun: dry) {
                s.phase = .running(done: 0, total: dry.files, fraction: 0)
                stage = .migration(s, note: nil)
            }
        } else {
            op = .switchMode(id: id, project: sid, root: p.root, from: from, to: kind.target, planID: plan)
            stage = .switching(switchText(kind, SX3Engine.Progress()), fraction: 0)
        }
        AppLog.app("sx3 switch: \(p.slug) \(kind.rawValue) started")
        Task { @MainActor in
            // PB-285: the worker learns which organization and evidence store the project's graph has, so the move uploads
            // the local graph and checks its counts before the mode is set (a project with no store is moved as before)
            if kind.usesMigration { await SX3Service.shared.configureGraph(for: p, serverID: sid) }
            // PB-438: the project's calls with no server row get one first (any age, oldest first), so their files can go;
            // a call that does not get its id stays pending and the stop names it, Continue tries it again
            if kind.usesMigration {
                let left = await CallSyncService.shared.registerForMove(p, progress: { [weak self] done, n in
                    guard let self, self.running, case .migration(let s, _) = self.stage else { return }
                    self.stage = .migration(s, note: MoveCallRegistration.progress(done: done, total: n))
                }, stillRunning: { [weak self] in self?.running ?? false })
                self.callsLeft = MoveCallRegistration.callsLeft(left)
            }
            let res = await Self.result(op)
            await self.ended(kind, Self.outcome(res), report: Self.report(res))
        }
    }

    private func follow(_ kind: StorageSwitchKind) {
        watch = []
        last = SX3Engine.Progress(); pausedFor = nil; sawMode = false
        // the refs an earlier run asked for are not this run's (the status keeps them)
        askedFetch = Set(SX3Service.shared.status.needsFetch)
        SX3Service.shared.updates.receive(on: DispatchQueue.main)
            .sink { [weak self] e in MainActor.assumeIsolated { self?.event(e, kind) } }
            .store(in: &watch)
        if kind.usesMigration {
            SX3Service.shared.$status.map(\.needsFetch).removeDuplicates().receive(on: DispatchQueue.main)
                .sink { [weak self] refs in MainActor.assumeIsolated { self?.fetch(refs) } }
                .store(in: &watch)
            graphWatch = []
            SX3Service.shared.updates.receive(on: DispatchQueue.main)
                .sink { [weak self] e in MainActor.assumeIsolated { self?.graphEvent(e) } }
                .store(in: &graphWatch)
        }
        // PB-279: the worker's pauses (a call, the battery, a metered network) are fed by SX3Service for the whole life of the
        // worker, not by this window; the move only reads the worker's paused and running states below.
        SX3Service.shared.refreshConditions()
    }

    /// The run ended. Nothing is cleared here: a pause that still holds (a call, a low battery, a metered network) stays.
    private func stopFollowing() {
        watch = []
    }

    /// PB-285: "Project memory: N of M recent calls" on the migration screen while the 90-day backfill reads and uploads them
    /// (it starts when the move is done, so this runs after `running` ended). Counts only; a text of a call never gets here.
    private func graphEvent(_ e: SX3Engine.Event) {
        guard case .graphProgress(let g) = e, g.project == serverID, g.phase == "backfill", g.callsTotal > 0,
              case .migration(let s, _) = stage else { return }
        let key = g.callsDone >= g.callsTotal ? "storage.migrate.graph" : "storage.migrate.graph.waiting"
        stage = .migration(s, note: MigrationText(key, ["done": "\(g.callsDone)", "n": "\(g.callsTotal)"]))
    }

    private func event(_ e: SX3Engine.Event, _ kind: StorageSwitchKind) {
        guard running else { return }
        switch e {
        case .progress(let pr):
            last = pr
        case .state(let s, let reason, _):
            if s == "paused" { pausedFor = reason ?? "call" } else if s == "running" { pausedFor = nil } else { return }
        case .mode(let p, _):
            guard p == serverID else { return }
            sawMode = true            // in a switch to M1 the server delete comes after this
        default: return
        }
        if kind.usesMigration {
            guard case .migration(var s, _) = stage else { return }
            let total = last.filesTotal > 0 ? last.filesTotal : dry.files
            if let r = pausedFor { s.phase = .paused(reason: r, done: last.filesDone, total: total) }
            else { s.phase = .running(done: last.filesDone, total: total, fraction: last.fraction) }
            let finishing = pausedFor == nil && last.filesTotal > 0 && last.filesDone >= last.filesTotal
            stage = .migration(s, note: finishing ? MigrationText("storage.migrate.finishing") : nil)
        } else {
            if let r = pausedFor {
                stage = .switching(MigrationText("storage.migrate.paused." + (StorageMigrationScreen.pauseReasons.contains(r) ? r : "call")), fraction: last.fraction)
            } else if kind == .toLocal && sawMode {
                stage = .switching(MigrationText("storage.toLocal.deleting"), fraction: 1)
            } else {
                stage = .switching(switchText(kind, last), fraction: last.fraction)
            }
        }
    }

    private func switchText(_ kind: StorageSwitchKind, _ pr: SX3Engine.Progress) -> MigrationText {
        let total = pr.filesTotal > 0 ? pr.filesTotal : (flow?.plan?.count ?? 0)
        let args = ["done": "\(pr.filesDone)", "n": "\(total)"]
        switch kind {
        case .toLocal:
            return pr.filesTotal > 0 && pr.filesDone >= pr.filesTotal ? MigrationText("storage.toLocal.verifying") : MigrationText("storage.toLocal.progress", args)
        case .copyFromServer: return MigrationText("storage.toCopy.progress", args)
        default: return MigrationText("storage.migrate.progress", args)
        }
    }

    /// needs_fetch: a file listed with a Drive copy but gone from this Mac. The existing Drive client fetches it and the
    /// worker gets `fetched` with the ref and the local path only.
    private func fetch(_ refs: [String]) {
        guard running else { return }
        let p = project, runID = self.runID
        let fetchRoot = (AppPaths.support.path as NSString).appendingPathComponent("sx3")
        for ref in refs where askedFetch.insert(ref).inserted {
            Task { @MainActor in
                // a failure is told by the Drive client; the file stays pending and the engine asks again
                _ = await DriveRecordings.shared.fetchForMigration(ref: ref, project: WorkspaceService.projectID(p), root: p.root, fetchRoot: fetchRoot,
                                                                   handBack: { ref, path in
                    do { try await SX3Service.shared.send(.fetched(id: runID, ref: ref, path: path)); return true } catch { return false }
                })
            }
        }
    }

    /// The run ended: the mode is read back from projects.json (SX3Service's ack wrote it there), then the flow decides.
    private func ended(_ kind: StorageSwitchKind, _ r: (status: String, reason: String?), report: SX3Engine.StopReport?) async {
        stopFollowing()
        keptHere = kind.usesMigration ? StorageSwitchFailure.keptHere(report) : nil
        keptCalls = kind.usesMigration ? MoveCallRegistration.keptCalls(report?.keptCalls ?? []) : nil
        let slug = project.slug
        let now = await StorageSwitchWindow.readMode(slug)
        guard var f = flow else { return }
        f.finish(status: r.status, reason: r.reason, modeNow: now ?? f.mode)
        flow = f
        running = false
        StorageSwitchWindow.releaseRun(slug)
        // PB-331: a failed end names its step (a code, never a file or a name); nothing retries by itself
        let failedStep = r.status == "done" ? "" : ", step \(StorageSwitchFailure.step(for: r.reason))"
        AppLog.app("sx3 switch: \(slug) \(kind.rawValue) ended \(r.status) (\(r.reason ?? "-"))\(failedStep), mode now \(f.mode.rawValue)")
        StorageSwitchWindow.tell(slug, mode: f.mode)
        switch f.phase {
        case .done(let k):
            StorageSwitchWindow.clearRequest(slug)
            StorageSwitchWindow.setFailure(slug, nil)
            if !firstRun { StorageServerSyncService.switchDone(slug, k.target) }
            if k.usesMigration { await afterMove() } else { stage = .result(doneText(k), ok: true) }
        case .choosing:
            refuse(f.refusal ?? .noPlan)
        case .interrupted(let k, let why):
            StorageSwitchWindow.setFailure(slug, StorageSwitchFailure(target: k.target, kind: k.rawValue, reason: why, at: Date(), report: report))
            // PB-438: the reason in words with its counts and what to fix, never the engine's code
            stage = .result(k.usesMigration ? Self.stopText(reason: why, report: report)
                                            : (f.message ?? MigrationText("storage.switch.interrupted")), ok: false)
        case .finishing:
            stage = .result(MigrationText("storage.migrate.finishing"), ok: false)
        case .confirming, .running:
            break
        }
        runEnded = true
        StorageSwitchWindow.ended(self)
    }

    private func doneText(_ k: StorageSwitchKind) -> MigrationText {
        let n = "\(flow?.plan?.count ?? 0)"
        switch k {
        case .toLocal: return MigrationText("storage.toLocal.done")
        case .copyFromServer: return MigrationText("storage.toCopy.progress", ["done": n, "n": n])
        default: return MigrationText("storage.migrate.done", ["n": n])
        }
    }

    /// After a move to M2 in a plain local folder: the engine's delete plan and the one confirmation (4.6).
    private func afterMove() async {
        let done = MigrationText("storage.migrate.done", ["n": "\(dry.files)"])
        guard var screen = flow?.migrationScreen(dryRun: dry) else { stage = .result(done, ok: true); return }
        screen.phase = .done
        stage = .migration(screen, note: done)
        guard screen.removesLocally, !firstRun else { return }      // PB-372: the batch asks once for all (`batchDeleteOffer`)
        await offerDelete(screen)
    }

    /// The engine's delete plan for the moved project and its offer on the stage; nil when nothing may be removed.
    @discardableResult
    private func offerDelete(_ screen: StorageMigrationScreen) async -> MigrationDeleteOffer? {
        let r = await Self.result(.deletePlan(id: SX3Service.shared.newID(), project: serverID, root: project.root))
        guard case .success(.deletePlan(let p)) = r else {
            AppLog.app("sx3 switch: \(project.slug) no delete plan (\(Self.outcome(r).reason ?? "error")), nothing removed")
            return nil
        }
        let plan = MigrationDeletePlan(confirmCount: p.files, confirmBytes: p.bytes, planId: p.planID, blockers: p.blockers)
        guard let offer = screen.deleteOffer(plan) else { return nil }
        stage = .deleteOffer(screen, offer)
        return offer
    }

    // MARK: PB-372, the batch of "Use this for all my projects"

    /// The checked project starts with the person's one confirmation for all: the same guards as the buttons of the
    /// window (`startMove` on the dry run, `startSwitch` on the confirmed plan). False when it did not start.
    func startChecked() -> Bool {
        switch stage {
        case .migration(let s, _) where s.phase == .dryRun: startMove()
        case .confirmSwitch: startSwitch()
        default: return false
        }
        return running
    }

    /// After a batch move to M2 in a plain local folder: the engine's delete plan, put on the stage for the one question.
    func batchDeleteOffer() async -> MigrationDeleteOffer? {
        guard firstRun, case .migration(let s, _) = stage, s.phase == .done, s.removesLocally else { return nil }
        return await offerDelete(s)
    }

    /// Cancel or Close. A run that goes on keeps going (the window opens on it again).
    func cancel() {
        if !running { flow?.cancel() }
        onClose()
    }

    /// The window closed with nothing running: a request that will not run is dropped, so the picker shows the real
    /// mode; an interrupted switch keeps it (Continue is offered when it opens again).
    func closedAtRest() {
        guard !shot else { return }
        if flow?.canContinue != true {
            StorageSwitchWindow.clearRequest(project.slug)
            StorageSwitchWindow.tell(project.slug, mode: flow?.mode ?? project.storageMode)
        }
    }

    // MARK: answers

    static func result(_ c: SX3Engine.Command) async -> Result<SX3Engine.Event, Error> {
        do { return .success(try await SX3Service.shared.request(c)) } catch { return .failure(error) }
    }

    /// With the caller's timeout: the dry run and the switch plan list a whole project, longer than the default 120 s.
    static func result(_ c: SX3Engine.Command, timeout: Double?) async -> Result<SX3Engine.Event, Error> {
        do { return .success(try await SX3Service.shared.request(c, timeout: timeout)) } catch { return .failure(error) }
    }

    /// An answer as the flow's words: `done`, `failed` with the reason, `refused` or `busy` with the engine's code.
    nonisolated static func outcome(_ r: Result<SX3Engine.Event, Error>) -> (status: String, reason: String?) {
        switch r {
        case .success(.state(let s, let reason, _)): return s == "done" ? ("done", nil) : ("failed", reason ?? s)
        case .success: return ("failed", "unexpected")
        case .failure(let e):
            if let code = refusedCode(r) { return (code == "busy" ? "busy" : "refused", code) }
            switch e as? SX3Hub.Failure {
            case .exited?: return ("failed", "exited")
            case .timeout?: return ("failed", "timeout")
            case .notRunning?: return ("failed", "not_running")
            default: return ("failed", e is SX3Worker.StartError ? "not_running" : "error")
            }
        }
    }

    /// The engine's refusal code when the worker answered the op with an `error` event.
    /// PB-438: the counts of a move's end (calls not on the server yet, files that did not upload or arrive, files kept here).
    nonisolated static func report(_ r: Result<SX3Engine.Event, Error>) -> SX3Engine.StopReport? {
        guard case .success(.state(_, _, let rep)) = r else { return nil }
        return rep
    }

    /// PB-438: "The move stopped: <each cause with its count and what to fix>." Never the bare code.
    static func stopText(reason: String?, report: SX3Engine.StopReport?) -> MigrationText {
        let why = StorageSwitchFailure.why(reason: reason, report: report).map { L($0.key, $0.args) }.joined(separator: "; ")
        return MigrationText("storage.migrate.failed", ["reason": why])
    }

    nonisolated static func refusedCode(_ r: Result<SX3Engine.Event, Error>) -> String? {
        guard case .failure(let e) = r, case .refused(let code, _)? = e as? SX3Hub.Failure else { return nil }
        return code
    }
}

/// The window's content for each stage.
struct StorageSwitchView: View {
    @ObservedObject var host: StorageSwitchHost

    private func T(_ t: MigrationText) -> String { L(t.key, t.args) }

    var body: some View {
        switch host.stage {
        case .checking:
            frame {
                HStack(spacing: 8) {
                    ProgressView().controlSize(.small)
                    Text(L("storage.switch.checking")).font(PN.Font.caption)
                }
            } buttons: { closeButton }
        case .refused(let t):
            frame { Text(T(t)).font(PN.Font.caption).fixedSize(horizontal: false, vertical: true) } buttons: { closeButton }
        case .migration(let s, let note):
            StorageMigrationView(screen: s, note: note.map(T), keptHere: s.phase == .done ? [host.keptHere, host.keptCalls].compactMap { $0 }.map(T).joined(separator: " ").nilIfEmpty : nil, onStart: { host.startMove() }, onResume: { host.resumeWorker() }, onClose: { host.cancel() })
        case .deleteOffer(let s, let o):
            StorageMigrationDeleteConfirm(screen: s, offer: o, onConfirm: { host.confirmDelete($0) }, onKeep: { host.keep() })
        case .confirmSwitch:
            frame {
                if let c = host.flow?.confirmation {
                    Text(T(c)).font(PN.Font.caption).fixedSize(horizontal: false, vertical: true)
                        .padding(10).background(RoundedRectangle(cornerRadius: 8).fill(PN.C.accent.opacity(0.08)))
                }
                if let n = host.flow?.notice {
                    Text(T(n)).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
                }
            } buttons: {
                Button(L("common.cancel")) { host.cancel() }.buttonStyle(.pnTertiary).keyboardShortcut(.cancelAction)
                Spacer()
                Button(L("storage.switch.confirm")) { host.startSwitch() }.buttonStyle(.pnPrimary).keyboardShortcut(.defaultAction)
                    .disabled(host.flow?.canConfirm != true)
            }
        case .switching(let t, let fraction):
            frame {
                ProgressView(value: min(1, max(0, fraction))).progressViewStyle(.linear)
                Text(T(t)).font(PN.Font.caption)
            } buttons: { closeButton }
        case .result(let t, let ok):
            frame {
                if ok && t.key == "storage.migrate.done" {
                    // PB-438: the ended move (also after the local delete or Keep) says done with a check and the count
                    Text(L("storage.migrate.doneTitle")).font(PN.sys(13, .semibold))
                    HStack(alignment: .top, spacing: 8) {
                        Image(systemName: "checkmark.circle.fill").frame(width: 18).foregroundStyle(PN.C.accent)
                        Text(T(t)).font(PN.Font.caption).fixedSize(horizontal: false, vertical: true)
                    }
                    if let k = host.keptHere { Text(T(k)).font(PN.Font.caption).fixedSize(horizontal: false, vertical: true) }
                    if let k = host.keptCalls { Text(T(k)).font(PN.Font.caption).fixedSize(horizontal: false, vertical: true) }
                } else {
                    Text(T(t)).font(PN.Font.caption).fixedSize(horizontal: false, vertical: true)
                    if !ok && t.key == "storage.migrate.failed" {
                        // PB-438: the files kept here, and the button that is really there
                        if let k = host.keptHere { Text(T(k)).font(PN.Font.caption).fixedSize(horizontal: false, vertical: true) }
                        if let k = host.keptCalls { Text(T(k)).font(PN.Font.caption).fixedSize(horizontal: false, vertical: true) }
                        ForEach(Array(host.callsLeft.enumerated()), id: \.offset) { _, c in
                            Text(T(c)).font(PN.Font.caption).fixedSize(horizontal: false, vertical: true)
                        }
                        if host.flow?.canContinue == true && !host.running {
                            Text(L("storage.migrate.then")).font(PN.Font.caption).fixedSize(horizontal: false, vertical: true)
                        }
                    }
                }
            } buttons: {
                closeButton
                if host.flow?.canContinue == true && !host.running {
                    // PB-331: no default-key shortcut, so a held Enter never starts a stopped move again within seconds
                    Button(L("common.continue")) { host.resumeRun() }.buttonStyle(.pnPrimary)
                }
            }
        }
    }

    private var closeButton: some View {
        HStack {
            Button(L("common.close")) { host.cancel() }.buttonStyle(.pnTertiary).keyboardShortcut(.cancelAction)
            Spacer()
        }
    }

    private func frame<C: View, B: View>(@ViewBuilder _ content: () -> C, @ViewBuilder buttons: () -> B) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(L("storage.switch.window.title")).font(PN.sys(15, .semibold))
            Text(host.project.name).font(PN.sys(13, .medium)).foregroundStyle(PN.C.text3)
            content()
            Spacer(minLength: 0)
            HStack { buttons() }
        }
        .padding(20).frame(width: 520, height: 300)
    }
}

/// One switch window per project, one move or switch at a time on this Mac.
@MainActor
enum StorageSwitchWindow {
    static var windows: [String: NSWindow] = [:]
    /// The host of each project with an open window or a run still going: reopening shows the same run.
    static var hosts: [String: StorageSwitchHost] = [:]
    /// The project whose move or switch runs now.
    static var running: String?
    /// Posted with `slug` and `mode` (raw) after a run or when a window closes: the project page follows the real mode.
    static let changed = Notification.Name("PacenoteStorageModeChanged")
    private static var observers: [String: NSObjectProtocol] = [:]

    static func open(project p: Project, target: StorageMode, firstRun: Bool = false) {
        guard SignInGate.pass("storage switch", again: { open(project: p, target: target, firstRun: firstRun) }) else { return }      // PB-443
        if let w = windows[p.slug] {
            // the same run, or the same choice: shown again. Another choice while nothing runs: a new window for it
            if hosts[p.slug]?.running == true || hosts[p.slug]?.target == target {
                w.makeKeyAndOrderFront(nil); NSApp.activate(ignoringOtherApps: true)
                return
            }
            w.close()           // closed(): the resting host goes, its request is dropped
        }
        let existing = hosts[p.slug]
        let host = existing ?? StorageSwitchHost(project: p, target: target, firstRun: firstRun)
        hosts[p.slug] = host
        let w = NSWindow(contentViewController: NSHostingController(rootView: Localized { StorageSwitchView(host: host) }))
        w.styleMask = [.titled, .closable]
        w.title = L("storage.switch.window.title")
        w.isReleasedWhenClosed = false
        w.tabbingMode = .disallowed
        w.level = .floating
        host.onClose = { [weak w] in w?.close() }
        windows[p.slug] = w
        let slug = p.slug
        observers[slug] = NotificationCenter.default.addObserver(forName: NSWindow.willCloseNotification, object: w, queue: .main) { _ in
            MainActor.assumeIsolated { closed(slug) }
        }
        w.center(); w.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        if existing == nil { host.load() }
    }

    private static func closed(_ slug: String) {
        if let o = observers.removeValue(forKey: slug) { NotificationCenter.default.removeObserver(o) }
        windows[slug] = nil
        guard let h = hosts[slug], !h.running else { return }     // a run goes on: its host stays for the next open
        hosts[slug] = nil
        h.closedAtRest()
    }

    /// A run ended; with its window already closed the host is let go.
    static func ended(_ h: StorageSwitchHost) {
        guard windows[h.project.slug] == nil, hosts[h.project.slug] === h else { return }
        hosts[h.project.slug] = nil
        h.closedAtRest()
    }

    static func claim(_ slug: String) -> Bool {
        if let r = running, r != slug { return false }
        running = slug
        return true
    }

    static func releaseRun(_ slug: String) { if running == slug { running = nil } }

    /// The project's mode as projects.json holds it now (off the main thread); nil when it cannot be read.
    static func readMode(_ slug: String) async -> StorageMode? {
        await Task.detached(priority: .utility) { () -> StorageMode? in
            ProjectRegistry.load(from: AppPaths.projects).project(slug: slug)?.storageMode
        }.value
    }

    /// Drops the project's mode request (`sx3.projectModeRequests`) of the account signed in (PB-331: requests are kept per
    /// account and project, StorageServerSyncService.setRequest writes ProjectModeChoice.requestsKey).
    static func clearRequest(_ slug: String) {
        guard StorageServerSyncService.requests[slug] != nil else { return }
        StorageServerSyncService.setRequest(slug, nil)
    }

    /// PB-331: the last failed move or switch of each project (Settings > Storage shows it with Try again).
    static var failures: [String: StorageSwitchFailure] {
        StorageSwitchFailure.decode(UserDefaults.standard.dictionary(forKey: StorageSwitchFailure.defaultsKey) as? [String: String] ?? [:])
    }

    static func setFailure(_ slug: String, _ f: StorageSwitchFailure?) {
        let d = UserDefaults.standard
        let all = d.dictionary(forKey: StorageSwitchFailure.defaultsKey) as? [String: String] ?? [:]
        let next = StorageSwitchFailure.setting(all, slug: slug, f)
        guard next != all else { return }
        d.set(next, forKey: StorageSwitchFailure.defaultsKey)
        NotificationCenter.default.post(name: StorageServerSyncService.requestsChanged, object: nil)
    }

    static func tell(_ slug: String, mode: StorageMode) {
        NotificationCenter.default.post(name: StorageSwitchWindow.changed, object: nil, userInfo: ["slug": slug, "mode": mode.rawValue])
        Task { @MainActor in CallHistory.shared.scan() }     // PB-122-int-I (BUG M): the history paths follow the files of the new mode
    }

    // MARK: the list of projects to move ("Use this for all my projects", app-T4, PB-372)

    /// The listed projects as the window shows them (the saved list, read the way older versions saved it).
    static func moveRows() -> [StorageMoveList.Row] {
        let known = SettingsWindow.model.registry.projects.map { StorageMoveList.Known(slug: $0.slug, name: $0.name, mode: $0.storageMode) }
        return StorageMoveList.rows(pending: UserDefaults.standard.stringArray(forKey: StorageFirstRunWindow.pendingMoveKey) ?? [],
                                    projects: known, target: StorageFirstRunWindow.savedDefault)
    }

    /// Why the window cannot open now (nil = it can): the flag off, signed out, a call, a move already going.
    static func moveListBlocked() -> String? {
        let settings = SettingsWindow.model
        guard SX3Flag.on(settings.config), PacenoteAccount.shared.signedIn else { return "storage.moveList.blocked.account" }
        if CallEngine.shared.isRunning { return "storage.moveList.blocked.call" }
        if running != nil || StorageMoveBatch.shared.batch != nil { return "storage.moveList.blocked.busy" }
        return nil
    }

    /// Opens the one window for all listed projects. Returns the reason when it cannot open now (shown by the caller).
    @discardableResult
    static func openMoveList() -> String? {
        if let why = moveListBlocked() { AppLog.app("sx3 move list: not opened (\(why))"); return why }
        StorageMoveListWindow.show()
        return nil
    }
}

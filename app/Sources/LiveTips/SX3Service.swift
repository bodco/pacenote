import Combine
import Foundation
import LiveTipsCore

/// PB-122-int (D1, D4, D5; docs/specs/PB-122-int-integration.md): the one SX3 engine worker of this app run. It starts
/// lazily on the first op, only while the flag `sx3` is on and the person is signed in; it is started again once after an
/// exit nobody asked for (a later op starts it again too). The matching of answers by id, the timeouts and the
/// `mode` -> `mode_ack` answer live in `SX3Hub` (LiveTipsCore, CoreChecks IntP); this holder binds them to the app:
/// the engine program (as project memory resolves it), the Keychain dedup key, the session token, the registry.
///
/// Secrets: the token and the dedup key go to the worker over stdin only (`SX3Worker`); nothing here logs them. The
/// Keychain read and every file check run off the main thread.
@MainActor
final class SX3Service: ObservableObject {
    static let shared = SX3Service()

    /// What the migration screens show (phase, progress, the last error).
    @Published private(set) var status = SX3Engine.Status()
    /// The last progress, state, mode, pending or mirror event.
    @Published private(set) var lastUpdate: SX3Engine.Event?
    /// Every progress, state, mode, pending and mirror event, in order.
    let updates = PassthroughSubject<SX3Engine.Event, Never>()

    /// Why the worker could not start the last time (nil when it runs or was never asked to).
    @Published private(set) var startError: String?

    private let current = WorkerRef()
    private var hub: SX3Hub!
    private var starting: Task<Void, Error>?
    /// PB-348: at most 3 restarts of a worker that ends right after its start; then no process, and one notice.
    private var gate = SX3RestartGate()
    /// Set by the worker's first line (`ready`); an end before it is a worker that could not start.
    private var spoke = false
    private var stopping = false
    /// Bumped by each start: the exit of an older worker (stopped, then replaced) changes nothing.
    private var generation = 0
    private var sessionWatch: AnyCancellable?
    private var conditions: SX3Engine.Conditions?
    /// PB-279: a metered or constrained network (NWPath.isExpensive / isConstrained), set by the call engine's path monitor.
    private var metered = false
    private var conditionTimer: Timer?

    private init() {
        let current = self.current
        hub = SX3Hub(send: { c in
            guard let w = current.worker, w.running else { return false }
            w.send(c)
            return true
        }, mode: Self.modePorts, onUpdate: { [weak self] e in
            // the hub calls this on the worker's queue (main)
            MainActor.assumeIsolated {
                self?.lastUpdate = e
                self?.updates.send(e)
            }
        })
        // another person or a sign-out: the worker holds the old token and dedup key, so it stops; the ids are theirs
        sessionWatch = PacenoteAccount.shared.$session.map { $0?.email }.removeDuplicates().dropFirst()
            .sink { [weak self] _ in
                MainActor.assumeIsolated {
                    SX3ProjectIDs.shared.clear()
                    self?.gate.reset()
                    self?.stop()
                }
            }
    }

    /// The flag `sx3` (config.json features), from the settings already in memory.
    var flagOn: Bool { SX3Flag.on(SettingsWindow.model.config) }

    var running: Bool { current.worker?.running == true }

    // MARK: ops

    /// A new op id.
    func newID() -> String { hub.newID() }

    /// Starts the worker if needed, sends the op and waits for its answering event: 120 s, or until the end for a real
    /// move or a switch (`Command.longRunning`). Throws `SX3Hub.Failure` or `SX3Worker.StartError`.
    func request(_ c: SX3Engine.Command) async throws -> SX3Engine.Event {
        try await request(c, timeout: c.longRunning ? nil : 120)
    }

    /// As `request(_:)` with the caller's timeout; nil waits until the answer or the worker's exit.
    func request(_ c: SX3Engine.Command, timeout: Double?) async throws -> SX3Engine.Event {
        try await ensureStarted()
        return try await hub.request(c, timeout: timeout)
    }

    /// An op with no answer (`fetched`, `pause`, `resume`).
    func send(_ c: SX3Engine.Command) async throws {
        try await ensureStarted()
        guard let w = current.worker, w.running else { throw SX3Hub.Failure.notRunning }
        w.send(c)
    }

    /// Pause or resume from the Mac's state (a call, the battery, a metered network); nothing when no worker runs.
    /// Kept, so a worker started later (lazily, or the restart) pauses at once during a call.
    func update(_ c: SX3Engine.Conditions) {
        let was = conditions.flatMap { SX3Engine.pauseReason($0) }
        conditions = c
        current.worker?.update(c)
        // PB-279: an upload pass a pause stopped is tried again as soon as the pause ends (the 5 minute pass is the fallback)
        if was != nil && SX3Engine.pauseReason(c) == nil { CallEngine.shared.workspaceKick("pause ended", after: 5) }
    }

    /// PB-279: all three conditions of the Mac, read now (a call, the power source and level, the network); the worker is
    /// told only when the pause reason changes.
    func refreshConditions() {
        update(SX3Engine.Conditions(inCall: CallEngine.shared.isRunning, onBattery: PowerState.onBattery,
                                    batteryPercent: PowerWatch.percent, metered: metered))
    }

    /// The network changed (from the call engine's path monitor).
    func setMetered(_ m: Bool) {
        guard m != metered else { return }
        metered = m
        refreshConditions()
    }

    /// For the life of the worker: a call has no event to hear, so it is read every 3 seconds (a memory read); the power
    /// source and the network report their own changes.
    private func startConditionWatch() {
        PowerWatch.start()
        CallEngine.shared.workspaceWatchNetwork()
        conditionTimer?.invalidate()
        let t = Timer(timeInterval: 3, repeats: true) { [weak self] _ in
            let span = ActionTrail.span(UITimerPolicy.tickName("sx3_conditions")); defer { span.end() }
            MainActor.assumeIsolated { self?.refreshConditions() }
        }
        t.tolerance = 1
        RunLoop.main.add(t, forMode: .common)
        conditionTimer = t
    }

    /// Stops the worker (sign-out, quit); the next op starts it again.
    func stop() {
        guard let w = current.worker else { return }
        stopping = true
        w.stop()
    }

    // MARK: PB-461: the refresh of the components after an app update

    /// Set while the refresh after an app update replaces Pacenote's Python and packages: no worker starts (an op fails
    /// with a start error and is tried again later, as when the worker cannot start).
    private(set) var heldForUpdate = false

    /// Not a safe point to stop the worker: an op waits for its answer (an upload, a move, a switch), an op whose wait
    /// timed out is not answered yet (the worker may still upload; an hour at most), or a start runs.
    var busy: Bool { starting != nil || (running && (hub.waitingCount > 0 || hub.unanswered(within: 3600) > 0)) }

    /// Stops the worker for the refresh and keeps it stopped until `releaseHold`. The caller checked `busy` first.
    func holdForUpdate() {
        heldForUpdate = true
        if running { AppLog.app("sx3 worker: stopped for the update of the components") }
        stop()
    }

    /// The refresh ended: the worker may start again; `restart` starts it now (it ran before the hold).
    func releaseHold(restart: Bool) {
        guard heldForUpdate else { return }
        heldForUpdate = false
        guard restart else { return }
        AppLog.app("sx3 worker: started again after the update of the components")
        Task { @MainActor in try? await self.ensureStarted() }
    }

    // MARK: D5: the server project id

    /// The project's server id from the call sync's registration (`POST /v1/projects`, the same organization rule as a
    /// call of the project). The registration keeps its own cache per account and organization and forgets an id after
    /// an organization move or a 422, so it is asked every time; `SX3ProjectIDs` keeps the answer for the synchronous
    /// readers (the `mode` event, ServerPrep).
    func serverProjectID(for p: Project) async throws -> String {
        guard let me = await PacenoteAccount.shared.meNow() else { throw PacenoteAccountError.notSignedIn }
        let org = PacenoteServer.orgForCall(stored: "", onServer: false, linkedOrg: p.homeOrg, me: me)
        let bodyOrg = (me.org(org)?.isPersonal ?? true) ? "" : org
        let id = try await CallSyncService.shared.projectID(p, orgID: bodyOrg, personal: bodyOrg.isEmpty)
        SX3ProjectIDs.shared.remember(slug: p.slug, id: id)
        return id
    }

    // MARK: PB-285: the project's graph

    /// Tells the worker which organization and evidence store the project's graph has (it keeps both). Nothing for a project
    /// with no evidence store or no organization id; a failure is only logged (the files move and upload as before, and the
    /// check before the flip then has no graph settings to check).
    func configureGraph(for p: Project, serverID: String) async {
        guard let uid = p.evidenceUid, !uid.isEmpty, let me = await PacenoteAccount.shared.meNow() else { return }
        let org = PacenoteServer.orgForCall(stored: "", onServer: false, linkedOrg: p.homeOrg, me: me)
        guard !CallSync.orgQuery(org).isEmpty else { return }
        do {
            _ = try await request(.graphUpload(id: newID(), project: serverID, org: org, uid: uid, configOnly: true), timeout: 30)
        } catch { AppLog.app("sx3 graph: settings not sent (\(type(of: error)))") }
    }

    // MARK: the worker

    func ensureStarted() async throws {
        // PB-461: first, so an op never reaches a worker that is being stopped for the refresh
        if heldForUpdate { throw SX3Worker.StartError.launch("held for the update of the components") }
        if running { return }
        // PB-348: the gate is closed after the restarts a worker that cannot start was allowed: nothing is spawned again
        if gate.closed { throw SX3Worker.StartError.launch("the engine keeps ending right after its start") }
        if let starting { return try await starting.value }
        let t = Task { @MainActor in try await self.launch() }
        starting = t
        do { try await t.value; starting = nil } catch { starting = nil; throw error }
    }

    private struct Prepared { let plan: EvidenceEngine.Plan; let key: SX3Engine.DedupKey }

    private func launch() async throws {
        guard flagOn else { throw SX3Worker.StartError.flagOff }
        guard PacenoteAccount.shared.signedIn else { throw SX3Worker.StartError.noToken }
        let config = SettingsWindow.model.config
        let saved = config.engine, support = AppPaths.support.path
        let appRoot = config.effectiveAppRoot(appSupport: support)
        let bundleEngine = ((Bundle.main.resourcePath ?? "") as NSString).appendingPathComponent("engine/spikes/m0")
        // the engine's files and the Keychain (it can prompt) are read off the main thread
        let prepared = await Task.detached(priority: .utility) { () -> Prepared in
            let fm = FileManager.default
            let plan = EvidenceEngine.plan(saved: saved, appRoot: appRoot, bundleEngine: bundleEngine,
                                           exists: { fm.fileExists(atPath: $0) }, isExecutable: { fm.isExecutableFile(atPath: $0) })
            return Prepared(plan: plan, key: SX3Engine.dedupKey(store: SecretStore(service: BuildVariant.appBundleID)))
        }.value
        guard case let .ready(engine, _) = prepared.plan else {
            startError = "engine missing"
            throw SX3Worker.StartError.launch("the engine program is missing")
        }
        guard case let .key(key) = prepared.key else {
            startError = "dedup key"
            throw SX3Worker.StartError.noDedupKey(prepared.key)
        }
        let spawn = SX3Engine.spawn(python: engine.sidecarPython, coreDir: engine.sidecarDir, support: support,
                                    base: ProcessInfo.processInfo.environment, secrets: [key])
        let hub = self.hub!
        generation += 1
        stopping = false
        spoke = false
        let gen = generation
        let w = SX3Worker(
            spawn: spawn, api: PacenoteAccount.shared.base.absoluteString, dedupKey: key,
            token: { @MainActor in try? await PacenoteAccount.shared.accessToken() },
            queue: .main, log: { AppLog.app($0) },
            onStatus: { [weak self] s in MainActor.assumeIsolated { self?.status = s } },
            onEvent: { [weak self] id, e in MainActor.assumeIsolated { if let self, self.generation == gen { self.spoke = true } }; hub.receive(id: id, event: e) },
            onExit: { [weak self] code in MainActor.assumeIsolated { self?.exited(code, generation: gen) } })
        startConditionWatch()
        refreshConditions()                                // PB-279: the Mac's state is known before the first op
        current.worker = w
        if let conditions { w.update(conditions) }        // sent right after the hello
        do {
            try await w.start(flagOn: flagOn)
            startError = nil
        } catch {
            startError = "\(error)"
            throw error
        }
    }

    private func exited(_ code: Int32, generation gen: Int) {
        guard gen == generation else { return }
        hub.exited()
        conditionTimer?.invalidate(); conditionTimer = nil
        // the next start builds a worker from the engine and the key as they are then
        current.worker = nil
        if stopping { stopping = false; return }
        guard flagOn, PacenoteAccount.shared.signedIn else { return }
        // PB-348 (0.34.2 started it once; later ops started it again without end, 161 times on build 5013): up to 3
        // restarts of a worker that ends right after its start, then the gate closes and the person sees one notice
        switch gate.ended(spoke: spoke) {
        case .restart:
            AppLog.app("sx3 worker: ended by itself (\(code)), starting it again")
            Task { @MainActor in try? await self.ensureStarted() }
        case .giveUp(let notify):
            if startError == nil { startError = "exit \(code)" }     // the call page says why its files wait
            guard notify else { return }
            AppLog.app("sx3 worker: ended right after its start \(SX3RestartGate.restartsAllowed + 1) times (\(code)), not started again")
            // the action makes the Try again button: a retry closure alone shows none (NoticeCenter.post)
            NoticeCenter.shared.post(L("sx3.worker.gaveUp"), level: .warning, action: .retry, retry: { [weak self] in
                MainActor.assumeIsolated { self?.reopen() }
            })
        }
    }

    /// PB-348: opens the restart gate and starts the worker (the notice's Try again; a repair of the components or a
    /// retry of the waiting files can call it too).
    func reopen() {
        gate.reset()
        startError = nil
        Task { @MainActor in try? await self.ensureStarted() }
    }

    // MARK: D4: the mode the worker set on the server

    private static let modePorts = SX3Hub.ModePorts(
        slug: { id in
            if let s = SX3ProjectIDs.shared.slug(id: id) { return s }
            // an organization project's id is known without the cache (ServerPrep's best guess)
            return await MainActor.run { SettingsWindow.model.registry.projects.first { ServerPrep.serverProjectID($0) == id }?.slug }
        },
        write: { slug, mode in
            await MainActor.run {
                let ok = SettingsWindow.model.registry.update(slug: slug) { $0.storageMode = mode }
                CallHistory.shared.scan()      // PB-122-int-I (BUG M): the call files moved with the switch, so the history paths follow
                return ok
            }
        },
        read: { slug in
            await Task.detached(priority: .utility) { () -> StorageMode? in
                ProjectRegistry.load(from: AppPaths.projects).project(slug: slug)?.storageMode
            }.value
        })
}

/// The worker the hub writes to, read from the worker's queue as well as the main actor.
private final class WorkerRef: @unchecked Sendable {
    private let lock = NSLock()
    private var w: SX3Worker?
    var worker: SX3Worker? {
        get { lock.lock(); defer { lock.unlock() }; return w }
        set { lock.lock(); w = newValue; lock.unlock() }
    }
}
